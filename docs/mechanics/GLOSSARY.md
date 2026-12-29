# 术语表

<p class="wiki-meta-note">更新时间：2026-12-16 · 基线：Client 2.8.01 / Data 80.2.0 · 来源：dump.cs、GameAssembly.dll.i64、gamedata_const.json</p>

本表统一记录《明日方舟》核心战斗机制中的中文术语、客户端 C# 标识符与官方词条键（`ba.*`）。全局 Buff 键名（`buff_table.json` 全量 115 条）与通用 BSON 模板键名索引见 [常见 Buff 与键名对照](status/buff-keys-reference.md)。

---

## 1. 核心机制术语对照

### 1.1 伤害、抗性与元素损伤

| 术语 / 客户端标识符 | 机制定义 | 详参 |
|---|---|---|
| **法术抗性**<br>`AttributeType.MAGIC_RESISTANCE (3)` | 范围 `[0, 100]`，按比例减免法术伤害，保留 `5%` 保底，支持先固定后比例穿透。 | [属性系统](combat/attributes.md)、[伤害计算](combat/damage.md) |
| **元素抗性**<br>`AttributeType.EP_DAMAGE_RESISTANCE (31)` | 范围 `[0, 100]`，按 `atk * (1 - res/100)` 减免**元素伤害（本源伤害）**，保留 `5%` 保底，不支持穿透。 | [属性系统](combat/attributes.md)、[伤害计算](combat/damage.md) |
| **损伤抵抗**<br>`AttributeType.EP_RESISTANCE (32)` | 范围 `[0, 100]`，按比例减免**元素损伤条累积（EP 扣减）**，保留 `5%` 保底（`MIN_ATK_FACTOR = 0.05`）。 | [属性系统](combat/attributes.md)、[伤害计算](combat/damage.md) |
| **元素损伤**<br>`Modifier.TargetType.EP` / `m_epArray` | 扣减目标对应元素的 `m_epArray[elem]`（底层倒计数，归 `0` 触发爆发），不直接扣减生命值，受 `EP_RESISTANCE (32)` 与损伤屏障影响。 | [伤害计算](combat/damage.md) |
| **元素伤害 / 本源伤害**<br>`DamageType.ELEMENT (5)` | 直接扣减生命值，受 `EP_DAMAGE_RESISTANCE (31)` 与元素脆弱（`ba.elementfragile`）影响，保留 `5%` 保底，不支持穿透。 | [伤害计算](combat/damage.md) |
| **真实伤害**<br>`DamageType.PURE (3)` | 直接扣减生命值，无视防御、法术抗性与元素抗性，无 `5%` 保底，受通用脆弱（`ba.fragile`）等伤害乘区影响。 | [伤害计算](combat/damage.md) |
| **生命流失**<br>`ModifierFlag.SKIP_MODIFIER_EVENT (128)` | 跳过常规伤害事件钩子，默认不受 `INVINCIBLE (5)` 阻挡。 | [伤害计算](combat/damage.md) |
| **受无敌阻挡的生命流失**<br>`SKIP_MODIFIER_CONSIDER_UNHURTABLE (32768)` | 与生命流失组合使用时额外检查 `isDisappeared \|\| IsUnhurtableWithModifier`，目标处于无敌状态时取消本次扣血。 | [伤害计算](combat/damage.md) |
| **类斩杀伤害**<br>`INSTANT_KILL_LIKE_DAMAGE`（`SharedFlag 13`） | 屏蔽暴击红字浮字显示。 | [伤害计算](combat/damage.md) |
| **命中率**<br>`DAMAGE_HITRATE_PHYSICAL (33)` / `MAGICAL (34)` | 在攻击起手（`AbstractBasicAttack.OnCastStart`）由攻击方掷骰写入 `damageMissFlag`；未命中取消伤害（`CancelReason.HIT_FAILED = 6`，显示 `MISS`）、屏蔽 `isDamageMissable` 附带 Buff 并阻断受击回复技力。 | [伤害计算](combat/damage.md)、[技力与触发](unit/skill/sp-and-trigger.md) |
| **闪避**<br>`Nodes.Evade` | 在受击端 `BuffContainer.OnTakeDamage` 逐 Buff 独立掷骰；触发后取消伤害（`CancelReason.EVADED = 2`，显示 `MISS`），执行时点晚于受击回复技力。 | [伤害计算](combat/damage.md)、[索敌与仇恨](targeting/target-selection.md) |

### 1.2 生存、治疗、护盾与屏障

