# 元素损伤与爆发机制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [属性系统与面板四乘区](./attributes.md) · [伤害计算与防护管线](./damage.md) · [常见 Buff 键名与通用 BSON 模板](../status/buff-keys-reference.md) · [常见 Buff 与键名对照](../status/buff-keys-reference.md)

元素损伤系统负责五种元素累积槽（`m_epArray`）的倒计数扣减、损伤屏障吸收、自然恢复、爆发状态触发与冷却恢复周期控制。客户端底层将**元素损伤（`TargetType.EP = 5`，扣减 `m_epArray`）**与**元素伤害/本源伤害（`DamageType.ELEMENT = 5`，直接扣减 `m_hp`）**明确区分，后者计算见 [伤害计算与防护管线](./damage.md)。

---

## 1. `m_epArray` 倒计数模型与损伤上限

### 1.1 倒计数与多元素独立存储

与“从 `0` 累加至上限”的显示表现相反，客户端底层 `Entity.m_epArray` 为长度 `6` 的数组（按 `ElementType = 1..5` 索引），采用**倒计数模型**：

- 实体入场时，5 种元素槽位均初始化为当前 `maxEp`；
- 受到元素损伤时，`Modifier.finalDelta` 为**负数**，`newEp = oldEp + finalDelta`；
- 当任意一种元素的 `m_epArray[elem]` 降至 `<= 0` 且目标处于存活态时，触发 `OnEpZero(elem)` → `EPController.OnElementBreak(elem)` 进入元素爆发。
- **目标合法性校验**：`BattleUtil.CheckElementModifierValid` 直接排除中立单位（`side != SideType.NEUTRAL(4)`），该校验在元素损伤 `Modifier` 构造期即前置生效（详见 §2.3）。

### 1.2 上限判定（领袖 `2000`）与 `MAX_EP` 变更同步

- **普通 / 精英 / 领袖上限（`Enemy.get_maxEp`）**：
  $$\text{maxEp} = \text{Attributes.GetValue}(\text{MAX\_EP}) + \text{Consts.EXTRA\_MAX\_EP\_BY\_LEVEL\_TYPE}[\text{enemy.data.levelType}]$$
  其中 `AttributesData` 的 `[Meta(28, 0, 1000)]` 默认 `MAX_EP = 1000`，`Torappu.Battle.Consts.EXTRA_MAX\_EP_BY\_LEVEL_TYPE` 为 `[0, 0, 1000]`（按 `NORMAL = 0`、`ELITE = 1`、`BOSS = 2` 索引）。因此我方干员及普通/精英敌人基础元素损伤上限为 **`1000`**，领袖（`BOSS = 2`）为 **`2000`**；属性系统（Buff）对 `MAX_EP (28)` 的修改直接叠加在基础项上。
- **`MAX_EP` 动态变更缩放**：当 `MAX_EP (28)` 触发 `Entity.OnAttributeDirty` 时，系统遍历全部 5 种元素按比例缩放当前剩余值：`m_ep[elem] = (oldEp / oldMaxEp) * newMaxEp`，并同步刷新 `_UpdateEpRecovery(0)` 与 `m_epRecoveryTimer`。

### 1.3 自然恢复与 `minEpType`

- **自然恢复（`Entity._UpdateEpRecovery`）**：受 `AttributeType.EP_RECOVERY_PER_SEC (29)` 驱动，按周期同时为全部 5 种元素执行 **`+1` EP** 恢复（若实体正处于爆发冷却期间，`SetEpInternal` 会忽略常规变更）。
- **`Entity.get_minEpType`**：按 `ElementType = 1..5` 顺序遍历，返回当前剩余 EP 严格最小（即累积元素损伤最多）的元素类型；若 5 种元素均处于满值状态则返回 `ElementType.NONE (0)`。

---

## 2. 损伤公式、`EP_RESISTANCE` vs `EP_DAMAGE_RESISTANCE` 与损伤屏障

### 2.1 元素损伤累积公式与 5% 保底

`BattleFormula.CalculateElementDamage` 存在三个重载：有源重载 `(Entity source, Entity target, FP atkScale)`（`0x6BA5F0`，先计算 `dmg = source.atk * atkScale`）、无源带倍率重载 `(FP atk, Entity target, FP atkScale)`（`0x6BA330`，先计算 `dmg = atk * atkScale` 再转发至双参重载）与无源数值重载 `(FP atk, Entity target)`（`0x6BA420`），最终均进入核心计算：

