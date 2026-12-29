---
name: ark-custom-element
description: Standard end-to-end framework workflow, anti-omission checklist, C++ EP compatibility contract, and 30Hz verification manual for adding new custom elemental injuries (#6+, elementId >= 100) in Arknights 2.8.01 (`CustomEpSystem`). Use whenever designing, implementing, or auditing a new custom elemental injury type so zero vanilla EP rules or edge cases are missed.
---

# Ark Custom Elemental Injury (`#6+`) — 框架标准流程与防遗漏手册

Use this skill whenever adding a **brand-new custom elemental injury**（第 6 种及以上元素损伤，`elementId >= 100`）or extending `ark-battle/native/custom_ep_system.{h,cpp}`.

> **职责边界**：本手册仅覆盖**元素损伤框架本身**（蓄积、爆发、恢复、原版兼容契约与清理）。通用干员/技能装配、官方 `BuffDB` 索引与 QuickJS 事件规范见 `ark-custom-operator` 与 `ark-native-hook`；文末 `test_ep` / `disorder` 仅作为用法范例，与框架解耦。

---

## 0. 核心原则与分层选型

1. **原版优先，框架与案例解耦**：
   - 原版 5 种元素（`SANITY=1`, `WATER=2`, `FIRE=3`, `DARK=4`, `ANGER=5`）直接走原版管线；爆发附加原版控制/增减益直接引用官方 `BuffDB` 键。
   - `custom_ep_system.{h,cpp}` 保持 100% 通用数据驱动，不在 C++ 中硬编码任何具体自定义元素或单位专属逻辑。
   - 爆发常驻 Buff 与施加新元素的技能须填全 VFX / Audio / UI 字段（`override_effect_key`、`audio_signal`、技能描述与图标）。
2. **两层实现选型**：
   - **Layer 1（首选 — 纯声明式，0 QuickJS，0 C++）**：新元素由爆发瞬伤（分友/敌）+ 爆发常驻 Buff 构成时，直接在 manifest 声明 `custom_elements[]` + `custom_buffs[]`，并通过原生 `ActionNode` 施加。
   - **Layer 2（事件驱动 QuickJS-NG，零 `tick`）**：当爆发包含原版 `ActionNode` 无法表达的动态规则（如按状态重定向伤害、出手级概率拦截 `abilityCastStart`）时，监听 `elementBreak` / `elementBreakEnd` 并调用原生 `ark.dealCustomElementDamage` / `ark.addBuff` / `ark.stageSchedule`。
   - **引擎层改动**：仅当需要扩展通用 `CustomEpSystem` 底层规则时才编辑 `custom_ep_system.{h,cpp}`，且须满足第 3 节全部 10 项原版兼容契约与 `ark-native-hook` 规范。

---

## 1. 元素设计期 10 项核对清单

| # | 元素框架维度 | 必填字段 / 规则 | 注意事项 |
|---|---|---|---|
| 1 | **唯一元素键** | `key`（小写下划线，不与 `NONE/SANITY/WATER/FIRE/DARK/ANGER` 重名） | 统一使用字符串 `key`，不硬编码数字 ID |
| 2 | **上限策略** | `max_ep_override`（默认 `0` 跟随 `entity.get_maxEp()`：普怪/干员 1000、Boss 2000，自动响应动态 `MAX_EP` Buff） | 除非需要固定阈值，否则保持 `0` |
| 3 | **我方干员爆发时长** | `char_break_duration`（秒，`>= 0.0`，`0.0` 表示瞬时恢复） | 友/敌双端分别显式声明 |
| 4 | **敌方单位爆发时长** | `enemy_break_duration`（秒，`>= 0.0`，`0.0` 表示瞬时恢复） | 同上 |
| 5 | **爆发瞬伤与伤害类型** | `char_break_damage` / `enemy_break_damage` + `break_damage_type`（`DamageType`，默认 `"ELEMENT"` = `5`，可选 `PHYSICAL`/`MAGICAL`/`PURE`/`HEAL`/`ELEMENT`；`ark.registerElement` 同步支持 `breakDamageType`，经 `BattleFormula.CalculateDamage` 结算） | 友/敌数值常不对称，优先分开声明 |
| 6 | **爆发常驻 Buff 与表现** | `char_break_buffs[]` / `enemy_break_buffs[]`（优先复用官方 `BuffDB` 键；自定义 Buff 填全 `life_time_type="LIMITED"`、`life_time`、`override_effect_key`、`audio_signal`、`status_resistable`） | 确保 Windows 端有完整特效与音效表现 |
| 7 | **行医与自然回复开关** | `healable`（默认 `true`）、`natural_recovery`（`EP_RECOVERY_PER_SEC`，默认 `true`） | 仅特殊不可净化元素设为 `false` |
| 8 | **元素抗性开关** | `respect_ep_resistance`（走 `BattleFormula.CalculateElementDamage` + 5% 保底，默认 `true`） | 默认遵循原版元素抗性规则 |
| 9 | **动态叠加 Buff 清理** | 若脚本在爆发期间附加持续至爆发结束的 Buff，必须在 `elementBreakEnd` 移除 | 避免被 `ReduceEpBreakCooldownDuration` 提前结束爆发时残留 |
| 10 | **原版互斥策略** | 默认 `independentBars = false`（与原版元素对称互斥，爆发期 `isEPFreeAll = true`） | 非明确需求不开启 `ark.setIndependentEpBars(true)` |

---

## 2. 元素系统常见坑点

| # | 常见问题 | 原因 / 后果 | 正确做法 |
|---|---|---|---|
| 1 | 绕开 `Modifier(TargetType.EP)` 手写计数器 | 元素抗性、元素护盾、行医索敌、筛选器与中立排除全部失效 | 通过 `custom_elements[]` + 原生 `ActionNode` / `ark.dealCustomElementDamage` 走 `CustomEpSystem` 原生管线 |
| 2 | 动态叠层 Buff 未在 `elementBreakEnd` 清理 | 爆发结束或提前缩短冷却后 Buff 永久滞留 | 凡爆发期动态挂的 `INFINITY` Buff，一律在 `elementBreakEnd` 中 `ark.removeBuff` |
| 3 | 只配置敌方爆发漏配我方（或反之） | 干员中招后爆发空转或误吃敌方高额瞬伤 | 友/敌的 `duration`、`damage`、`buffs` 显式分开配置 |
| 4 | 用 `MAX_EP +500` 测试普通单位动态上限 | 原版 `AttributesData` 将 `MAX_EP(28)` 钳位在 `[0, 1000]`（Boss 的 2000 来自 `EXTRA_MAX_EP_BY_LEVEL_TYPE[2] = +1000`） | 测试动态 `MAX_EP` 比例缩放使用减上限（如 `-500`: `1000 → 500`） |
| 5 | 误把 `Modifier.TargetType.EP` 记成 `3` | `3` 是 `CHARCTER_LIMIT`，2.8.01 中 `Modifier.TargetType.EP = 5` | 监听元素治疗/损伤 Modifier 时使用 `targetType === 5` |

---

## 3. C++ `CustomEpSystem` 10 项原版兼容契约

改动 `ark-battle/native/custom_ep_system.{h,cpp}` 时，必须同时满足以下 10 项契约：

1. **UI 绝不越界**：`Entity.get_minEpType()` 与 `get_minEpTypeToShow()` 绝不返回 `>= 6`（UI 固定索引 `epArrayToShow[0..5]`）；自定义槽位只存 C++ 侧表 `custom_ep_`，不越界写 `m_epArray[6]`。
2. **行医自动索敌（Gap 1）**：`Entity.get_minEpRatio`、`FilterUtil._Filter_EpMinAscHpRatioAscFirstNotAllFull` / `_Filter_HpRatioAscEpMinAscFirstNotAllFull`、`Nodes.CheckTargetEpIsFull`、`Nodes.FilterByTargetEpRatio` 计入自定义元素，确保满血仅吃自定义元素的友方也能被行医优先治疗。
3. **原版筛选器与验证器（Gap 2）**：`Entity.get_isInEpBreakRecovery`、`FilterUtil` 57/69、`FilterIsInEpBreakRecoveryValidator.Validate`（经 `<>xLuaBaseProxy_Validate`）、`Nodes.IsTargetInEPBreakRecovery`、`Nodes.FilterEPBreakRecoveryType` 识别自定义 100+ 爆发状态。
4. **默认模式对称互斥（Gap 3）**：`independentBars = false` 下，自定义爆发 ↔ 原版爆发双向对称置 `isEPFreeAll = true`、清空并同步线性回满所有其它条、阻断一切元素伤/元素奶、不产生假原版爆发 Buff，且在 `BlockElementDamage` 护盾扣层之前拦截。
5. **清零前事件保序（Gap 4）**：自定义条跌至 `<= 0` 时，严格在 clamp / 写 0 / 触发爆发之前派发 `Buff.Event.ON_BEFORE_TRY_SET_EP_ZERO (46)`。
6. **原版伤害管线全透传**：走真实 `Modifier(TargetType.EP)` → `Entity.ApplyModifier` → `Entity.OnTakeEPDamage`，保留 `CheckElementModifierValid`（排除 `NEUTRAL`）、`CalculateElementDamage`（`EP_RESISTANCE` + 5% 保底）、`BlockElementDamage`、`EpDamageScale`、`EP_RECOVERY_PER_SEC`、`OnAttributeDirty(MAX_EP)` 比例缩放。
7. **`ReduceEpBreakCooldownDuration` 同步**：缩短爆发恢复时间时同步推进自定义槽位并提前触发 `elementBreakEnd`。
8. **跨局状态隔离**：`CustomEpSystem::Reset()` 在每局开局与结束彻底清空所有注册表与实体状态。
9. **确定性遍历**：所有玩法结算遍历使用有序 `std::map` 或排序后的 `std::vector`，不依赖 `unordered_map` 顺序。
10. **零硬编码 RVA + `/W4 /WX` 零警告**：全部绑定走 `native_bindings.inl`，改动 `.cpp` 全部通过 `clang-cl /W4 /WX`。

---

## 4. 参考范例（与框架解耦）

### 范例 A：纯声明式 0-QuickJS 新元素（`test_ep`）
```json
{
  "custom_elements": [
    {
      "key": "test_ep",
      "char_break_duration": 6.0,
      "enemy_break_duration": 6.0,
      "char_break_damage": 500.0,
      "enemy_break_damage": 777.0,
      "char_break_buffs": ["ep_break_test_ep_char"],
      "enemy_break_buffs": ["ep_break_test_ep_enemy"],
      "max_ep_override": 0.0,
      "healable": true,
      "natural_recovery": true,
      "respect_ep_resistance": true
    }
  ],
  "custom_buffs": [
    {
      "buff_key": "ep_break_test_ep_char",
      "life_time_type": "LIMITED",
      "life_time": 6.0,
      "override_type": "UNIQUE",
      "status_resistable": "NO",
      "override_effect_key": "buff_ep_break_fire",
      "audio_signal": "b_char_ep_break",
      "attr_modifiers": [{ "attribute_type": "DEF", "formula_item": "ADDITION", "value": -150.0 }]
    },
    {
      "buff_key": "ep_break_test_ep_enemy",
      "life_time_type": "LIMITED",
      "life_time": 6.0,
      "override_type": "UNIQUE",
      "status_resistable": "NO",
      "override_effect_key": "buff_ep_break_fire",
      "audio_signal": "b_enemy_ep_break",
      "attr_modifiers": [{ "attribute_type": "DEF", "formula_item": "ADDITION", "value": -200.0 }]
    }
  ]
}
```
> 声明后，在原生 `BuffData` / `ActionNode` 中按字符串键 `"test_ep"` 引用，或在脚本中通过 `ark.dealCustomElementDamage(src, tgt, "test_ep", value)` 施加。

### 范例 B：声明式 + 事件驱动新元素（`disorder` 紊乱损伤 · 方案 B）
- 声明式注册 `custom_elements: [{ key: "disorder", char_break_duration: 10, enemy_break_duration: 10, char_break_damage: 0, enemy_break_damage: 6000, ... }]`；脆弱直接复用官方内置 `BuffDB["weak[limit]"]`（`BuffKey="weak"`, `OverrideKey="weak[bonus]"`, `damage_scale=1.2..2.0`，严格遵守 `ANY_ATTACK_EXCEPT_ELEMENT` 与同源取最高，禁止手造无类型过滤的 `DamageScale` 冒充脆弱）；特效全部复用官方预制雷电资产（`leizi_skill_02_line`、`leizi_skill_02_hit`、`leizi2_talent_02_hit_02`、`common_061_numb_hit_01`、`common_061_palsy_overflow_numb_01`）。
- 脚本监听 `abilityCastStart`（我方爆发 10s 内每次出手 40% 概率 `AbilityFinishReason.PALSY` 整轮打断 + 500 真实自伤）与 `beforeApplyModifier`（敌方爆发 10s 内非 `AttackType.BUFF` 攻击时 60% 概率 `CancelReason.INTERRUPT` 取消原攻击，直接雷击攻击者周围 `2.0` 格内至多 3 名敌方单位——含攻击者自身 + 至多 2 名最近敌方，无链式弹跳、按 `(dist, uid)` 确定性排序——对每名受击敌人结算：① 攻击者 `400%` ATK 元素伤害（`DamageType.ELEMENT`, `AttackType.BUFF`）、② 叠加 1 层官方 `weak[limit]`（`damage_scale = 1.2 → 2.0`，上限 5 层 = +100%，持续 `10.0s`，在 `buffFinish`/`entityFinish` 中清理叠层计数）、③ 施加 `250` 点紊乱损伤（`ark.dealCustomElementDamage`）以自然触发邻近敌人二次爆发；凭借 `ctx.depth === 0` 与 `AttackType.BUFF` 过滤防止同帧无限递归）。完整验证见 [verify_custom_elements.py](../../../ark-battle/examples/verify_custom_elements.py) 与 [record_disorder_ui_demo.py](../../../ark-battle/examples/record_disorder_ui_demo.py)。

---

## 5. 验收门禁

1. **静态编译与元素防遗漏检查**：
   ```bash
   ark-battle/.venv/bin/python ark-battle/examples/verify_best_practices.py
   ```
2. **30Hz 实机双向确定性回归**（声明式 `custom_elements[]`、兼容缺口 1–4、`abilityCastStart`、`w1 fast == w2 realtime` 0 diff）：
   ```bash
   ark-battle/.venv/bin/python ark-battle/examples/verify_custom_elements.py
   ```
3. 确认无残留进程：`pgrep -af "ArkStudioPlayer|wineserver|Xvfb" || echo "CLEAN"`。