| 术语 / 客户端标识符 | 机制定义 | 详参 |
|---|---|---|
| **护盾 / 物理护盾**<br>`Nodes.BlockDamage`（`ba.shield` / `ba.physhield`） | 按层/次在 `OnTakeDamage` 拦截伤害；拦截成功调用 `Modifier.Cancel(BLOCK = 3)`（显示 `BLOCK`），伤害不计入 `BattleLogger`。 | [伤害计算](combat/damage.md)、[Buff 系统](status/buff-system.md) |
| **屏障**<br>`Entity.m_es`（`ba.barrier`） | 实体上的数值吸收层，上限为 `maxHp * Max(m_maxEsRatio, FP.Min)`（`Nodes.SetCharacterMaxEs`），完全吸收时设置 `CancelReason = 4`（蓝字吸收量）。 | [伤害计算](combat/damage.md) |
| **损伤屏障**<br>`Nodes.BlockElementDamage`（`ba.epbarrier`） | 在 `OnTakeEPDamage` 按黑板余量吸收元素损伤，通过将 `modifier.value` 归零生效，不调用 `Cancel`。 | [伤害计算](combat/damage.md) |
| **治疗**<br>`DamageType.HEAL (4)` / `ApplyModifier` | 经过 `ApplyModifier` 事件链，受禁疗（`HEAL_FREE = 7`）取消，可触发治疗钩子与过量治疗转屏障。 | [属性系统](combat/attributes.md)、[伤害计算](combat/damage.md) |
| **生命回复（缓回）**<br>`HP_RECOVERY_PER_SEC (13)`<br>`HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO (19)` | 由 `Entity._UpdateHpRecovery`（`0x7445D0`）按计时器直接执行 `set_hp(hp + 1)`，不经过 `ApplyModifier`，不受禁疗影响且不触发治疗事件。 | [属性系统](combat/attributes.md)、[伤害计算](combat/damage.md) |
| **无敌**<br>`AbnormalFlag.INVINCIBLE (5)` | 在 `OnTakeDamage` 取消常规伤害（含沉睡穿透位 `256` 除外）及 `32768` 生命流失，同时压制普通缴械 `DISARMED (11)`。 | [伤害计算](combat/damage.md)、[异常状态](status/abnormal-states.md) |
| **不死（锁血）**<br>`AbnormalFlag.UNDEADABLE (6)` | 照常执行受击与伤害结算，最终生命值下限钳制为 `hp >= 1`（负血量模式下 `minusHp <= maxMinusHp - 1`）。 | [伤害计算](combat/damage.md) |
| **负血量**<br>`Entity.minusHp` / `maxMinusHp` | `maxMinusHp > 0` 时，超出生命值的伤害记入 `minusHp`；后续治疗优先扣减 `minusHp`，归零后再回复生命值。 | [伤害计算](combat/damage.md) |
| **假死重生**<br>`Unit.DoFakeDeath` / `RebornState` | 生命值归零时若 `CheckReborn` 返回真，进入 `RebornState` 而不走常规死亡或撤退流程。 | [实体与状态机](unit/entity-and-states.md) |

### 1.3 异常状态、抵抗免疫与可选性

