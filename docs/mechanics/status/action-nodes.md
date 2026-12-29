# 高频 Action.Nodes 动作节点词典

<p class="wiki-meta-note">基线：Client 2.8.01 / Hotupdate 26-12-04（Data 80.2.0） · 数据源：buff_template_data（9,325 模板 / 45,052 节点实例）与 GameAssembly.dll</p>

> 相关词条：[全量 Action.Nodes 节点速查表](./action-nodes-catalog.md) · [Buff 生命周期、覆盖仲裁与 ActionNode](./buff-system.md) · [常见 Buff 键名与通用 BSON 模板](./buff-keys-reference.md) · [术语表](../GLOSSARY.md)

《明日方舟》战斗中的条件判断、黑板运算、伤害修正、状态派生、技能控制与空间位移，主要由挂载在 `BuffTemplate.eventToActions`、`Ability` 与 `Projectile` 上的 `Torappu.Battle.Action.Nodes.*` 动作节点组合驱动。本词典基于客户端 `2.8.01` 全量 `buff_template_data` 配置统计与 `GameAssembly.dll` 底层实现，梳理公共调度与解析底座，并逐类详述高频与核心战斗节点的执行分支、黑板键读取顺序、回退规则及布尔返回值语义。

![Action.Nodes 调度、黑板解析与核心节点家族](../diagrams/status-action-nodes.svg)

---

## 1. 全局统计与公共解析底座

### 1.1 全量统计与 Top 15 事件钩子

在 `2.8.01` 客户端数据中，动作节点体系的整体规模如下：

- **`buff_template_data` 模板总数**：`9,325` 份；
- **实际使用节点种类**：`1,495` 种 `$type`（全部隶属 `Torappu.Battle.Action.Nodes+<Name>, Assembly-CSharp`，与 `dump.cs` 中共 `1,629` 个 `Nodes.*` 类/结构体定义 100% 对应）；
- **`eventToActions` 节点实例总数**：`45,052` 个（含 `IfElse`、`IfConditions`、`EmitProjectile` 等嵌套子节点）。

按涵盖模板数统计，最高频的 15 个 `Buff.Event` 触发钩子如下（112 项完整事件列表见 [Buff 系统](./buff-system.md)）：

| 排名 | 事件钩子 | 涵盖模板数 | 典型挂载用途 |
|---:|---|---:|---|
| 1 | `ON_BUFF_START` | 5,038 | 初始化黑板参数、挂载派生 Buff、切换模式与播放入场特效 |
| 2 | `ON_BUFF_TRIGGER` | 2,250 | 周期或手动触发伤害、治疗、回技力、叠层与范围检索 |
| 3 | `ON_BUFF_FINISH` | 1,462 | 结束清理派生 Buff、恢复模式、触发离场效果或清算计数 |
| 4 | `ON_TAKE_DAMAGE` | 672 | 闪避、庇护减伤、固定减伤、护盾吸收、反伤与受击计数 |
| 5 | `ON_OUTPUT_DAMAGE` | 280 | 出伤侧增伤、附伤、吸血、施加异常与命中联动 |
| 6 | `ON_OWNER_FINISH` | 279 | 宿主离场（含击杀、撤退、进点）后的状态清理与连锁 |
| 7 | `ON_OWNER_KILLED` | 227 | 宿主被击杀时的亡语爆炸、分裂召唤与击杀计数 |
| 8 | `ON_CALCULATE_DAMAGE` | 209 | 攻防计算前的倍率修正、弱点伤害判型与临时属性写入 |
| 9 | `ON_APPLIED_MODIFIER` | 138 | 修饰器落地结算后的实际变化量读取与触发响应 |
| 10 | `ON_SKILL_START` | 132 | 干员开启技能时的附加 Buff、弹药/模式切换与重置 |
| 11 | `ON_SKILL_FINISH` | 113 | 干员技能结束时的状态回收与后置动作 |
| 12 | `ON_AFTER_OUTPUT_DAMAGE` | 105 | 出伤结算完成后按实际伤害量触发追加伤害或元素损伤 |
| 13 | `ON_BEFORE_TRY_SET_HP_ZERO` | 100 | 致死前拦截（锁血、免死、转阶段与消耗免死次数） |
| 14 | `ON_TARGET_KILLED` | 96 | 击杀目标后的回技力、回血、刷新冷却与叠层奖励 |
| 15 | `ON_BUFF_DISABLE` | 91 | Buff 因沉默/晕眩/覆盖禁用时的临时清理与表现隐藏 |

### 1.2 `ActionUtil.RunActions` 调度链与短路规则

所有节点数组均通过 `ActionUtil.RunActions(actions, sourceType, blackboard, ref snapshot)`（`0x1299800`）顺序推进：

1. **空数组直通**：若 `actions` 为 `null` 或长度为 `0`，直接返回 `true`。
2. **初值设定**：初始化 `lastResult = true`，顺序遍历每个 `node`。
3. **来源掩码校验**：检查 `(sourceType & node.allowedSource) == sourceType`（`SourceType` 位掩码：`FROM_BUFF = 1`、`FROM_ABILITY = 2`、`FROM_PROJECTILE = 4`、`FROM_BATTLE_AVG = 8`、`FROM_ENVIRONMENT = 16`、`FROM_VALIDATOR = 32`）。不匹配时输出错误日志并**立即终止整条数组并返回 `false`**。
4. **严格短路判定**：调用 `ActionUtil.CheckExecute(node, lastResult)` 校验 `node.executeCondition`：
   - `ALWAYS (0)`：始终通过；
   - `PREVIOUS_SUCCEED (1)`（`ActionNode.get_executeCondition` 默认值）：仅当 `lastResult == true` 时通过；
   - `PREVIOUS_FAILED (2)`：仅当 `lastResult == false` 时通过。
   - **一旦 `CheckExecute` 返回 `false`，`RunActions` 立即中止循环并返回 `false`**，不会跳过当前节点继续执行后续节点。
5. **结果传递**：通过校验后执行 `lastResult = node.Execute(blackboard, sourceType, ref snapshot)`；循环全部完成后返回最后一个节点的 `lastResult`。

因此，动作节点返回 `true` 还是 `false` 不仅表示自身执行成败，还会直接决定其后紧跟节点是否短路终止。

### 1.3 `ActionTargetType` 与 `Nodes.GetActionTarget`

绝大多数节点通过 `Nodes.GetActionTarget(ref snapshot, targetType)`（`0x109D720`）从 `Context.Snapshot`（值类型，`0x100` 字节）解析目标实体。枚举值大于 `11` 时一律返回 `null`：

| 枚举值 | 成员名 | `Context.Snapshot` 来源与精确解析逻辑 |
|---:|---|---|
| `0` | `TARGET` | 直接返回 `snapshot.target`（`+0x08`） |
| `1` | `SOURCE` | 直接返回 `snapshot.source`（`+0x00`） |
| `2` | `BUFF_SOURCE` | `snapshot.buff`（`+0x10`）非空时返回 `buff.source`，否则 `null` |
| `3` | `BUFF_OWNER` | `snapshot.buff`（`+0x10`）非空时返回 `buff.owner`，否则 `null` |
| `4` | `MODIFIER_TARGET` | 返回 `snapshot.modifier.target`（`+0x20` 内嵌 `Modifier`） |
| `5` | `MODIFIER_SOURCE` | 返回 `snapshot.modifier.source` |
| `6` | `MAIN_TARGET` | 直接返回 `snapshot.mainTarget`（`+0xC8`） |
| `7` | `MAINBUFF_SOURCE` | `snapshot.mainBuff`（`+0xF8`）非空时返回 `mainBuff.source`，否则 `null` |
| `8` | `PROJECTILE_SOURCE` | `snapshot.projectile`（`+0xB8`）经 `UnityEngine.Object` 判活后返回 `projectile.source`，否则 `null` |
| `9` | `PROJECTILE_TRACETARGET` | `snapshot.projectile`（`+0xB8`）判活后返回 `projectile.traceTarget`，否则 `null` |
| `10` | `ABILITY_OWNER` | `snapshot.ability`（`+0x18`）判活后返回 `ability.owner`，否则 `null` |
| `11` | `MODIFIER_ORIGINAL_SOURCE` | 返回 `snapshot.modifier.originalSource`（穿透转发/二次来源的原始发起者） |

### 1.4 `TryResolveActionBlackboard` 与动态键路由

黑板写入与查询节点共享两套公共解析函数：

- **`Nodes.TryResolveActionBlackboard(blackboard, source, ref snapshot, out resolved)`（`0x109DAE0`）**：
  - `ActionBlackboardSource.CURRENT (0)`：直接输出当前传入的 `blackboard`；
  - `ActionBlackboardSource.PROJECTILE_SHARED (1)`：检查 `snapshot.projectile`（`+0xB8`）存活状态，存活时输出 `projectile.sharedActionBlackboard`，否则输出 `null`；
  - 其他枚举值一律输出 `null`；函数返回 `resolved != null`。
- **`Nodes.TryResolveActionBlackboardKey(key, keySource, keyTargetType, ref snapshot, out resolvedKey)`（`0x109D9C0`）**：
  - 配合 `ActionBlackboardKeySource`：`CONSTANT (0)` 直接使用序列化常量键名，`TARGET_INSTANCE_UID (1)` 以 `keyTargetType` 对应实体的实例 UID 生成按实体隔离的动态黑板键。

---

## 2. 流程控制、条件分支与黑板运算节点

### 2.1 `IfElse`、`IfConditions`、`IfNot` 与 `AlwaysNext`

这 4 个 `Condition/Logic` 节点共同构成 BSON 模板的控制流骨架：

- **`IfElse`（`0x1219220`，3,940 次 / 2,134 模板）**：
  - 字段：`_conditionNode`（`0x10`）、`_succeedNodes`（`0x18`）、`_failNodes`（`0x20`）。
  - 执行：若 `_conditionNode == null`，直接返回 `false`。否则执行 `_conditionNode.Execute(...)`：返回 `true` 时执行 `_succeedNodes`，返回 `false` 时执行 `_failNodes`。
  - **返回值语义**：`IfElse` 并非恒返回 `true`，而是**直接透传命中分支 `ActionUtil.RunActions(...)` 的布尔返回值**。若命中分支为空数组，返回 `true`；若命中分支中途短路返回 `false`，`IfElse` 同样向外返回 `false`，会继续触发外层动作链短路。