```csharp
FP epRes = TSMath.Max(FP.Zero, target.epResistance);
FP rawEp = dmg * TSMath.Max(FP.Zero, FP.One - epRes * FP(0.01f));
FP finalEp = TSMath.Max(dmg * BattleFormula.MIN_ATK_FACTOR, rawEp);
```

- **5% 保底保护**：与物理/法术/元素伤害相同，元素损伤累积同样使用 `BattleFormula.MIN_ATK_FACTOR = FP(0.05f)`（IEEE-754 `0.05000000074505806f`）保底；即使目标 `epResistance >= 100`，每次仍至少承受 `5%` 的元素损伤。

### 2.2 损伤抵抗（`32`）vs 元素抗性（`31`）

| 枚举槽位 | `AttributesData` 字段与范围 | 作用对象 | 扣减公式 | 保底与穿透 |
|---|---|---|---|---|
| `EP_RESISTANCE (32)`<br>**损伤抵抗** | `epResistance`<br>`[0, 100]` | **元素损伤累积**（`TargetType.EP`，扣减 `m_epArray`） | `dmg * Max(0, 1 - epRes * 0.01f)` | 有 5% 保底；无穿透 |
| `EP_DAMAGE_RESISTANCE (31)`<br>**元素抗性** | `epDamageResistance`<br>`[0, 100]` | **元素/本源伤害**（`DamageType.ELEMENT`，扣减 `m_hp`） | `(finalAtk * Max(0, 100 - epDmgRes)) * 0.01f` | 有 5% 保底；无穿透 |

### 2.3 损伤屏障、元素损伤缩放与 `DoApplyModifier`

元素损伤/元素回复 `Modifier`（`TargetType.EP = 5`）在工厂构造期及进入 `Entity.ApplyModifier` 后的关键分派如下：

1. **构造期合法性前置取消（`Modifier.NewElementDamageModifierAfterCalculate` vs `Modifier.NewElementHeal`）**：
   - **元素损伤构造期当场取消**：`Modifier.NewElementDamageModifierAfterCalculate`（`0x952500`）写入 `targetType = EP (5)`、`deltaType = MINUS (2)` 与 `elementType` 后，即当场执行 `if (!BattleUtil.CheckElementModifierValid(target)) mod.Cancel(Modifier.CancelReason.UNHURTABLE /* 1 */)`，将 `deltaType` 改写为 `CANCELLED (0)`。由于取消发生在对象构造完成的瞬间，严格早于 `Entity.ApplyModifier` 与事后的 `force = true` 或 `SetIgnoreCancelReasonMask` 设置，下游无法撤销或绕过该取消；进入 `_OnBeforeApplyingModifier`、`OnOutputModifier` 与不早退的 `OnTakeEPDamage` 时，该 `Modifier` 已处于 `isCancelled == true` 状态。
   - **元素回复不做此校验**：`Modifier.NewElementHeal`（`0x952720`）构造 `targetType = EP (5)`、`deltaType = ADD (1)`、`elementType = NONE (0)` 时，不调用 `BattleUtil.CheckElementModifierValid`，构造期不对中立单位执行前置取消。
2. **`Entity.OnTakeEPDamage` 门控、不早退与 `force` 穿透不对称**：
   - **免疫与无敌门控**：当 `!force` 时，先后检查 `get_isEPFreeAll()`（为真则 `Cancel(CancelReason.NONE = 0)`）与 `IsUnhurtableWithModifier(modifier)`（涵盖 `isDisappeared` 与无敌等状态，为真则 `Cancel(CancelReason.UNHURTABLE = 1)`）；
   - **消失/取消后均不早退**：与 `Entity.OnTakeDamage` 在 `isDisappeared` 时直接早退跳过 `BuffContainer` 不同，**`OnTakeEPDamage` 无论目标是否处于 `isDisappeared`，还是已被 `isEPFreeAll` / 无敌取消，均不早退，无条件继续执行 `buffContainer.OnTakeEPDamage(ref modifier)`**（未主动校验 `!modifier.isCancelled` 的受击监听节点在取消态下仍会被触发）：
     - **损伤屏障（`Nodes.BlockElementDamage`）**：校验 `!isCancelled && isElementDamage`，读取来源或自身 Buff 黑板键 `_shieldBlackboardKey` 剩余护盾量 `S`，写回 `S_new = Max(0, S - dmg)`，并将 `modifier.value` 压低至 `Abs(Min(0, S - dmg))`。该节点**直接将数值压低至 `0`，不调用 `Modifier.Cancel`**；
     - **元素损伤缩放（`Nodes.EpDamageScale`）**：支持 `oneMinus` 减免模式、可叠层 `1 + Max(0, v) * stack` 与直乘模式，缩放 `modifier.value`。
   - **`force = true` 穿透不对称**：当 `force == true` 时，`OnTakeEPDamage` 跳过 `isEPFreeAll` 与 `IsUnhurtableWithModifier` 门控（可穿透无敌并进入 `buffContainer.OnTakeEPDamage`），但下游写入阶段 `DoApplyModifier` 仍会无条件拦截 `isEPFreeAll`。