| 术语 / 客户端标识符 | 机制定义 | 详参 |
|---|---|---|
| **抵抗**<br>`ONE_MINUS_STATUS_RESISTANCE (26)`（`ba.buffres`） | 反向存储倍率（默认 `1.0`，常见抵抗为 `0.5`）。在 `Buff._PreprocessDeltaTime` 按 `dt / Max(0.001, oneMinusStatusResistance * (1 - abnormalRes))` 逐帧加速受抵抗 Buff 倒计时。 | [异常状态](status/abnormal-states.md) |
| **特定异常抗性**<br>`IAbnormalResistanceModifier` | 针对单一 `AbnormalFlag` 的抗性系数，与通用抵抗乘算。 | [异常状态](status/abnormal-states.md) |
| **异常免疫**<br>`AbnormalImmune` | 查询期压制对应的直接 `AbnormalFlag`，不销毁 Buff 本体，且不压制 `AbnormalCombo` 展开的子标志位。 | [异常状态](status/abnormal-states.md) |
| **异常反制**<br>`AbnormalAnti` | 既在创建前拦截携带对应标志位的新 Buff，又在施加瞬间 `MarkFinish` 驱散已存在的旧 Buff。 | [异常状态](status/abnormal-states.md) |
| **组合免疫**<br>`AbnormalComboImmune` | 针对 `AbnormalCombo`（`SLEEPING / SHELTERING / ISOLATE / NIGHTMARE`）的拦截通道。 | [异常状态](status/abnormal-states.md) |
| **隐匿**<br>`AbnormalFlag.INVISIBLE (9)`（`ba.invisible`） | 计入 `Entity.isTargetFree`（可被 `CheckAbnormalImmune(9)` 反隐解除）；未阻挡时不成为敌方攻击与溅射目标。 | [异常状态](status/abnormal-states.md)、[索敌与仇恨](targeting/target-selection.md) |
| **迷彩**<br>`AbnormalFlag.CAMOUFLAGE (17)`（`ba.camou`） | 不计入 `isTargetFree`，仅阻挡敌方普通索敌（仍受溅射影响），友方技能可正常选中；同样受 `CheckAbnormalImmune(9)` 反隐解除。 | [异常状态](status/abnormal-states.md)、[索敌与仇恨](targeting/target-selection.md) |
| **隐藏**<br>`AbnormalFlag.HIDDEN (4)` | 由 `get_isHidden`（`HIDDEN \|\| INVINCIBLE`）聚合。 | [异常状态](status/abnormal-states.md) |
| **不可选中 / 友方不可选中**<br>`TARGET_FREE (2)` / `ALLY_TARGET_FREE (15)` | 分别屏蔽全阵营或仅友方选中判定。 | [索敌与仇恨](targeting/target-selection.md) |
| **缴械 / 强制缴械**<br>`DISARMED (11)` / `FORCE_DISARMED (18)` | `get_isDisarmed = FORCE_DISARMED(18) \|\| (DISARMED(11) && !INVINCIBLE(5))`；无敌状态压制普通缴械但不压制强制缴械。 | [异常状态](status/abnormal-states.md) |
| **战栗**<br>`AbnormalFlag.DISARMED_COMBAT (31)`（`ba.tremble`） | 仅在被阻挡时禁止普通攻击。 | [异常状态](status/abnormal-states.md) |
| **沉默**<br>`AbnormalFlag.SILENCED (12)` | 暂停带有 `isSilenceable` 标记的 Buff 或被动能力（触发 `ON_DISABLE`），不直接禁止开启主动技能。 | [异常状态](status/abnormal-states.md) |
| **静默**<br>`AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)` | 禁止开启主动技能（例如凋亡爆发期间）。 | [异常状态](status/abnormal-states.md)、[技力与触发](unit/skill/sp-and-trigger.md) |
| **沉睡**<br>`AbnormalCombo.SLEEPING (0)`（`ba.sleep`） | 展开 `BLOCK_FREE(3) \| INVINCIBLE(5) \| STUNNED_NO_AMPLIFY_DAMAGE(19)`，表现为无敌、无法行动、不可阻挡。 | [异常状态](status/abnormal-states.md) |
| **噩梦**<br>`AbnormalCombo.NIGHTMARE (3)`（`ba.nightmare`） | 仅展开 `19`（无无敌、可阻挡），累计承伤达 `40%` 最大生命惊醒；附带 `AbnormalComboImmune.SLEEPING`；非严格模式 `GetAbnormalCombo(SLEEPING)` 同时匹配噩梦。 | [异常状态](status/abnormal-states.md) |
| **小睡**<br>`AbnormalFlag.DOZE (43)` | 独立 `AbnormalFlag`（属于 `ABFLAGS_IS_AUTO_STATUS_RESISTABLE`），进入 `Character.States.DozeState`。 | [异常状态](status/abnormal-states.md) |
| **浮空 / 缚地**<br>`LEVITATE (25)` / `GROUND_BOUND (45)` | 对 `massLevel > 3` 的敌人入场一次性将总持续时间除以 `2`（独立于状态抵抗）；缚地生效瞬间调用 `ReleaseFromBlocker` 脱离阻挡。 | [异常状态](status/abnormal-states.md) |
| **套索失效位**<br>`AbnormalFlag.OUT_OF_GROUND (28)` | 用于 `LassoProjectile` 判断目标是否不可被套索命中。 | [索敌与仇恨](targeting/target-selection.md) |
| **近地悬浮 / 起飞**<br>`ba.float` / `ba.liftoff` | 近地悬浮由 `motionMode`（空中）与 `pathfindingMotionMode`（地面寻路）分离实现；起飞将干员切换为空中态，不阻挡地面但可阻挡飞行敌人。 | [地图与寻路](map/map-and-pathfinding.md) |

### 1.4 攻速、Buff、技能、费用与外围系统