- **`IfConditions`（`0x1218CE0`，541 次 / 320 模板）**：
  - 字段：`_conditionsNode`（`0x10`）、`_succeedNodes`（`0x18`）、`_failNodes`（`0x20`）、`_isAnd`（`0x28`）。
  - 执行：若 `_conditionsNode` 为 `null` 或空数组，直接返回 `false`。否则顺序执行各条件节点 `res = _conditionsNode[i].Execute(...)`，并在 `res != _isAnd` 时**立即短路跳出**：
    - `_isAnd == true`（逻辑与）：任一条件为 `false` 即跳出并进入 `_failNodes`；全为 `true` 进入 `_succeedNodes`。
    - `_isAnd == false`（逻辑或）：任一条件为 `true` 即跳出并进入 `_succeedNodes`；全为 `false` 进入 `_failNodes`。
  - **返回值语义**：与 `IfElse` 相同，直接透传命中分支 `RunActions` 的返回值。
- **`IfNot`（`Execute: 0x1219980`，`get_executeCondition: 0x1219AD0`，1,825 次 / 1,375 模板）**：
  - 无序列化字段。覆写 `executeCondition` 为 `PREVIOUS_FAILED (2)`。
  - 在 `RunActions` 中，当前一节点返回 `false` 时通过检查并执行返回 `true`，将控制流翻转为成功态以驱动后续默认节点；当前一节点返回 `true` 时 `CheckExecute` 失败并直接短路中止整条链。
- **`AlwaysNext`（`Execute: 0x12076C0`，`get_executeCondition: 0x1207810`，1,511 次 / 886 模板）**：
  - 无序列化字段。覆写 `executeCondition` 为 `ALWAYS (0)`。
  - 无论前一节点返回 `true` 还是 `false` 均通过检查并重置 `lastResult = true`，用于在单条数组中分隔互不依赖的多段逻辑。

### 2.2 `FilterByBlackboardValue`

- **入口**：`0x11FC630`（1,202 次 / 662 模板）
- **核心字段**：`_targetType`、`_anotherBuff`、`_buffKey`、`_blackboardKey`、`_blackboardKeyFromBb`、`_valueToCompare`（`int`）、`_anotherKeyToCompare`、`_condType`（`CompareType`：`LT=0, LE=1, GT=2, GE=3, EQUALS=4`）。
- **执行流程与精确规则**：
  1. **动态键名解析**：若当前 `blackboard != null` 且 `_blackboardKeyFromBb` 非空，从当前黑板读取字符串键 `_blackboardKeyFromBb`（未命中时回退 `_blackboardKey`）作为待查键名 `key`；否则直接使用 `_blackboardKey`。
  2. **目标与跨 Buff 黑板切换**：解析 `target = GetActionTarget(snapshot, _targetType)`。若 `target == null` 或 `key` 为空，返回 `false`。若 `_anotherBuff == true`，在 `target.buffContainer` 调用 `GetFirstBuffByKey(_buffKey)`：未找到返回 `false`，找到后将读取黑板切换为该 Buff 的黑板。
  3. **定点数比较**：从选定黑板读取左值 `lhs = bb.GetFpOrDefault(key, 0)`；右值默认为 `FP(_valueToCompare)`，若 `_anotherKeyToCompare` 非空则改为读取 `bb.GetFpOrDefault(_anotherKeyToCompare, FP(_valueToCompare))`（注意：切换 `_anotherBuff` 后右值键也从切换后的目标黑板读取）。调用 `MathUtil.GetCompareFuncFP(_condType)` 返回比较结果。

### 2.3 `CalculateBlackboardValueViaParams`

- **入口**：`0x10EA0D0`（1,012 次 / 504 模板）
- **核心字段**：`_inputKey`、`_outputKey`、`_multiplyParamKey`、`_dividedParamKey`、`_useRemainder`、`_addParamKey`、`_minusParamKey`、`_minValueKey`、`_maxValueKey`、`_finalAbs`、`_finalCeil`、`_finalFloor`、`_finalRound`、`_useAbilityBlackboard`、`_abilityName`。
- **执行流程与边界**：
  1. **能力黑板路由**：若 `_useAbilityBlackboard == true`，要求 `_abilityName` 非空，并固定在 `BUFF_OWNER (3)` 上调用 `TryFindFirstAttachedAbility(_abilityName)`，查找失败或能力无效时返回 `false`；成功则将读写黑板切换为该能力黑板。
  2. **输入存在性门控**：若 `!bb.ContainsKey(_inputKey)` 或 `_outputKey` 为空，直接返回 `false`。
  3. **浮点读取与除数保护**：按 `float` 读取 `input`、`mul`、`div`、`add`、`minus`。**仅当 `div > 0.0f` 时执行运算并写回 `_outputKey`；若 `div <= 0.0f`，跳过计算且不写入 `_outputKey`，但节点依然返回 `true`**。
  4. **严格运算顺序**（`div > 0.0f`）：
     - 先乘后除/取余：`prod = input * mul`；`_useRemainder == true` 取浮点余数，否则 `prod / div`；
     - 顺序加减：非零时依次 `+ add`、`- minus`；
     - 后置变换（可依次叠加）：`_finalAbs`（绝对值）→ `_finalCeil`（向上取整）→ `_finalFloor`（向下取整）→ `_finalRound`（`Math.Round` 银行家舍入，`.5` 向偶数取整）；
     - 区间截断：`_minValueKey` 非空时取 `max(v, minVal)`，`_maxValueKey` 非空时取 `min(v, maxVal)`；
     - 写入 `bb.Assign(_outputKey, v)` 并返回 `true`。

### 2.4 `AssignValueToBB`

- **入口**：`0x10E9360`（688 次 / 319 模板）
- **核心字段**：`_blackboardKey`、`_blackboardSource`、`_keySource`、`_keyTargetType`、`_value`（`float`）、`_copyFromKey`、`_assignString`。
- **执行流程**：
  1. 依次调用 `TryResolveActionBlackboard` 与 `TryResolveActionBlackboardKey` 解析目标黑板 `targetBb` 与目标键 `resolvedKey`；任一失败返回 `false`。
  2. 若 `_copyFromKey` 非空，从 `targetBb` 中读取 `_copyFromKey`（`_assignString == true` 时读字符串默认 `""`，否则读 `float` 默认 `_value`）；否则直接使用常量 `_value`（或 `""`）。
  3. 写入 `targetBb.Assign(resolvedKey, val)` 并返回 `true`。

### 2.5 `FilterDamageModifer`

- **入口**：`0x1217210`（205 次 / 158 模板；类名原文拼写 `Modifer`）
- **精确 8 步串联校验**（任一不满足即返回 `false`，全部通过返回 `true`）：
  1. 校验 `modifier.isDamage == true`。
  2. `_filterModifierCancelled == true`：若 `modifier.isCancelled == true`，返回 `false`。
  3. `_filterAttackType == true`：要求 `(modifier.attackType & _attackTypeFilter) == _attackTypeFilter`（掩码全包含）。
  4. `_filterApplyWay == true`：要求 `(_applyWay & modifier.applyWay) == modifier.applyWay` **且** `modifier.applyWay != NONE (0)`。
  5. `_filterDamageType == true`：校验 `modifier.damageType` 命中位掩码 `_damageMask`。
  6. `_filterSharedMask == true`：校验 `modifier.CheckSharedFlag(_sharedFlag)` 为真。
  7. `_filterModifierSource == true`：取 `modSrc = modifier.source`，为空则返回 `false`；若 `_filterBySourceId == true` 校验 `modSrc.id == _sourceId`，否则校验 `modSrc == GetActionTarget(snapshot, _source)`（均非空）。
  8. `_checkHasScource == true`（字段名原文拼写 `Scource`）：校验 `(modifier.source == null) == _isNoSource`（`_isNoSource = true` 匹配无来源伤害，`false` 匹配有来源伤害）。

### 2.6 `CheckContainsBuff`

- **入口**：`0x120AD10`（2,258 次 / 1,603 模板）
- **核心字段**：`_targetType`、`_buffKeys`、`isAND`、`_loadFromBlackboard`、`_checkBuffSource`、`_buffSourceType`、`_checkSourceHost`。
- **执行流程**：
  1. 解析 `target = GetActionTarget(snapshot, _targetType)`；若 `target == null`，或（`_buffKeys` 为空且 `_loadFromBlackboard == false`），直接返回 `false`。
  2. 解析 `source = GetActionTarget(snapshot, _buffSourceType)`。
  3. **黑板单键分支**（`_loadFromBlackboard == true`）：读取当前黑板 `"buff_key"`，非空时调用 `_CheckContainsBuffInternal(key, target, source)`（`0x120AFC0`），空则结果为 `false`。
  4. **数组多键分支**（`_loadFromBlackboard == false`）：`isAND == true` 时初值 `true` 并对全部 `_buffKeys` 执行按位与；`isAND == false` 时初值 `false` 并对全部 `_buffKeys` 执行按位或（遍历完整数组不提前跳出）。
  5. 内部校验依赖 `BuffContainer` 启用态查询（禁用态 Buff 不可见），开启 `_checkBuffSource` 时进一步比对 Buff 来源或来源宿主（`_checkSourceHost`）。

### 2.7 其余高频流程控制、条件与黑板节点速查