3. **`Entity.DoApplyModifier`（`TargetType.EP = 5` 分支）**：
   - 无条件检查目标 `isEPFreeAll`，为真则直接返回 `false` 拦截写入（即便 `force == true` 亦无法写入）；
   - 若 `deltaType == ADD (1)`（**元素回复**）：遍历 `ElementType` `1..5`，对全部 5 种元素逐一调用 `_DoApplyEPModifierInternal`（即单次元素回复同时回复所有元素的累积条）；
   - 否则（**元素损伤**）：仅对 `modifier.elementType`（`1..5`）调用 `_DoApplyEPModifierInternal` → `SetEpInternal`。

---

## 3. 元素爆发触发、清零机制与恢复周期

### 3.1 `SetEpInternal` 与冷却门控

`Entity.SetEpInternal(FP value, bool force, ElementType curType)` 负责最终写入 `m_epArray[curType]`：

- 若 `m_epController.isInBreakRecovery && !force`：**直接忽略一切常规 EP 变更**（爆发冷却期间免疫所有同/异种元素损伤累积，也不受常规元素回复与自然恢复影响）；
- 否则钳制 `m_epArray[elem] = Clamp(newEp, 0, maxEp)`；
- 当 `m_epArray[elem] <= 0` 且实体处于存活态时，触发 `OnEpZero(elem)` → `EPController.OnElementBreak(elem)`。

### 3.2 `EPController.OnElementBreak` 与 `_StartEPRecovery`

`Entity.EPController.OnElementBreak(ElementType curEPDamageType)` 按以下步骤启动元素爆发：

1. 若 `isInBreakRecovery` 已为真，直接返回；
2. 从 `EPBreakBuffDB.GetBreakData(elem)` 查表获取对应元素的爆发配置，调用 `EPController._GetEpBreakDuration(data)` 判定冷却总时长：
   - 若 `m_owner is Character && m_owner.side == ALLY(1)`，取 `data.elementBreakDuration`；
   - 否则（敌方/中立单位），取 `data.enemyElementBreakDuration`。
3. 依次执行：
   - 置 `recoveryType = elem`；
   - 触发 `buffContainer.OnBeforeEPBreakStart()`；
   - 调用 `_CreateBrokenBuff(data, duration)` 挂载对应的 `ep_break_*` Buff；
   - 调用 `_StartEPRecovery(duration)`：置 `m_epRecoverTotal = duration`、`m_epRecoverElapsed = 0`、`isInBreakRecovery = true`，并调用 `SetAllEpInternal(0, force=true)` **将全部 5 种元素的剩余槽同时归零**（清空其他 4 种元素此前已累积的进度）；
   - 若触发来源为我方 `Character`，调用 `BattleLogger.LogEpBreakModifier` 记账。

### 3.3 `EPController.OnTick` 恢复与冷却缩减

在爆发冷却期间，每逻辑帧执行 `EPController.OnTick(FP deltaTime)`：

1. 按 `AttributeType.EP_BREAK_RECOVER_SPEED (35)` 推进计时器：
   $$\text{m\_epRecoverElapsed} \mathrel{+}= \text{deltaTime} \times \text{owner.epBreakRecoverSpeed}$$
2. 未满冷却总时长时，按当前恢复进度比例强制回填全部 5 种元素槽：
   ```csharp
   SetAllEpInternal(maxEp * (m_epRecoverElapsed / m_epRecoverTotal), force: true);
   ```