| 术语 / 客户端标识符 | 机制定义 | 详参 |
|---|---|---|
| **攻击速度 / 基础攻击间隔**<br>`ATTACK_SPEED (7)` / `BASE_ATTACK_TIME (8)` | 实际攻击间隔 = `baseAttackTime / (Clamp(attackSpeed, 10, 600) / 100)`；`ATTACK_SPEED` 属性默认下限 `20`，仅 `OverrideDataRange` 可降至 `10`。 | [属性系统](combat/attributes.md)、[攻击节拍](unit/attack-rhythm.md) |
| **迟钝**<br>`AttributeType.SLOW_DOWN (36)`（`ba.slowdown`） | 范围 `[0, 1]`，降低移动速度、攻击速度、部分技能施放/冷却及 Buff 时间流速。 | [Buff 系统](status/buff-system.md) |
| **停顿 / 束缚**<br>`sluggish`（`ba.sluggish`）/ `UNMOVABLE (13)`（`ba.root`） | 停顿使移动速度 `-80%`；束缚禁止移动，不打断攻击。 | [异常状态](status/abnormal-states.md)、[地图与寻路](map/map-and-pathfinding.md) |
| **Buff `EXTEND` / `EXTEND_TIME` / `STACK`**<br>`OverrideType.EXTEND (3)` / `EXTEND_TIME (4)` / `STACK (1)` | `EXTEND(3)` 取 `Max(new, old)` 重置剩余时间（`takeSnapshotWhenExtend` 为真时刷新快照并合并黑板）；`EXTEND_TIME(4)` 直接累加剩余时间且不刷新快照；`STACK(1)` 叠层并重算属性。 | [Buff 系统](status/buff-system.md) |
| **过载**<br>`Overload`（词条键 `ba.overdrive`） | 技能持续时间分为两段，经过一半（`OVERLOAD_RATIO = 0.5`）触发二段效果。客户端 C# 标识符为 `Overload`。 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **充能 / 蓄力 / 吟唱 / 装备应变**<br>`MaxChargeTime > 1` / `ba.charged` / `ba.chant` / `RetriggerableCastSkillWithCost` | 充能按层消耗 SP；蓄力满 1 倍可开、满 2 倍强化，开启时耗尽全部 SP；吟唱停手读条期间受控中止；装备应变允许在场干员再次耗费激活额外效果。 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **再部署原费 / 实时部署费 / 费用下限**<br>`Card.get_rawCost` / `Card.get_cost` / `CostController.minCost` | `get_rawCost = FloorToInt(rawCostData * Min(2.0, 1 + 0.5 * respawnCnt))`（总倍率上限 `2.0x`）；`get_cost` 再应用缩放与固定修正；当前费用 `< 0`（最低至 `minCost`）时自然回费速率 `-50%`。 | [费用与手牌](stage/cost-and-deck.md) |
| **符文 / 全局 Buff / 肉鸽 `unKeepBuff` / 环境系统**<br>`RuneData` / `GlobalBuff` / `unKeepBuff` / `GlobalEnvSystem` | 符文在战前改写关卡与单位配置；全局 Buff 在战中按 `Entity.id` 跨再部署监听并下发 Buff；肉鸽 `unKeepBuff.key` 为外围处理器注册键，经外围映射为符文或全局 Buff；环境系统管理天气、地块与 Boss 免疫广播。 | [全局 Buff 与符文](stage/global-buff-and-runes.md) |

---

## 2. 常用属性槽位速查（`Torappu.AttributeType`）

完整 38 项枚举定义见 [属性系统与面板四乘区](combat/attributes.md)。以下摘录带有特殊单位换算、范围限制或结算规则的常用槽位：