| 节点类名（`Nodes.*`） | 出现次数 | 分类 | 核心配置字段与用途 |
|---|---:|---|---|
| `CheckUnitCurrentMode` | 380 | `Condition/State` | `_targetType`, `_checkCurModeIndex`, `_loadCurModeBbKey`：校验单位当前模式索引 |
| `CheckContainsDerviedBuff` | 341 | `Condition/Buff` | `_derviedBuffKey`：检查当前 Buff 是否持有指定键名的派生子 Buff（类名原文 `Dervied`） |
| `CheckBlocked` | 289 | `Condition/State` | `_targetType`, `_checkBlockedBySource`, `_checkBlockedBySourceToken`, `_checkBlockedCount`：检查阻挡状态及阻挡者归属 |
| `FilterByBuffStackCount` | 283 | `Condition/Buff` | `_buffKey`, `_stackCountKey`, `_condType`, `_checkFromUnoverridableBuffCount`, `_checkSnapshotBuff`：按 Buff 层数或不可覆盖计数比较 |
| `BlackboardAdd` | 232 | `Blackboard` | `_blackboardKey`, `_addition`, `_additionKey`, `_isFloat`, `_outputKey`, `_maxKey`：黑板键值增减与上限钳制 |
| `CheckAbnormalFlag` / `CheckAbnormalFlags` | 230 / 79 | `Condition/Abnormal` | `_abnormalFlag(s)`, `_targetType`, `_isUnset`：校验目标是否携带或未携带指定异常标志 |
| `FilterByTargetHpRatio` | 206 | `Condition/Attribute` | `_targetType`, `_condType`, `_value`, `_useSourceHpRatio`：按当前生命比例阈值过滤 |
| `CheckUnitAlive` | 194 | `Condition/State` | `_ownerType`：检查目标实体是否存活 |
| `ModifyBlackboard` | 187 | `Special/Blackboard` | `_blackboardKeys`, `_fromBlackboardKeys`, `_value`, `_addBasedOriginValue`：批量覆写或增量修改黑板键值 |
| `IsBlackboardZero` | 181 | `Blackboard` | `_var`, `_noVarShowWarning`：判断指定黑板键是否为零 |
| `IfTarget` / `IfTargetSide` | 171 / 127 | `Condition/Logic` | `_motionMask`, `_unitType`, `_applyWay`, `_sideMask`：按移动方式、单位类型、施放方式或阵营过滤 |
| `CheckFilterTag` | 165 | `Condition/Filter` | `_targetType`, `_filterTag`, `_bbKey`：校验实体是否具备指定过滤标签 |
| `Dice` | 165 | `Random` | `_probKey`：按黑板概率键消耗战斗随机数掷骰 |
| `AssignAttributeToBB` | 163 | `Blackboard` | `_targetType`, `_attributeType`, `_scaleVar`, `_blackboardKey`, `_useRawValue`：采样目标面板属性乘倍率后写入黑板 |
| `EnsureBlackboardDefaultValue` | 126 | `Blackboard` | `_defaultSettings`：为缺失键补全默认值而不覆盖已有值 |
| `AddCharacterSharedBlackboard` / `AddGlobalBlackboard` | 103 / 76 | `Common` | 写入干员共享黑板或战场全局黑板（支持通道 `_channel` 与 `_overwrite` 控制） |
| `FilterDeathReason` | 93 | `Condition/State` | `_source`, `_finishReason`：过滤单位离场/死亡原因 |
| `FilterAbilityFamily` / `CheckCharSkillAffecting` / `CheckSkillIndex` | 78 / 78 / 66 | `Condition/Skill` | 过滤能力族、检查干员技能是否生效或匹配携带技能槽位 |
| `CheckCharacterDefaultDirection` / `FilterByTargetSpRatio` | 65 / 64 | `Condition` | 校验干员部署默认朝向或当前技力比例 |
| `CheckTargetProfession` / `CheckModifierContainsKey` / `CheckEnemyId` | 56 / 56 / 55 | `Condition` | 校验职业/分支、伤害修饰器自定义键或敌方 ID 白/黑名单 |
| `FilterEPBreakRecoveryType` / `FilterElementDamageModifer` | 53 / 6 | `Condition` | 过滤元素爆发恢复类型或元素损伤类型 |
| `ForEachTargetInRange` | 0 | `Common` | `_targetOptions`, `_radius`, `_rangeId`, `_perTargetActions`：按范围遍历目标并逐一执行子动作数组 |

---

## 3. 伤害、治疗、元素与防护修正节点

### 3.1 `DamageScale` 与 `EpDamageScale`

两个缩放节点分别用于常规伤害与元素损伤的乘区修正（详细乘区公式见 [伤害、治疗与元素损伤](../combat/damage.md)）：

- **`DamageScale`（`0x11735C0`，392 次 / 339 模板）**：
  - **门控**（不通过返回 `false`）：
    1. 仅当 `modifier.isCancelled && modifier.isDamage` 时返回 `false`；
    2. `_filterDamageType` 校验 `_damageMask`；
    3. `_filterApplyWay` 校验 `(modifier.applyWay & _applyWayFilter) == modifier.applyWay`；
    4. `_filterModifierKey` 且 `_modifierKey` 非空时校验 `modifier.customKeys.Contains(_modifierKey)`；
    5. `_isStackable == true` 且 `snapshot.buff == null` 时记错误日志返回 `false`。
  - **层数取值**：`_isStackable == true` 时按 `_isValidStackCnt` 取 `buff.validStackCnt` 或 `buff.stackCnt`，否则取 `1`（非 `STACK` Buff 的 `validStackCnt` 为 `0`）。
  - **计算与默认键**：
    - `_isOneMinus == true`（庇护/减伤）：读 `_customKey`（空则回退 `"damage_resistance"`），`value = value * Max(0, 1 - res * stack)`；
    - `_isOneMinus == false`（脆弱/增伤）：读 `_customKey`（空则回退 `"damage_scale"`）；`_isStackable == true` 时 `value = value * (Max(0, scale) * stack + 1)`，否则 `value = value * scale`。
  - **差值累计写回**：若 `_cachedDeltaValueToBBKey` 非空，将 `(newValue - oldValue)` 累加写回黑板的该键。成功返回 `true`。

- **`EpDamageScale`（`0x1176730`，21 次 / 19 模板）**：
  - **门控**（不通过返回 `false`）：`!modifier.isCancelled`；`_filterElementType` 校验 `modifier.elementType == _elementType`；`_filterApplyWay` 校验 `applyWay`；`_isStackable == true && snapshot.buff == null` 记错误日志返回 `false`。
  - **与 `DamageScale` 的关键行为差异**：
    - 当 `_isOneMinus == true`（元素损伤减免）时，**不乘以叠层数**，直接按 `_customKey`（空则回退默认元素减免键）计算 `value = value * Max(0, 1 - res)`；
    - 当 `_isOneMinus == false`（元素损伤增幅）时，支持 `_isStackable` 线性叠层 `value = value * (Max(0, scale) * stack + 1)` 或非叠层直乘 `value = value * scale`。
  - 写回 `modifier.value` 并返回 `true`。

### 3.2 `DamageFixedValueResistance`、`BlockDamage`、`BlockElementDamage` 与 `Evade`

四个受击侧防御节点均主要挂载于 `ON_TAKE_DAMAGE` / `ON_TAKE_EP_DAMAGE`：

- **`DamageFixedValueResistance`（`0x1172430`，4 次 / 4 模板）**：
  - 门控：`!modifier.isCancelled && modifier.isDamage`，开启 `_filterDamageType` 时校验 `_damageMask`，不通过返回 `false`。
  - 读黑板 `"damage_resistance"`（缺失时回退 `_fixedValue`），执行带符号加算并钳制下限至 `0`：`modifier.value = Max(0, modifier.value + val)`（减伤配置负值，可减至 `0`，不受 5% 保底限制）。回写 `snapshot.modifier` 返回 `true`。
- **`BlockDamage`（`0x116DBA0`，132 次 / 128 模板）**：
  - 门控：`!modifier.isCancelled && modifier.isDamage`；可选过滤 `_damageMask` 与 `_applyWayFilter`；按 `_showDamageNumber` 选取取消原因 `BLOCKED_WITH_DAMAGE_NUMBER (4)` 或 `BLOCKED (3)`，调用 `modifier.CheckIgnoreCancel(reason)`——若伤害无视该格挡原因则直接返回 `false`（不消耗盾量）。
  - 吸收量 `blockAmt`：基准取 `dmg = Max(0, modifier.value)`：
    - `_useDynamicVar == true`（数值护盾，优先于 `_useFixedValue`）：读取黑板动态盾量键（默认 `0`），取 `blockAmt = Min(dmg, available)` 并调用 `_AssignDynamicVar`（`0x116E4F0`）扣减剩余盾量（`_allowNegativeDynamicVar` 控制是否允许扣为负值）；
    - `_useFixedValue == true`：读取黑板 `"value"`（默认 `0`），取 `blockAmt = Min(dmg, available)` 并调用 `_AssignDynamicVar`；
    - 两者皆为 `false`（次数/完全抵挡盾）：`blockAmt = dmg`。
  - 结算与破盾分支：累加 `modifier.extraData += blockAmt`，算 `rem = modifier.value - blockAmt`：
    - `rem <= 0`（完全抵挡）：调用 `modifier.Cancel(reason)`，取消成功时触发 `target.OnBlockDamage(ref modifier)`、播放格挡特效（优先黑板特效键，其次 `_specifyBlockEffect`，否则内置默认格挡特效）与音效，并将 `modifier.value` 归 `0`；
    - `rem > 0`（破盾溢出）：**不取消修饰器，不触发 `OnBlockDamage` 与格挡特效**，仅将 `modifier.value` 写回为 `rem`。
  - 两种分支均回写 `snapshot.modifier` 并返回 `true`。
- **`BlockElementDamage`（`0x116E880`，2 次 / 2 模板）**：
  - 门控：`!modifier.isCancelled && modifier.isElementDamage`，否则返回 `false`。
  - 盾量来源：默认取 `snapshot.buff`；若 `_shieldByAnotherSource == true` 且 `_sourceBuffKey` 非空，解析 `_shieldSource` 实体并校验其有效状态，改取其 `GetFirstBuffByKey(_sourceBuffKey)`。Buff 或黑板为空返回 `false`。
  - 计算：读取 `_shieldBlackboardKey` 剩余量 `S`（默认 `0`）与 `dmg = Max(0, modifier.value)`，写回 `S_new = Max(0, S - dmg)`，并将 `modifier.value` 置为 `Abs(Min(0, S - dmg))`。**不调用 `Modifier.Cancel`**，仅压低损伤数值至 `0` 后返回 `true`。
- **`Evade`（`0x11122B0`，32 次 / 32 模板）**：
  - 校验 `!modifier.isCancelled`，再经 `_VerifyModifier`（`0x11126A0`）校验 `isDamage`、`_applyWayFilter` 与 `_damageMask`。
  - 读取黑板 `"prob"`（默认 `0`）并调用 `BattleController.randomImp` 独立掷骰；命中后调用 `modifier.Cancel(CancelReason.MISS = 2)`（受 `ignoreMissFlag` / `ignoreCancelReasonMask` 约束）。
  - **仅当 `Cancel(MISS)` 返回成功时**，调用 `snapshot.target.OnEvadeDamage(ref modifier)`、回写 `snapshot.modifier` 并返回 `true`；其余任一步失败均返回 `false`。

### 3.3 `WeakDamage`、`AdvancedApplyDamage`、`ApplyDamage` 与 `AOEDamage`