3. 当 `m_epRecoverElapsed >= m_epRecoverTotal` 时，调用 `SetAllEpInternal(maxEp, force: true)` 将全部 5 种元素重置为满值 `maxEp`，清零计时器并退出 `isInBreakRecovery = false`。
4. 若外部技能/效果缩短冷却，通过 `ReduceEpBreakCooldownDuration(FP deltaSeconds)` 与 `_RefreshEpRecoverAfterCooldownReduced()` 推进并刷新恢复进度。

---

## 4. 五大元素敌我爆发参数

下表提取自客户端原生配置表 [ep_breakbuff_table1cdc7b](../assets/client_anon/ep_breakbuff_table1cdc7b) 及对应 BSON 模板；敌我双侧共 10 套 `ep_break_*` 模板的完整 ActionNode 树与键名对照详见 [常见 Buff 键名与通用 BSON 模板](../status/buff-keys-reference.md) 与 [常见 Buff 与键名对照](../status/buff-keys-reference.md)。

| `ElementType` | 我方冷却 (`elementBreakDuration`) | 敌方冷却 (`enemyElementBreakDuration`) | `elementBuffs` | 我方承受（`*_char`）要点 | 敌方承受（`*_enemy`）要点 |
|---|---:|---:|---|---|---|
| `SANITY (1)`<br>神经 | `10.0s` | `10.0s` | `["ep_break_sanity"]` | `1000` 真实伤害 + `stun`（`10s`）+ `ep_break_sanity[epfree]` | `6000` 元素伤害 + 叠 `3` 层麻痹 `palsy[stack]` |
| `WATER (2)`<br>侵蚀 | `10.0s` | `8.0s` | `["ep_break_water"]` | `800` 物理伤害 + 永久叠层 `DEF -100`（`ep_water_def_down`） | `5000` 元素伤害 + 永久叠层 `DEF -120` |
| `FIRE (3)`<br>灼燃 | `10.0s` | `10.0s` | `["ep_break_fire"]` | `1200` 法术伤害 + 期间 `MAGIC_RESISTANCE -20`（`10s`） | `7000` 元素伤害 + 期间 `MAGIC_RESISTANCE -20`（`10s`） |
| `DARK (4)`<br>凋亡 | `15.0s` | `15.0s` | `["ep_break_dark"]` | `15s` 内禁用主动技能/停回 SP，每秒扣 `1` SP + `100` 法伤 | 附 `ATK -50%` 阶梯衰减（`15s` 线性恢复）+ 每秒 `800` 元素伤害 |
| `ANGER (5)`<br>狂躁 | `15.0s` | `15.0s` | `["ep_break_anger"]` | `15s` 内攻速 `+50`，每秒受 `100` 真伤（每次攻击/技能 `+50`，上限 `600`） | 攻速 `+20`，第 $t$ 秒（$t=1..15$）受 $160 + 130t$ 元素伤害（最高 `2110`） |

---

## 5. 数值算例

### 算例 1：损伤抵抗 5% 保底、损伤屏障与领袖 `2000` 上限

设某领袖敌人 `levelType = BOSS (2)`、`MAX_EP = 1000`，则其实际 `maxEp = 1000 + 1000 = 2000`。同时该目标拥有损伤抵抗 `EP_RESISTANCE = 98`（即 98% 抵抗）以及损伤屏障 `BlockElementDamage` 剩余吸收量 `S = 150`。

若我方以 `atk * atkScale = 1000` 施加一次灼燃（`FIRE`）元素损伤：
1. **损伤抵抗公式**：
   - 按抵抗比例计算：`rawEp = 1000 * Max(0, 1 - 98 * 0.01) = 1000 * 0.02 = 20`；
   - 触发 5% 保底：`finalEp = Max(1000 * 0.05, 20) = 50`（不会降为 `20`）。
2. **损伤屏障吸收**：
   - `BlockElementDamage` 消耗 `50` 点损伤屏障，`S_new = Max(0, 150 - 50) = 100`；
   - `modifier.value` 被直接压低为 `0`（不触发 `Cancel`），本次对 `m_epArray[FIRE]` 的实际扣减为 `0`，该元素槽仍维持 `2000`。

### 算例 2：异种元素进度同步清零与爆发恢复加速