| 属性 / 槽位枚举 | 默认范围 | 结算说明 |
|---|---|---|
| **法术抗性**<br>`3 · MAGIC_RESISTANCE` | `[0, 100]` | 百分比减免法术伤害，保留 `5%` 保底，支持先固定后比例穿透 |
| **移动速度**<br>`6 · MOVE_SPEED` | `[0.1, +∞)` | `Entity.get_moveSpeed` 内部乘以 `BattleOptions.MOVE_MULTIPLIER = 0.5f`（面板 `1.0` = `0.5` 格/秒） |
| **攻击速度**<br>`7 · ATTACK_SPEED` | `[20, +∞)` | 属性默认下限 `20`；公式 `CalculateAttackInterval` 另行钳制于 `[10, 600]` |
| **每秒固定生命回复**<br>`13 · HP_RECOVERY_PER_SEC` | `[0, +∞)` | 走 `_UpdateHpRecovery` 缓回通道，不经过 `ApplyModifier` |
| **比例 / 固定无视防御**<br>`17 · DEF_PENETRATE` / `25 · DEF_PENETRATE_FIXED` | `[0, 1]` / `[0, +∞)` | 顺序：先减固定穿透 → `Max(0, ...)` → 再乘 `(1 - 比例穿透)` |
| **比例 / 固定无视法抗**<br>`18 · MAGIC_RESIST_PENETRATE` / `27 · MAGIC_RESIST_PENETRATE_FIXED` | `[0, 1]` / `[0, +∞)` | 顺序同上；元素伤害（`ELEMENT`）不应用穿透 |
| **按最大生命比例每秒回血**<br>`19 · HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO` | `[0, 1]` | 与 `13` 合并进入同一缓回计时器，不受禁疗影响 |
| **嘲讽等级**<br>`20 · TAUNT_LEVEL` | `[-2, 2]` | 用于索敌排序优先级，负值降低被选中优先级 |
| **待部署区堆叠上限**<br>`22 · MAX_DECK_STACK_CNT` | `[0, +∞)` | 召唤物/装置卡牌在待部署区的最大堆叠数量 |
| **重量等级 / 基础推拉力度**<br>`23 · MASS_LEVEL` / `24 · BASE_FORCE_LEVEL` | 无显式上下限 | 力度差决定位移初速度与失衡时间；`massLevel > 3` 触发浮空/缚地时长减半 |
| **`1 - 状态抵抗`**<br>`26 · ONE_MINUS_STATUS_RESISTANCE` | `[0.001, 1000]` | 反向存储，默认 `1.0`；常规「抵抗」为 `×0.5`（倒计时流速 `dt / 0.5 = 2x`） |
| **元素损伤槽基础上限**<br>`28 · MAX_EP` | `[0, 1000]` | 领袖敌人额外加 `EXTRA_MAX_EP_BY_LEVEL_TYPE[2] = 1000`（总计 `2000`） |
| **每秒元素损伤自然恢复**<br>`29 · EP_RECOVERY_PER_SEC` | `[0, +∞)` | 走 `_UpdateEpRecovery`，对 5 种元素同步 `+1` EP（冷却期无效） |
| **技力自然回复效率倍率**<br>`30 · SP_RECOVER_RATIO` | `[0, +∞)` | 仅作用于自动回复技力，不影响受击/攻击回复 |
| **元素抗性**<br>`31 · EP_DAMAGE_RESISTANCE` | `[0, 100]` | 减免元素伤害（本源伤害），保留 `5%` 保底 |
| **损伤抵抗**<br>`32 · EP_RESISTANCE` | `[0, 100]` | 减免元素损伤累积（EP 扣减），保留 `5%` 保底 |
| **物理 / 法术命中率**<br>`33 · DAMAGE_HITRATE_PHYSICAL` / `34 · MAGICAL` | `[0, 1]` | 攻击起手掷骰，写入 `damageMissFlag` |
| **元素爆发冷却恢复速度**<br>`35 · EP_BREAK_RECOVER_SPEED` | `[0, +∞)` | 缩放 `EPController.OnTick` 恢复计时步长 `dt * epBreakRecoverSpeed` |
| **迟钝（时间流速系数）**<br>`36 · SLOW_DOWN` | `[0, 1]` | 对应 `ba.slowdown`，缩放移速、攻速、部分技能与状态流速 |
| **阻挡判定半径缩放**<br>`37 · BLOCK_RADIUS_SCALE` | `[0, +∞)` | 缩放基准阻挡半径 `0.7071f`（$\sqrt{2}/2$） |

---

## 3. 五种元素损伤敌我参数

> 来源：[gamedata_const.json](assets/client_data/gamedata_const.json)（`TermDescriptionDict` `ba.dt.*`）与 [元素损伤与爆发机制](combat/elemental-damage.md)。
> 损伤上限：我方干员、普通/精英敌人 `1000`；领袖敌人 `2000`。任意一种元素爆发会清空其余 4 种元素进度，并在冷却期内免疫所有元素损伤。

| 元素类型 / 内部代号 | 敌方对我方爆发（`ba.dt.<type>`） | 我方对敌方爆发（`ba.dt.<type>2`） |
|---|---|---|
| **神经损伤**<br>`neural` · `SANITY (1)` | 1000 点真实伤害 + 晕眩 10 秒 | 立即 6000 点元素伤害 + 3 层麻痹（10 秒冷却） |
| **侵蚀损伤**<br>`erosion` · `WATER (2)` | 800 点物理伤害 + 永久防御力 -100 | 立即 5000 点元素伤害 + 永久防御力 -120，可叠加（8 秒冷却） |
| **灼燃损伤**<br>`burning` · `FIRE (3)` | 1200 点法术伤害 + 10 秒内法术抗性 -20 | 立即 7000 点元素伤害 + 期间法术抗性 -20（10 秒冷却） |
| **凋亡损伤**<br>`apoptosis` · `DARK (4)` | 15 秒内无法开启技能，每秒损失 1 点技力并受 100 点法术伤害 | 附加 50% 虚弱（期间逐渐恢复）+ 每秒 800 点元素伤害（15 秒冷却） |
| **狂躁损伤**<br>`rampage` · `ANGER (5)` | 15 秒内攻速 +50，每秒受 100 点真实伤害（每次攻击提升 50，最高 600） | 敌人攻速 +20，每秒受逐渐提升的元素伤害（最高 2110）（15 秒冷却） |

---

## 4. 官方战斗词条（`ba.*`）映射表

提取自 [gamedata_const.json](assets/client_data/gamedata_const.json) `TermDescriptionDict`（省略纯联动阵营名单标签 `ba.laiosteam` / `ba.mujica` / `ba.sees`）。

### 4.1 控制、异常与选中类