- **`WeakDamage`（`0x117E480`，1 次 / 1 模板）**：
  - 对应官方词条“弱点伤害”（`ba.weaknessatk`，**非脆弱**），挂载于伤害计算阶段。
  - 调用 `TryGetWeakDamage(ref snapshot, out phyDmg, out magDmg, _sourceType)`（`0x117E5C0`）估算当前攻击的物理与法术预期伤害；返回 `false` 时节点返回 `false`。
  - 比较两者相对大小（`MathUtil.RELATIVE_GT`）：
    - `phyDmg > magDmg` → 将 `snapshot.atkInfo.damageType`（`snapshot + 0xD0`）改写为 `DamageType.PHYSICAL (1)`；
    - `magDmg > phyDmg` → 改写为 `DamageType.MAGICAL (2)`；
    - 两者相对相等 → 保持原 `damageType` 不变。
  - 比较完成后返回 `true`。

- **`AdvancedApplyDamage`（`0x1152240`，333 次 / 306 模板）**：
  - 核心伤害施加节点。先解析 `source = GetActionTarget(_sourceType)` 与 `target = GetActionTarget(_targetType)`；若 `_forceUseProjectileCachedAtk && _getCachedAtkFromBlackboard` 为真，从黑板 `_cachedAtkKey` 刷新 `m_cachedAtk`。
  - **早退条件**：`target == null`，或 `source == null && m_cachedAtk < 0`，直接返回 `false`。
  - 经虚方法 `_SetAtkScale(bb, source)`（`0x1152CE0`）取得倍率后，按优先级走 4 条构建路径：
    1. `_baseOnHostAtk == true`：将 `source` 转为 `Character` 并调用 `TryGetAtkAsHostBased(out hostAtk)`（失败返回 `false`），按 `_emitSourceOnCalculateDamage` 选择 `CalculateDamageByAtkWithSourceOnCalDmg` 或 `CalculateDamageByAtkNoSource`；
    2. `_noSource == true && _onlyUseSourceOnCalculateDamage == false`：取 `source.atk` 走 `CalculateDamageByAtkNoSource`；
    3. `_forceUseProjectileCachedAtk && _useSourceWhenUseCachedAtk && source != null`：用 `m_cachedAtk` 走 `CalculateDamageByAtkWithSourceOnCalDmg`；
    4. 默认路径：若 `source == null || _forceUseProjectileCachedAtk` 用 `m_cachedAtk` 走 `CalculateDamageByAtkNoSource`，否则走 `CalculateDamageBySource`。
  - 统一挂接 `ignoreForSp`、`SetIgnoreMissFlag`、`SetIgnoreCancelReasonMask`、`_modifierKey`、黑板自定义键、`SKIP_MODIFIER_EVENT (7)`（`_skipModifierEvent == true`）及可选 `_sharedFlagIndex`。若 `_noSource && _onlyUseSourceOnCalculateDamage` 均为真，在计算完成后再将 `modifier.source` 清空为 `null`。
  - 调用 `ok = target.ApplyModifier(ref mod, false)`。若 `_assignRealDamageToBB` 为真将 `Abs(mod.realDelta)` 写入黑板 `"value"`；若 `_assignFinalDamageToBB` 为真将 `Abs(mod.finalDelta)` 写入黑板 `"value"`（两者同时启用时后者覆盖前者）。返回 `ok`。

- **`ApplyDamage`（`0x11545F0`，代码/弹道直连，BSON 0 次）**：
  - 直接使用 `snapshot.source` 与 `snapshot.target`；若 `target == null` 或（`source == null && m_cachedAtk < 0`）返回 `false`。
  - 先按 `snapshot.mainTarget` 调用 `_SetAttackTypeByMainTarget` 设定主/溅射攻击类型，再通过虚方法 `CreateDamageModifier`（`0x1154220`）构造修饰器并挂接 `_modifierKey`、黑板自定义键及可选 `m_sharedFlag`，返回 `target.ApplyModifier(ref mod, false)`。

- **`AOEDamage`（`0x1168380`，99 次 / 93 模板）**：
  - 若 `_useAbilitySourceSide == true`，校验 `snapshot.source != null` 并以其初始化 `m_targetOptions`；否则以 `GetActionTarget(_sourceType)` 初始化（来源为空均返回 `false`）。
  - 以 `GetActionTarget(_targetType)` 为中心调用 `_TryGetEntities_DISPOSE`（`0x11694B0`）收集目标；选敌失败时清空 `m_targetOptions`、释放对象池列表并返回 `false`。
  - 解析命中特效（`_createEffect` 为真时优先黑板覆写键，回退 `_hitEffectKey`）与黑板倍率 `_damageScale`，调用 `_DoAoeBuffAndDamage`（`0x1168CD0`）批量施加伤害与 `_buffs`，清理后返回 `true`。

### 3.4 `ApplyElementDamage`、`AdvancedApplyHeal`、`HealViaMaxHpRatio`、`DamageSplit` 与 `InstantKill`

- **`ApplyElementDamage`（`0x116B6E0`，119 次 / 98 模板）**：
  - 解析 `source`（`_noSource == true` 时置 `null`，否则按 `_sourceType`）与 `target = GetActionTarget(_targetType)`。
  - 早退条件（返回 `false`）：`target == null`；或 `source == null && !_noSource` 且满足 `m_cachedAtkEp < 0` 或 `m_cacheSideType == target.side`（避免无源缓存损伤误伤同阵营）。
  - 两条计算路由：
    - **固定值模式**（`_isFixedEpDamage == true`）：读黑板 `_fixedEpDamageKey`（回退 `_fixedEpDamage`），取 `Max(0, val)` 经 `BattleFormula.CalculateElementDamage` 结算目标损伤抗性；`_loadElementTypeFromBb == true` 时从黑板读取整数覆盖元素类型；`_fixedEpDamageScale` 非空时读黑板倍率乘算；生成 `NewElementDamageModifierAfterCalculate`。
    - **倍率模式**（`_isFixedEpDamage == false`）：读黑板 `_epDamageScale` 更新倍率；若 `_multiplyWithBuffValidStackCnt` 且 `_buffKey` 非空，取 `_buffSourceType` 实体上该 Buff 的 `validStackCnt` 乘算（下限 `0`）；再调 `CreateElementDamageModifier`。
  - `_isEnvElementDamage == true` 时置 `SharedFlagIndex.IS_ENVIRONMENT_ELEMENT_DAMAGE (14)`，最终返回 `target.ApplyModifier(ref mod, false)`。

- **`AdvancedApplyHeal`（`0x1197880`，30 次 / 29 模板）**：
  - 解析 `target = GetActionTarget(_targetType)`（为 `null` 返回 `false`），读黑板 `_healScaleKey` 作为基础倍率。
  - 若 `_scaleUpIfUnderHpRatio == true` 且 `target.hpRatio <= 黑板血线阈值`，用黑板低血量强化倍率键**直接替换**基础倍率；若 `_scaleUpByBlackboardKey` 非空，读取乘数（默认 `1`）经 `BattleUtil.MergeScale` 合并。
  - 治疗量按 3 路解析（`source = GetActionTarget(_sourceType)`）：`_useDynamicVar == true` 从黑板动态变量键取基准值；否则 `source != null` 按来源面板计算；否则要求 `m_cachedAtk >= 0` 用缓存攻击力计算（否则返回 `false`）。
  - **目标回退边界**：若 `_useInputTargetAsHealTarget == false`，施加 `Modifier.NewHeal` 时实际目标会切回 **`snapshot.target`**，而非前面用于读取血线与计算的 `_targetType`。挂载自定义键后返回 `finalTarget.ApplyModifier(ref mod, _ignoreHealFree)`。

- **`HealViaMaxHpRatio`（`0x11A1220`，155 次 / 149 模板）**：
  - 解析 `healTarget = GetActionTarget(_healTarget)`（为 `null` 返回 `false`）。
  - **字段反向语义**：`_getMaxHpFromTarget == false` 时读取 `healTarget.maxHp`；`_getMaxHpFromTarget == true` 时反而读取 **`snapshot.source.maxHp`**（若 `snapshot.source == null` 返回 `false`）。
  - 读取黑板生命比例键（默认 `0`），按 `ratio * maxHp` 构造 `Modifier.NewHeal`；`_skipModifierEvent == true` 时置 `SKIP_MODIFIER_EVENT (7)`；返回 `healTarget.ApplyModifier(ref mod, _ignoreHealFree)`。

- **`DamageSplit`（`0x1174BB0`，1 次 / 1 模板）**：
  - 门控：`splitTarget = GetActionTarget(_targetType)` 非空，且 `!modifier.isCancelled && modifier.isDamage`；不通过返回 `false`。
  - 读取黑板 `"damage_resistance"` 作为分摊比例 `r`，算得 `splitDmg = modifier.value * Max(0, r)`，调用 `CalculateDamageByAtkNoSource(splitDmg, splitTarget, DamageType.PURE (3), SourceApplyWay.NONE (0), 1.0, _attackType)`，强制设置 `ignoreForSp = true` 与 `SKIP_MODIFIER_EVENT (7)`。
  - **机制注意**：本节点仅向 `splitTarget` 施加无来源真实分摊伤害，**不直接减少原 `modifier.value`**（原承伤者的减免通常由同一 Buff 中的 `DamageScale` 配合执行）。返回 `splitTarget.ApplyModifier(ref mod, false)`。

- **`InstantKill`（`0x11786E0`，516 次 / 456 模板）**：
  - 目标解析：`_killSource == true` 时直接取 `snapshot.source`，否则取 `GetActionTarget(_targetType)`；为 `null` 返回 `false`。
  - **集结点特判**：若 `_withdrawIfRallyPoint == true` 且目标为 `RallyPoint`，处于 `inRallyPointMode` 时直接返回 `_resultIfInRallyPointMode`（不击杀）；否则调用撤退虚方法并返回结果。
  - **三条终结路径**（按优先级互斥）：
    1. `_noReason == true`：`Entity.FinishWithNoReason(target)`；
    2. `_markReachExit == true`：调用抵达终点虚方法（传入 `_switchState`）；
    3. 默认：`Entity.Suicide(target, _noSource, _skipReborn)`（`_skipReborn` 控制是否跳过重生/阶段转换）。
  - 执行后调用目标实体状态检查虚方法并返回其布尔结果。

### 3.5 其余高频伤害、治疗与修饰器节点速查