设某普通敌人（`maxEp = 1000`）此前已累积 `400` 点灼燃损伤（`m_epArray[FIRE] = 600`），随后受到 `1000` 点神经（`SANITY`）元素损伤：
1. `m_epArray[SANITY]` 由 `1000` 扣减至 `0`，触发 `EPController.OnElementBreak(SANITY)`；
2. 查 `ep_breakbuff_table1cdc7b` 得 `enemyElementBreakDuration = 10.0s`，`OnElementBreak` 挂载 `ep_break_sanity` 并调用 `_StartEPRecovery(10.0)`；
3. `_StartEPRecovery` 执行 `SetAllEpInternal(0, force=true)`，此时 `m_epArray[FIRE]` **同步由 `600` 被归零**（先前累积的 `400` 点灼燃进度清空）；
4. 若该敌人带有使 `EP_BREAK_RECOVER_SPEED (35)` 提升至 `1.25` 的效果，则 `OnTick` 每秒推进 `1.25s` 进度，经过 `10.0 / 1.25 = 8.0s` 后 `m_epRecoverElapsed >= 10.0`，全部 5 种元素槽重置为 `1000` 并解除冷却免疫。

---

## 6. 枚举、`EPController` 字段偏移与参考源码索引

### 6.1 `Torappu.Battle.ElementType` 枚举