| 官方词条 / 键名 | 底层核心枚举 / 类 / 机制 | 详参 |
|---|---|---|
| **异常状态**<br>`ba.debuff` | `AbnormalFlag` / `AbnormalCombo` / `StatusResistable` 总称 | [异常状态](status/abnormal-states.md) |
| **抵抗**<br>`ba.buffres` | `AttributeType.ONE_MINUS_STATUS_RESISTANCE (26)`；受控 Buff 持续时间减半；麻痹每 5 秒流失 1 层（同名不叠加） | [异常状态](status/abnormal-states.md) |
| **晕眩**<br>`ba.stun` | `AbnormalFlag.STUNNED (0)`；无法移动、阻挡、攻击及使用技能（自动受抵抗） | [异常状态](status/abnormal-states.md) |
| **寒冷**<br>`ba.cold` | `AbnormalFlag.COLD (23)`；攻速 -30，持续期内再受寒冷转为冻结（显式 `StatusResistable = YES`） | [异常状态](status/abnormal-states.md) |
| **冻结**<br>`ba.frozen` | `AbnormalFlag.FROZEN (16)`；无法行动，敌方被冻结时法术抗性 -15（自动受抵抗） | [异常状态](status/abnormal-states.md) |
| **停顿**<br>`ba.sluggish` | `sluggish` Buff；移动速度 `-80%` | [地图与寻路](map/map-and-pathfinding.md) |
| **束缚**<br>`ba.root` | `AbnormalFlag.UNMOVABLE (13)`；无法移动 | [异常状态](status/abnormal-states.md) |
| **浮空**<br>`ba.levitate` | `AbnormalFlag.LEVITATE (25)`；变为空中单位且无法行动；对 `massLevel > 3` 持续时间减半 | [异常状态](status/abnormal-states.md) |
| **缚地**<br>`ba.groundbind` | `AbnormalFlag.GROUND_BOUND (45)`；变为地面单位、无法移动、部分悬浮掉落；对 `massLevel > 3` 时长减半 | [异常状态](status/abnormal-states.md) |
| **沉睡**<br>`ba.sleep` | `AbnormalCombo.SLEEPING (0)`；无敌、无法行动、不可阻挡 | [异常状态](status/abnormal-states.md) |
| **噩梦**<br>`ba.nightmare` | `AbnormalCombo.NIGHTMARE (3)`；无法行动（不无敌），承伤达 40% 最大生命惊醒；期间免疫再次进入噩梦 | [异常状态](status/abnormal-states.md) |
| **恐惧**<br>`ba.fear` | `AbnormalFlag.FEARED (33)` + `Enemy.FearController`；无法阻挡并四散逃跑 | [异常状态](status/abnormal-states.md) |
| **诱导**<br>`ba.attract` | `AbnormalFlag.ATTRACTED (41)` + `Enemy.AttractController`；无法阻挡并向目标点移动（自动受抵抗） | [异常状态](status/abnormal-states.md) |
| **麻痹**<br>`ba.palsy` | `AbnormalFlag.PALSY (39)` / `PALSYING (40)` + `Unit.PalsyController`；上限 3 层，普攻时消耗 1 层打断本次攻击 | [异常状态](status/abnormal-states.md) |
| **战栗**<br>`ba.tremble` | `AbnormalFlag.DISARMED_COMBAT (31)`；被阻挡后无法进行普通攻击 | [异常状态](status/abnormal-states.md) |
| **迟钝**<br>`ba.slowdown` | `AttributeType.SLOW_DOWN (36)`；降低移速、攻速、部分技能与异常恢复速度（同名取最高） | [Buff 系统](status/buff-system.md) |
| **重伤**<br>`ba.dying` | 移速下降且不可阻挡，10 秒后自然死亡，被击杀为击杀者回复技力 | [技力与触发](unit/skill/sp-and-trigger.md) |
| **隐匿**<br>`ba.invisible` | `AbnormalFlag.INVISIBLE (9)`；不阻挡时不成为敌方攻击目标 | [索敌与仇恨](targeting/target-selection.md) |
| **迷彩**<br>`ba.camou` | `AbnormalFlag.CAMOUFLAGE (17)`；不阻挡时不成为敌方普攻目标，无法躲避溅射 | [索敌与仇恨](targeting/target-selection.md) |
| **近地悬浮**<br>`ba.float` | 行动方式空中态 + 地面寻路；无法被阻挡或近战攻击 | [地图与寻路](map/map-and-pathfinding.md) |
| **起飞**<br>`ba.liftoff` | 干员切为空中态，不阻挡地面、不被地面攻击，可阻挡飞行敌人 | [地图与寻路](map/map-and-pathfinding.md) |
| **失重**<br>`ba.weightless` | `mass_loss` Buff；重量等级 `-1`（`MASS_LEVEL`，同名不叠加） | [地图与寻路](map/map-and-pathfinding.md) |

### 4.2 伤害乘区、属性增益与护盾屏障类

