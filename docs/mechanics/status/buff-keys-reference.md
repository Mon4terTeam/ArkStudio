# 常见 Buff 键名与通用 BSON 模板

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 数据来源：[buff_table.json](../assets/client_data/buff_table.json)（115 条）· [buff_template_data](../assets/client_anon/buff_template_data)（18 MB BSON，9,325 条）· [ep_breakbuff_table1cdc7b](../assets/client_anon/ep_breakbuff_table1cdc7b) · [battle_misc_table.json](../assets/client_data/battle_misc_table.json) · `gamedata_const.json`
> 相关词条：[Buff 生命周期与容器机制](./buff-system.md) · [Action.Nodes 动作节点系统](./action-nodes.md) · [异常状态与抵抗](./abnormal-states.md) · [术语表](../GLOSSARY.md)

《明日方舟》中许多通用战斗机制并非硬编码在 C# 引擎内，而是通过 `buff_table.json`（115 条全局 Buff）与 `buff_template_data`（18 MB BSON，共 9,325 条模板）组合 ActionNode 动作树实现。本页建立玩家/词条中文名称、官方词条键（`ba.*`）、全局 Buff 键（`BuffKey`）、BSON 模板键（`TemplateKey`）、覆盖仲裁键（`OverrideKey`）、黑板参数键与底层 ActionNode 执行逻辑之间的完整索引。

---

## 1. 名称与内部键名差异对照

部分机制的客户端内部键名与官方中文或 `ba.*` 词条键采用不同英文词汇，检索配置表与模板数据时可按以下对应关系查找：

| 机制 / 官方词条 | 实际内部键名（`buff_table` / BSON） | 说明 |
|---|---|---|
| **脆弱**<br>`ba.fragile` | `weak[inf]` / `weak[limit]`<br>`overrideKey = weak[bonus]` | 内部以 `weak` 命名；按伤害类型分 `weak[phy]`、`weak[magic]`、`weak[ep]` |
| **虚弱（降攻）**<br>`ba.weaken` | `attr_down[atk]` / `attr_down[atk][inf]` | 通过 `ATK` 槽 `FINAL_SCALER` 实现 |
| **庇护（比例减伤）**<br>`ba.protect` | `damage_resistance[inf]` / `damage_resistance[limit]` | 百分比减伤，对应 `Nodes.DamageScale` |
| **伤害减免（固定值）**<br>`ba.dmgresistance` | `damage_reduce_all[inf/limit]`<br>`damage_reduce_physical/magical/pure/element[*]` | 固定数值减伤，调用 `DamageFixedValueResistance`，可减至 `0` |
| **鼓舞**<br>`ba.inspire` | `encourage[atk]` / `encourage[def]` / `encourage[max_hp]` | 通过 `FetchBaseValueFromSourceEntity=true` + `FINAL_SCALER(3)` 重定向入最终加算区 |
| **坚忍**<br>`ba.berserk` | `limit_bonus[atk/attack_speed/def/magic_resistance/sp_recover]` | 按已损失生命比例动态加成 |
| **精力充沛**<br>`ba.strong` | `peak_performance[inf]`<br>`peak_performance[atk/attack_speed]` | 生命值高于阈值时生效 |
| **失重**<br>`ba.weightless` | `mass_loss` | `MASS_LEVEL -1` |
| **五大元素爆发**<br>`ba.dt.neural / erosion / burning / apoptosis / rampage` | `ep_break_sanity` / `ep_break_water` / `ep_break_fire` / `ep_break_dark` / `ep_break_anger` | 内部沿用 `sanity`（神经）、`water`（侵蚀）、`fire`（灼燃）、`dark`（凋亡）、`anger`（狂躁）五组代号 |
| **过载**<br>`ba.overdrive` | 代码类 / 常量为 `Overload`（`OVERLOAD_RATIO = 0.5`） | 词条键为 `overdrive`，C# 实现名为 `Overload` |
| **战栗**<br>`ba.tremble` | `disarmed_combat`（`AbnormalFlag.DISARMED_COMBAT = 31`） | 被阻挡时禁止普通攻击 |
| **抵抗**<br>`ba.buffres` | `status_resistance[inf/limit]`<br>`overrideKey = status_resistance[bonus]` | 属性槽为 `ONE_MINUS_STATUS_RESISTANCE (26)`（反向存储，默认 `1.0`，抵抗常为 `0.5`） |

---

## 2. 控制、异常与抵抗驱散类

### 2.1 全局 Buff 与模板索引

> 枚举速查：`Life`（`LifeTimeType`）：`0 = IMMEDIATELY`、`1 = LIMITED`、`2 = INFINITY`；`ovT`（`OverrideType`）：`0 = DEFAULT`、`1 = STACK`、`2 = UNIQUE`、`3 = EXTEND`；`Res`（`StatusResistable`）：`0 = NO`、`1 = YES`、`2 = AUTOMATIC`。

