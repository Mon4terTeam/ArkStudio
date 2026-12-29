# 属性系统与面板四乘区

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [伤害计算与防护管线](./damage.md) · [治疗与生命回复](./heal-and-recovery.md) · [元素损伤与爆发机制](./elemental-damage.md) · [Buff 系统](../status/buff-system.md) · [异常状态与抵抗](../status/abnormal-states.md)

属性系统负责战斗外角色基础面板装配，以及战斗内实体实时属性（与异常状态标志/抗性）的四乘区合成、修饰器聚合、上下限钳制（Clamp）与脏标记缓存。

---

## 1. 宏观管线与战前装配

![属性系统初始化与面板四乘区计算管线](../diagrams/core-02-attribute-pipeline.svg)

属性数据流分为战前静态装配与战中实时计算两个阶段：

1. **战前面板构建（入场前）**：[Torappu.AttributesCalculator](../assets/il2cpp/dump.cs#L92861) 读取角色基础数据 [CharacterData](../assets/il2cpp/dump.cs#L92874)、养成输入（精英化、等级、潜能、信赖、模组 [AttributesCalculator.Input](../assets/il2cpp/dump.cs#L92811)）及外部 Buff（`ExternalBuff`），输出静态 [Torappu.AttributesData](../assets/il2cpp/dump.cs#L167090)。
2. **战斗内实时属性管线**：[Torappu.Battle.Attributes](../assets/il2cpp/dump.cs#L385258) 持有实体的原始属性数组 `m_rawData`（`ObscuredFP[]`）、缓存数组 `m_cachedData`（`ObscuredFP[]`）、默认范围 `m_dataRange`、覆写范围 `m_overrideDataRange` 与按属性槽索引的修饰器集合 `m_attributeModifiers`（`HashSet<IAttributesModifier>[]`）。
3. **修饰器接入边界**：所有战斗内动态修改实体属性或异常标志的对象均须实现 [Attributes.IAttributesModifier](../assets/il2cpp/dump.cs#L385165) 接口（继承自 [Attributes.IAttributesDataProvider\<AttributeType\>](../assets/il2cpp/dump.cs#L385156)），通过 `AddModifier` / `RemoveModifier` 注册或注销。
4. **上下游交互**：
   - 上游输入：`Entity.Init` 初始化实体属性；`Buff`、`BasicSkill`、`EnemySkill`、`FeverBehaviour`、`DeckBuffWrapper`、`EPController`、各类 `States` 等作为 `IAttributesModifier` 注入修饰。
   - 下游输出：`Entity` 各属性访问器（如 `get_atk`、`get_def`、`get_maxHp`、`get_moveSpeed`、`get_attackTime` 等）调用 `Attributes.GetValue` / `GetValueRoundToInt` 向[伤害结算](./damage.md)、移动与阻挡、技能与技力系统提供实时数值。

> [!NOTE]
> `dump.cs` 中另存在同名组件 [Torappu.Battle.AttributesCalculator](../assets/il2cpp/dump.cs#L513166)（继承 `MonoBehaviour`，仅含 `_characterDB` / `_uniequipDB` / `_characterInst` / `_characterAttributes` 序列化字段），属编辑器/测试预览用途，与静态面板计算类 [Torappu.AttributesCalculator](../assets/il2cpp/dump.cs#L92861) 无关。

### 1.1 战前面板装配规则

- **模组白值外层叠加**：`AttributesCalculator._CalculateFinalAttribute` 的计算公式为：
  ```csharp
  FP v = (((rawValue + addition) * TSMath.Max(FP.Zero, multiplier) + finalAddition) * finalScaler) + equipAddValue;
  return TSMath.Clamp(v, range.x, range.y);
  ```
  模组白值加成 `equipAddValue`（`s_finalEquipAdditions`）加在**四乘区全部算完之后、Clamp 之前的最外层**，不受战前外部 Buff 乘区缩放。
- **肉鸽战前属性公式**：`RoguelikeBattleManager._ApplyFinalAttributes` 按以下方式计算藏品等肉鸽战前属性加成：
  $$\text{final} = \text{Clamp}\big((\text{raw} + C_{\text{add}}) \times (1 + C_{\text{mul\_add}}) \times C_{\text{mul}},\ \min,\ \max\big)$$
- **默认值与缺失范围回退**：`AttributesData..ctor` 将 `MAX_DECK_STACK_CNT` 默认值初始化为 `-1`；未标注显式 `[Meta]` 上下限的属性在 `AttributeMetaAttribute.GetRangeAsTVector2` 中回退至 `FP.MinValue` / `FP.MaxValue`。
- **职业掩码判定**：`BattleUtil.CheckProfessionMask(mask, targetProf, treatNoneAsAll)` 在 `treatNoneAsAll == true && mask == 0` 时返回 `true`（兼容全职业），否则按 `(targetProf & mask) == targetProf` 判定；客户端共定义 `78` 个干员职业分支（含第 78 号 `mechanizedrifleman` 阵地射手）。

---

## 2. 战斗内四乘区公式与修饰器装配

### 2.1 四乘区合成与上下限 Clamp

`Torappu.Battle.Attributes._CalculateAttributeValue` 实现了战斗内单槽位属性的实时合成管线，全部运算在 Q32.32 定点数 `FP` 上执行：

```csharp
FP Dp = FP.Zero;      // 直接加算初值 0
FP Dt = FP.One;       // 直接乘算初值 1（即 1 + Σmultiplier）
FP Fp = FP.Zero;      // 最终加算初值 0
FP Ft = FP.One;       // 最终乘算初值 1

// 仅遍历 m_attributeModifiers[attr]；GetValue 返回 true 才累加
foreach (var mod in m_attributeModifiers[(int)attr]) {
    if (mod.GetValue(attr, out var add, out var mul, out var fAdd, out var fScaler)) {
        Dp += add;
        Dt += mul;
        Fp += fAdd;
        Ft *= fScaler;
    }
}

m_dirtyMask &= ~(1L << (int)attr);
FP raw = m_rawData[(int)attr].Decrypt();
FP res = (((raw + Dp) * TSMath.Max(FP.Zero, Dt)) + Fp) * Ft;
FP clamped = TSMath.Clamp(res, GetMinValue(attr), GetMaxValue(attr));
m_cachedData[(int)attr] = (ObscuredFP)clamped;
return clamped;
```

- **上下限覆盖规则（`GetMinValue` / `GetMaxValue`）**：当 `m_overrideDataRange[attr].HasValue` 为真时，**完全替换** `m_dataRange[attr]`（而非取交集）。
- **入场初始化 Clamp（`Attributes.Reset`）**：遍历 `AttributesData.fieldMetas`，先将 `[Meta]` 的 `GetRangeAsTVector2()` 写入 `m_dataRange`，对每个 `rawData` 初始值执行一次 `TSMath.Clamp(val, min, max)` 后才写入 `m_rawData`、拷贝至 `m_cachedData` 并清零 `m_dirtyMask`；同时把 `AttributesData` 上的 `stunImmune` 等布尔字段转为初始免疫计数写入 `m_abnormalImmuneCounter` / `m_abnormalComboMgr`。
- **整数面板取整（`GetValueRoundToInt`）**：经 `MathUtil.RoundToInt` 调用 `FP.Round`，采用**严格银行家舍入（四舍六入五成双）**。

### 2.2 `ProcessFinalScaler` 与来源实体重定向（鼓舞）

`SharedUtils.ProcessFinalScaler(FP x)` 的定义如下：

```csharp
return (x >= FP.Zero) ? x : (FP.One + x);
```

当 `x == 0` 时满足 `x >= 0`，原样返回 `0` 而不是 `1`；当配置负值（如 `-0.10` 表示降低 10%）时，转换为 `1 + (-0.10) = 0.90`。

`Buff._LoadAttributesModifier(AttributeModifierData data, int stackCnt)` 在装载属性修饰时按以下顺序执行：

1. 将 38 个属性槽位归零（`m_attributeFinalScalers` 归 `1`）。
2. 读取单条修饰值 `val`：若 `loadFromBlackboard` 为真则先尝试 `blackboard.TryGetFP(Enum2Str(attrType))`，未命中则回退静态 `modifier.value`。
3. **先乘层数，再执行 `ProcessFinalScaler`**：
   ```csharp
   val = val * (FP)stackCnt;
   ```
   因此对可叠层的负值 `FINAL_SCALER`（例如每层 `-0.10`、叠 3 层），计算结果为 $\text{ProcessFinalScaler}(-0.30) = 0.70$，呈**线性累加衰减**而非 $0.90^3 = 0.729$。
4. **`fetchBaseValueFromSourceEntity == true` 乘区重定向（鼓舞机制）**：
   先执行 `m_source.Lock()` 获取来源实体，若来源实体为空则直接跳过该修饰项；否则读取 `srcVal = source.attributes.GetValue(attrType)` 并按以下规则写入：

   | `FormulaItemType` | 计算式 | 实际写入 Buff 数组 | 等效四乘区归属 |
   |---|---|---|---|
   | `ADDITION (0)` | `srcVal + val` | `m_attributeAdditions` | 直接加算区 `Dp` |
   | `MULTIPLIER (1)` | `srcVal * val` | **`m_attributeAdditions`（重定向）** | **直接加算区 `Dp`** |
   | `FINAL_ADDITION (2)` | `srcVal + val` | `m_attributeFinalAdditions` | 最终加算区 `Fp` |
   | `FINAL_SCALER (3)` | `srcVal * ProcessFinalScaler(val)` | **`m_attributeFinalAdditions`（重定向）** | **最终加算区 `Fp`** |

5. **`fetchBaseValueFromSourceEntity == false` 标准路径**：
   - `ADDITION (0)` → `m_attributeAdditions += val`
   - `MULTIPLIER (1)` → `m_attributeMultipliers += val`
   - `FINAL_ADDITION (2)` → `m_attributeFinalAdditions += val`
   - `FINAL_SCALER (3)` → `m_attributeFinalScalers *= ProcessFinalScaler(val)`
6. 装载结束后，若来源实体非空则调用 `m_runtimeAttributesSnapshot.TakeSnapshot(source.attributes)`。
7. 读取阶段 `Buff.GetValue` 检查 `get_isEnabled()`：未启用时输出 `(0, 0, 0, 1)` 并返回 `false`；启用时返回四组数组对应槽位值并返回 `true`。

### 2.3 `Entity` 属性 Getter 与攻速/移速换算

| Getter | 实现逻辑 |
|---|---|
| `Entity.get_atk` | 直接返回 `Attributes.GetValue(ATK)` |
| `Entity.get_maxHp` / `get_def` / `get_magicResistance` | 直接委托 `Attributes.GetValue` |
| `Entity.get_moveSpeed` | 返回 `(Attributes.GetValue(MOVE_SPEED) * FP(BattleOptions.MOVE_MULTIPLIER)).AsFloat()`；其中 `BattleOptions.MOVE_MULTIPLIER = 0.5f`（面板 `1.0` 移速对应 `0.5` 格/秒） |
| `Entity.get_attackTime` | 调用 `BattleFormula.CalculateAttackInterval(GetValue(BASE_ATTACK_TIME), GetValue(ATTACK_SPEED))`：将攻速 Clamp 至 `[10, 600]` 后计算 `baseAttackTime / (clampedAspd / 100)` |

- **攻速双重下限差异**：`AttributesData` 上的 `[Meta(7, 20)]` 将 `ATTACK_SPEED` 属性默认下限 Clamp 在 **`20`**；而 `BattleFormula.CalculateAttackInterval` 内部另将攻速 Clamp 在 **`[10, 600]`**。上限 `600` 由 `BattleFormula` 硬编码约束，下限 `10` 仅当 `OverrideDataRange` 覆写突破默认 `20` 后才会生效。关于攻击帧率与动作节奏，详见 [攻击节奏](../unit/attack-rhythm.md)。

---

## 3. `IAttributesModifier` 分类与属性脏回调

### 3.1 20 个 `IAttributesModifier` 实现类分类

客户端共有 **20 个直接实现 `Attributes.IAttributesModifier` 的类**（另含 29 个未重写子类），按实际职责分为两类：

- **参与数值属性四乘区计算（仅 3 个类）**：
  1. `Torappu.Battle.Buff`：主力属性修饰器。
  2. `Torappu.Battle.SimpleAttributeModifier`：直接按槽位返回自身四组 `FP[]` 并恒返回 `true`。
  3. `Torappu.Battle.Deck.Card.DeckBuffWrapper`：需 `checkAffectInDeckAndDummy == true`，按 `stackMode == 1 ? stackCnt : 1` 从黑板读取**首个匹配该 `AttributeType` 的修饰项**并乘 `stackCnt`；其 `FINAL_SCALER` 分支直接写 `*a6 = val * stackCnt`，**不调用 `ProcessFinalScaler`**。
- **纯异常标志修饰器（其余 17 个类）**：`GetValue` 恒返回 `false` 或 `get_attributeMask` 恒返回 `0`，仅通过 `AddModifier` 向 `m_abnormalFlagModifiers` 注册异常/免疫掩码，不产生任何数值属性修饰（详参 [异常状态与抵抗](../status/abnormal-states.md)）。

| # | 类全名 | `dump.cs` 行号 | `GetValue` RVA | `get_attributeMask` RVA | 数值修饰行为 |
|---:|---|---:|---|---|---|
| 1 | `Torappu.Battle.SimpleAttributeModifier` | [L385403](../assets/il2cpp/dump.cs#L385403) | `0x6936E0` | `0x52CD20` | **生效**（返回四数组） |
| 2 | `Torappu.Battle.Buff` | [L390793](../assets/il2cpp/dump.cs#L390793) | `0x6C15C0` | `0x6CF8A0` | **生效**（`isEnabled` 时） |
| 3 | `Torappu.Battle.Deck.Card.DeckBuffWrapper` | [L393641](../assets/il2cpp/dump.cs#L393641) | `0x71CB00` | `0x71D490` | **生效**（手牌/虚拟单位） |
| 4 | `Torappu.Battle.EnemySkill`（含 1 子类） | [L396793](../assets/il2cpp/dump.cs#L396793) | `0x730140` | `0x731630` | 恒返回 `false`（纯异常） |
| 5 | `Torappu.Battle.Entity.EPController` | [L397222](../assets/il2cpp/dump.cs#L397222) | `0x75CD90` | `0x75E1B0` | 恒返回 `false`（纯异常） |
| 6 | `Torappu.Battle.BasicSkill`（含 26 子类） | [L437822](../assets/il2cpp/dump.cs#L437822) | `0x9C7AE0` | `0x9CCA90` | 恒返回 `false`（纯异常） |
| 7 | `Torappu.Battle.FeverBehaviour`（含 1 子类） | [L438652](../assets/il2cpp/dump.cs#L438652) | `0x9D4B10` | `0x9D64A0` | 恒返回 `false`（纯异常） |
| 8 | `MoveLikeRespawnSkillHelper.AbnormalFlagModifier` | [L440293](../assets/il2cpp/dump.cs#L440293) | `0x9DCBC0` | `0x6B69E0` | 恒返回 `false`（纯异常） |
| 9–12 | `Character.States.{Doze,Freeze,Reborn,Dialog}State` | `L458433`–`L458664` | `0xAE2DA0` 等 | `0xAE3490` 等 | `mask=0` / 恒 `false` |
| 13–19 | `Enemy.States.{Freeze,Levitate,Unbalance,Disappear,Blink,Reborn,Dialog}State` | `L460858`–`L461562` | `0xB0F770` 等 | `0xB10030` 等 | `mask=0` / 恒 `false` |
| 20 | `Torappu.Battle.Skills.SandboxV3RecipeHolder` | [L515139](../assets/il2cpp/dump.cs#L515139) | `0xD95CC0` | `0xD97090` | 恒返回 `false`（纯异常） |

> [!NOTE]
> 另存在 `SandboxV3BattleStatManager.SandboxV3StatSimpleModifier`（[L537854](../assets/il2cpp/dump.cs#L537854)），其实现的是 `IAttributesDataProvider<SandboxV3StatType>`，不实现 `Attributes.IAttributesModifier`，不参与实体 `AttributeType` 管线。`MoveLikeRespawnSkillHelper.AbnormalFlagModifier` 的 `get_attributeMask` 与 `get_abnormalAntiMask`、`get_abnormalComboMask` 共享 RVA `0x6B69E0`（`return 0` 空实现）。

### 3.2 缓存失效与属性脏回调链

调用 `AddModifier`、`RemoveModifier`、`MarkAttributeDirty` 或 `MarkAttributesDirty` 时，置位 `m_dirtyMask` 对应比特位并触发 `onAttributeMarkedDirty`。下一次调用 `GetValue` 读取该槽位时若脏位为 `1`，才执行 `_CalculateAttributeValue` 并刷新 `m_cachedData`（惰性重算）。

`Entity.OnAttributeDirty` 及各子类覆写（`Unit`、`Character`、`Enemy`）负责将属性变化实时同步到依赖组件：

| 变更属性槽 | 触发动作 |
|---|---|
| `MAX_HP (0)` | 立即按比例缩放当前血量 `set_hp((oldHp / oldMaxHp) * newMaxHp)`（`minusHp` 不变），并刷新 `_UpdateHpRecovery(0)` 与 `m_hpRecoveryTimer` |
| `MAX_EP (28)` | 遍历全部 5 种元素按比例缩放 `m_ep[elem] = (oldEp / oldMaxEp) * newMaxEp`，并刷新 `_UpdateEpRecovery(0)` 与 `m_epRecoveryTimer` |
| `ATTACK_SPEED (7)` / `BASE_ATTACK_TIME (8)` | 重算 `BattleFormula.CalculateAttackInterval` 并通知所有 `Ability` |
| `SP_RECOVERY_PER_SEC (14)` / `SP_RECOVER_RATIO (30)` | 驱动 `SpController.UpdateSpRecoveryPerSec` |
| `BLOCK_CNT (5)` | 在 `Character` / `Enemy` 中触发 `BlockManager.UpdateBlockees` + `BuffContainer.OnBlockCntChanged`（敌人阻挡数降为 `0` 时调用 `ReleaseBlock`） |
| `TAUNT_LEVEL (20)` | 触发 `Character.UpdateHatred` |
| `BLOCK_RADIUS_SCALE (37)` | 触发 `Character.RevalidateBlockees` |

---

## 4. 数值算例

### 算例 1：战斗内四乘区与鼓舞重定向

设某干员入场基础攻击力 `raw = 800`，战中同时拥有：
- 技能直接加算 `ADDITION +120` 与直接乘算 `MULTIPLIER +0.60`（即 $+60\%$）；
- 来自攻击力为 `600` 的辅助干员的鼓舞 Buff（`fetchBaseValueFromSourceEntity = true`、`FormulaItemType = FINAL_SCALER (3)`、配置系数 `0.50`）；
- 另一个独立 Buff 的攻击力提升 `FINAL_SCALER 1.20`（非鼓舞，进入 `Ft`）。

结算过程：
1. 鼓舞项重定向：`srcVal = 600`，$\text{ProcessFinalScaler}(0.50) = 0.50$，计算 $600 \times 0.50 = 300$，**重定向写入 `Fp`**（而非 `Ft`）；
2. 汇总四乘区：$D_p = 120$，$D_t = 1 + 0.60 = 1.60$，$F_p = 300$，$F_t = 1.20$；
3. 合成结果：
   $$(((800 + 120) \times \max(0,\ 1.60)) + 300) \times 1.20 = (920 \times 1.60 + 300) \times 1.20 = 1772 \times 1.20 = 2126.4$$
4. 若取整数面板显示（`GetValueRoundToInt`），经 `FP.Round` 银行家舍入后为 `2126`（若小数部分恰好为 `.5`，向偶数舍入）。

### 算例 2：可叠层负值 `FINAL_SCALER` 虚弱与 `Dt` 归零保护

设某单位基础攻击力 `raw = 1000`，同时承受：
- 1 个可叠层虚弱 Buff，每层 `ATK FINAL_SCALER = -0.10`，当前叠至 `stackCnt = 3` 层；
- 1 个独立直接乘算减益 `ATK MULTIPLIER = -1.20`（无其他正直接乘算）。

结算过程：
1. `Buff._LoadAttributesModifier` 先乘层数：$\text{val} = -0.10 \times 3 = -0.30$，再调用 $\text{ProcessFinalScaler}(-0.30) = 1 + (-0.30) = 0.70$（而非 $0.90^3 = 0.729$）；
2. 直接乘算区：$D_t = 1 + (-1.20) = -0.20$，经 `TSMath.Max(0, Dt)` 截断为 `0`；
3. 若无其他加算项，`(((1000 + 0) * 0) + 0) * 0.70 = 0`，不会出现负攻击力。

### 算例 3：攻速双重下限与移速换算

设某单位 `BASE_ATTACK_TIME = 1.0`，`MOVE_SPEED = 1.2`，受某 Buff 施加 `ATTACK_SPEED ADDITION = -95`（初始 `attackSpeed = 100`）：
1. 默认范围下：`AttributesData` 的 `[Meta(7, 20)]` 将 `ATTACK_SPEED` 钳制在 `20`，实际攻击间隔为 $1.0 / (20 / 100) = 5.0\text{ s}$；
2. 若关卡/机制通过 `OverrideDataRange(ATTACK_SPEED, min=5, max=null)` 突破 `20` 的属性下限，则 `Attributes.GetValue(ATTACK_SPEED)` 返回 `5`，但 `BattleFormula.CalculateAttackInterval` 仍按硬编码下限 `10` 截断，实际攻击间隔为 $1.0 / (10 / 100) = 10.0\text{ s}$；
3. 该单位实时移速 `Entity.get_moveSpeed` 返回 $1.2 \times 0.5 = 0.6$ 格/秒。

---

## 5. 枚举、字段偏移与常量附录

### 5.1 `Torappu.AttributeType` 完整枚举与 `[Meta]` 上下限

位置：[dump.cs L1518805-L1518848](../assets/il2cpp/dump.cs#L1518805-L1518848)（`TypeDefIndex: 39315`，底层类型 `int`）。共定义了 **`38` 个有效属性槽位（`0` ~ `37`）**，哨兵值 `E_NUM = 38`（含 `4` 个保留槽 `RESERVED_0` ~ `RESERVED_3`）。

| 数值 | 枚举成员名 | 语义 / 对应 `AttributesData` 字段 | `[Meta]` 默认上下限（来自 `AttributesData`） |
|---:|---|---|---|
| `0` | `MAX_HP` | `maxHp`（最大生命值） | `min = 1`（无 `max`） |
| `1` | `ATK` | `atk`（攻击力） | `min = 0`（无 `max`） |
| `2` | `DEF` | `def`（防御力） | `min = 0`（无 `max`） |
| `3` | `MAGIC_RESISTANCE` | `magicResistance`（法术抗性） | `min = 0, max = 100` |
| `4` | `COST` | `cost`（部署费用） | `min = 0`（无 `max`） |
| `5` | `BLOCK_CNT` | `blockCnt`（阻挡数） | `min = 0`（无 `max`） |
| `6` | `MOVE_SPEED` | `moveSpeed`（移动速度属性） | `min = 0.1`（无 `max`） |
| `7` | `ATTACK_SPEED` | `attackSpeed`（攻击速度） | `min = 20`（无 `max`） |
| `8` | `BASE_ATTACK_TIME` | `baseAttackTime`（基础攻击间隔） | `min = 0`（无 `max`） |
| `9` | `RESERVED_0` | 保留槽位 0 | 无对应字段 |
| `10` | `RESERVED_1` | 保留槽位 1 | 无对应字段 |
| `11` | `RESERVED_2` | 保留槽位 2 | 无对应字段 |
| `12` | `RESERVED_3` | 保留槽位 3 | 无对应字段 |
| `13` | `HP_RECOVERY_PER_SEC` | `hpRecoveryPerSec`（每秒生命回复固定值） | `min = 0`（无 `max`） |
| `14` | `SP_RECOVERY_PER_SEC` | `spRecoveryPerSec`（每秒技力回复固定值） | `min = 0`（无 `max`） |
| `15` | `ABILITY_RANGE_FORWARD_EXTEND` | `abilityRangeForwardExtend`（攻击范围前向延伸） | `[Meta(15)]` 无显式上下限 |
| `16` | `MAX_DEPLOY_COUNT` | `maxDeployCount`（最大部署数占位） | `min = 0`（无 `max`） |
| `17` | `DEF_PENETRATE` | `defPenetrate`（比例无视防御） | `min = 0, max = 1` |
| `18` | `MAGIC_RESIST_PENETRATE` | `magicResistPenetrate`（比例无视法抗） | `min = 0, max = 1` |
| `19` | `HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO` | `hpRecoveryPerSecByMaxHpRatio`（按最大生命比例每秒回血） | `min = 0, max = 1` |
| `20` | `TAUNT_LEVEL` | `tauntLevel`（嘲讽等级） | `min = -2, max = 2` |
| `21` | `RESPAWN_TIME` | `respawnTime`（再部署时间） | `min = 0`（无 `max`） |
| `22` | `MAX_DECK_STACK_CNT` | `maxDeckStackCnt`（待部署区堆叠上限） | `min = 0`（无 `max`） |
| `23` | `MASS_LEVEL` | `massLevel`（重量等级） | `[Meta(23)]` 无显式上下限 |
| `24` | `BASE_FORCE_LEVEL` | `baseForceLevel`（基础推拉力度等级） | `[Meta(24)]` 无显式上下限 |
| `25` | `DEF_PENETRATE_FIXED` | `defPenetrateFixed`（固定无视防御） | `min = 0`（无 `max`） |
| `26` | `ONE_MINUS_STATUS_RESISTANCE` | `oneMinusStatusResistance`（1 - 异常状态抗性） | `min = 0.001, max = 1000` |
| `27` | `MAGIC_RESIST_PENETRATE_FIXED` | `magicResistPenetrateFixed`（固定无视法抗） | `min = 0`（无 `max`） |
| `28` | `MAX_EP` | `maxEp`（元素损伤槽上限） | `min = 0, max = 1000` |
| `29` | `EP_RECOVERY_PER_SEC` | `epRecoveryPerSec`（每秒元素损伤回复/衰减） | `min = 0`（无 `max`） |
| `30` | `SP_RECOVER_RATIO` | `spRecoverRatio`（技力回复效率倍率） | `min = 0`（无 `max`） |
| `31` | `EP_DAMAGE_RESISTANCE` | `epDamageResistance`（元素抗性，减元素伤害） | `min = 0, max = 100` |
| `32` | `EP_RESISTANCE` | `epResistance`（损伤抵抗，减元素损伤累积） | `min = 0, max = 100` |
| `33` | `DAMAGE_HITRATE_PHYSICAL` | `damageHitratePhysical`（物理伤害命中率） | `min = 0, max = 1` |
| `34` | `DAMAGE_HITRATE_MAGICAL` | `damageHitrateMagical`（法术伤害命中率） | `min = 0, max = 1` |
| `35` | `EP_BREAK_RECOVER_SPEED` | `epBreakRecoverSpeed`（元素损伤爆发恢复速度） | `min = 0`（无 `max`） |
| `36` | `SLOW_DOWN` | `slowDown`（减速/时间流逝减缓系数） | `min = 0, max = 1` |
| `37` | `BLOCK_RADIUS_SCALE` | `blockRadiusScale`（阻挡判定半径缩放） | `min = 0`（无 `max`） |
| `38` | `E_NUM` | 枚举总数哨兵值（非属性槽） | — |

### 5.2 `Torappu.AttributesData`、`AttributesDeltaData` 与 `AttributesCalculator` 布局

**`Torappu.AttributesData`**（[dump.cs L167090-L167247](../assets/il2cpp/dump.cs#L167090-L167247)）：
- 静态字段：`0x0` `ZERO` (`AttributesData`)；`0x8` `s_fieldMetas` (`List<AttributesData.FieldMeta>`)。
- 实例数值字段（加密类型与 `[Meta]` 标记）：
  - `0x10`: `ObscuredInt maxHp` `[Meta(0, 1)]`
  - `0x24`: `ObscuredInt atk` `[Meta(1, 0)]`
  - `0x38`: `ObscuredInt def` `[Meta(2, 0)]`
  - `0x4C`: `ObscuredFloat magicResistance` `[Meta(3, 0, 100)]`
  - `0x64`: `ObscuredInt cost` `[Meta(4, 0)]`
  - `0x78`: `ObscuredInt blockCnt` `[Meta(5, 0)]`
  - `0x8C`: `ObscuredFloat moveSpeed` `[Meta(6, 0.1)]`
  - `0xA4`: `ObscuredFloat attackSpeed` `[Meta(7, 20)]`
  - `0xBC`: `ObscuredFloat baseAttackTime` `[Meta(8, 0)]`
  - `0xD4`: `ObscuredInt respawnTime` `[Meta(21, 0)]`
  - `0xE8`: `ObscuredFloat hpRecoveryPerSec` `[Meta(13, 0)]`
  - `0x100`: `ObscuredFloat spRecoveryPerSec` `[Meta(14, 0)]`
  - `0x118`: `ObscuredInt maxDeployCount` `[Meta(16, 0)]`
  - `0x12C`: `ObscuredInt maxDeckStackCnt` `[Meta(22, 0)]`
  - `0x140`: `ObscuredInt tauntLevel` `[Meta(20, -2, 2)]`
  - `0x154`: `ObscuredInt massLevel` `[Meta(23)]`
  - `0x168`: `ObscuredInt baseForceLevel` `[Meta(24)]`
  - `0x17C`: `ObscuredFloat epDamageResistance` `[Meta(31, 0, 100)] [JsonIgnore]`
  - `0x194`: `ObscuredFloat epResistance` `[Meta(32, 0, 100)] [JsonIgnore]`
  - `0x1AC`: `ObscuredFloat damageHitratePhysical` `[Meta(33, 0, 1)] [JsonIgnore]`
  - `0x1C4`: `ObscuredFloat damageHitrateMagical` `[Meta(34, 0, 1)] [JsonIgnore]`
  - `0x1DC`: `ObscuredInt blockVolume`（无 `[Meta]`）
  - `0x1F0`: `private ObscuredFloat abilityRangeForwardExtend` `[Meta(15)] [JsonIgnore]`
  - `0x208`: `private ObscuredFloat defPenetrate` `[Meta(17, 0, 1)] [JsonIgnore]`
  - `0x220`: `private ObscuredFloat magicResistPenetrate` `[Meta(18, 0, 1)] [JsonIgnore]`
  - `0x238`: `private ObscuredFloat hpRecoveryPerSecByMaxHpRatio` `[Meta(19, 0, 1)] [JsonIgnore]`
  - `0x250`: `private ObscuredFloat defPenetrateFixed` `[Meta(25, 0)] [JsonIgnore]`
  - `0x268`: `private ObscuredFloat oneMinusStatusResistance` `[Meta(26, 0.001, 1000)] [JsonIgnore]`
  - `0x280`: `private ObscuredFloat magicResistPenetrateFixed` `[Meta(27, 0)] [JsonIgnore]`
  - `0x298`: `ObscuredInt maxEp` `[Meta(28, 0, 1000)] [JsonIgnore]`
  - `0x2AC`: `ObscuredFloat epRecoveryPerSec` `[Meta(29, 0)] [JsonIgnore]`
  - `0x2C4`: `private ObscuredFloat spRecoverRatio` `[Meta(30, 0)] [JsonIgnore]`
  - `0x2DC`: `private ObscuredFloat epBreakRecoverSpeed` `[Meta(35, 0)] [JsonIgnore]`
  - `0x2F4`: `private ObscuredFloat slowDown` `[Meta(36, 0, 1)] [JsonIgnore]`
  - `0x30C`: `private ObscuredFloat blockRadiusScale` `[Meta(37, 0)] [JsonIgnore]`
- 异常免疫布尔字段（`0x324` ~ `0x32F`）：
  - `0x324`: `stunImmune` `[AbnormalImmuneMeta(0)]`
  - `0x325`: `silenceImmune` `[AbnormalImmuneMeta(12)]`
  - `0x326`: `sleepImmune` `[AbnormalComboImmuneMeta(0)]`
  - `0x327`: `frozenImmune` `[AbnormalImmuneMeta(16)]`
  - `0x328`: `levitateImmune` `[AbnormalImmuneMeta(25)]`
  - `0x329`: `disarmedCombatImmune` `[AbnormalImmuneMeta(31)]`
  - `0x32A`: `fearedImmune` `[AbnormalImmuneMeta(33)]`
  - `0x32B`: `palsyImmune` `[AbnormalImmuneMeta(39)]`
  - `0x32C`: `attractImmune` `[AbnormalImmuneMeta(41)]`
  - `0x32D`: `teleportImmune` `[AbnormalImmuneMeta(44)]`
  - `0x32E`: `groundBoundImmune` `[AbnormalImmuneMeta(45)]`
  - `0x32F`: `isolateImmune` `[AbnormalComboImmuneMeta(2)]`
- **`Torappu.AttributesDeltaData`**（[L167241](../assets/il2cpp/dump.cs#L167241)）：继承自 `AttributesData`，无新增字段，仅定义 `.ctor()`。

**`Torappu.AttributesCalculator`**（[dump.cs L92811-L92914](../assets/il2cpp/dump.cs#L92811-L92914)）静态缓冲区字段：
- `0x0`: `s_sharedBuffList` (`List<ExternalBuff>`)
- `0x8`: `s_multipliers` (`FP[]`)
- `0x10`: `s_additions` (`FP[]`)
- `0x18`: `s_finalAdditions` (`FP[]`)
- `0x20`: `s_finalScalers` (`FP[]`)
- `0x28`: `s_finalEquipAdditions` (`FP[]`)

### 5.3 `Torappu.Battle.Attributes` 编译期常量与字段偏移

位置：[dump.cs L385258-L385284](../assets/il2cpp/dump.cs#L385258-L385284)（`TypeDefIndex: 10221`）。

- **编译期常量**：
  - `ATTRIBUTES_NUM_FITS_IN_LONG = 24`
  - `ABNORMAL_FLAGS_NUM_FITS_IN_LONG = 16`
  - `ABNORMAL_COMBO_NUM_FITS_IN_LONG = 58`
  - `ATTRIBUTES_RANGE = 274877906943`（`0x3FFFFFFFFF = (1 << 38) - 1`，精确覆盖 `0..37` 共 38 个 `AttributeType` 位）
  - `ABNORMAL_FLAGS_RANGE = 70368744177663`（`0x3FFFFFFFFFFF = (1 << 46) - 1`）
  - `ABNORMAL_COMBO_RANGE = 15`（`0xF`）
- **实例字段偏移**：

| 偏移 | 类型 | 字段名 | 说明 |
|---|---|---|---|
| `0x10` | `HashSet<Attributes.IAttributesModifier>` | `m_abnormalFlagModifiers` | 提供异常标志/免疫/抗性掩码的修饰器集合 |
| `0x18` | `HashSet<Attributes.IAttributesModifier>[]` | `m_attributeModifiers` | 按 `AttributeType`（`0..37`）索引的修饰器集合数组 |
| `0x20` | `short[]` | `m_abnormalFlagsCounter` | 异常标志引用计数数组 |
| `0x28` | `short[]` | `m_abnormalImmuneCounter` | 异常免疫引用计数数组 |
| `0x30` | `short[]` | `m_abnormalAntiCounter` | 异常对抗（Anti）引用计数数组 |
| `0x38` | `HashSet<Attributes.IAbnormalResistanceModifier>` | `m_abnormalResistanceModifiers` | 异常抗性修饰器集合（`readonly`） |
| `0x40` | `FP[]` | `m_abnormalResistanceCache` | 异常抗性缓存数组（`readonly`） |
| `0x48` | `long` | `m_abnormalResistanceDirtyMask` | 异常抗性脏位掩码 |
| `0x50` | `Attributes.AbnormalComboManager` | `m_abnormalComboMgr` | 复合异常状态管理器 |
| `0x58` | `ObscuredFP[]` | `m_rawData` | 原始基础属性数组（入场数值/覆写值） |
| `0x60` | `TSVector2[]` | `m_dataRange` | 默认属性 `[min, max]` 范围数组 |
| `0x68` | `ObscuredFP[]` | `m_cachedData` | 计算后最终属性值缓存数组 |
| `0x70` | `Nullable<TSVector2>[]` | `m_overrideDataRange` | 动态覆写属性 `[min, max]` 范围数组 |
| `0x78` | `long` | `m_dirtyMask` | 38 位属性脏标记位图（第 `i` 位为 1 表示需重算） |
| `0x80` | `Action<AttributeType, FP>` | `onAttributeMarkedDirty` | 属性标脏回调 |
| `0x88` | `Action<AbnormalFlag>` | `onAbnormalFlagDirty` | 异常标志标脏回调 |
| `0x90` | `Action<AbnormalCombo>` | `onAbnormalComboDirty` | 复合异常标脏回调 |

### 5.4 `AttributeModifierData` 与 `Buff` 属性修饰字段

1. **`AttributeModifierData.AttributeModifier.FormulaItemType`**（[L167250](../assets/il2cpp/dump.cs#L167250)）：
   `ADDITION = 0`（直接加算）、`MULTIPLIER = 1`（直接乘算）、`FINAL_ADDITION = 2`（最终加算）、`FINAL_SCALER = 3`（最终乘算）。
2. **`AttributeModifierData.AttributeModifier`**（[L167262](../assets/il2cpp/dump.cs#L167262)）：
   - `0x10`: `AttributeType attributeType`
   - `0x14`: `FormulaItemType formulaItem`
   - `0x18`: `float value`
   - `0x1C`: `bool loadFromBlackboard`
   - `0x1D`: `bool fetchBaseValueFromSourceEntity`
3. **`Torappu.Battle.Buff` 相关字段**（[L390805-L390862](../assets/il2cpp/dump.cs#L390805-L390862)）：
   - `0x48`: `FP[] m_attributeMultipliers`
   - `0x50`: `FP[] m_attributeAdditions`
   - `0x58`: `FP[] m_attributeFinalAdditions`
   - `0x60`: `FP[] m_attributeFinalScalers`
   - `0xC0`: `RuntimeAttributesSnapshot m_runtimeAttributesSnapshot`
   - `0x220`: `long <attributeMask>k__BackingField`（及 `0x228`~`0x248` 各类异常 Mask）

### 5.5 `gamedata_const.json` 相关面板与力度常量

[gamedata_const.json](../assets/client_data/gamedata_const.json) 中与属性/面板显示/力度相关的顶层常量如下：

| 键名 | 值 | 定位 / 备注 |
|---|---|---|
| `HpMax` | `6000.0` | UI 属性条参考上限（非战斗 Clamp 上限） |
| `AttackMax` | `2000.0` | UI 属性条参考上限（非战斗 Clamp 上限） |
| `DefMax` | `1000.0` | UI 属性条参考上限（非战斗 Clamp 上限） |
| `ReMax` | `100.0` | UI 法抗参考上限 |
| `FeverGameData` | `{"FeverDuration": 20.0, "FeverNeed": 450.0}` | 狂热系统常量 |
| `PullForceZeroIndex` / `PullForces` | `3` / `[0.0, 2.0, 10.0, 40.0, 42.0, 44.0, 46.0]` | 拉力力度档位表 |
| `PushForceZeroIndex` / `PushForces` | `3` / `[0.0, 100.0, 200.0, 400.0, 450.0, 530.0, 580.0]` | 推力力度档位表 |

战斗内属性的默认 Clamp 上下限并不在 `gamedata_const.json` 中，而是以 `[Meta(...)]` 特性硬编码在 `Torappu.AttributesData` 字段上，并由 `Attributes.Reset` 写入 `m_dataRange`。此外，核心方法入口均保留 `XLua.DelegateBridge` 热更新委托槽，运行时可受热更新脚本动态覆写。

---

## 6. 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §1 | `Entity::Init(AttributesData, ...)` (`0x7387D0` / `0x738910`)<br>`Torappu.Battle.AttributesCalculator::.ctor` (`0x52C1C0`) | 实体入场初始化属性<br>同名编辑器预览 MonoBehaviour（非静态计算类） |
| §1.1 | `AttributesCalculator::_TryGetRawData` (`0x1ACAB00`)<br>`AttributesCalculator::TryGetBasicData` (`0x1AC9630`)<br>`AttributesCalculator::_ResetFormulaItems` (`0x1ACA960`)<br>`AttributesCalculator::TryGetFinalData` (`0x1AC97E0`)<br>`AttributesCalculator::FetchUniEquipAttributesDelta` (`0x1AC8FB0`)<br>`AttributesCalculator::FetchUniEquipAttributeAddition` (`0x1AC8D40`)<br>`AttributesCalculator::FetchEquipAttributesAdd` (`0x1AC8C00`)<br>`AttributesCalculator::LoadAttributeModifiers` (`0x1AC9490`)<br>`AttributesCalculator::LoadAbnormalFlags` (`0x1AC92E0`)<br>`AttributesCalculator::LoadAbnormalCombos` (`0x1AC9130`)<br>`AttributesCalculator::_LoadAttributeModifiers` (`0x1ACA4F0`)<br>`AttributesCalculator::_CollectExternalBuffs` (`0x1ACA360`)<br>`AttributesCalculator::_CalculateFinalAttribute` (`0x1ACA250`)<br>`AttributesCalculator::.cctor` (`0x1ACABA0`) | 战前原始面板提取<br>战前基础面板计算<br>重置静态乘区缓冲区<br>战前最终面板装配（含模组、潜能、外部 Buff）<br>提取模组属性增量<br>提取模组属性加算<br>从黑板提取装备外层白值加成<br>装载属性修饰列表<br>装载异常标志<br>装载复合异常标志<br>内部修饰装载逻辑<br>收集外部 Buff 列表<br>四乘区算完后最外层加 `equipAddValue` 再 Clamp<br>静态构造初始化缓冲区 |
| §1.1 | `RoguelikeBattleManager::_ApplyFinalAttributes` (`0xDC06C0`)<br>`AttributesData::.ctor` (`0x2375CD0`)<br>`AttributeMetaAttribute::GetRangeAsTVector2` (`0x2373ED0`)<br>`BattleUtil::CheckProfessionMask` (`0xB6DC20`) | 肉鸽战前藏品属性公式<br>初始化 `MAX_DECK_STACK_CNT = -1`<br>无显式 `[Meta]` 回退 `FP.MinValue` / `FP.MaxValue`<br>职业掩码判定（含 `treatNoneAsAll`） |
| §2.1 | `Attributes::get_rawData` (`0x685F20`, File `0x684920`)<br>`Attributes::.ctor()` (`0x6859E0`, File `0x6843E0`)<br>`Attributes::.ctor(AttributesData)` (`0x685C70`, File `0x684670`)<br>`Attributes::Reset` (`0x6849C0`, File `0x6833C0`)<br>`Attributes::OverwriteRawData` (`0x684580`, File `0x682F80`)<br>`Attributes::OverrideDataRange` (`0x6840F0`, File `0x682AF0`)<br>`Attributes::ClearDataRangeOverride` (`0x682DA0`, File `0x6817A0`)<br>`Attributes::OverwriteAllAttributesRawData` (`0x6842E0`, File `0x682CE0`)<br>`Attributes::GetValue` (`0x683DF0`, File `0x6827F0`)<br>`Attributes::GetRawValue` (`0x683CF0`, File `0x6826F0`)<br>`Attributes::GetValueRoundToInt` (`0x683D80`, File `0x682780`)<br>`Attributes::_CalculateAttributeValue` (`0x685310`, File `0x683D10`)<br>`Attributes::GetMinValue` (`0x683C00`, File `0x682600`)<br>`Attributes::GetMaxValue` (`0x683B20`, File `0x682520`)<br>`Attributes::Dump` (`0x682E50`, File `0x681850`) | 获取 `m_rawData` 数组引用<br>默认构造<br>以 `AttributesData` 构造<br>写入 `[Meta]` 范围、入场 Clamp 原始值与免疫计数<br>覆写单个 `m_rawData`<br>覆写单个属性上下限（完全替换）<br>清除属性上下限覆写<br>批量覆写全部 `m_rawData`<br>含缓存与惰性重算的最终定点数读取<br>获取未叠加修饰器的原始值<br>调用 `MathUtil.RoundToInt` 银行家舍入取整<br>单个属性四乘区合成与 Clamp 核心入口<br>查询有效属性下限<br>查询有效属性上限<br>导出当前快照为 `AttributesData` |
| §2.1 | `ObscuredFP::Decrypt` (`0x6A5C700`)<br>`ObscuredFP::_InternalDecrypt` (`0x6A5CA60`)<br>`MathUtil::RoundToInt` (`0x6A448F0`)<br>`FP::Round` (`0x6A5AF30`)<br>`TSMath::Max` (`0x6A5DDB0`) | 解密 `ObscuredFP` 定点数<br>内部解密实现<br>定点数转整数面板舍入<br>Q32.32 银行家舍入<br>定点数最大值比较 |
| §2.2 | `SharedUtils::ProcessFinalScaler` (`0x2157200`)<br>`Buff::_LoadAttributesModifier` (`0x6CC7C0`)<br>`Buff::GetValue` (`0x6C15C0`) | `(x >= 0) ? x : (1 + x)` 终乘因子预处理<br>先乘层数再调 `ProcessFinalScaler` 与来源实体重定向<br>检 `get_isEnabled()` 输出四乘区修饰值 |
| §2.3 | `Entity::get_atk` (`0x7454E0`)<br>`Entity::get_moveSpeed` (`0x74B290`)<br>`BattleOptions::.cctor` (`0x610620`)<br>`Entity::get_attackTime` (`0x745620`)<br>`BattleFormula::CalculateAttackInterval` (`0x6B9530`)<br>`Entity::get_maxHp` / `get_def` / `get_magicResistance` (`0x74AB90` / `0x7468D0` / `0x74A710`) | 委托 `Attributes.GetValue(ATK)`<br>`MOVE_SPEED * MOVE_MULTIPLIER` 换算<br>初始化 `MOVE_MULTIPLIER = 0.5f`<br>委托攻速间隔计算<br>攻速 Clamp `[10, 600]` 计算攻击间隔<br>委托 `Attributes.GetValue` |
| §3.1 | `SimpleAttributeModifier::GetValue` / `get_attributeMask` (`0x6936E0` / `0x52CD20`)<br>`Buff::GetValue` / `get_attributeMask` (`0x6C15C0` / `0x6CF8A0`)<br>`DeckBuffWrapper::GetValue` / `get_attributeMask` (`0x71CB00` / `0x71D490`)<br>`EnemySkill::GetValue` / `get_attributeMask` (`0x730140` / `0x731630`)<br>`Entity.EPController::GetValue` / `get_attributeMask` (`0x75CD90` / `0x75E1B0`)<br>`BasicSkill::GetValue` / `get_attributeMask` (`0x9C7AE0` / `0x9CCA90`)<br>`FeverBehaviour::GetValue` / `get_attributeMask` (`0x9D4B10` / `0x9D64A0`)<br>`MoveLikeRespawnSkillHelper.AbnormalFlagModifier::GetValue` / `get_attributeMask` (`0x9DCBC0` / `0x6B69E0`)<br>`Character.States.*::GetValue` / `get_attributeMask` (`0xAE2DA0` 等 / `0xAE3490` 等)<br>`Enemy.States.*::GetValue` / `get_attributeMask` (`0xB0F770` 等 / `0xB10030` 等)<br>`SandboxV3RecipeHolder::GetValue` / `get_attributeMask` (`0xD95CC0` / `0xD97090`) | 直接返回四数组并恒为 `true`<br>主力属性修饰器<br>手牌/虚拟单位修饰（不调 `ProcessFinalScaler`）<br>纯异常修饰（恒 `false`）<br>纯异常修饰（恒 `false`）<br>纯异常修饰（恒 `false`）<br>纯异常修饰（恒 `false`）<br>纯异常修饰（与抗/组合掩码共享 `0x6B69E0` 返回 `0`）<br>4 个干员状态类，仅异常掩码<br>7 个敌人状态类，仅异常掩码<br>纯异常修饰（恒 `false`） |
| §3.2 | `Attributes::AddModifier` (`0x682A00`, File `0x681400`)<br>`Attributes::RemoveModifier` (`0x684700`, File `0x683100`)<br>`Attributes::AddModifierToSingleAttribute` (`0x682920`, File `0x681320`)<br>`Attributes::MarkAttributeDirty` (`0x683EE0`, File `0x6828E0`)<br>`Attributes::MarkAttributesDirty` (`0x683FD0`, File `0x6829D0`)<br>`Attributes::GetAbnormalFlag` / `GetAbnormalImmune` / `GetAbnormalResistance` (`0x6836D0` / `0x6837C0` / `0x683830`)<br>`Attributes::_CalculateAbnormalDirtyByModifier` (`0x6850D0`, File `0x683AD0`)<br>`Entity::OnAttributeDirty` (`0x73A980`)<br>`Unit::OnAttributeDirty` (`0xB451E0`)<br>`Character::OnAttributeDirty` (`0xABD320`)<br>`Enemy::OnAttributeDirty` (`0xAE9750`) | 按掩码注册修饰器<br>注销修饰器并标脏<br>注册修饰器到单个属性槽<br>标记单个属性槽脏位并触发回调<br>按位掩码批量标记脏位<br>查询异常标志、免疫位与抗性（File `0x6820D0` / `0x6821C0` / `0x682230`）<br>按修饰器掩码标记异常脏位<br>同步 `MAX_HP`、`MAX_EP` 等基础属性变更<br>驱动攻速、技力恢复速度重算<br>驱动干员阻挡、嘲讽仇恨与阻挡半径更新<br>驱动敌人阻挡数归零释放阻挡等联动 |
| §5.2 | `AttributesData::get_fieldMetas` (`0x2376210`)<br>`AttributesData::Assign` / `ApplyDelta` / `Lerp` (`0x2374A20` / `0x2374830` / `0x2374E00`)<br>`AttributesData::ReadAttributesField` / `WriteAttributesField` (`0x2375140` / `0x23753A0` / `0x23756D0`)<br>`AttributesData::.cctor` (`0x2375770`)<br>`AttributesDeltaData::.ctor` (`0x23767F0`) | 获取属性元数据列表<br>赋值、增量叠加与插值<br>反射读写 `AttributesData` 字段（`float` / `FP` 重载）<br>静态构造收集 `[Meta]` 元数据<br>`AttributesDeltaData` 默认构造 |