| 节点类名（`Nodes.*`） | 出现次数 | 分类 | 核心配置字段与用途 |
|---|---:|---|---|
| `FixedValueDamage` | 212 | `Damage` | `_damageType`, `_damageKey`, `_atkScaleKey`, `_noSourceDamage`, `_undeadable`：按固定数值与倍率施加伤害 |
| `AtkScaleUp` | 196 | `Damage` | `_applyWay`, `_atkScaleKey`, `_overwriteAtkScale`, `_cancelIfAtkScaleZero`：修改当前攻击 `atkScale` |
| `IsDamage` / `IsHeal` / `IsElementDamage` | 130 / 66 / 30 | `Modifier` | 无配置字段；判断当前 `snapshot.modifier` 的类型（控制链分流） |
| `CancelModifier` | 126 | `Modifier` | `_reason`：按指定 `CancelReason` 取消当前修饰器 |
| `DamageViaMaxHpRatio` / `DamageViaCurHpRatio` | 100 / 12 | `Damage` | 按最大生命或当前生命比例施加伤害（支持 `_isUndeadable` 与 `_ceilingDamageToInt`） |
| `NoSourceDamage` | 68 | `Damage` | `_damageKey`, `_damageWithoutModify`, `_isEnvDamage`, `_instantKillLikeDamage`：无来源环境或机制伤害 |
| `ModifierScaleUp` | 66 | `Modifier` | `_scaleKey`：对通用 `Modifier` 数值乘以黑板倍率 |
| `DamageViaAttr` | 47 | `Damage` | `_attributeType`, `_getAttrFromTarget`, `_blackboardKey`：按目标或来源任意属性槽倍率造成伤害 |
| `FixedValueHeal` / `AOEHeal` / `ApplyHeal` | 45 / 5 / 2 | `Heal` | 固定值治疗、范围批量治疗与基础持续/比例治疗 |
| `ConsumeTrySetHpZeroModifier` | 33 | `Modifier` | `_blockThisHpSet`, `_dontConsumeWhenUndeadable`：在 `ON_BEFORE_TRY_SET_HP_ZERO` 拦截致死归零 |
| `ApplyElementDamageBasedOnDamageValue` | 14 | `Damage` | `_elementType`, `_damageMask`：按当前伤害修饰器数值的固定比例附带元素损伤 |
| `ApplyFixedElementDamage` | 9 | `Damage` | `_elementType`, `_damageValueKey`, `_damageScaleKey`, `_calculateDamage`：固定数值元素损伤 |
| `EqualizeTargetHpRatio` / `CopyHealth` / `ExchangeHpRatio` | 8 / 3 / 0 | `Attribute/Converter` | 同步、复制或互换双方的生命值比例 |
| `AtkToHpRecovery` | 4 | `Converter` | `_getAtkFromTarget`, `_getAtkTargetType`：按攻击力转换为每秒生命回复 |
| `SplitDamageByMultiAttack` / `DamageSplitToBuffKeySources` / `SplitDamageToNearbyOperators` | 2 / 1 / 1 | `Damage` | 多段拆分伤害、向指定 Buff 来源分摊伤害或向周边干员分摊伤害 |

---

## 4. Buff 生命周期与黑板联动节点

### 4.1 `CreateBuff`

- **入口**：`0x10FDEB0`（4,600 次 / 2,971 模板，全库出现频率最高）
- **核心字段**：`_buff`、`_buffOwner`、`_useSpecialBuffSource`、`_specialBuffSource`、`_isDerivedBuff`、`_finishDerivedBuffIfParentFinish`、`_inherateSourceProjectileFromParentBuff`、`_hookEffectKeyFromSourceProjectile`。
- **执行流程**：
  1. 解析 `owner = GetActionTarget(snapshot, _buffOwner)`；为 `null` 时返回 `false`。
  2. 默认继承 `snapshot.buff` 的 `source` 与 `ability`（无父 Buff 时均置 `null`）；若 `_useSpecialBuffSource == true`，用 `GetActionTarget(_specialBuffSource)` 覆盖来源。
  3. **弹道特效替换**：若 `_hookEffectKeyFromSourceProjectile == true` 且父 Buff 持有存活的 `sourceProjectile`，扫描 `projectile.effectReplacePairs` 对 `_buff.overrideEffectKey` 执行键值替换。
  4. 深拷贝当前黑板（`new Blackboard(bb)`）；若 `_inherateSourceProjectileFromParentBuff == true` 则透传父 Buff 的 `sourceProjectile`；调用 `owner.AddBuff(...)`。
  5. 若 `_isDerivedBuff == true`，调用 `Buff.AddDerivedBuffSafe(snapshot.buff, newBuff, _finishDerivedBuffIfParentFinish)` 注册派生子 Buff。
  6. **返回值注意**：只要 `owner != null`，**即使 `AddBuff` 因免疫、反制或 `UNIQUE` 覆盖拦截返回 `null`，`CreateBuff` 仍恒返回 `true`**（需要按施加成败分流时应改用带 `_failIfNotAdded` 的 `CreateBuffById`）。

### 4.2 `CreateBuffInRange`

- **入口**：`0x10F4DF0`（234 次 / 187 模板）
- **执行流程与五种选区路由**：
  1. 解析 `source = GetActionTarget(_sourceType)`；若 `_useHostAsSource == true` 且 `source != null`，强转为 `Unit` 并替换为其 `host`（非 `Unit` 或宿主为空返回 `false`）。
  2. 解析范围中心 `pivot = GetActionTarget(_targetType)`（为 `null` 返回 `false`），结合 `_useCentainSide` / `_side` 初始化 `TargetOptions`。
  3. 按优先级互斥执行 4 类空间检索：
     - `_useRadius == true`：以 `pivot.mapPosition` 为圆心、读黑板半径键调用 `FindTargetsInCircle_DISPOSE`；
     - `_useRangeToShow == true`：取干员（`_useTargetRangeInsteadOfSource ? pivot : source`）指定模式（`_rangeModeIndex < 0` 取当前模式）的 `GetRangeOfMode` 与 `extraRangesToShow`，筛选 `_rangeTargetSideType` 阵营单位；
     - `_useGlobalRange == true`：调用 `FindTargetsFromAllUnits_DISPOSE` 检索全场；
     - 网格盒检索：按 `_useAttackRange`（攻击技能 `rangeId`）→ `_useCurrentModeRange`（当前模式 `rangeId`）→ 黑板/字段 `_rangeId` 解析范围 ID（空则返回 `false`）；若 `_checkGiantTrapAllLocateTiles` 且锚点为 `GiantTrap` 走 `_FindGiantTrapTargets`，否则按 `pivot` 格位与朝向调 `FindTargetsInBox_DISPOSE`。
  4. **批量施加与随机单体分支（返回值不同！）**：
     - `_randomTarget == false`：交由 `_DoAddBuffToTargets`（`0x10F62D0`）批量施加，释放池化列表后**恒返回 `true`**（哪怕命中 0 人）；
     - `_randomTarget == true`：依次剔除当前普攻目标（`_excludeCurAtkTarget`）、中心锚点（`_excludeTarget`），再按 `_filterByBuildableType` 与 `_filterByTags` 过滤；**若过滤后列表为空，返回 `false`**；非空时通过 `randomImp.Uniform<Entity>` 抽选 1 名目标施加全部 `_buffs`（含派生绑定）并返回 `true`。

### 4.3 `CreateBuffStacked`

- **入口**：`0x10F7A70`（98 次 / 78 模板）
- **执行流程**：
  1. 解析 `owner = GetActionTarget(_buffOwner)`（为 `null` 返回 `false`），深拷贝黑板，从黑板读取整数 `_stackCntKey`（回退常量 `_stackCnt`）作为叠层次数 `N`。
  2. **循环施加门控**：
     - 若 `_buff.overrideType == OverrideType.STACK (1)`，循环调用 `_AddBuff`（`0x10F7CC0`）`N` 次（`N <= 0` 则不施加）；
     - 否则若 `_isDisableOverrideBuff == true && _buff.disableOverride == true`，同样循环调用 `N` 次；
     - 否则（普通可覆盖非叠层 Buff）：**忽略 `N`，仅施加 1 次**。
  3. 完成后返回 `true`。

### 4.4 `FinishBuffsById`

- **入口**：`0x10FF690`（1,794 次 / 1,171 模板）
- **执行流程与边界**：
  1. 解析 `target = GetActionTarget(_targetType)`；`_loadFromBlackboard == true` 时读取黑板 `"buff_key"`（回退 `_buffKey`），否则直接取 `_buffKey`。
  2. **空目标特例**：若 `target == null`，**直接返回 `true`**，不中断后续节点链。
  3. 若 `_finishHostBuff == true`：强转 `target` 为 `Unit` 并取 `host`；若非 `Unit` 或无宿主，返回 `false`。
  4. **双清除分支**：
     - `_checkBuffSource == true`：解析 `src = GetActionTarget(_sourceType)`，非空时调用 `Entity.RemoveBuffsByBuffSource(target, src, key, _alsoClearNullSource)`（此路径不使用 `_decCntIfStack` / `_decCnt`）；
     - `_checkBuffSource == false`：读黑板整数 `_decCntKey`（回退 `_decCnt`），若 `_excludeThisBuff == true` 传入 `snapshot.buff` 避免自删，调用 `Entity.RemoveBuffs(target, key, _decCntIfStack, _updateOverrideMap, decCnt, excluded)`。
  5. 完成后返回 `true`。

### 4.5 `AssignBuffBlackboard`

- **入口**：`0x10DE920`（496 次 / 242 模板）
- **执行流程**：
  1. 解析 `target = GetActionTarget(_targetType)` 与 `srcFilter = GetActionTarget(_assignToBuffSourceType)`；若 `target == null`、`_blackboardKey` 为空、或（`_checkAssignToBuffSource && srcFilter == null`），返回 `false`。
  2. `_useBlackboardBuffKey == true` 时读黑板 `"buff_key"`（回退 `_buffKey`）；若 `buffKey` 为空且 `_useCurBuffBB == false && _assignToMainBuff == false`，返回 `false`。
  3. **来源黑板选择**：若 `_buffKeyAssignFrom` 非空，在 `target` 上查找首个匹配 Buff 并改用其黑板作为源数据（未找到返回 `false`）；否则使用当前黑板。
  4. **写入目标与模式**（底层 `_AssignBuffBlackboard`，`0x10DF070`，支持 `AssignMode`：`OVERRIDE=0, MIN=1, MAX=2` 及 `_assignString`）：
     - 若 `_assignToMainBuff == true`：`snapshot.mainBuff == null` 返回 `false`，否则写入 `mainBuff`（写入后继续执行后续判断）；
     - 若 `_useCurBuffBB == true`：写入当前黑板并返回 `true`；
     - 若 `_assignFirstBuff == true`：查找首个匹配 Buff（按是否过滤来源），透传 `_AssignBuffBlackboard` 的返回值；
     - 默认批量模式：按 `_checkAssignToBuffSource` 与 `_includeDisableBuffs`（启用时调用 `GetAllUnfinishedBuffsByKey*`，包含禁用但未结束的 Buff）检索列表；**列表为空返回 `false`**，遍历写入中任一失败即返回 `false`，全部成功返回 `true`。