位置：[dump.cs L376883](../assets/il2cpp/dump.cs#L376883)：
`NONE = 0`、`SANITY = 1`（神经）、`WATER = 2`（侵蚀）、`FIRE = 3`（灼燃）、`DARK = 4`（凋亡）、`ANGER = 5`（狂躁）、`E_NUM = 6`。

### 6.2 `Entity.EPController` 实例字段偏移

位置：[dump.cs L397222-L397230](../assets/il2cpp/dump.cs#L397222-L397230)（`TypeDefIndex: 10382`，实现 `Attributes.IAttributesModifier`）：

| 偏移 | 类型 | 字段名 | 说明 |
|---|---|---|---|
| `0x10` | `ElementType` | `recoveryType` | 当前处于爆发恢复中的元素类型 |
| `0x18` | `Entity` | `m_owner` | 所属实体引用 |
| `0x20` | `bool` | `m_isInBreakRecovery` | 是否处于爆发冷却恢复期间 |
| `0x28` | `List<Buff>` | `m_epBreakElementBuffs` | 当前爆发挂载的 `ep_break_*` Buff 列表 |
| `0x30` | `FP` | `m_epRecoverTotal` | 本次爆发恢复总时长 |
| `0x38` | `FP` | `m_epRecoverElapsed` | 本次爆发已恢复累计时长 |

`EPController.OnElementBreak`、`Entity.ApplyModifier`、`DoApplyModifier` 等核心方法入口均保留 `XLua.DelegateBridge` 热更新委托槽，运行时可受热更新脚本动态覆写。

### 6.3 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（2.8.01 RVA） | 机制要点 |
|---|---|---|
| §1.1 | `BattleUtil::CheckElementModifierValid` (`0xB6D940`) | 排除中立单位（`side != SideType.NEUTRAL(4)`） |
| §1.2 | `Enemy::get_maxEp` (`0xAF9360`)<br>`Torappu.Battle.Consts::.cctor` (`0x611F20`)<br>`Entity::OnAttributeDirty` (`0x73A980`) | `Attributes.GetValue(MAX_EP) + EXTRA_MAX_EP_BY_LEVEL_TYPE[levelType]`<br>初始化 `EXTRA_MAX_EP_BY_LEVEL_TYPE = [0, 0, 1000]`（领袖 `2000`）<br>`MAX_EP` 变更时按比例缩放 5 元素并刷新 `_UpdateEpRecovery(0)` |
| §1.3 | `Entity::_UpdateEpRecovery` (`0x744380`)<br>`Entity::get_minEpType` (`0x74B010`) | 受 `EP_RECOVERY_PER_SEC (29)` 驱动，同时为 5 种元素 `+1` EP<br>遍历 `1..5` 返回剩余 EP 严格最小的元素类型（全满返回 `0`） |
| §2.1 | `BattleFormula::CalculateElementDamage` (`0x6BA5F0` / `0x6BA330` / `0x6BA420`) | 有源、无源带倍率（先算 `atk * atkScale` 转发至 `0x6BA420`）与无源数值三重载；`EP_RESISTANCE (32)` 减免并保留 `MIN_ATK_FACTOR (0.05f)` 保底 |
| §2.3 | `Modifier::NewElementDamageModifierAfterCalculate` (`0x952500`)<br>`Modifier::NewElementHeal` (`0x952720`)<br>`Entity::_OnApplyingModifier` (`0x7437F0`)<br>`Entity::OnTakeEPDamage` (`0x73DFA0`)<br>`Entity::IsUnhurtableWithModifier` (`0x7398B0`)<br>`Nodes.BlockElementDamage::Execute` (`0x116E880`)<br>`Nodes.EpDamageScale::Execute` (`0x1176730`)<br>`Entity::DoApplyModifier` (`0x7353D0`)<br>`Entity::_DoApplyEPModifierInternal` (`0x742F30`)<br>`Entity::OnAfterOutputElementDamage` (`0x739FC0`) | 元素损伤工厂构造期当场调用 `CheckElementModifierValid` 并在不合法时 `Cancel(UNHURTABLE = 1)`（早于 `ApplyModifier` 与 `force`/`ignoreCancelReasonMask`）<br>元素回复工厂（`elementType = NONE`），不调用 `CheckElementModifierValid`<br>通用应用派发并按类型路由至 `OnTakeEPDamage`<br>非 `force` 检 `isEPFreeAll`/无敌取消，消失或取消后均**不早退**仍调 `buffContainer.OnTakeEPDamage`<br>无敌/消失/不可选中门控<br>读取黑板余量 `S` 吸收并直接压低 `modifier.value`（不调 `Cancel`）<br>元素损伤倍率缩放（`oneMinus` / 叠层 / 直乘）<br>`EP` 分支：无条件拦截 `isEPFreeAll`；`ADD(1)` 遍历 `1..5` 回复全部元素，否则仅处理目标元素<br>执行单个元素 EP 变更并转调 `SetEpInternal`<br>来源端元素损伤输出后钩子 |
| §3.1 | `Entity::SetEpInternal` (`0x7402E0`)<br>`Entity::SetAllEpInternal` (`0x73FC10`)<br>`Entity::OnEpZero` (`0x73BFC0`) | 冷却期免疫常规变更；钳制 `[0, maxEp]` 并在归零时触发 `OnEpZero`<br>强制重置/回填全部 5 种元素槽位<br>EP 归零回调，转交 `EPController.OnElementBreak` |
| §3.2 | `Entity.EPController::OnElementBreak` (`0x75CE70`)<br>`Entity.EPController::_GetEpBreakDuration` (`0x75DA10`)<br>`Entity.EPController::_CreateBrokenBuff` (`0x75D810`)<br>`Entity.EPController::_StartEPRecovery` (`0x75DD60`) | 校验冷却、挂爆发 Buff、清零全部元素槽并记账 `LogEpBreakModifier`<br>区分我方干员（`Character && ALLY`）与敌方选取爆发冷却时长<br>创建并挂载 `ep_break_*` Buff<br>启动恢复计时器并 `SetAllEpInternal(0, force=true)` 清零 5 元素 |
| §3.3 | `Entity.EPController::OnTick` (`0x75D280`)<br>`Entity.EPController::ReduceEpBreakCooldownDuration` (`0x75D4D0`)<br>`Entity.EPController::_RefreshEpRecoverAfterCooldownReduced` (`0x75DB30`) | 按 `dt * epBreakRecoverSpeed` 线性回填 5 元素并在满时长时退出冷却<br>缩短当前爆发恢复剩余时间<br>冷却缩短后同步刷新恢复进度 |
| §6.2 | `Entity.EPController::get_isInBreakRecovery` / `set_isInBreakRecovery` (`0x75E210` / `0x75E270`)<br>`Entity.EPController::Reset` / `OnFinish` / `.ctor` (`0x75D710` / `0x75D1A0` / `0x75DEF0`)<br>`Entity.EPController::GetValue` (`0x75CD90`)<br>`Entity.EPController::get_attributeMask` / `get_abnormalFlagMask` / `get_abnormalImmuneMask` (`0x75E1B0` / `0x75E0D0` / `0x75E150`)<br>`Entity.EPController::get_abnormalAntiMask` / `get_abnormalComboMask` / `get_abnormalComboImmuneMask` (`0x75DFB0` / `0x75E070` / `0x75E010`) | 读写爆发冷却状态标志<br>初始化、重置与释放 `EPController`<br>`IAttributesModifier` 接口实现（恒返回 `false`）<br>`EPController` 异常标志与免疫掩码访问器<br>`EPController` 异常对抗与复合异常掩码访问器 |