| 官方词条 / 键名 | 底层实现 / 叠加规则 | 详参 |
|---|---|---|
| **脆弱**<br>`ba.fragile` | `weak[inf/limit]`（`Nodes.DamageScale`）；物理/法术/真实承伤提升（同名取最高，不含元素伤害） | [伤害计算](combat/damage.md) |
| **物理脆弱**<br>`ba.physicfragile` | `weak[phy][inf/limit]`；物理承伤提升（同名取最高） | [伤害计算](combat/damage.md) |
| **法术脆弱**<br>`ba.magicfragile` | `weak[magic][inf/limit]`；法术承伤提升（同名取最高） | [伤害计算](combat/damage.md) |
| **元素脆弱**<br>`ba.elementfragile` | `weak[ep][inf/limit]`；元素（本源）承伤提升（同名取最高） | [伤害计算](combat/damage.md) |
| **庇护**<br>`ba.protect` | `damage_resistance[inf/limit]`（`Nodes.DamageScale`）；物理与法术承伤按比例降低（同名取最高） | [伤害计算](combat/damage.md) |
| **对空庇护**<br>`ba.airprotect` | `damage_resistance[fly][phy_and_mag]`；来自空中的物理与法术承伤按比例降低（同名取最高） | [伤害计算](combat/damage.md) |
| **伤害减免**<br>`ba.dmgresistance` | `damage_reduce_*`（`Nodes.DamageFixedValueResistance`）；承伤降低固定数值（同名取最高） | [伤害计算](combat/damage.md) |
| **术法充盈**<br>`ba.magicarcane` | 造成的法术伤害提升（同名取最高） | [伤害计算](combat/damage.md) |
| **弱点伤害**<br>`ba.weaknessatk` | `common_weak_damage`（`Nodes.WeakDamage`）；比较目标物防与法抗，自动切换更优伤害类型 | [伤害计算](combat/damage.md) |
| **虚弱**<br>`ba.weaken` | `attr_down[atk]`；攻击力按比例降低（最终乘算，同名取最高） | [属性系统](combat/attributes.md) |
| **折射**<br>`ba.refraction` | 生效时法术抗性 `+70`（`MAGIC_RESISTANCE`） | [属性系统](combat/attributes.md) |
| **鼓舞**<br>`ba.inspire` | `encourage[atk/def/max_hp]`；附加属性计入最终加算区 `Fp`（同类属性取最高） | [属性系统](combat/attributes.md) |
| **偷取**<br>`ba.steal` | `steal_attr_target/*` + `steal_attr_self/*`；降低目标属性并作为自身加成，受上下限约束 | [属性系统](combat/attributes.md) |
| **坚忍**<br>`ba.berserk` | `limit_bonus/*`；按已损失生命比例获得属性加成（同类属性取最高） | [属性系统](combat/attributes.md) |
| **精力充沛**<br>`ba.strong` | `peak_performance/*`；生命值高于阈值时获得属性加成（同类属性取最高） | [属性系统](combat/attributes.md) |
| **护盾 / 物理护盾**<br>`ba.shield` / `ba.physhield` | `Nodes.BlockDamage`；每层抵挡一次伤害 / 物理伤害（`CancelReason.BLOCK = 3`） | [伤害计算](combat/damage.md) |
| **屏障**<br>`ba.barrier` | `Entity.m_es`；按数值吸收伤害（上限受 `m_maxEsRatio` 约束） | [伤害计算](combat/damage.md) |
| **损伤屏障**<br>`ba.epbarrier` | `Nodes.BlockElementDamage`；按数值吸收元素损伤 | [伤害计算](combat/damage.md) |

### 4.3 技能、费用与特殊行动类