### 4.6 其余高频 Buff 生命周期与黑板节点速查

| 节点类名（`Nodes.*`） | 出现次数 | 分类 | 核心配置字段与用途 |
|---|---:|---|---|
| `FinishBuff` | 1,195 | `Buff` | `_decCntIfStack`, `_updateOverrideMap`：结束当前 `snapshot.buff`（或扣减 1 层） |
| `FinishDerivedBuff` / `FinishDerivedBuffById` | 489 / 131 | `Buff` | `_buffKey`, `_decCntIfStack`, `_updateOverrideMap`：结束当前 Buff 的全部或指定键名派生子 Buff |
| `AssignBuffBlackboardFromOthers` | 249 | `Blackboard` | `_targetType`, `_blackboardKey`, `_valueKey`, `_buffKey`, `_filterBuffSource`：从其他 Buff 读取键值写入当前黑板 |
| `TriggerBuffsByKeys` / `TriggerBuff` | 248 / 93 | `Buff` | `_buffKeys`, `_excludeThisBuff`, `_forceTrigger`, `_triggerAllBuffs`：手动触发目标或当前 Buff 的 `ON_BUFF_TRIGGER` |
| `CreateBuffUseAbilitySelector` | 244 | `Buff` | `_abilityName`, `_excludeTarget`, `_actionFailedIfNoTarget`, `_assignTargetCntToBB`：复用指定能力的目标选择器批量挂载 Buff |
| `AddBuffBlackboard` | 200 | `Blackboard` | `_blackboardKey`, `_buffKey`, `_addition`, `_additionKey`, `_maxValueKey`：对目标 Buff 黑板执行数值累加 |
| `CreateBuffById` | 181 | `Buff` | `_buffKey`, `_loadFromBlackboard`, `_isDerivedBuff`, `_failIfNotAdded`：按 `BuffDB` 共享键名创建 Buff，支持施加失败时返回 `false` |
| `CreateCardBuff` | 91 | `Card` | `_target`, `_lifeType`, `_enableMaxStackCount`, `_filterIsInHand`：向待部署/手牌卡片挂载卡面 Buff |
| `AssignBuffCountIntoBlackboard` / `AssignBuffStackCntToBlackboard` | 74 / 10 | `Blackboard/Buff` | 将目标身上指定 Buff 的数量或层数写入黑板 |
| `CreateBuffToCertainSideUnits` / `CreateBuffUseTargetAsSource` | 61 / 49 | `Buff` | 按阵营全员挂 Buff，或以指定目标实体反设为新 Buff 的来源 |
| `RefreshTokenDeployAndStackCnt` | 4 | `Token` | 刷新召唤物的最大可部署数与库存层数 |
| `SetBuffLifeTimeAndRemainingTime` / `UpdateStackBuffMaxStackCnt` | 2 / 1 | `Buff` | 动态改写 Buff 总时长/剩余时间或最大叠层上限 |

---

## 5. 技力、费用、技能与弹药控制节点

### 5.1 `ModifySp`

- **入口**：`0x1118340`（352 次 / 320 模板）
- **执行流程**：
  1. 解析 `source = snapshot.source` 与 `target = GetActionTarget(_targetType)`（为 `null` 返回 `false`）。
  2. **技力回复类型过滤**：若 `_dontCheckSpType == false`，检查 `(target.spController.spType & _spMask) != 0`（`INCREASE_WITH_TIME = 1`、`INCREASE_WHEN_ATTACK = 2`、`INCREASE_WHEN_TAKEN_DAMAGE = 4`），不匹配直接返回 `false`。
  3. **四条技力量计算路由**（互斥优先级，均优先读取黑板 `_spString`）：
     - `_modifyByRatio == true`：`RoundToInt(target.maxSp * bb.GetFpOrDefault(_spString, FP(_modifyRatio)))`；
     - `_modifyByRatioBasedOnCurSP == true`：`RoundToInt(target.sp * bb.GetFpOrDefault(_spString, 0))`；
     - `_modifyBySpCost == true`：直接取 `target.spController.spCost`；
     - 默认固定值：`bb.GetIntOrDefault(_spString, _modifyValue)`。
  4. **扣减翻转与修饰器施加**：若 `_isMinis == true`（字段名原文 `isMinis`），将数值取负 `-val`；构造 `Modifier.NewSp(FP(val), source, target)`。若 `_dontShowSpUI == true` 打标 `FORCE_NOT_TO_DISPLAY_SP_FLAG (4)`；挂接 `_customModifierKey` 与黑板自定义键；读取黑板布尔覆写键（回退 `_forceFlag`）传入 `ApplyModifier(ref mod, force)` 并返回其结果（`force == false` 时受禁回/禁改 SP 标志拦截）。

### 5.2 `ModifyCost`

- **入口**：`0x11173F0`（77 次 / 73 模板）
- **执行流程**：
  1. 解析 `source = GetActionTarget(_sourceType)`（允许为 `null`），从黑板读取整数 `_blackboardKey`（默认 `0`）。
  2. 调用 `BattleController.ModifyCost(delta, source, uid, _forceToDisplayNumber, _forceToDisplayNegativeNumber, ...)`；若费用发生实际变化，同步调用 `BattleLogger.OnCostUnnaturalRecovered(delta)` 记账。
  3. **返回值**：无论费用是否触顶或发生实际变更，恒返回 `true`。

### 5.3 `TriggerAbility`

- **入口**：`0x1231EF0`（565 次 / 445 模板）
- **执行流程**：
  1. 解析 `owner = GetActionTarget(_ownerType) as Unit`（非 `Unit` 或为 `null` 返回 `false`）。
  2. **召唤物重定向宿主**：若 `_triggerHostAbility == true`，强转 `owner` 为 `Character`，通过 `UnitManager.GetFirstCharacterByUid(char.tokenOrHostUid)` 查找宿主干员，若宿主存活则替换为宿主执行。
  3. **可用性校验**：若 `_checkCanUseAblityFlag == true` 且 `!owner.canUseAtkOrCbt`，返回 `false`。
  4. **查找与施放**：解析 `target = GetActionTarget(_targetType)` 与能力名（优先黑板覆写键，回退 `_abilityName`；为空返回 `false`）。调用 `owner.TryFindFirstAttachedAbility(name, out ability, _useFirstActiveAbility)`（未找到返回 `false`）；若 `_notInterruptAbilityIfCasting == true && ability.isCasting`，返回 `false`。
  5. `_castDirectly == true` 时执行无目标直放，否则传入 `target` 触发施放。
  6. **返回值**：`_useCastResult == true` 时透传施放结果，否则恒返回 `true`。

### 5.4 `AmmoSkillCountModifier`

- **入口**：`0x11DC390`（25 次 / 18 模板）
- **执行流程**：
  1. 解析 `target = GetActionTarget(_targetType) as Character`，将其当前技能强转为 `CastSkillWithLimitTimes`（弹药/限次技能基类）；非干员或非弹药技能返回 `false`。
  2. 依次按开关组合执行 4 项操作（可同时开启多项）：
     - **上限修改**（`_modifyMaxCount == true`）：当 `_restoreMaxCount == true`（`!get_addMaxCount`）或 `_addCountBBKey` 为空时传 `0` 复位加成；否则按 `_addCountUsePercent` 读浮点调 `SetMaxAdditionCountPercent(snapshot.buff, val)`，或读整数（回退 `_addCount`）调 `SetMaxAdditionCount(snapshot.buff, cnt)`；
     - **弹药回复**（`_recoverEventCount == true` 且 `_recoverCountBBKey` 非空）：按 `_recoverCountUsePercent` 取 `CeilToInt(ratio * maxCount)` 或直接读整数（回退 `_recoverCount`），调用 `RecoverEventCount(cnt, _recoverSkipLimitCheck)` 并记录 `evtRet = (recovered > 0)`；
     - **弹药消耗**（`_consumeEventCount == true` 且 `_consumeCountBBKey` 非空）：读整数（回退 `_consumeCount`）调用 `ConsumeEventCount(cnt, true)`；
     - **清空余弹**（`_discardRemainingCount == true`）：调用 `DiscardRemainingCount(_discardSoft, _triggerConsumeEvent)`。
  3. **返回值**：`_useEvtRetAsReturnValue == true` 时返回 `evtRet`（未执行回复分支时为 `true`），否则恒返回 `true`。

### 5.5 其余高频技力、费用与技能控制节点速查

| 节点类名（`Nodes.*`） | 出现次数 | 分类 | 核心配置字段与用途 |
|---|---:|---|---|
| `SwitchMode` | 1,236 | `Common` | `_modeIndex`, `_loadModeFromBlackboard`, `_restoreDefault`, `_restartFSM`：切换单位形态/行为模式（可选重启状态机） |
| `TriggerEnemySkill` | 318 | `Special/Skill` | `_skillName`, `_checkSkillReady`, `_interruptCurAbility`, `_clearPalsyingBuffBeforeTrigger`：触发敌方技能并可选打断当前动作或清麻痹 |
| `ModifyAbilityBlackboard` | 115 | `Special/Ability` | `_blackboardKeys`, `_fromBlackboardKeys`, `fromAbilityBlackBoard`, `_fromBuffBlackboard`：跨 Buff/能力修改目标能力黑板 |
| `InterruptAbility` | 81 | `Special/Ability` | `_ownerType`, `_abilityName`, `_stopAffect`, `_emitAttackFinishOnly`, `_useCurrentAbility`：打断指定或当前运行能力 |
| `ClearCharacterSp` | 48 | `Special/Attribute` | `_forceFlag`, `_charFrom`：清空干员当前技力 |
| `InterruptCharacterSkill` / `TriggerSkill` | 36 / 32 | `Common/Skill` | 强制中止或触发干员主技能（支持 `_resetAbilityCooldown` 与 `_checkBeforeTrigger`） |
| `UpdateAbilityCoolDown` / `ExtendAbilityCooldown` / `ReInitEnemySkillCoolDown` | 32 / 4 / 7 | `Special/Ability` | 重置、修改周期或延长指定能力/敌方技能冷却时间 |
| `InterruptEnemyAbility` / `InterruptEnemyCombat` / `InterruptCharacterAbility` / `InterruptCharacterAttack` | 31 / 11 / 8 / 7 | `Common/Special` | 按阵营与类别打断技能或普攻（`InterruptCharacterAttack` 可重置普攻后摇冷却） |
| `ChangeCharBlockMode` / `ModifyAttackMaxTarget` | 30 / 5 | `Special` | 动态切换干员阻挡模式或指定模式下的最大攻击目标数 |
| `ModifyCostIncreaseTime` / `ReturnDeployCost` | 4 / 3 | `Common/Special` | 乘除调整自然回费间隔或返还目标干员部署费用 |