| 机制 / 官方词条 | `BuffKey` / `TemplateKey` | 仲裁与生存期 | 关键标志位、属性修饰与黑板键 |
|---|---|---|---|
| **晕眩**<br>`ba.stun` | `stun`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [0 (STUNNED)]`；自动受抵抗 |
| **沉默** | `silence`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [12 (SILENCED)]` |
| **沉睡**<br>`ba.sleep` | `sleep`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalCombo: [0 (SLEEPING)]`（展开 `3\|5\|19`）；时长键 `"sleep"` |
| **噩梦**<br>`ba.nightmare` | `nightmare`<br>tpl: `nightmare` | ov: `None` (`2 UNIQUE`)<br>life: `1` · res: `2` | `AbnormalCombo: [3 (NIGHTMARE)]`、`ComboImmune: [0 (SLEEPING)]`；默认 `duration=6.0`, `nightmare_wake_hp_ratio=0.4`（见 §2.3） |
| **小睡** | `doze` / `doze[inf]`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1/2` · res: `1` | `AbnormalFlag: [43 (DOZE)]`；显式受抵抗；`battle_misc_table.miscConfig` 设 `defaultDozeAnimPlaybackSpeed=0.65`，驱动 `Character.States.DozeState` |
| **恐惧**<br>`ba.fear` | `fear`<br>tpl: `fear_buff` | ov: `None` (`0`)<br>life: `1` · res: `1` | `AbnormalFlag: [33 (FEARED)]`；显式受抵抗 |
| **停顿**<br>`ba.sluggish` | `sluggish` / `sluggish[inf]`<br>tpl: `empty` | ov: `null`（默认 `sluggish`, `0`）<br>life: `1/2` · res: `2` | `MOVE_SPEED(6)` `FINAL_SCALER(3) -0.8`（移速 `-80%`）；`DurationKey = "sluggish"` |
| **迟钝**<br>`ba.slowdown` | （BSON 模板直接实例化）<br>tpl: `slow_down` → `slow_down_internal` | ov: `slow_down` (`0`)<br>prio: `["slow_down"]` | `battle_misc_table.miscConfig.slowDownTemplateKey = "slow_down"`；`StackByBuffStart` 叠层计算 `-value * cur_stack_cnt`，经 `AttributeModifierWithBB` 同步修饰 `SLOW_DOWN(36)` / `MOVE_SPEED(6)` / `ATTACK_SPEED(7)` |
| **战栗**<br>`ba.tremble` | `disarmed_combat`<br>tpl: `disarmed_combat` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [31 (DISARMED_COMBAT)]`（被阻挡时禁止普攻） |
| **缴械且沉默** | `disarmed_and_cant_use_skill`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [11 (DISARMED), 12 (SILENCED)]` |
| **我方寒冷**<br>`ba.cold` | `c2e_cold`<br>tpl: `c2e_cold` | `disableOverride=true`（多实例共存）<br>life: `1` · res: `1` | `AbnormalFlag: [23 (COLD)]`；时长键 `"cold"`，`TriggerCnt=1`, `WaitFirstTriggerInterval=true`；两层转为 `c2e_freeze[holder]`（见 §2.2） |
| **我方寒冷攻速减益**<br>`ba.cold` | `c2e_cold[debuff]`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `2` · res: `2` | `ATTACK_SPEED(7)` `ADDITION -30.0`（由 `c2e_cold` 挂载） |
| **我方冻结容器**<br>`ba.frozen` | `c2e_freeze[holder]`<br>tpl: `c2e_freeze[holder]` | `disableOverride=true`<br>life: `2`（派生自 `c2e_cold`）· res: `2` | `AbnormalFlag: [16 (FROZEN)]`；挂载 `c2e_freeze` |
| **我方冻结减抗**<br>`ba.frozen` | `c2e_freeze`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `2`（派生自 `holder`/`double_cold`）· res: `2` | `MAGIC_RESISTANCE(3)` `ADDITION -15.0`（另含 `DEF FINAL_ADDITION 0` 占位） |
| **我方双寒冷直冻**<br>`ba.frozen` | `c2e_freeze[double_cold]` / `[freeze_key]`<br>tpl: `c2e_freeze[double_cold]` | `disableOverride=true`<br>life: `1` · res: `1` | `AbnormalFlag: [16 (FROZEN)]`；时长键 `"cold"`（或 `"c2e_freeze"`）；直接施加冻结态的通用模板 |
| **敌方寒冷**<br>`ba.cold` | `e2c_cold`<br>tpl: `e2c_cold` | ov: `None` (`0`)<br>life: `1` · res: `1` | `AbnormalFlag: [23 (COLD)]` + `ATTACK_SPEED(7) ADDITION -30.0`；时长键 `"freeze"`；重复受寒清除全部 `e2c_cold` 并施加 `e2c_freeze` |
| **敌方冻结**<br>`ba.frozen` | `e2c_freeze`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [16 (FROZEN)]`；时长键 `"freeze"`（无减法抗等属性修饰） |
| **麻痹叠层**<br>`ba.palsy` | `palsy[stack]`<br>tpl: `palsy[stack]` | ov: `palsy[stack]` (`1 STACK`, `MaxStackCnt=3`)<br>life: `2` · res: `2` | `AbnormalFlag: [39 (PALSY)]`；`bb: palsy_resistance_timer.interval = 10.0`（抵抗 ×0.5 后为 5s/层，见 §2.3） |
| **麻痹延迟触发**<br>`ba.palsy` | `palsy_trigger`<br>tpl: `palsy_delay_trigger` | ov: `None` (`0`)<br>life: `2` · res: `2` | 监听普攻触发消耗层数并挂载 `palsying` |
| **麻痹生效期**<br>`ba.palsy` | `palsying`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [40 (PALSYING)]`；默认 `duration = 0.5` |
| **麻痹抵抗计时**<br>`ba.palsy` | （BSON 模板）<br>tpl: `palsy_resistance_timer` | — | 调用 `UpdatePalsyDecayInterval` 按 `ONE_MINUS_STATUS_RESISTANCE` 缩放衰减间隔 |
| **抵抗**<br>`ba.buffres` | `status_resistance[inf]` / `[limit]`<br>tpl: `empty` | ov: `status_resistance[bonus]` (`0`)<br>life: `2/1` · res: `2` | `ONE_MINUS_STATUS_RESISTANCE(26)` `FINAL_SCALER`（读黑板 `one_minus_status_resistance`） |
| **抵抗降低** | `status_resistance_reduction[inf]` / `[limit]`<br>tpl: `empty` | ov: `status_resistance[reduction]` (`0`)<br>life: `2/1` · res: `2` | `ONE_MINUS_STATUS_RESISTANCE(26)` `FINAL_SCALER`（独立于 `bonus` 覆盖组） |
| **净化** | `purify`<br>tpl: `purify` | ov: `None` (`0`)<br>life: `0` · res: `2` | 瞬时驱散可抵抗异常状态 |
| **基础异常反制** | `resistable_abnormal_flag_anti`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalAnti: [0 (STUNNED), 23 (COLD), 16 (FROZEN)]`（反制 + 驱散） |
| **可抵抗状态反制** | `status_resistable_anti`<br>tpl: `empty` | ov: `None` (`0`)<br>life: `1` · res: `2` | `AbnormalFlag: [30 (ANTI_STATUS_RESISTABLE)]`（拦截所有 `isStatusResistable` Buff） |

> 注：束缚（`UNMOVABLE = 13`）、浮空（`LEVITATE = 25`）、缚地（`GROUND_BOUND = 45`）、诱导（`ATTRACTED = 41`）、隐匿（`INVISIBLE = 9`）、迷彩（`CAMOUFLAGE = 17`）、无敌（`INVINCIBLE = 5`）、不死（`UNDEADABLE = 6`）未在 `buff_table.json` 中单独建立单一全局键，而由各干员/敌人专属 Buff 或 BSON 模板直接配置 `AbnormalFlags` / 对应控制器组件（例如 `abnormal_buff[attracted]`、`camouflage_has_ally_in_range`）。

### 2.2 寒冷与冻结动作树链路

敌我双侧采用两套不同的模板结构实现两层寒冷转冻结：

- **我方对敌（`c2e_cold` → `c2e_freeze[holder]` → `c2e_freeze`）**：
  1. 单层 `c2e_cold` 启用（`ON_BUFF_ENABLE` / `ON_BUFF_LATE_ENABLE`）时，若宿主无 `c2e_freeze[holder]` 则派生 `c2e_cold[debuff]`（攻速 `-30`）。
  2. 执行 `CheckTriggerableBuffsByKeys(excludeThisBuff=true, ["c2e_cold"])`，检查宿主是否已有另一条 `TriggerCnt` 尚未耗尽的 `c2e_cold`。
  3. 若存在，则依次调用 `TriggerBuff` 与 `TriggerBuffsByKeys(excludeThisBuff=true)`，使两条 `c2e_cold` 同步耗尽 `TriggerCnt=1` 并触发 `ON_BUFF_TRIGGER`：
     - 各自派生 `c2e_freeze[holder]`（`isDerived=true, finishIfParentFinish=false`）；
     - 若宿主生效 `FROZEN(16)`，移除 `c2e_cold[debuff]`；
     - `c2e_freeze[holder]` 校验 `CheckAbnormalFlag(FROZEN)`，未被免疫时派生 `c2e_freeze`（法抗 `-15`），否则移除 `c2e_freeze`。
  4. 由于已配对的两条 `c2e_cold` 耗尽了 `TriggerCnt`，后续施加第 3 层 `c2e_cold` 不会与旧实例再次配对，需待另有一条未触发的 `c2e_cold` 共存时才重新触发。
- **敌方对我（`e2c_cold` → `e2c_freeze`）**：
  - `e2c_cold` 在 `ON_BUFF_START` 检查宿主是否已存在 `e2c_cold` 或 `e2c_freeze`；若存在且不免疫 `FROZEN(16)`，则创建 `e2c_freeze` 并调用 `FinishBuffsById("e2c_cold", excludeThisBuff=false)` 清除全部 `e2c_cold`。

### 2.3 噩梦惊醒与麻痹动作树链路

- **`nightmare`（噩梦）伤害惊醒流程**（`onEventPriority = LOWER_PRIORITY`）：
  1. **`ON_BUFF_START`**：调用 `NightmareShowBuff`；经 `AssignValueToBB` 读取黑板键 `nightmare_wake_hp_ratio`（`buff_table.json` 为 `0.4`，模板内 `_value=0.5` 仅作为键缺失时的默认值）；由 `AssignAttributeToBB` 计算惊醒阈值 `nightmare_dmg_cap = MAX_HP * 0.4`。
  2. **`ON_TAKE_DAMAGE`**：
     - `FilterDamageCancellation(_acceptUncancelled=true)` 过滤已取消伤害；
     - 严格校验 `CheckAbnormalCombo(NIGHTMARE, strictCombo=true)`；
     - 若目标满足 `IsPropLikeEnemy`（次数盾/道具类敌方），每次受击累加 `+1.0` 至 `nightmare_dmg_accum`；
     - 常规单位调用 `AssignDamageValueToBlackboard(_assignValueWithoutCalculate=true, _assignRealDelta=false)`，直接读取 `modifier.value` 累加至 `nightmare_dmg_accum`；
     - 当 `nightmare_dmg_accum >= nightmare_dmg_cap` 时，调用 `TriggerNightmareWake` 并结束 `nightmare`。
  3. **`ON_BUFF_BEFORE_FINISH`**：调用 `FinishAllBuffsWithCertainAbnormalCombo(SLEEPING)`，连带清除沉睡。
- **`palsy[stack]` / `palsying` / `palsy_trigger`（麻痹）动作树**：
  - **基础配置**：`palsy[stack]` 为 `OverrideType = STACK (1)`、`MaxStackCnt = 3`（可由 `Unit.PalsyController` 限缩至 `palsyLimitedStackCnt = 2`）、`LifeTimeType = INFINITY`、`AbnormalFlags = [PALSY(39)]`，黑板含 `palsy_resistance_timer.interval = 10.0`。
  - **抵抗衰减计时器**：
    - `palsy[stack]` 在 `ON_BUFF_START` 及后续 `ON_OTHER_BUFF_START` / `ON_OTHER_BUFF_LATE_ENABLE` 检测到宿主拥有 `status_resistance[*]` 或 `CheckAbnormalResistance(PALSY) > 0` 时，派生子 Buff `palsy_resistance_timer`（启用 `stripBlackboardParamsWithBuffKey = true`，将 `"palsy_resistance_timer.interval": 10.0` 剥离前缀作为 `"interval"` 传入）。
    - `palsy_resistance_timer` 在启动与每次触发后调用 `UpdatePalsyDecayInterval(baseInterval=10.0, minInterval=0.03)`，按 `10.0 * oneMinusStatusResistance * (1 - palsyRes)` 缩放触发周期（常规抵抗 `0.5` 对应 `5.0s`），每次触发扣除 1 层 `palsy[stack]`。
  - **普攻打断与 2 秒兜底**：
    - `ON_ABILITY_START`（仅 `ATTACK_OR_COMBAT` 且非 `ignorePalsyInterrupt`）挂载 `palsy_trigger`（`TriggerInterval = 2.0s`），若动作前摇满 2 秒仍未结束则强制触发 `palsy[stack]`；
    - `ON_ABILITY_FINISH`（`FinishReason.PALSY = 4`）立即触发 `palsy[stack]` 的 `ON_BUFF_TRIGGER`：挂载 `0.5s` 的 `palsying`（`PALSYING=40`），消耗 1 层麻痹（若存在 `palsy_prob_retain` 则先按概率判定保留），随后调用 `TriggerPalsy` 切入 `Enemy.States.PalsyState`。

---

## 3. 伤害乘区、减伤、护盾、闪避与属性增减益类

多数「同名取最高」状态采用 `OverrideType = DEFAULT (0)`、共享 `overrideKey` 及 `priorityBBKeys`（按指定黑板值降序排列，仅激活队首 Buff，禁用其余同名实例）。

### 3.1 脆弱、庇护、固定伤害减免与弱点伤害（`buff_table.json`）

| 机制 / 官方词条 | `BuffKey` / `TemplateKey` | 覆盖仲裁与优先键（`Type = 0`） | 底层实现与作用说明 |
|---|---|---|---|
| **通用脆弱**<br>`ba.fragile` | `weak[inf]` / `weak[limit]`<br>tpl: `damage_scale[input]` | ov: `weak[bonus]`<br>prio: `["damage_scale"]` | `ON_TAKE_DAMAGE` → `DamageScale(ANY_ATTACK_EXCEPT_ELEMENT, oneMinus=false)`；物理/法术/真实伤害提升（同名取高，不含元素伤害） |
| **物理脆弱**<br>`ba.physicfragile` | `weak[phy][inf]` / `weak[phy][limit]`<br>tpl: `damage_scale[phy]` | ov: `weak[phy][bonus]`<br>prio: `["damage_scale"]` | `DamageScale` 单系过滤，物理伤害提升（同名取高） |
| **法术脆弱**<br>`ba.magicfragile` | `weak[magic][inf]` / `weak[magic][limit]`<br>tpl: `damage_scale[mag]` | ov: `weak[magic][bonus]`<br>prio: `["damage_scale"]` | `DamageScale` 单系过滤，法术伤害提升（同名取高） |
| **元素脆弱**<br>`ba.elementfragile` | `weak[ep][inf]` / `weak[ep][limit]`<br>tpl: `damage_scale[element]` | ov: `weak[ep][bonus]`<br>prio: `["damage_scale"]` | `DamageScale` 元素系过滤，元素（本源）伤害提升（同名取高；元素损伤缩放使用 `EpDamageScale`） |
| **庇护**<br>`ba.protect` | `damage_resistance[inf]` / `[limit]`<br>tpl: `damage_resistance` | ov: `damage_resistance[bonus]`<br>prio: `["damage_resistance"]` | `ON_TAKE_DAMAGE` → `DamageScale(PHYSICAL_AND_MAGICAL, oneMinus=true)`；物理与法术承伤比例降低（同名取高） |
| **对空庇护**<br>`ba.airprotect` | `damage_resistance[fly][phy_and_mag]`<br>tpl: 同 `BuffKey` | ov: `damage_resistance[fly][phy_and_mag]`<br>prio: `["damage_resistance"]` | 校验 `MODIFIER_SOURCE` 或 `PROJECTILE_SOURCE` 为 `FLY` → `DamageScale(..., oneMinus=true)`；来自空中来源的物理与法术承伤比例降低 |
| **全伤庇护（含真伤）** | `damage_resistance[IncludePure]`<br>tpl: 同 `BuffKey` | ov: `damage_resistance[IncludePure]`<br>prio: `["damage_resistance"]` | `ON_TAKE_DAMAGE` → `DamageScale(ANY_ATTACK, oneMinus=true)`；包含真实伤害在内的承伤比例降低 |
| **全伤害固定减免**<br>`ba.dmgresistance` | `damage_reduce_all[inf]` / `[limit]`<br>tpl: 同 `BuffKey` | ov: `None` | 瞬时派发物理/法术/真实/元素四项子 Buff（见下 4 行） |
| **物理固定减免**<br>`ba.dmgresistance` | `damage_reduce_physical[inf]` / `[limit]`<br>tpl: `damage_reduce_physical` | ov: `damage_reduce_physical`<br>prio: `["damage_resistance"]` | `ON_TAKE_DAMAGE` → `DamageFixedValueResistance`：`Max(0, modifier.value + delta)`；物理伤害减固定值（可减至 `0`，不受 5% 保底限制） |
| **法术固定减免**<br>`ba.dmgresistance` | `damage_reduce_magical[inf]` / `[limit]`<br>tpl: `damage_reduce_magical` | ov: `damage_reduce_magical`<br>prio: `["damage_resistance"]` | `DamageFixedValueResistance`；法术伤害减固定值（可减至 `0`） |
| **真伤固定减免**<br>`ba.dmgresistance` | `damage_reduce_pure[inf]` / `[limit]`<br>tpl: `damage_reduce_pure` | ov: `damage_reduce_pure`<br>prio: `["damage_resistance"]` | `DamageFixedValueResistance`；真实伤害减固定值（可减至 `0`） |
| **元素伤害固定减免**<br>`ba.dmgresistance` | `damage_reduce_element[inf]` / `[limit]`<br>tpl: `damage_reduce_element` | ov: `damage_reduce_element`<br>prio: `["damage_resistance"]` | `DamageFixedValueResistance`；元素伤害减固定值（可减至 `0`） |
| **弱点伤害**<br>`ba.weaknessatk` | `common_weak_damage`<br>tpl: `common_weak_damage_buff` | ov: `None` | 比较目标物防与法抗，自动转为更优伤害类型（`Nodes.WeakDamage`） |

### 3.2 属性增益、减益与特殊资源类（`buff_table.json`）

| 机制 / 官方词条 | `BuffKey` / `TemplateKey` | 覆盖仲裁与优先键 | 核心属性修饰与底层实现 |
|---|---|---|---|
| **虚弱（降攻）**<br>`ba.weaken` | `attr_down[atk]` / `attr_down[atk][inf]`<br>tpl: `empty` | ov: `null` / `attr_down[atk]` (`0`)<br>prio: `["atk"]` | `ATK(1)` `FINAL_SCALER(3)`（读黑板 `atk`）；同名取最高 |
| **鼓舞**<br>`ba.inspire` | `encourage[atk]` / `[def]` / `[max_hp]`<br>tpl: `empty` | ov: `null`（默认用 `buffKey`, `0`）<br>prio: `["atk"]` 等 | `FetchBaseValueFromSourceEntity=true` + `FINAL_SCALER(3)` → 重定向累加至**最终加算区 `Fp`** |
| **偷取（目标降属）**<br>`ba.steal` | `steal_attr_target[atk]` / `[attack_speed]` / `[def]` / `[max_hp]`<br>tpl: `steal_attr_target` | ov: `null` (`0`)<br>prio: `["atk"]` 等 | 目标端挂对应属性 `FINAL_ADDITION(2)` 减益（自身等于来源时结束）；默认 `steal_duration = 3600.0` |
| **偷取（自身增属）**<br>`ba.steal` | `steal_attr_self[atk]` / `[attack_speed]` / `[def]` / `[max_hp]`<br>tpl: `empty` | ov: `null`（`disableOverride=true`, `isDurableBuff=true`） | 配合 `steal_attr_target` 使用的自身侧最终加算增益 |
| **坚忍**<br>`ba.berserk` | `limit_bonus[atk]` / `[attack_speed]` / `[def]` / `[magic_resistance]` / `[sp_recover]`<br>tpl: 同 `BuffKey` | ov: `null` (`0`) | 按已损失生命比例动态增益（黑板 `max_hp_ratio`, `max_<attr>`）；每 `0.25s` 调 `HpRatioToAttributeMul`（攻/防）或 `HpRatioToAttributeAdd`（攻速/法抗/回技）更新属性修饰 |
| **精力充沛**<br>`ba.strong` | `peak_performance[inf]`（派发 `[atk]` / `[attack_speed]`）<br>tpl: `peak_performance` / `empty` | ov: `null`（`disableOverride=true`, `0`） | 每 `0.1s` 检 `FilterByTargetHpRatio > 0`，生命值高于阈值时派生 `[atk]`（`MULTIPLIER(1)`）/`[attack_speed]`（`ADDITION(0)`），不达标则移除派生 |
| **失重**<br>`ba.weightless` | `mass_loss`<br>tpl: `empty` | ov: `null`（默认 `mass_loss`, `0`）<br>prio: `["mass_level"]` | `MASS_LEVEL(23)` `ADDITION(0) -1.0`（重量等级 `-1`） |
| **阻挡半径缩放** | `block_radius_scaler[inf]` / `[limit]`<br>tpl: `empty` | ov: `block_radius_scaler` | `BLOCK_RADIUS_SCALE(37)` `ADDITION`（读黑板） |
| **技力自然回复加成** | `spRecover`<br>tpl: `empty` | ov: `None` | `SP_RECOVERY_PER_SEC(14)` `ADDITION`（读黑板） |
| **持续流失技力** | `sp_loss`<br>tpl: `sp_loss` | ov: `None` | 默认 `bb: sp = -1.0, interval = 1.0` |
| **省弹（弹药概率不消耗）** | `spareShot` / `spareShot_dynamic`<br>tpl: `spareShot` | ov: `spareShot` | `spareShot` 默认 `bb: prob = 0.2`；`spareShot_dynamic` 由外部黑板传概率 |

### 3.3 常用通用 BSON 模板与特化状态速查

以下状态通常由干员/敌人技能与天赋模板直接引用 BSON 模板键或专属模板实现：

| 机制分类 | BSON `TemplateKey` / 载体 | 底层实现与典型用途 |
|---|---|---|
| **护盾 / 物理护盾** | `shield`、`shield_all`、`shield_physical`、`shield_physical_infinity`、`shield_magic`、`shield_for_physical_and_magical`、`shield_atten`、`shield_on_skill_start`、`damage_block*` | `ON_TAKE_DAMAGE` → `Nodes.BlockDamage`（`CancelReason.BLOCK = 3`）；`shield*` 消耗 `dynamic` 至 `0` 结束，`shield_atten` 周期衰减，`damage_block*` 按次/概率格挡 |
| **损伤屏障** | 干员专属模板（如 `agoat2_s_2`、`philae_s_1`） | `ON_APPLYING_MODIFIER` → `IsElementDamage` → `BlockElementDamage`（压零 `modifier.value`，不调用 `Cancel`） |
| **闪避** | `evade`、`evade_physical`、`evade_magic`、`evade_ranged`、`evade_physical_melee` | `Nodes.Evade`；在 `OnTakeDamage` 独立掷骰（`CancelReason.EVADED = 2`） |
| **伤害缩放通用模板** | `damage_scale[out]`、`damage_scale[out][phy]`、`damage_scale[out_mag]`、`damage_scale[in][phy]`、`damage_scale[pure]`、`damage_scale[ep]`、`damage_scale[ep_dark]`、`damage_scale[unblocked]`、`damage_scale[filter_tag]`、`damage_scale[decay]` | 各类出伤/承伤条件倍率模板（`Nodes.DamageScale`） |
| **条件减伤通用模板** | `damage_resistance[phy]`、`damage_resistance[physics]`、`damage_resistance[when_block]`、`damage_resistance[ranged][when_block]`、`damage_resistance[stun&cold&frozen]`、`damage_resistance[aura]`、`damage_resistance_GE[aura]` | 阻挡/远程/受控/光环等条件比例减伤模板 |
| **附加伤害钩子** | `common_damage_on_output_damage`、`common_damage_on_take_damage`、`ep_damage_based_on_damage_value` | 攻击附伤、反伤与按伤害量附带元素损伤 |
| **折射** | 无通用 `buff_table` 条目 | 见专属敌方模板（如 `acrefd/m/r` 沉默切模式、反制减速等） |
| **重伤** | `character_dying` / `cooperate_player[dying]` | 保全派驻与联机模式专属，超时强撤/死亡或重生恢复 |

---

## 4. 五大元素损伤爆发模板（敌我共 10 套）

### 4.1 `ep_breakbuff_table1cdc7b` 冷却时长与分流入口

`ep_breakbuff_table1cdc7b` 将 5 种 `ElementType` 映射到 5 个中转总控入口 Buff；总控入口 Buff 在 `ON_BUFF_START` 按 `IsCharacterOrTokenOrTrap && side == ALLY` 分流至我方爆发 Buff（`*_char`）或敌方爆发 Buff（`*_enemy`）：

| `ElementType` | 我方爆发冷却（`elementBreakDuration`） | 敌方爆发冷却（`enemyElementBreakDuration`） | 总控入口与敌我爆发 Buff |
|---|---:|---:|---|
| **神经损伤**<br>`SANITY (1)` | `10.0s` | `10.0s` | 入口：`ep_break_sanity`<br>我方：`ep_break_sanity_char` · 敌方：`ep_break_sanity_enemy` |
| **侵蚀损伤**<br>`WATER (2)` | `10.0s` | `8.0s` | 入口：`ep_break_water`<br>我方：`ep_break_water_char` · 敌方：`ep_break_water_enemy` |
| **灼燃损伤**<br>`FIRE (3)` | `10.0s` | `10.0s` | 入口：`ep_break_fire`<br>我方：`ep_break_fire_char` · 敌方：`ep_break_fire_enemy` |
| **凋亡损伤**<br>`DARK (4)` | `15.0s` | `15.0s` | 入口：`ep_break_dark`<br>我方：`ep_break_dark_char` · 敌方：`ep_break_dark_enemy` |
| **狂躁损伤**<br>`ANGER (5)` | `15.0s` | `15.0s` | 入口：`ep_break_anger`<br>我方：`ep_break_anger_char` · 敌方：`ep_break_anger_enemy` |

### 4.2 敌我 10 套 `ep_break_*` 动作树与完整参数

| 元素 | 我方承受（`*_char`，敌→我） | 敌方承受（`*_enemy`，我→敌） |
|---|---|---|
| **神经 (`SANITY`)** | `IMMEDIATELY`：挂 `stun`（`stun = 10.0`）+ `ep_break_sanity[epfree]` + `NoSourceDamage(PURE, ep_sanity_damage = 1000)`。 | `IMMEDIATELY`：非免疫麻痹时 `CreateBuffStacked("palsy[stack]", palsy_stack_cnt = 3)` 叠 3 层麻痹 + `NoSourceDamage(ELEMENT, ep_sanity_damage = 6000)`。 |
| **侵蚀 (`WATER`)** | `LIMITED`：挂永久可叠层 `ep_water_def_down`（`DEF ADDITION def = -100`, `max_stack_cnt = -1`）+ `NoSourceDamage(PHYSICAL, ep_water_damage = 800)`。 | `INFINITY + IsDurableBuff + STACK(max_stack_cnt = -1)`：自带 `DEF ADDITION def = -120`；`ON_BUFF_START` 造成 `NoSourceDamage(ELEMENT, ep_water_damage = 5000)`；`ON_OWNER_REBORN` 重挂特效。 |
| **灼燃 (`FIRE`)** | `INFINITY`（随母 10s）：派生 `ep_fire_magic_res_down`（`MAGIC_RESISTANCE ADDITION magic_resistance = -20`, 可叠层）+ `NoSourceDamage(MAGICAL, ep_fire_damage = 1200)`。 | `INFINITY`（随母 10s）：自带 `MAGIC_RESISTANCE ADDITION magic_resistance = -20`；`ON_BUFF_START` 造成 `NoSourceDamage(ELEMENT, ep_fire_damage = 7000)`。 |
| **凋亡 (`DARK`)** | `INFINITY`（随母 15s）：派生 `sp_loss`（`waitFirst=false`，每 `interval = 1.0s` 扣 `sp = -1`，附带 `SKILL_NOT_ACTIVATABLE(24)` + `SP_RECOVER_STOPPED(1)`）与 `periodic_magic_damage`（每 `1.0s` 造成 `damage = 100` 法伤）。 | `INFINITY`（随母 `duration = 15.0s`）：<br>① 派生 `ep_break_dark[ratio_atk]`：初挂 `ATK FINAL_SCALER atk_down = -0.5`，算阶梯步长 `atk_divid = 0.5 / 15 = 1/30`，每 `interval = 1.0s` 销毁重建 `attr_down[atk]` 使衰减值线性增加 `1/30`（15 阶梯线性恢复）；<br>② 派生 `periodic_element_damage`（`waitFirst=false`，每 `1.0s` 造成 `damage = 800` 元素伤害）。 |
| **狂躁 (`ANGER`)** | `LIMITED`（15s，`TriggerInterval=1.0s, waitFirst=true`）：派生 `attack_speed = +50`；初始 `value = 100`，每次 `ON_ABILITY_SPELL_ON`（攻击/技能）令 `value += value_add (50)`（上限 `value_max = 600`，由 `[mark]` 防单次动作重复计数）；每 `1.0s` 执行 `NoSourceDamage(PURE, value)`。 | `INFINITY`（随母 15s，`TriggerInterval=1.0s, waitFirst=true`）：派生 `attack_speed = +20`，初始 `anger_damage_accum = 0`；每 `1.0s` 的 `ON_BUFF_TRIGGER` 令 `anger_damage_accum += anger_damage_step (130)`，再调用 `BleedingDamagePerSec(ELEMENT, anger_damage_base = 160, accum)`。第 $t$ 秒（$t=1..15$）造成 $160 + 130t$ 元素伤害（第 1 秒 `290`，第 15 秒 `2110`）。 |

---

## 5. 特定活动与特殊模式全局键（`buff_table.json` 其余条目）

以下列出全局表 `buff_table.json` 中供特殊玩法与活动关卡复用的通用键：

| 类别 | `BuffKey` | 说明 |
|---|---|---|
| **卫戍协议（AutoChess）** | `autochess_common_boss_buff`、`autochess_enemy_preview_buff`、`autochess_special_enemy_buff`、`autochess_trigger_skill[on_take_damage]` | Boss 不死锁血（`ab=[6]`）、预览态锁定（`ab=[1,3,5,7,18,20,22]`）、受击触发技能 |
| **竞速模式（Racing）** | `racing_mode_bleeding`、`racing_mode_falldown_listener`、`racing_mode_recover`、`racing_mode_recover_trigger`、`racing_mode_use_item` | 竞速掉血、摔落保护（`falldown_protection=5.0`）、回血与道具触发 |
| **多维合作 / 联机** | `cooperate_teleport_buff` | 联机传送状态模板 |
| **通用关卡机制** | `buff_swim`（`ov=under_sea`）、`buff_yang` / `buff_yin`（明晦）、`dragon_fire` / `dragon_fire[damage]`（灼地/龙焰）、`enemy_confinement` / `enemy_confinement_final`、`act28side_energy_buff` / `act28side_over_energy_buff` | 跨关卡复用的地块/活动机制 Buff |

---

## 6. 关联 ActionNode 源码索引

| ActionNode（`Torappu.Battle.Action.Nodes.*`） | `Execute` RVA | 机制要点 |
|---|---:|---|
| `CheckTriggerable` / `CheckTriggerableBuffsByKeys` | `0x10F4310` / `0x10F4110` | 校验 `Buff.get_triggerable` 与同 Key 另一可触发 Buff |
| `TriggerBuff` / `TriggerBuffsByKeys` | `0x1103930` / `0x1103EF0` | 触发自身/派生/指定 Key Buff 的 `ON_BUFF_TRIGGER` |
| `CreateBuffById` | `0x10F4A70` | 调 `Entity.AddBuffById` 透传黑板并绑定派生关系 |
| `PalsyBuffAdd` / `TriggerPalsy` / `UpdatePalsyDecayInterval` | `0x1118900` / `0x1232CC0` / `0x1268BE0` | 麻痹溢出、切 `PalsyState`、按抵抗缩放衰减周期 |
| `DamageFixedValueResistance` | `0x1172430` | `Max(0, modifier.value + delta)`，位于 `ON_TAKE_DAMAGE` |
| `EpDamageScale` | `0x1176730` | 支持 `oneMinus`、按层数 `1+Max(0,v)*stack` 与直乘 |
| `BleedingDamagePerSec` / `NoSourceDamage` | `0x116D400` / `0x1163F90` | `(accum + base) * interval` 递增伤害与无源伤害构建 |
| `AssignValueToBB` / `AssignDamageValueToBlackboard` | `0x10E9360` / `0x10E1DF0` | `GetFloatOrDefault` 回退语义；按 `_assignRealDelta` 读取 `modifier.value` 或 `Abs(realDelta)` |
| `HpRatioToAttributeMul` / `HpRatioToAttributeAdd` | `0x1160DE0` / `0x1160C00` | 按血量比例动态刷新 Buff 属性修饰 |
| `StackByBuffStart` | `0x11035D0` | 按同 Key+同 Source 查找首条 Buff 累加层数并强制触发 |