| 官方词条 / 键名 | 底层核心机制 | 详参 |
|---|---|---|
| **过载**<br>`ba.overdrive` | 客户端代码名为 `Overload`（`OVERLOAD_RATIO = 0.5`）；技能持续分两段，过半触发额外效果 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **蓄力**<br>`ba.charged` | 技力可充至 2 倍上限，满 2 倍开启触发额外效果（开启时耗尽全部技力） | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **吟唱**<br>`ba.chant` | 停止攻击读条一段时间后尝试开启技能，期间受控则中止 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **装备应变**<br>`ba.alter` | `RetriggerableCastSkillWithCost`；选中在场干员后满足条件可二次激活额外效果 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **补弹**<br>`ba.addbullet` | 为他人弹药类技能补弹；单次技能期间被补充量不超过该次装弹上限 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **绑定**<br>`ba.binding` | 绑定对象不在场时技能强制结束，清空技力且无法回复技力 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **持续攻击**<br>`ba.permanentatk` | 无论攻击范围内有无目标都持续发起攻击 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **移动**<br>`ba.addash` | `MoveLikeRespawnSkillHelper`；不退场，保留当前血量在目标位置重新部署 | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **部署费用下限**<br>`ba.costlowerbound` | `CostController.minCost`；允许费用跌破 `0` 至下限，费用 `< 0` 时自然回费 `-50%` | [费用与手牌](stage/cost-and-deck.md) |
| **魔力**<br>`ba.magicpoint` | 特殊技力资源，整场战斗继承（联动机制） | [技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **Fever**<br>`ba.fever` | `FeverBehaviour`；累计至 450 点，手动开技后全场对应成员 20 秒内持续释放技能 | [属性系统](combat/attributes.md)、[技能生命周期](unit/skill/lifecycle-and-subclasses.md) |
| **触发型效果**<br>`ba.triggereffect` | 施加于目标的一次性增益/减益 Buff，满足特定条件时触发并消耗 | [Buff 系统](status/buff-system.md) |

---

## 5. 引擎内部缩写与常用符号

| 缩写 / 完整含义 | 定义与用途 | 详参 |
|---|---|---|
| **`FP` / `ObscuredFP`**<br>Fixed-Point（Q32.32 定点数） | 64 位有符号整数（低 32 位小数，`1.0 = 1 << 32`），用于帧同步与代理作战确定性；`ObscuredFP` 为防内存修改包装 | [帧循环](engine/frame-loop.md) |
| **`PeriodicTimer` / `PrecisePeriodicTimer`**<br>普通周期计时器 / 精确余量计时器 | 前者到期钳制归零（丢弃单帧溢出余量）；后者保留溢出余量 `rem += period`（用于周期回复与触发） | [帧循环](engine/frame-loop.md) |
| **`PRD`**<br>Pseudo-Random Distribution | 伪随机分布，失败递增概率、成功重置 | [帧循环](engine/frame-loop.md) |
| **`Dp / Dt / Fp / Ft`**<br>属性四乘区 | `(((raw + Dp) * Max(0, Dt)) + Fp) * Ft`：直接加算 / 直接乘算 / 最终加算 / 最终乘算 | [属性系统](combat/attributes.md) |
| **`ProcessFinalScaler`**<br>最终乘算负值转换函数 | `x >= 0 ? x : (1 + x)`；Buff 叠层时先乘层数再调用此函数 | [属性系统](combat/attributes.md) |
| **`Modifier`**<br>战斗数值变更载体 | 统一封装 HP 伤害、治疗、SP 变更、EP 元素损伤的入参、事件状态、取消原因与 `realDelta` / `finalDelta` | [伤害计算](combat/damage.md) |
| **`m_es`**<br>Energy Shield（屏障值） | 实体数值吸收层，对应官方术语「屏障」 | [伤害计算](combat/damage.md) |
| **`minusHp` / `maxMinusHp`**<br>负血量槽 | 实体血量锁 `1` 后承接溢出伤害的缓冲区，治疗优先偿还 | [伤害计算](combat/damage.md) |
| **`minEpType`**<br>损伤最重的元素类型 | 底层 EP 倒计数剩余值严格最小的 `ElementType`（全满返回 `NONE = 0`） | [伤害计算](combat/damage.md) |
| **`Blackboard`**<br>黑板键值表 | 技能、Buff、弹道与 ActionNode 间传递动态参数（`FP` / `string`）的键值容器 | [Buff 系统](status/buff-system.md) |
| **`ActionNode`**<br>动作节点（`Torappu.Battle.Action.Nodes.*`） | `BuffTemplate.eventToActions` 展平后的原子指令（如 `DamageScale`、`Evade`、`CreateBuff`） | [Buff 系统](status/buff-system.md) |
| **`OverrideGroup`**<br>Buff 覆盖仲裁组 | 按 `overrideKey` 分组的优先级队列，依据 `OverrideType (0..4)` 仲裁激活、覆盖、叠层或延长 | [Buff 系统](status/buff-system.md) |
| **`BObject`**<br>战斗对象基类 | `Entity`、`Projectile` 等战斗实体的公共基类，管理生命周期、帧回调与 `isDisappeared` 标志 | [实体与状态机](unit/entity-and-states.md) |
| **`SPFA`**<br>Shortest Path Faster Algorithm | 地图多源寻路算法，生成到各蓝门/检查点的流场距离，配合 Bresenham 视线检测避免穿角 | [地图与寻路](map/map-and-pathfinding.md) |
| **`unKeepBuff`**<br>肉鸽局外非持久化 Buff | 集成战略进战前由服务端/外围注入的配置项，其 `key` 为处理器注册键，经外围映射为符文或全局 Buff | [全局 Buff 与符文](stage/global-buff-and-runes.md) |
| **`__Hotfix*`**<br>xLua 热修复委托槽 | 核心战斗方法入口预留的静态 Lua 代理检查位，用于线上热修逻辑 | [帧循环](engine/frame-loop.md) |