---

## 6. 位移、召唤、弹道发射与表现节点

### 6.1 `EmitProjectile`

- **入口**：`0x11B8820`（99 次 / 79 模板）
- **执行流程与来源门控**：
  1. 解析 `source = GetActionTarget(_sourceType)`（为 `null` 返回 `false`），读取黑板覆写键或 `_projectileKey`（为空返回 `false`），解析 `target = GetActionTarget(_targetType)`。
  2. 调用 `_TryGetProjectileTarget`（`0x11B9130`，失败返回 `false`）确定落点/追踪目标，调用 `_GetProjectileStart`（`0x11B8E30`）确定发射起点。
  3. **按 `ActionNode.SourceType` 解析归属能力（严格门控）**：
     - `FROM_BUFF (1)`：要求 `snapshot.buff != null`；`_useSnapshotAbilityWhenFromBuff == true` 时取 `snapshot.ability`，否则取 `snapshot.buff.ability`（为空且未启用前者返回 `false`）；
     - `FROM_ABILITY (2)`：要求 `snapshot.ability` 存活；
     - `FROM_PROJECTILE (4)`：要求 `snapshot.projectile` 及 `projectile.ability` 均存活；
     - 其余 `SourceType` 直接返回 `false`。
  4. 按 `_useSourceAsProjectileSource` 选择 `BattleController.CreateProjectileUseSourceAsProjectileSource` 或 `CreateProjectile` 创建弹道；随后依次调用：
     - `RegisterActions(_ev, _actions, !_overwriteActions, _cacheAtkToActions)`；
     - `RegisterBuffs(_buffDataList, !_overwriteBuffs)`；
     - 若 `_extraBlackboard == true`：`RegisterExtraBlackboard(bb, !_overwriteBlackboard)`；
     - 若 `_dealHitTargetAfterCreate == true && target != null`：立即触发 `DealHitTarget(target, _forceDealHitTarget)`。
  5. 完成后返回 `true`。

### 6.2 `Knockback` 与 `DragTowardSource`

两个物理位移节点底层均调用 `BattleFormula.CalculatePushForce(forceLevel, enemy.massLevel)`，但在方向退化与返回值语义上存在关键区别（完整力档与质量公式见 [位移物理系统](../map/shift-physics.md)）：

- **`Knockback`（`0x11BD660`，11 次 / 11 模板）**：
  1. 解析 `source = GetActionTarget(_source)` 与 `enemy = GetActionTarget(_target) as Enemy`；任一无效返回 `false`。
  2. 计算总力度档位 `forceLevel = bb.GetIntOrDefault(forceKey, 0) + source.baseForceLevel`，计算 `delta = enemy.mapPosition - source.mapPosition`。
  3. **朝向力与 `0.0625` 距离平方阈值退化**（`_useSourceDirection == true`）：
     - 若 `MapUtil.ParseDirection(delta) == source.direction` **且** `delta.sqrMagnitude > 0.0625f`（即距源点超过 `0.25` 格，`TOO_CLOSE_TOLERANCE_SQR`），沿 `source.direction` 对应的正交轴方向施力，力度不变；
     - 否则（偏离朝向扇区或距离 `<= 0.25` 格），**力度档位减去 `_decreaseForceLevelWhenNotInDirection`**，并退化为径向归一化向量 `NormalizeDirectionSafely(delta)`。
  4. 计算 `pushForce = BattleFormula.CalculatePushForce(forceLevel, enemy.massLevel)`：**若 `pushForce <= 0`，直接返回 `false`**；否则施加击退冲量（`isKnockback = true`）并返回 `true`。

- **`DragTowardSource`（`0x11B3500`，6 次 / 6 模板）**：
  1. 解析 `source = GetActionTarget(_source)` 与 `enemy = GetActionTarget(_target) as Enemy`；任一无效返回 `false`。
  2. 计算 `forceLevel = source.baseForceLevel + bb.GetIntOrDefault(forceKey, 0)`，计算指向源点的径向单位向量 `NormalizeDirectionSafely(source.mapPosition - enemy.mapPosition)`。
  3. 计算 `pushForce = BattleFormula.CalculatePushForce(forceLevel, enemy.massLevel)`：仅当 `pushForce > 0` 时调用拉拽施力（`isKnockback = false`）。
  4. **返回值差异**：即使 `pushForce <= 0` 未产生位移，**依然返回 `true`**（与 `Knockback` 不同）。

### 6.3 `SummonEnemiesFollowMyRoute`

- **入口**：`0x11E7CB0`（71 次 / 65 模板）
- **执行流程**：
  1. 解析 `hostEnemy = GetActionTarget(_source) as Enemy`（非 `Enemy` 或为 `null` 返回 `false`）。
  2. 从黑板读取覆写键（敌方 Key、召唤数 `summonCount`、延迟时间、随机偏移范围，各自回退对应序列化字段）并深拷贝黑板。
  3. 判定 `unharmful`（`_useLocalUnharmfulFlag ? _unharmful : hostEnemy.options.unharmful`）与调度器计敌标志 `managedByScheduler`（同时开启 `_managedByScheduler` 与 `_managedBySchedulerIfHarmful` 时，仅对 `!unharmful` 敌方计入调度器）。
  4. **单点快捷路径**（`_onlySummonOneInTheSamePlace == true`）：直接以宿主当前位置启动 1 次 `Scheduler.SpawnSummonedEnemyTrackedInGameMode` 协程并返回 `true`。
  5. **多点与坐标解析路径**（`_onlySummonOneInTheSamePlace == false`）：
     - `_useMapPosition == true`：若 `_useTargetPosition == true` 取 `_targetType` 实体位置（为空返回 `false`）；否则若 `_spawnOnMyRouteWithDistance == true` 且黑板存在距离键，调用 `DirectionCursor.PredictFuturePositionAlongPath` 预测路线前方落点与路径点索引；否则取 `hostEnemy.mapPosition`。
     - `_useMapPosition == false`：取 `FindNearestPassableTile`（`_spawnOnHostRootTile == true` 时直接取宿主落脚格）并转为局部坐标。
     - 叠加 `_useOffsetInBB` / `_offset`（`_useOffsetForEach == true` 时按中心对称步进展开），循环 `summonCount` 次（可选 `_useRandomDelay` 随机延迟）依次启动生成协程，返回 `true`。

### 6.4 其余高频位移、召唤、生命周期与表现/面板写回节点速查

| 节点类名（`Nodes.*`） | 出现次数 | 分类 | 核心配置字段与用途 |
|---|---:|---|---|
| `ChangeMotionMode` | 104 | `Special/Position` | `_target`, `_resetToDefault`, `_motionMode`：切换单位地面/飞行移动模式 |
| `Withdraw` | 93 | `Common` | `_withdrawSource`, `_switchToDeadState`, `_force`, `_needLog`：强制撤退指定单位 |
| `MoveNextLevelBranch` | 60 | `Special/Position` | `_isLoop`, `_branchId`, `_maxValidEnemyCount`：切换敌人关卡路线分支 |
| `ModifyLifePoint` | 52 | `Common` | `_sourceType`, `_isSub`, `_blackboardKey`, `_isReachExit`：增减我方目标生命值（蓝门血量） |
| `SummonEnemyWithRuntimeRoute` / `SummonEnemiesWithRuntimeNearestEndPointRoute` | 42 / 19 | `Summon` | 按运行时起终点坐标或最近终点动态寻路召唤敌方单位 |
| `BlinkNode` / `TryBlink` | 21 / 3 | `Position/Football` | `_toNextCheckpoint`, `_toMapPosition`, `_branchId`, `_distanceCustomKey`：敌人沿路径点、距离或坐标闪现位移 |
| `KnockBackWithDirection` / `KnockBackWithCharacterDirection` | 9 / 5 | `Physics` | 按固定/黑板方向或干员朝向施加击退 |
| `CreateEffect` / `PlayAudio` | 1,174 / 551 | `Common/Audio` | `_effectKey`, `_audioSignal`：挂载战斗视觉特效与播放音频信号 |
| `LogExtraBattleInfo` | 282 | `BattleLog` | `_logType`, `_key`, `_additionValueKey`：向战斗统计与任务系统上报自定义日志 |
| `AttributeModifierWithBB` / `ModifyAttributeRawDataByEntity` | 207 / 5 | `Converter` | `_attributeType`, `_valueKey`, `_formulaType`：直接将黑板值或参照实体属性写入目标属性槽 |
| `ChangeAnimatorMeshRenderer` / `ModifyAnimatorHookerReplacePair` | 93 / 84 | `Special/Graphic` | 开关模型网格渲染器或替换 Spine/Animator 动作映射表 |

---

## 7. 常见名称与实际节点名映射

部分常见游戏机制的节点类名与玩家习惯叫法存在明显差异，或保留了早期拼写变体，检索 BSON 模板与反编译符号时可按以下对照查找：

| 常见机制 / 查询关键词 | 实际节点类名（`Nodes.*`） | 关键辨析 |
|---|---|---|
| **弱点伤害**（`ba.weaknessatk`） | `WeakDamage` | 比较物/法预期伤害并自动切型，**并非脆弱** |
| **脆弱 / 庇护**（`ba.fragile` / `ba.protect`） | `DamageScale` | `_isOneMinus = false` 为脆弱/增伤，`true` 为庇护/减伤 |
| **固定数值减伤**（`ba.dmgresistance`） | `DamageFixedValueResistance` | 带 0 下限截断；`DamageValueModify` 则不做 0 截断 |
| **护盾 / 次数盾 / 元素护盾** | `BlockDamage` / `BlockElementDamage` | 前者完全吸收时 `Cancel` 修饰器；后者仅压低数值至 `0` |
| **伤害分摊** | `DamageSplit` / `DamageSplitToBuffKeySources` / `SplitDamageToNearbyOperators` | `DamageSplit` 只对分摊对象补无来源真伤，不改原修饰器 |
| **弹药上限 / 装填 / 消耗 / 丢弃** | `AmmoSkillCountModifier` | 专用于 `CastSkillWithLimitTimes` 弹药类技能 |
| **闪现 / 瞬移** | `BlinkNode` / `TryBlink` / `Transport` | 常规敌人闪现由 `BlinkNode` 实现 |
| **免死 / 锁血触发拦截** | `ConsumeTrySetHpZeroModifier` | 挂载于 `ON_BEFORE_TRY_SET_HP_ZERO` 拦截血量归零 |
| **生命比例同步 / 交换 / 复制** | `EqualizeTargetHpRatio` / `ExchangeHpRatio` / `CopyHealth` | `EqualizeTargetHpRatio` 用于均摊/对齐血线比例 |
| **攻击力转每秒回血** | `AtkToHpRecovery` | 分类位于 `Converter` 而非 `Heal` |
| **保留历史拼写的类名与字段** | `FilterDamageModifer` / `FilterElementDamageModifer` / `CheckContainsDerviedBuff` | `Modifer` 缺 `i`、`Dervied` 字母倒置；另有 `_isMinis`、`_checkHasScource`、`_useCentainSide`、`_checkCanUseAblityFlag` 等字段 |

---

## 8. 参考源码索引

索引基线为 Client `2.8.01` `GameAssembly.dll`（`dump.cs`）。

| 类别 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 调度与解析底座 | `ActionNode::get_executeCondition` (`0x1095430`)<br>`ActionUtil::RunActions` (`0x1299800`)<br>`ActionUtil::CheckExecute` (`0x1298D70`)<br>`Nodes::GetActionTarget` (`0x109D720`)<br>`Nodes::TryResolveActionBlackboard` (`0x109DAE0`)<br>`Nodes::TryResolveActionBlackboardKey` (`0x109D9C0`) | 默认 `PREVIOUS_SUCCEED` 执行条件<br>节点数组严格短路调度循环<br>三态 `ExecuteCondition` 校验<br>12 项 `ActionTargetType` 路由<br>当前黑板与弹道共享黑板路由<br>常量键与实例 UID 动态键解析 |
| §2 流程控制与黑板 | `Nodes.IfElse::Execute` (`0x1219220`)<br>`Nodes.IfConditions::Execute` (`0x1218CE0`)<br>`Nodes.IfNot::Execute` (`0x1219980`)<br>`Nodes.IfNot::get_executeCondition` (`0x1219AD0`)<br>`Nodes.AlwaysNext::Execute` (`0x12076C0`)<br>`Nodes.AlwaysNext::get_executeCondition` (`0x1207810`)<br>`Nodes.FilterByBlackboardValue::Execute` (`0x11FC630`)<br>`Nodes.CalculateBlackboardValueViaParams::Execute` (`0x10EA0D0`)<br>`Nodes.AssignValueToBB::Execute` (`0x10E9360`)<br>`Nodes.FilterDamageModifer::Execute` (`0x1217210`)<br>`Nodes.CheckContainsBuff::Execute` (`0x120AD10`)<br>`Nodes.CheckContainsBuff::_CheckContainsBuffInternal` (`0x120AFC0`) | 条件分支并透传命中分支返回值<br>多条件短路与/或分支<br>反转前置失败结果<br>返回 `PREVIOUS_FAILED (2)`<br>无条件续接后续节点链<br>返回 `ALWAYS (0)`<br>动态键与跨 Buff 黑板定点比较<br>能力黑板路由、除数门控与银行家舍入<br>黑板/弹道共享黑板赋值与复制<br>伤害修饰器 8 维串联过滤<br>黑板单键与多键非短路与/或校验<br>Buff 存在性与来源/宿主内部比对 |
| §3 伤害、防护与治疗 | `Nodes.DamageScale::Execute` (`0x11735C0`)<br>`Nodes.EpDamageScale::Execute` (`0x1176730`)<br>`Nodes.DamageFixedValueResistance::Execute` (`0x1172430`)<br>`Nodes.BlockDamage::Execute` (`0x116DBA0`)<br>`Nodes.BlockDamage::_AssignDynamicVar` (`0x116E4F0`)<br>`Nodes.BlockElementDamage::Execute` (`0x116E880`)<br>`Nodes.Evade::Execute` (`0x11122B0`)<br>`Nodes.Evade::_VerifyModifier` (`0x11126A0`)<br>`Nodes.WeakDamage::Execute` (`0x117E480`)<br>`Nodes.WeakDamage::TryGetWeakDamage` (`0x117E5C0`)<br>`Nodes.AdvancedApplyDamage::Execute` (`0x1152240`)<br>`Nodes.ApplyDamage::Execute` (`0x11545F0`)<br>`Nodes.AOEDamage::Execute` (`0x1168380`)<br>`Nodes.ApplyElementDamage::Execute` (`0x116B6E0`)<br>`Nodes.AdvancedApplyHeal::Execute` (`0x1197880`)<br>`Nodes.HealViaMaxHpRatio::Execute` (`0x11A1220`)<br>`Nodes.DamageSplit::Execute` (`0x1174BB0`)<br>`Nodes.InstantKill::Execute` (`0x11786E0`) | 庇护/脆弱缩放、叠层与差值累加写回<br>元素损伤缩放（`oneMinus` 不乘叠层）<br>固定值减伤下限截断至 0<br>护盾抵挡、破盾溢出与 `Cancel` 联动<br>数值盾剩余量扣减回写<br>元素盾压低数值至 0（不调 `Cancel`）<br>闪避独立掷骰与 `MISS` 取消<br>闪避伤害类型与施放方式校验<br>物/法预期比较改写 `atkInfo.damageType`<br>估算物理与法术预期伤害<br>4 路攻击力来源路由与伤害回写黑板<br>基于主目标动态区分溅射的伤害施加<br>范围选敌、特效解析与批量伤害/Buff<br>固定/倍率元素损伤与同阵营防误伤门控<br>低血量倍率替换与目标回退边界<br>最大生命比例治疗（`_getMaxHpFromTarget` 反向语义）<br>向分摊对象施加无来源真实分摊伤<br>集结点撤退特判与 3 路即死终结 |
| §4 Buff 生命周期 | `Nodes.CreateBuff::Execute` (`0x10FDEB0`)<br>`Nodes.CreateBuffInRange::Execute` (`0x10F4DF0`)<br>`Nodes.CreateBuffInRange::_DoAddBuffToTargets` (`0x10F62D0`)<br>`Nodes.CreateBuffStacked::Execute` (`0x10F7A70`)<br>`Nodes.FinishBuffsById::Execute` (`0x10FF690`)<br>`Nodes.AssignBuffBlackboard::Execute` (`0x10DE920`)<br>`Nodes.AssignBuffBlackboard::_AssignBuffBlackboard` (`0x10DF070`) | 创建 Buff、弹道特效替换、派生绑定且恒返回 `true`<br>4 类空间选区与随机单体空列表返回 `false`<br>范围内目标批量挂 Buff<br>仅 `STACK` 或 `disableOverride` 执行循环叠层<br>空目标返回 `true`、宿主重定向与按来源清除<br>跨 Buff/主 Buff/含禁用态批量黑板同步<br>支持 `OVERRIDE/MIN/MAX` 写入模式 |
| §5 技力与技能控制 | `Nodes.ModifySp::Execute` (`0x1118340`)<br>`Nodes.ModifyCost::Execute` (`0x11173F0`)<br>`Nodes.TriggerAbility::Execute` (`0x1231EF0`)<br>`Nodes.AmmoSkillCountModifier::Execute` (`0x11DC390`) | `SpType` 过滤、4 路算量与 `_isMinis` 符号翻转<br>修改部署费用、非常规回费记账且恒返回 `true`<br>宿主能力重定向、施放中保护与结果透传<br>`CastSkillWithLimitTimes` 弹药上限/回弹/消耗/清弹 |
| §6 位移、召唤与弹道 | `Nodes.EmitProjectile::Execute` (`0x11B8820`)<br>`Nodes.EmitProjectile::_GetProjectileStart` (`0x11B8E30`)<br>`Nodes.EmitProjectile::_TryGetProjectileTarget` (`0x11B9130`)<br>`Nodes.Knockback::Execute` (`0x11BD660`)<br>`Nodes.DragTowardSource::Execute` (`0x11B3500`)<br>`Nodes.SummonEnemiesFollowMyRoute::Execute` (`0x11E7CB0`) | 按 `SourceType` 绑定归属能力并注册动作/Buff/黑板<br>弹道发射起点解析<br>弹道追踪目标或落点解析<br>朝向力、`0.0625` 距离平方退化与零力返回 `false`<br>向源点拉拽（零力跳过施力但仍返回 `true`）<br>路径预测/最近可行走格选点与协程批量召敌 |
| 高频扩展节点 | `Nodes.SwitchMode::Execute` (`0x111A940`)<br>`Nodes.TriggerEnemySkill::Execute` (`0x1295780`)<br>`Nodes.FinishBuff::Execute` (`0x10FECC0`)<br>`Nodes.FinishDerivedBuff::Execute` (`0x10FFC20`)<br>`Nodes.TriggerBuffsByKeys::Execute` (`0x1103EF0`)<br>`Nodes.CreateBuffUseAbilitySelector::Execute` (`0x10FBF00`)<br>`Nodes.CreateBuffById::Execute` (`0x10F4A70`)<br>`Nodes.FixedValueDamage::Execute` (`0x115FCC0`)<br>`Nodes.DamageViaMaxHpRatio::Execute` (`0x115DBE0`)<br>`Nodes.AtkScaleUp::Execute` (`0x1155190`)<br>`Nodes.BlinkNode::Execute` (`0x126C120`)<br>`Nodes.Withdraw::Execute` (`0x111BA60`)<br>`Nodes.AttributeModifierWithBB::Execute` (`0x1155850`) | 模式切换<br>触发敌方技能<br>结束当前 Buff<br>结束派生子 Buff<br>按键触发 Buff<br>复用能力选择器挂 Buff<br>按 `BuffDB` 键创建 Buff<br>固定值伤害<br>最大生命比例伤害<br>修改攻击倍率<br>路径/坐标闪现位移<br>撤退单位<br>黑板值写入属性槽 |
