# Buff 生命周期、覆盖仲裁与 ActionNode

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [异常状态与抵抗免疫](./abnormal-states.md) · [Action.Nodes 动作节点](./action-nodes.md) · [常见 Buff 与内部键名对照表](./buff-keys-reference.md)

《明日方舟》战斗逻辑中的状态效果与可编程行为由 Buff 实例与容器层（`Torappu.Battle.Buff`、`Buff.BuffContainer`、`Buff.OverrideGroup`、`BuffDB`）、双层事件总线与上下文栈（`Torappu.EventPool<TEnum>`、`BattleEvent`、`Entity.Event`、`Buff.Event`、`Context`）以及数据驱动动作节点引擎（`Torappu.Battle.Action.ActionNode`、`ActionUtil`、`Nodes.*`、`Torappu.Blackboard`）三大子系统协同驱动。

![Buff 容器、覆盖仲裁与 ActionNode 事件执行架构](../diagrams/core-04-buff-architecture.svg)

---

## 1. 宏观架构与生命周期

### 1.1 三索引容器与对象池延迟回收

每个战斗实体通过 `Entity.<buffContainer>k__BackingField`（偏移 `0x168`）持有自身的 `Buff.BuffContainer`，战场全局 Buff 由 `BattleController.m_globalBuffs` 管理。`Buff.BuffContainer` 内部维护三套索引结构：

1. **`m_buffs`（`0x18`，`Buff.SortedDoubleBufferedBuffList`）**：继承自 `DoubleBufferedList<ObjectPtr<Buff>>`，按 `Buff.CompareTo` 排序的双缓冲列表，保证事件遍历过程中的增删安全；
2. **`m_buffOverrideMap`（`0x20`，`Dictionary<string, Buff.OverrideGroup>`）**：以 `overrideKey` 索引覆盖仲裁组；
3. **`m_buffUidMap`（`0x28`，`Dictionary<uint, Buff>`）**：以递增的 `instanceUid` 提供 $O(1)$ 查找与移除。

Buff 实例由对象池 `m_buffPool` 统一分配与回收。销毁或结束的 Buff 不在当帧直接破坏遍历序列，而是通过 `BattleController.RecycleBuffNextFrame` 登记并在后续回收流程（`_UpdateDelayToRecycleBuffContainer` / `_RecycleBuffContainerImmediatelly`）中完成延迟归还对象池。

### 1.2 创建准入与启动序列

`BuffContainer.NewBuff` 按以下 10 步顺序执行准入检查、实例初始化、启动与覆盖仲裁：

1. **清理已结束实例**：调用 `_CheckFinishedBuffs()` 清理已标记结束的旧 Buff。
2. **异常反制准入拦截**：调用 `_CheckThroughBuffAbnormalAnti(buffData)` 检查新 Buff 的 `abnormalFlags` 是否命中宿主当前的 `AbnormalAnti`（详见[异常状态与抵抗免疫](./abnormal-states.md)）。
3. **浮空准入检查**：当 Buff 含 `AbnormalFlag.LEVITATE (25)` 时，仅限 `Enemy` 宿主，且需满足 `ground || isGroundBound`；若宿主已处于浮空态，则新 Buff 必须同时携带 `AbnormalFlag.FORCE_LEVITATE (36)`。
4. **缚地准入检查**：当 Buff 含 `AbnormalFlag.GROUND_BOUND (45)` 时，仅限 `Enemy` 宿主，需满足 `air || isLevitate`，且当前不可已处于 `isGroundBound`。
5. **来源—宿主交叉抵挡检查**：若 `source` 含 `AbnormalFlag.BUFF_ADD_CAN_BE_CANCELED_IF_DEFENSE (37)` 且 `owner` 含 `AbnormalFlag.DEFENSE_BUFF_ADD_IF_CANCELABLE_BUFF (38)`，直接拒绝创建并返回 `null`。
6. **对象池分配与重置**：从 `m_buffPool.Allocate()` 获取实例并调用 `Buff.Reset(...)`（三层黑板合并、属性修饰与动作加载、时长计算）；若配置了 `overrideEffectKey`，覆写特效键。
7. **状态免疫拦截**：调用 `_CheckThroughBuffStatusResistableAnti`——若 `buff.isStatusResistable && owner.attributes.GetAbnormalFlag(ANTI_STATUS_RESISTABLE = 30)`，立即 `Recycle` 归还对象池并返回 `null`。
8. **入表与启动**：写入 `m_buffs` 与 `m_buffUidMap`。若 `owner.inited`（`BObject +0x24`）为真，立即触发 `Buff.OnStart()`：先执行 `ON_BUFF_START (0)` 动作，再置 `m_started = true`，随后依次通知 `owner.OnOtherBuffStart`（可抵抗 Buff 走 `OnOtherResistableBuffStart`，逐 Buff 交错派发并受 `m_isFinished` 断路约束，见 §3.3）与 `owner.OnBuffStart`。
9. **实时反制驱散**：调用 `_FilterBuffAbnormalAnti(buff.abnormalAntiMask)`，对宿主身上所有被新 Buff 反制的旧 Buff 调用 `MarkFinish(true)` 实时清除。
10. **启用与覆盖入组**：若 `overrideKey` 为空，直接 `set_isEnabled(true)` 并返回；否则调用 `EnsureOverrideGroup` 获取或创建覆盖组，若尚未在组内，执行 `OverrideGroup._DoAddInternal(buff)`（返回 `false` 时立即 `_FinishAndRemoveBuff` 销毁新壳 Buff 并返回 `null`），最后调用 `OverrideGroup._DoUpdateInternal()` 刷新组内激活状态。

派生 Buff 可通过 `Buff.AddDerivedBuffSafe(parentBuff, derivedBuff, finishDerivedBuffIfParentFinish)`（`0x6BFD10`）建立父子关联并写入 `m_derivedBuffs`（`0x270`）。其中 `finishDerivedBuffIfParentFinish` 参数并不持久化，仅用于“调用瞬间父 Buff 已处于 `isFinished`”的竞态处理（为 `true` 则立即 `MarkFinish(true)` 子 Buff，为 `false` 则放弃挂载）；凡在父 Buff 存活期成功入表的派生子 Buff，父 Buff 结束时必然无条件级联清理。

### 1.3 帧推进、三段式时间缩放与启用态仲裁

每逻辑帧由 `BuffContainer.Tick` 驱动全部存活 Buff 执行 `Buff.OnTick(deltaTime)` 与 `Buff.OnLateTick()`：

1. **三段式 `deltaTime` 缩放（`Buff._PreprocessDeltaTime`）**：顺序执行以下三段缩放，彼此累乘或相除：
   ```csharp
   // 1) 状态抵抗加速流逝（m_isStatusResistable == true）：通用抵抗与逐异常抗性乘算，下限 0.001f
   if (m_isStatusResistable) {
       FP factor = TSMath.Max(FP(0.001f), owner.oneMinusStatusResistance * (FP.One - _GetAbnormalResistanceForThisBuff()));
       if (MathUtil.Equals(factor, FP.Zero)) factor = MathUtil.FP_LARGE_EPS;
       dt = dt / factor;   // 例如 50% 抵抗 → factor = 0.5 → dt 翻倍 → 持续时间减半
   }
   // 2) 元素爆发 Buff 恢复加速（m_isEpBreakBuff == true）
   if (m_isEpBreakBuff) dt = dt * owner.epBreakRecoverSpeed;
   // 3) 宿主时间减速（m_canSlowDown == true）
   if (m_canSlowDown)   dt = dt * owner.slowDown;
   ```
2. **启用态动态刷新（`Buff._UpdateIsEnabledIfNotFinished`）**：
   - 启用基准值为 `m_isManuallyEnabled`（`0x200`）；
   - 若以下 **5 项** 任一命中，则强制将实际启用态置为 `false`：
     - `m_isSilenceable && isSilenced`
     - `m_isStunnable && isStunned`
     - `m_isFreezable && isFrozen`
     - `m_isLevitatable && isActuallyLevitate`
     - `m_isGroundBoundable && isActuallyGroundBound`
     - 注：`m_isDamageMissable`（`0x1F1`）不参与此禁用判定。
   - 启用态发生翻转时原子同步属性与事件：
     - `false → true`：调用 `OnEnable`，向宿主 `Attributes` 注册属性与异常抗性修饰（`AddModifier` + `AddAbnormalResistanceModifier`），并派发 `ON_BUFF_ENABLE (24)`（延迟至 `OnLateTick` 处理 `m_isLateEnabled` 时对应 `ON_BUFF_LATE_ENABLE (32)`）；
     - `true → false`：调用 `OnDisable`，移除属性与异常抗性修饰（`RemoveModifier` + `RemoveAbnormalResistanceModifier`），并派发 `ON_BUFF_DISABLE (25)`。
3. **周期触发与生命扣减**：
   - 仅当 `isEnabled && m_triggerCnt != 0` 时推进 `m_triggerTimer`（`PrecisePeriodicTimer`）触发 `OnTrigger`（派发 `ON_BUFF_TRIGGER (2)`）；
   - 若 `m_remainingTime >= 0`（永久 Buff 常量 `INFINITY_TIME` 为 `-1`），执行 `m_remainingTime -= dt`；当 `m_remainingTime <= 0` 时调用 `DecStackCntOrMarkFinish(updateOverrideMap: true, isTimeUp: true, decCnt: 1)`；
   - 最后累加 `m_existingTime += dt`。
4. **外部直接时长改写（`SubtractRemainingTime` 与 `ForceSetLifeTimeAndRemainingTime_Unsafe`）**：
   - **`Buff.SubtractRemainingTime(FP deltaSeconds)`（`0x6C9010`）**：当 `deltaSeconds > 0` 时，**仅对 `m_data.lifeTimeType == LifeType.LIMITED (1)` 生效**（`IMMEDIATELY (0)`、`INFINITY (2)` 与 `CUSTOM (3)` 均被忽略）；直接计算 `m_remainingTime = Max(0, m_remainingTime - deltaSeconds)`，**完全绕过 `_PreprocessDeltaTime` 的三段缩放**（不受状态抵抗、元素爆发恢复倍率与时间减速影响，也不累加 `m_existingTime`）。若结果 `<= 0`，调用 `DecStackCntOrMarkFinish(updateOverrideMap: true, isTimeUp: true, decCnt: 1)`——对可叠层 Buff 一次性扣除超过当前层剩余时间的时长时，**溢出部分被 `0` 截断吞掉，不会结转扣减下一层**；同时因 `isTimeUp == true`，若配置了 `clearAllStackCntWhenTimeUp == true`，会一次清空全部层数。
   - **`Buff.ForceSetLifeTimeAndRemainingTime_Unsafe(FP newLifeTime)`（`0x6C12D0`）**：同样仅允许 `LifeType.LIMITED (1)`（否则报错返回），将 `m_lifeTime` 与 `m_remainingTime` 直接覆写为 `newLifeTime`（不重算重量 `> 3` 减半；即使 `newLifeTime <= 0` 也不当场调用 `DecStackCntOrMarkFinish`，延后至下一帧 `OnTick` 结算）。

### 1.4 结束清理、逆序结算与批量清场

Buff 的结束分为**当帧同步标记（`MarkFinish`）**与**延迟逆序结算（`_CheckFinishedBuffs` → `OnFinish`）**两个阶段，批量清场另有双趟处理路径：

1. **同步标记阶段（`Buff.MarkFinish(bool updateOverrideMap)`，`0x6C18F0`）**：
   若 `m_isFinished`（`0x1FA`）已为 `true` 则直接返回；否则在延迟 `OnFinish` 之前当场同步执行 5 步：
   1. **`ON_BUFF_BEFORE_FINISH (111)` 钩子**：若 `!m_isBuffBeforeFinishInvoking (0x1FC) && owner != null && _IsActionValid(111)`，置 `m_isBuffBeforeFinishInvoking = true` 并以 `setMeAsTarget = true` 执行 `ON_BUFF_BEFORE_FINISH (111)`。此窗口内 `m_isFinished` 仍为 `false`、`isEnabled` 仍为 `true`（自身属性、异常与抗性修饰均未撤销）；若动作内重入调用同一 Buff 的 `MarkFinish`，仅跳过重复执行 `111`，内层会直接完成后续禁用与标记。
   2. **当场禁用并卸载修饰**：在置 `m_isFinished = true` 之前内联执行 `set_isEnabled(false)`（将 `m_isManuallyEnabled` 置 `false` 并调 `_UpdateIsEnabledIfNotFinished()`），**当场触发 `OnDisable`**，同步向宿主移除属性与异常抗性修饰（`RemoveModifier` / `RemoveAbnormalResistanceModifier`）并派发 `ON_BUFF_DISABLE (25)`。
   3. **置位结束标记**：将 `m_isFinished`（`0x1FA`）置 `true`，并在 `finally` 中复位 `m_isBuffBeforeFinishInvoking = false`。
   4. **级联清理派生 Buff**：调用 `ClearDerivedBuffsIfNot(updateOverrideMap)`，将 `updateOverrideMap` 透传给全部派生子 Buff。
   5. **立即唤醒同组次优 Buff**：当 `updateOverrideMap == true` 时查询 `m_container.TryGetOverrideGroup(this, out group)` 并当场调用 `group.UpdateMe()`，使同 `DEFAULT` 覆盖组内的次高优先级旧 Buff 在当前调用栈即刻恢复启用。
2. **逆序延迟结算（`BuffContainer._CheckFinishedBuffs`，`0x6F1610`）**：
   - 与全部事件转发器使用正向迭代不同，`_CheckFinishedBuffs()` 显式调用 **`m_buffs.GetInversedEnumerator()` 按逆序遍历**容器：对每个有效且 `buff.isFinished == true` 的实例调用 `_FinishAndRemoveBuff(buff)`（`0x6F2940`，先从 `m_buffs` 与 `m_buffUidMap` 移除，再经 `_FinishBuff` `0x6F2A30` 执行 `OnFinish`，仅当 `OnFinish` 首次返回 `true` 时登记对象池回收），随后若 `overrideKey` 非空再从 `m_buffOverrideMap` 对应 `OverrideGroup` 移除。因此同帧/同事件内批量到期或被 `MarkFinish` 的多个 Buff，其 `ON_BUFF_FINISH (1)` 严格按 `m_buffs` **逆序**（后施加或低优先级优先）触发。
   - 遍历遇到的失效 `ObjectPtr` 仅标记 `hasInvalid = true`，仅当循环结束且 `!m_buffs.isInLoop`（无外层嵌套迭代）时才执行 `ClearInvalidElementsIfNotLoop` 压缩移除空槽。
3. **幂等终结兜底（`Buff.OnFinish(immediatelyFinishEffect)`，`0x6C4A00`）**：
   通过 `m_isActuallyFinished`（`0x1FB`）保证幂等（此时自身修饰已于 `MarkFinish` 卸载、派生子 Buff 已标记结束且同组次优 Buff 已激活），依次执行：`ClearDerivedBuffsIfNot(true)` → 执行 `ON_BUFF_FINISH (1)` 动作节点 → `attributes.RemoveModifier(this)` → 若 `m_abnormalResistanceMask != 0` 移除异常抗性修饰 → 通知 `owner.OnBuffFinish(this, ...)`。
4. **批量清场与双趟强杀（`BuffContainer.ClearWithWhiteList` `0x6D5E30` / `Clear` `0x6D6A50`）**：
   - **`m_isDurableBuff`（`0x1F0`）白名单语义**：仅在 `ClearWithWhiteList(inPutWhiteList, alsoRemoveDurableBuff: false)` 的 Pass 0 生效——遍历 `m_buffs`，将所有 `m_isDurableBuff == true` 的 Buff 的 **`key`** 自动追加到 `whiteList`（按 `key` 豁免而非按实例）；`Clear()` 完全不豁免 `m_isDurableBuff`。
   - **Pass 1 与 Pass 2 防复活强杀**：Pass 1 对全部待清理 Buff 调用 `_FinishBuff(buff, updateOverrideMap: false, delayToRecycle: true)` 触发 `ON_BUFF_FINISH (1)`；随后 Pass 2 再次扫描 `m_buffs`，捕获所有在 Pass 1 回调中新派生且 `m_isActuallyFinished == false` 的 Buff（`ClearWithWhiteList` 中若新 Buff 的 `key` 命中 `whiteList` 会被补录存活，否则纳入清理）。对这些新生 Buff **直接跳过 `OnFinish`（不发 `ON_BUFF_FINISH`）**，仅调用 `owner.attributes.RemoveModifier(buff)` 后**立即 `pool.Recycle(buff)`**，且**未调用 `attributes.RemoveAbnormalResistanceModifier(buff)`**（若新生 Buff 带有异常抗性修饰，其引用会残留在宿主抗性列表中）。
   - **列表清理跳过下标 `0` 边界**：`ClearWithWhiteList` Pass 3 内联的 `DoubleBufferedBuffList` 列表清理循环条件为 `for (int i = Count - 1; i > 0; i--)`（`i > 0` 而非 `i >= 0`），**跳过 `m_internalList[0]`**；即使首号元素不在白名单且已被结束或回收，仍留在 `m_buffs[0]` 直至后续 `_CheckFinishedBuffs` 清理，期间可能被不校验 `isFinished` 的查询接口命中。

---

## 2. 覆盖仲裁规则（OverrideGroup）与叠层计算

### 2.1 五种 OverrideType 对比

当 `BuffData.GetOverrideKey()` 返回非空字符串时，新 Buff 进入以 `overrideKey` 为键的 `Buff.OverrideGroup` 接受仲裁（`OverrideGroup._DoAddInternal` 与 `_DoUpdateInternal`）：

| `OverrideType` | 组非空时对新 Buff 的处理 | `_DoAddInternal` 返回值 | 组内旧 Buff 状态 |
|---|---|---|---|
| `DEFAULT (0)` | 直接加入 `PriorityQueue<Buff>` | `true`（保留新实例） | `_DoUpdateInternal` 仅激活队首首个未结束 Buff，其余低优先级 Buff **`set_isEnabled(false)`（禁用而非销毁）** |
| `STACK (1)` | 若 `m_maxStackCnt < 0 \|\| head.stackCnt + 1 <= m_maxStackCnt`：将组 `m_maxValidStackCnt` 写给 `head` 并调 `head._AddStack(newBuff)`（`++stackCnt`，`rem = Max(oldRem, newRem)`，重算属性）；若已满层且 `refreshRemainingTimeWhenStackMax == true` 则调 `_FillRemainingTimeWhenStackMax` | `false`（销毁新壳实例） | 原队首保留，层数与剩余时间更新 |
| `UNIQUE (2)` | 拒绝入组 | `false`（直接销毁新壳） | 原队首保持不变 |
| `EXTEND (3)` | 调 `head._FillRemainingTime(newBuff)`（**刷新/重置**剩余时间）；若 `takeSnapshotWhenExtend == true`（`BuffData +0x79`），同步调用 `head.TakeSnapshotToBuffAttribute()` 并把 `newBuff.blackboard` 合并覆盖进 `head.blackboard` | `false`（销毁新壳实例） | 原队首保留，时间刷新且可选更新快照与黑板 |
| `EXTEND_TIME (4)` | 调 `head._ExtendRemainingTime(newBuff)`（**累加延长**剩余时间），**不刷新属性快照，也不覆盖黑板** | `false`（销毁新壳实例） | 原队首保留，仅累加剩余时间 |

### 2.2 叠层重算、优先级排序与覆盖键拼接

1. **叠层属性重算（`_AddStack` → `_DoUpdateStack`）**：
   - 当 `m_maxValidStackCnt < 0 || m_stackCnt <= m_maxValidStackCnt` 时，重新调用 `_LoadAttributesModifier(m_data.attributes, m_stackCnt)` 并通过 `owner.attributes.MarkAttributesDirty(attributeMask)` 标脏属性（见[属性系统](../combat/attributes.md)）；
   - 若 `m_abnormalResistanceMask != 0 && isEnabled`，同步调用 `MarkAbnormalResistanceDirty`。
2. **组内排序与优先级自动计算（`Buff.CompareTo` & `_CalculatePriority`）**：
   - `Buff.CompareTo` 第一主键为 **`priority` 降序**（`-Int32.CompareTo`），同优先级时次键为 **`instanceUid` 升序**（先施加者优先）；
   - `_CalculatePriority`：若 `isAutoPriority == false` 直接返回 `data.priority`；若为自动优先级且 `priorityBBKeys` 非空，则累加各黑板键的 `Abs(value)`；否则累加 38 槽属性修饰值后缩放并 `RoundToInt`。
3. **独立来源覆盖键 `^N` 后缀格式（`Buff.Reset` + `GetOverrideKeyCandidate` + `EnsureOverrideIndependentKey`）**：
   - 当 `BuffData.independentCharacterSource == false`：直接取 `BuffData.GetOverrideKey()`；
   - 当 `BuffData.independentCharacterSource == true`：先拼出 `indKey = "{GetOverrideKey()}^"`（`StringLiteral_19172 = "^"`）：
     - 若来源为干员 `Character`：设置 `overrideKey = "{GetOverrideKey()}^{source.cardUid}"`，并调用 `EnsureOverrideIndependentKey(indKey, overrideKey)` 将容器中已有的裸键 `"{overrideKey}^"` 迁移至带 `cardUid` 的新键；
     - 若来源非 `Character`（如 `null`、敌人或环境）：调用 `GetOverrideKeyCandidate(indKey)` 线性扫描 `m_buffOverrideMap.Keys`，返回**首个以 `"{overrideKey}^"` 开头的既有键**，未命中则回退为 `"{overrideKey}^"`。

### 2.3 覆盖与叠层算例

1. **`STACK (1)` 叠层算例**：设某可叠层 Buff 配置 `OverrideType = STACK`、`maxStackCnt = 5`、`maxValidStackCnt = 3`、`lifeTime = 8.0s`、每层提供攻击力加算 `+20`。
   - $t = 0\text{s}$ 首次施加：`stackCnt = 1`，`validStackCnt = Min(1, 3) = 1`，攻击力 `+20`，`remainingTime = 8.0s`。
   - $t = 5.0\text{s}$ 再次施加相同 Buff（新实例 `lifeTime = 8.0s`）：旧实例已余 `3.0s`，触发 `_AddStack` 后 `stackCnt = 2`，`remainingTime = Max(3.0, 8.0) = 8.0s`，`validStackCnt = 2`，重算属性为 `+40`；新实例销毁。
   - 叠至第 `4` 层时：`stackCnt = 4`（未超 `maxStackCnt = 5`），但 `m_stackCnt > m_maxValidStackCnt (3)`，不再触发 `_DoUpdateStack` 递增属性（有效收益封顶在 `3` 层 `+60`）。
2. **`EXTEND (3)` 与 `EXTEND_TIME (4)` 算例**：设旧实例当前 `remainingTime = 3.0s`，新施加实例 `lifeTime = 5.0s`。
   - 若为 `EXTEND`：`_FillRemainingTime` 将剩余时间刷新为 `Max(5.0, 3.0) = 5.0s`（若新 Buff 为无限期 `< 0`，直接覆写为无限期），且当 `takeSnapshotWhenExtend == true` 时刷新属性快照并合并黑板。
   - 若为 `EXTEND_TIME`：`_ExtendRemainingTime` 将 `remainingTime` 与 `lifeTime` 双向累加 `+5.0s`（剩余变为 `8.0s`），保留原有属性快照与黑板；若新实例时长 `< 0` 则跳过累加，不归零也不覆盖。

---

## 3. 事件总线（EventPool）与事件分发

### 3.1 EventPool 发布-订阅与线程/重入安全集合

战斗系统与实体生命周期分别使用 `EventPool<BattleEvent>`（`BattleController.get_eventPool` / `BattleEventCenter`，共 `0..64` 计 `65` 个值）与 `EventPool<Entity.Event>`（`Entity.get_eventPool` / `Entity.EmitEvent`，共 `0..49` 计 `50` 个值），供系统组件、UI 与协程订阅：

- **`EventPoolBase.AddOrRemoveSafeCallbackSet.Emit`**：
  1. 执行 `m_iterCounter++` 后直接遍历 `HashSet<EventCallbackDelegate> m_internalSet`（迭代顺序依赖 .NET `HashSet` 内部槽位顺序，移除后再插入可能复用旧槽位）；
  2. 单个回调抛出的异常会被 `catch (Exception)` 捕获并写入 `DLog.LogError`，不会中断后续监听者；
  3. 遍历期间产生的订阅/退订操作暂存于 `m_pendingAddOrRemove`；仅当最外层 `m_iterCounter` 从 `1` 降回 `0` 时，按 FIFO 顺序写入 `m_internalSet` 并清空缓冲。

### 3.2 Buff.Event 直连路由、onEventPriority 与禁用态白名单

1. **实体事件直连路由**：战斗高频事件（伤害计算、受击、攻击、状态切换等）不经过泛型 `EventPool`，而是由 `Entity` 生命周期或伤害钩子直接调用 `BuffContainer.On*`，按 `m_buffs` 排序顺序逐一通知挂载的 Buff（`Buff._RunActions`）。
2. **`onEventPriority` 排序**：`BuffData.OnEventPriority`（及模板 `BuffTemplateDBData.onEventPriority`）决定同一事件下 Buff 在 `m_buffs` 排序或节点优先级中的触发次序：
   - 枚举定义 7 档常量：`HIGHER_PRIORITY = 2000`、`HIGH_PRIORITY = 1000`、`DEFAULT = 0`、`LOW_PRIORITY = -1000`、`LOWER_PRIORITY = -2000`、`LOWEST_PRIORITY = -3000`、`TITI_DOZE_PRIORITY = -4000`；
   - BSON 模板中除上述 7 档外，实装数据还存在 `-100` 与 `100` 各 1 例自定义优先级。
3. **禁用态白名单（`[RunActionsWhenDisabled]`）与 `ON_OWNER_BEFORE_DEAD (72)` 预检特例**：
   - `Buff.Event` 共 `112` 种事件（`0..111`），其中 **`13` 个** 标注 `[RunActionsWhenDisabled(True)]`（涵盖生命周期起止、启用禁用、宿主死亡/离场/抵达终点/结束前等），其余 **`99` 个** 事件在禁用态会被 `Buff._IsActionValid` 拦截跳过（完整清单见 §7.3）。
   - **实机特例（`BuffContainer.OnOwnerBeforeDead`，`0x6E78C0`）**：虽然 `ON_OWNER_BEFORE_DEAD (72)` 在枚举上标注 `[RunActionsWhenDisabled(True)]` 且其循环体内部未校验 `isFinishedOrDisabled`，但与 `OnOwnerFinish`、`OnOwnerDying`、`OnGameOver`、`OnOwnerPostBorn` 等免预检转发器不同，`OnOwnerBeforeDead` 入口先调用了要求至少存在 1 个启用态监听者（`!buff.isFinishedOrDisabled && buff._IsActionValid(72)`）的 **`_CheckBuffsActionValid(72)`（`0x6F1400`）**，返回 `false` 时直接退出，且函数末尾未调用 `_CheckFinishedBuffs()`。因此当宿主死亡瞬间身上不存在任何**启用态**的 `ON_OWNER_BEFORE_DEAD` 监听 Buff 时，所有处于禁用态（被沉默、硬控或被同 `OverrideGroup` 压制）的 `ON_OWNER_BEFORE_DEAD` Buff 会被整批跳过。
4. **事件重入保护（`EventReentryGuard`）**：
   - 通过静态开关 `s_enableEventReentryGuard`、分事件重入上限数组 `s_eventReentryLimits` 与实例深度数组 `m_eventReentryDepth`（`0x280`）防止反伤/连环触发导致死循环；
   - 默认伤害事件重入上限 `DEFAULT_DAMAGE_EVENT_REENTRY_LIMIT = 2`，击杀事件重入上限 `DEFAULT_KILL_EVENT_REENTRY_LIMIT = 10`，单帧阻断日志上限 `MAX_EVENT_REENTRY_BLOCK_LOGS_PER_FRAME = 8`。

### 3.3 关键事件转发特例与隐式副作用

除标准“预检 → 正向遍历启用态 Buff → `_CheckFinishedBuffs()`”转发模板外，以下容器与实例事件存在特殊的派发次序、短路语义或黑板写入副作用：

1. **新 Buff 启动交错派发与 `m_isFinished` 断路（`OnOtherResistableBuffStart` `0x6E65F0` / `OnOtherBuffStart` `0x6E6340` / `OnOtherBuffLateEnable` `0x6E6090`）**：
   - 三者均先将 `otherBuff` 压入 `Context.m_mainBuff`，正向遍历 `m_buffs` 时强制跳过自身（`buff != otherBuff`）与 `isFinishedOrDisabled` 实例。
   - 对于可抵抗 Buff，`OnOtherResistableBuffStart` 在 `_CheckBuffsActionValid(36) || _CheckBuffsActionValid(45)` 通过后，于单层循环内对**每个**启用态 Buff **先调 `ON_OTHER_BUFF_START (36)`，再调 `ON_OTHER_RESISTABLE_BUFF_START (45)`**（逐 Buff 交错而非全员先跑完 `36` 再跑 `45`，高优先级 Buff 的 `45` 早于低优先级 Buff 的 `36`）。
   - 三者在每次回调前均检测 `otherBuff.m_isFinished`（`0x1FA`）；一旦前序监听者将 `otherBuff` 标记结束（如抵挡或驱散），**立即 `break` 跳出整轮循环**（即使当前 Buff 刚在 `36` 中将 `otherBuff` 标结束，其自身的 `45` 也会被立即跳过），后续所有 Buff 均收不到通知。
2. **濒死免死不短路遍历与 `consumer` 透传（`OnBeforeTrySetHpZero` `0x6E0EB0` / `OnPostTrySetHpZero` `0x6E9BD0`）**：
   - `OnBeforeTrySetHpZero(ref Modifier modifier, out Buff consumer)` 入口置 `consumer = null`，经 `_CheckBuffsActionValid(27)` 后逐一遍历**全部**启用态 Buff：每轮将最新 `modifier` 同步写入上下文并调用 `Buff.OnBeforeTrySetHpZero(ref modifier)`，若 `modifier.isCancelled && consumer == null` 则将首个取消者记为 `consumer`，但**循环不短路（无 `break`）**，后续所有监听 Buff 仍会被逐一调用。若后续免死 Buff 的动作模板未自行校验 `!modifier.isCancelled`，单次致死伤害会同时触发/消耗多个免死效果。
   - 随后 `OnPostTrySetHpZero(Buff consumerBuff)` 通过 `_CheckBuffsActionValid(82)` 后将上述首位 `consumer` 压入 `Context.m_mainBuff`，派发 `ON_POST_TRY_SET_HP_ZERO (82)`。
3. **宿主退场事件序、`HP_ZERO_WITH_NO_SOURCE (8)` 屏蔽与 `mainTarget` 绑定（`Buff.OnOwnerFinish`，`0x6C5FA0`）**：
   - 击杀类退场（`Entity.IfReasonIsDeath(reason)` 为真）：依次派发 `ON_OWNER_KILLED (3)` →（仅当 **`reason != Entity.FinishReason.HP_ZERO_WITH_NO_SOURCE (8)` 且 `source != null`** 时）`ON_OWNER_KILLED_BY_MAIN_TARGET (29)` → `ON_OWNER_FINISH (4)`。以无来源生命归零（`8`）或 `source == null` 结算的死亡仍触发 `3` 与 `4`，但**不会触发 `29`**。
   - 抵达终点（`reason == REACH_EXIT (1)`）：依次派发 `ON_OWNER_REACH_EXIT (34)` → `ON_OWNER_FINISH (4)`；撤退、替换、重部署等其余退场原因仅触发 `ON_OWNER_FINISH (4)`。
   - 上述 4 个事件派发期间均将终结来源 `source` 压入 `Context.m_mainTarget`（对应 `ActionTargetType.MAIN_TARGET`），并以 `setMeAsTarget = true` 将宿主 `owner` 绑定至 `ActionTargetType.TARGET`。
4. **事件转发中的隐式黑板写入（`OnEntityWillOverlap` `0x6E3BE0` / `OnProjectileSelectTargets` `0x6EA560`）**：
   - **`OnEntityWillOverlap(Entity entity, SharedConsts.Direction direction)`**：当 `_CheckBuffsActionValid(64)` 通过后压入 `Context.m_target = entity`，并在循环中对宿主**全部启用态 Buff**（不论该 Buff 是否订阅 `ON_ENTITY_WILL_OVERLAP (64)`）先执行 `buff.blackboard.Assign("direction", (int)direction)` 再转发回调，会覆写宿主其他启用态 Buff 黑板中的 `"direction"` 键。
   - **`OnProjectileSelectTargets(Projectile projectile, int targetCount)`**：在 `_CheckBuffsActionValid(99)` 之前，只要 `projectile != null && projectile.blackboard != null`，即**无条件**向弹道黑板写入 `"projectile_targets_count" = targetCount`（即使宿主未挂载任何监听 `99` 的 Buff）。
5. **末尾未调用 `_CheckFinishedBuffs()` 的转发器**：
   - 在全部事件转发器中，仅 `OnOwnerBeforeDead`（`0x6E78C0`）、`OnBeforeTrySetEpZero`（`0x6E0C50`）、`OnEsOverZero`（`0x6E3F40`）、`OnSandboxOwnerResChanged`（`0x6EA8F0`）与 `OnAutoChessModeChanged`（`0x6DE710`）共 5 个方法末尾未调用 `_CheckFinishedBuffs()`；其回调中通过 `MarkFinish` 结束的 Buff 会延后至下次清场或 `Tick()` 才触发 `ON_BUFF_FINISH`。

---

## 4. 三层黑板合并与属性快照

### 4.1 三层配置来源与客户端数据统计

1. **`BuffData`（`Torappu.BuffData`）**：定义单个 Buff 的身份、生命周期、触发参数、覆盖策略、抗性/失效条件、属性修饰（`AttributeModifierData`）与静态黑板列表（`List<Blackboard.DataPair>`）。
2. **共享数据库 `BuffDB`（`Torappu.Battle.BuffDB`）**：加载 [buff_table.json](../assets/client_data/buff_table.json)（`217,263` 字节，顶层键 `"Buffs"`）。基线 `2.8.01` 共 **`115`** 条全局/共享 `BuffData`：
   - `OverrideType` 分布：`0 (DEFAULT): 110`、`1 (STACK): 3`、`2 (UNIQUE): 1`、`3 (EXTEND): 1`；
   - `LifeTimeType` 分布：`2 (INFINITY): 65`、`1 (LIMITED): 44`、`0 (IMMEDIATELY): 6`；
   - `TriggerLifeType` 分布：`0: 102`、`2: 11`、`1: 2`；
   - `StatusResistable` 分布：`2 (AUTOMATIC): 107`、`1 (YES): 8`；
   - 引用非 `"empty"` 模板的条目共 `75` 条（常见键名索引见[常见 Buff 与内部键名对照表](./buff-keys-reference.md)）。
3. **行为模板 `BuffTemplate`（`Torappu.Battle.BuffTemplate`）**：存储于 [buff_template_data](../assets/client_anon/buff_template_data)（`18,712,330` 字节单根 BSON 文档），按 `templateKey`（非 `"empty"`）解析绑定：
   - 顶层键总数 **`9,325`** 份 `BuffTemplate`，每份固定包含 `templateKey`、`effectKey`、`onEventPriority`、`eventToActions` 4 个字段；
   - `onEventPriority` 分布：`DEFAULT: 9,245`、`LOW_PRIORITY: 22`、`HIGH_PRIORITY: 16`、`HIGHER_PRIORITY: 15`、`LOWEST_PRIORITY: 15`、`LOWER_PRIORITY: 6`、`TITI_DOZE_PRIORITY: 4`、`-100: 1`、`100: 1`；
   - `eventToActions` 共含 **`12,568`** 个事件映射、**`44,875`** 个序列化 `ActionNode` 实例（含 `IfElse`/`IfNot`/`IfConditions` 嵌套子节点），单个事件内最大节点数为 **`25`**（`act1autochess_acarm079_buff.ON_BUFF_START`）；
   - 高频事件 Top 6：`ON_BUFF_START (5,038)`、`ON_BUFF_TRIGGER (2,250)`、`ON_BUFF_FINISH (1,462)`、`ON_TAKE_DAMAGE (672)`、`ON_OUTPUT_DAMAGE (280)`、`ON_OWNER_FINISH (279)`；
   - 高频节点 Top 6：`Nodes+CreateBuff (4,589)`、`Nodes+IfElse (3,924)`、`Nodes+CheckContainsBuff (2,250)`、`Nodes+IfNot (1,824)`、`Nodes+FinishBuffsById (1,794)`、`Nodes+AlwaysNext (1,506)`（典型模板逻辑见[通用战斗 BSON 模板](./buff-keys-reference.md)）。
4. **运行时动作数组扁平化**：`2.8.01` 运行时不存在 `ActionTree` 类；编辑器侧 `TNodeBuffTemplate` 在构建期或直读加载期通过 `ConvertToBuffTemplate` 展平为 `BuffTemplate.eventToActions`（双源合并与拓扑展平细节见 §5.4），运行时 `Buff._LoadActions` 将其装载进长度 `112`（`Buff.EVENT_NUM`）的锯齿数组 `m_actions: ActionNode[][]`（`0xB0`），事件分发为 $O(1)$ 下标寻址。

### 4.2 Buff.Reset 黑板合并与前缀剥离

`Buff.Reset` 按以下规则初始化 `m_blackboard`（`0xB8`）：

1. **防自覆盖深拷贝**：先对与自身 `m_blackboard` 同引用的 `extraBlackboard` / `extraBlackboard2` 做深拷贝，随后清空 `m_blackboard`。
2. **三层合并顺序**：
   - **常规路径**（`stripBlackboardParamsWithBuffKey == false` 或 `key` 为空）：依次执行 `Assign(extraBlackboard)` → `Assign(extraBlackboard2)` → `Assign(BuffData.blackboard)`；后写入者覆盖前者同名键；
   - **前缀剥离路径**（`stripBlackboardParamsWithBuffKey == true` 且 `key` 非空）：拼出前缀 `"{buffKey}."`（`StringLiteral_9412 = "{0}."`），对 `extraBlackboard` 与 `extraBlackboard2` 调用 `AssignByPrefix` + `AssignValueStrByPrefix` 提取带前缀参数并剥离前缀，再执行 `Assign(BuffData.blackboard)`；若合并后 `m_blackboard` 中仍不含 `durationKey`，还会回退用裸 `durationKey` 在 `extraBlackboard` / `extraBlackboard2` 中补取一次 `TryGetFP`。
3. **默认黑板键名**：
   - 持续时间键默认 `"duration"`；剩余时间覆写键默认 `"buff_remaining_time"`；
   - 触发间隔默认 `"interval"`；触发次数默认 `"trig_cnt"`；首次触发间隔默认 `"first_trigger_interval"`。

### 4.3 运行时属性快照（RuntimeAttributesSnapshot）

`Buff` 内嵌 `m_runtimeAttributesSnapshot`（`0xC0`，`RuntimeAttributesSnapshot` 结构体长度 **`0x130`** 字节），用于在 Buff 挂载或可选延展时锁存来源或宿主的基础面板快照，包含以下 9 项属性：`maxHp`、`atk`、`def`、`magicResistance`、`cost`、`blockCnt`、`attackSpeed`、`baseAttackTime`、`respawnTime`。

- **快照更新**：`Buff.TakeSnapshotToBuffAttribute` 负责采样写入快照；当 `BuffData.overrideType == EXTEND (3)` 且 `takeSnapshotWhenExtend == true`（`BuffData +0x79`）时，延展时间会同步刷新属性快照并合并覆写黑板。

---

## 5. ActionNode 执行模型与上下文快照栈

### 5.1 ActionUtil.RunActions 严格短路链与 ExecuteCondition

运行时 `ActionUtil.RunActions(actions, sourceType, blackboard, ref snapshot)` 初始置 `lastOneIsSucceed = true`，随后逐节点执行：

1. **来源掩码校验**：检查 `(sourceType & node.allowedSource) != sourceType`；若不匹配则记录错误日志并**立即终止返回 `false`**。
2. **条件短路（`CheckExecute(node, lastOneIsSucceed)`）**：校验 `ActionNode.ExecuteCondition`（`ALWAYS = 0`、`PREVIOUS_SUCCEED = 1`、`PREVIOUS_FAILED = 2`）；若返回 `false`，则**立即终止返回 `false`**（严格短路，不会跳过当前节点继续执行后续节点）。
3. **节点执行**：调用 `lastOneIsSucceed = node.Execute(blackboard, sourceType, ref snapshot)`。
4. **条件分支节点**：`Nodes.IfElse` 在执行命中的 `true` 或 `false` 分支后，会直接透传该分支 `RunActions` 的布尔返回值，从而驱动外部的 `PREVIOUS_SUCCEED` / `PREVIOUS_FAILED` 链式判定（与 `IfConditions` / `IfNot` / `AlwaysNext` 等构成完整控制流）。

### 5.2 Context 10 组栈与 ChangeGuard 回滚

`Buff._RunActionsCore` 通过 `Context.BeginChangeGard()` 压入当前执行上下文：

- 压入字段：`buff = this`、`source = this.source`；若 `setMeAsTarget == true` 则压入 `target = this.owner`；若 `owner` 有效则压入 `tile = owner.tile`；
- 随后调用 `Context.TakeSnapshot()` 生成值类型 `Context.Snapshot`（总长 `0x100` 字节，含 `source`、`target`、`buff`、`ability`、`modifier`（`0x98` 字节）、`projectile`、`tile`、`mainTarget`、`atkInfo`、`mainBuff`）交给 `ActionUtil.RunActions(m_actions[ev], SourceType.FROM_BUFF(1), m_blackboard, ref snapshot)`；
- 无论执行过程中是否抛出异常，均在 `ChangeGuard.Dispose()` 的 `finally` 逻辑中严格弹出并回滚 `Context` 持有的全部 **10 组栈**（`m_source`、`m_target`、`m_buff`、`m_ability`、`m_modifier`、`m_projectile`、`m_tile`、`m_atkInfo`、`m_mainTarget`、`m_mainBuff`），防止嵌套事件污染外层上下文。

### 5.3 次级伤害、护盾与闪避节点语义

动作节点引擎共包含 `1,625` 个 `Nodes.*` 子类，其中直接参与伤害与防御管线（[伤害、治疗与元素损伤](../combat/damage.md)）的核心次级节点如下：

| 节点类名（`Nodes.*`） | `Execute` RVA | 精确语义 |
|---|---|---|
| `Nodes.Evade` | `0x11122B0` | 校验 `!isCancelled && isDamage`、`applyWay` 与 `damageTypeMask` → 读黑板 `"prob"`（默认 `0`）→ 消耗 `BattleController.randomImp` 掷骰 → 成功时调用 `Modifier.Cancel(MISS = 2)`（自动受 `ignoreMissFlag` / `ignoreCancelReasonMask` 约束）并触发 `target.OnEvadeDamage`。**多闪避 Buff 独立掷骰，呈乘算叠加 $1 - \prod(1 - p_i)$** |
| `Nodes.EvadeByRemainingRatio` | `0x11126A0` | 按剩余比例计算闪避概率的闪避变体（共用 `_VerifyModifier` 校验） |
| `Nodes.DamageScale` | `0x11735C0` | `_isOneMinus` 为真时读 `"damage_resistance"` 乘 `Max(0, 1 - res * stack)`；否则读 `"damage_scale"`，可叠层时乘 `Max(0, scale) * stack + 1`。同 Buff 叠层线性加算，多 Buff 之间直接累乘 |
| `Nodes.EpDamageScale` | `0x1176730` | 元素损伤缩放节点 |
| `Nodes.DamageValueModify` | `0x1175100` | 校验非取消伤害、类型与施放方式 → 读黑板 `"value"`（默认 `0`）→ 直接 `modifier.value = modifier.value + val`（**不做 0 下限截断**） |
| `Nodes.DamageFixedValueResistance` | `0x1172430` | 校验 `!isCancelled && isDamage` 与类型 → 读黑板 `"damage_resistance"`（默认 `0`，带符号加算，减伤配置负值）→ `modifier.value = Max(0, modifier.value + val)`（**下限截断至 `0`，不受 5% 保底限制**） |
| `Nodes.BlockElementDamage` | `0x116E880` | 校验 `!isCancelled && isElementDamage` → 读取来源或自身 Buff 黑板键 `_shieldBlackboardKey` 剩余护盾 $S$ → 写回 $S_{\text{new}} = \max(0, S - \text{dmg})$ → 将 `modifier.value` 置为 $|\min(0, S - \text{dmg})|$（**直接压低数值至 `0`，不调用 `Modifier.Cancel`**） |
| `Nodes.BlockDamage` | `0x116DBA0` | 按护盾层数或数值抵挡常规伤害，命中时取消伤害修饰器（`CancelReason.BLOCK`） |

### 5.4 `TNodeAction` 编排资产与运行时双源加载

战斗运行期间，Buff 并不直接解释执行可视化节点图；如 §4.1 所述，`Buff._LoadActions`（`0x6CC5A0`）始终将扁平化的 `BuffTemplate.eventToActions` 装载至 `m_actions: ActionNode[][]`（`0xB0`）并按事件下标直接调度 [Action.Nodes 动作节点](./action-nodes.md)。`Torappu.Battle.Action.TNodeAction` 及其宿主资产 `TNodeBuffTemplate` 的作用集中在模板载入期——将编辑器侧以端口连线组织的节点图动态展平为标准 `BuffTemplate`，再并入统一的模板字典。

#### 5.4.1 `BuffDBUtil.LoadBuffTemplateDirectly` 双源顺序合并

在直读模板路径 `BuffDBUtil.LoadBuffTemplateDirectly(ref Dictionary<string, BuffTemplate> buffTemplate)`（`0xB717C0`）中，客户端并非仅在常规池缺失时才回退至 `TNode` 资产，而是按固定顺序执行**双源顺序合并**：

1. **常规模板池先行载入**：调用 `ResourceManager.Load<BuffTemplateHolder>("config/buff_template_holder")`，遍历 `holder._templates`（`0x18`），逐条执行 `buffTemplate.Add(tmpl.templateKey, tmpl)`。若发生键冲突或其他异常，`catch` 块打印 `"[BuffTable] Duplicated buff template: " + tmpl.templateKey` 后跳过并继续遍历。
2. **`TNode` 模板池无条件续载与动态展平**：常规池遍历结束后，函数无条件继续加载 `ResourceManager.Load<TNodeBuffTemplateHolder>("config/tnode_buff_template_holder")`，遍历 `tnodeHolder._templates`（`0x18`），逐条调用 `TNodeBuffTemplate.ConvertToBuffTemplate()`（`0xB67130`）在内存中实时转译为 `BuffTemplate`，再调用 `buffTemplate.Add(converted.templateKey, converted)` 写入同一字典。
3. **重名优先级与资源释放**：由于两阶段均通过 `Dictionary.Add` 写入并由 `catch` 捕获重名异常（阶段二在打印 `ex.ToString()` 后，若 `converted != null` 会追加打印 `"[BuffTable] Duplicated buff template: " + converted.templateKey`），当两个来源出现相同 `templateKey` 时，**先入表的常规 `BuffTemplateHolder` 模板优先保留**，而仅存在于 `TNodeBuffTemplateHolder` 中的模板会在直读模式下自动转译补全。最终 `finally` 块统一释放两个 Holder 的资源句柄。

#### 5.4.2 `TNodeBase` 架构定位与运行时展平流程

`TNodeBase`（`TypeDefIndex: 15699`）继承自 `XNode.Node`，**不属于 `ActionNode` 子类**，整个 `TNodeAction` 命名空间内也不存在任何 `Execute(Blackboard, SourceType, ref Context.Snapshot)` 执行入口。其运行时数据结构以 `TNodeBuffTemplate`（`nodeDataActionDict` `0x28`）为根，每条节点记录包装在 `SerializedTNodeDataAction` 中，分别持有序列化动作节点 `action`（`0x10`，`fiValue<ActionNode>`）与节点拓扑数据 `data`（`0x18`，`fiValue<TNodeBaseData>`）。

转译过程由以下两层协同完成：

1. **事件入口筛选与容错收集（`TNodeBuffTemplate.GetEventToActionMap`，`0xB671D0`）**：
   - 构造目标 `BuffTemplate.EventToActionMap` 后遍历 `nodeDataActionDict.get_Values()`。
   - 仅当 `item.data.Value` 可赋值为 `Nodes.OnEvent.OnEventTNodeData` 时作为展平起点，其余中间节点不直接作为根入口。
   - 在内层 `try` 块中创建 `List<ActionNode> output`，调用该入口的虚表 Slot 6 `FetchDataRef(nodeDataActionDict, ref output)` 递归收集整条动作链；随后读取 `OnEventTNodeData._eventType`（`0x30`），将 `output.ToArray()` 封装进 `ActionArray`（`fiValue<ActionNode[]>`）并调用 `eventToActionMap.Add(eventType, actionArray)`。
   - **单事件异常隔离**：若某事件的 `FetchDataRef` 或 `Add`（例如同一模板存在重复 `Buff.Event` 入口）抛出 `System.Exception`，`catch` 块依次通过 `DLog.LogError` 记录格式化错误（`"Failed to convert TNodeBuffTemplate to BuffTemplate. templateKey: {0}, effectKey: {1}, event: {2}"`）与 `ex.ToString()`，随后**吞掉异常并继续处理其余 `OnEvent` 节点**，不会中断整个模板的转译。
2. **默认线性链尾递归收集（`TNodeBase.TNodeBaseData.FetchDataRef`，`0x12ADEC0`）**：
   - 若 `nodeDataActionDict` 为空则抛出空引用异常；否则以当前节点的 `_iD`（`0x10`）查询 `nodeDataActionDict.ContainsKey(_iD)`。
   - 命中时读取对应 `SerializedTNodeDataAction.action.Value`（`ActionNode`）并直接追加至 `output`（仅校验外层包装与 `output` 非空，不对 `ActionNode` 本身判空）。
   - 接着调用 `get_portIDPairDict()`（`0x12AE670`）尝试获取 `"next"` 出边对应的 `TNodePortIDPair`（`sourcePortName` `0x0`、`targetPortName` `0x8`、`targetID` `0x10`）。仅当该边存在且 `string.Equals(pair.targetPortName, "from")` 成立时，按 `pair.targetID` 取出后继节点的 `data.Value`，通过虚表 Slot 6 尾递归调用 `nextData.FetchDataRef(nodeDataActionDict, ref output)`；否则顺序链正常终止。

#### 5.4.3 分支类 `TNode` 子类与运行期 `Action.Nodes` 的衔接

基类 `TNodeBaseData.FetchDataRef` 仅处理 `"next"` → `"from"` 的单向顺序链。对于条件分支、循环、多路并发与朝向分流等复合结构，`TNodeAction.Nodes` 定义了 10 组节点及对应 `*TNodeData`（均重写 `FetchDataRef`，除 `OnEvent` 外均重写 `SerializeData`），在展平阶段按各自专有输出端口递归组装子列表并回填至对应运行期 `ActionNode` 内部字段，从而无缝衔接 [Action.Nodes 动作节点](./action-nodes.md) 的树状执行图。

| 节点分类 | `TNodeAction.Nodes.*` 子类 | 专有输出端口字段（`TNodeBase` 偏移） | 展平职责与 `FetchDataRef` RVA |
|---|---|---|---|
| 事件入口 | `OnEvent` | 仅基类 `next`（`0x38`）；`OnEventTNodeData` 持 `_eventType`（`0x30`） | 作为 `GetEventToActionMap` 唯一根节点启动事件链展平（`0x12A92B0`） |
| 条件分支 | `IfElse` / `IfConditions` | `onSuccess`（`0x60`）、`onFail`（`0x68`） | 分别展开真/假两路子动作链并绑定到条件节点（`0x12A8890` / `0x12A8350`） |
| 随机与循环 | `RandomAction` / `Loop` | `actions`（`0x60`）、`otherwiseActions`（`0x68`）；`loopBody`（`0x60`） | 将随机分支或循环体端口展平为内嵌动作数组（`0x12A9D40` / `0x12A8E40`） |
| 多路顺序执行 | `AlwaysExecuteNodeList` | `_node1`..`_node8`（`0x60`..`0x98`，`MAX_NODE_COUNT = 8`） | 按槽位顺序展开最多 8 路子链（`0x1299CB0`） |
| 朝向分流 | `SwitchDirection` / `SwitchSourceDirection` | `rightNodes`（`0x60`）、`leftNodes`（`0x68`）、`upNodes`（`0x70`）、`downNodes`（`0x78`） | 展开四向分支端口至对应朝向分流节点（`0x12AD080` / `0x12AD7A0`） |
| 专项触发容器 | `CheckCanTriggerLikeAttack` / `RunActionsToWdslmAbilityTarget` | `attackTriggerNodes`（`0x60`）；`actionsToTargets`（`0x60`） | 展开攻触发校验或特定能力目标子动作链（`0x129E250` / `0x12AA280`） |

---

## 6. 边界条件与实现特例

1. **非叠层 Buff 的 `Buff.get_validStackCnt()` 返回 `0`**：
   - `Buff.get_validStackCnt` 实现为 `return m_maxValidStackCnt < 0 ? m_stackCnt : Math.Min(m_stackCnt, m_maxValidStackCnt);`；
   - `Buff.Reset` 将 `m_stackCnt` 初始化为 `1`，**但不会初始化 `m_maxValidStackCnt`（`0xA0`）**；只有 `OverrideGroup._DoAddInternal` 在 **`OverrideType.STACK (1)`** 分支才会写入 `buff.m_maxValidStackCnt = group.m_maxValidStackCnt`；
   - 因此对于非 `STACK` Buff，`m_maxValidStackCnt` 保持 C# 字段默认值 **`0`**，导致 `Math.Min(1, 0) == 0`。
2. **`independentCharacterSource` 与 `^N` 覆盖键后缀格式**：
   - 干员来源拼接为 `"{overrideKey}^{source.cardUid}"` 并迁移裸键 `"{overrideKey}^"`；非干员来源扫描 `m_buffOverrideMap.Keys` 返回首个以 `"{overrideKey}^"` 开头的既有键，未命中则回退为 `"{overrideKey}^"`。
3. **`EXTEND (3)` 与 `EXTEND_TIME (4)` 的精确区别及负时长特例**：
   - `Buff._FillRemainingTime`（`EXTEND`）：新 Buff 时长 `>= 0` 取 `Max(newLifeTime, oldRemaining)`，`< 0` 直接覆写为无限期；且在 `takeSnapshotWhenExtend == true` 时刷新属性快照与覆盖黑板；
   - `Buff._ExtendRemainingTime`（`EXTEND_TIME`）：仅在新 Buff 时长 `>= 0` 时双向累加 `remainingTime` 与 `lifeTime`，**新 Buff 时长 `< 0` 时直接跳过，不归零也不覆盖**，且不触碰快照与黑板。
4. **`DecStackCntOrMarkFinish` 扣层行为**：
   - 扣除层数后若剩余层数 `<= 0`，则清零剩余时间并调用 `MarkFinish`；否则将 `remainingTime` 重置为完整 `lifeTime` 并刷新叠层属性。
5. **容器查询、溯源与同帧移除边界**：
   - **启用态过滤差异**：`BuffContainer.ContainsBuff`（`0x6D79D0`）强制校验 `buff.isEnabled == true`，被覆盖或异常禁用的 Buff 对按名查询不可见（需忽略启用态时使用 `GetFirstBuffByKeyIgnoreEnabled`）。但 **`ContainsBuffFromCertainCardUid(string buffKey, uint cardUid)`（`0x6D72F0`）** 既不检查 `isEnabled` 也不检查 `isFinished`（禁用态及同帧已标记结束待回收的 Buff 均返回 `true`），且比对依据并非 `buff.source.cardUid`，而是读取 `buff.blackboard.GetFloatOrDefault("card_uid")` 强转整数后与 `cardUid` 比对。
   - **黑板最值 `FP.Zero` 初值钳制（`TryGetBuffBlackboardValueByBuffKey`，`0x6EF5C0`）**：函数入口固定以 `result = FP.Zero` 初始化基准值，再遍历所有 `key` 匹配且 `isEnabled` 的 Buff 取极大或极小。因此 `getMax == true` 实际返回 $\max(0, v_1, v_2, \dots)$（全负值返回 `0`），而 **`getMax == false` 实际返回 $\min(0, v_1, v_2, \dots)$，当全部匹配 Buff 的黑板值均为正数时会恒返回 `0`**。
   - **异常溯源遇无源断路（`TryGetFirstAbnormalFlagSource` `0x6F0560` / `TryGetFirstAbnormalComboSource` `0x6F02C0`）**：两函数正向遍历 `m_buffs`，一旦命中**首个** `isEnabled` 且对应掩码置位的 Buff 即取 `source = buff.source` 并直接返回 `source != null` 终止搜索——若首个命中者为环境/无源 Buff（`source == null`），即便后续存在带有效来源的同类异常 Buff，仍直接返回 `false`；同时，`TryGetFirstAbnormalFlagSource` 不展开 `abnormalComboMask`，`TryGetFirstAbnormalComboSource` 也不执行 `SLEEPING (0) → NIGHTMARE (3)` 的上位回退。
   - **同帧连续按名移除阻断（`RemoveOneBuffByKey(string buffKey, bool checkBuffFinished = false)`，`0x6EE1E0`）**：默认 `checkBuffFinished = false`，且内部仅调用 `buff.MarkFinish(true)` 而**不调用 `_CheckFinishedBuffs()`**。同帧内（在下次 `_CheckFinishedBuffs()` 之前）连续多次以默认参数调用时，后续调用会重复命中第一条已标记 `isFinished` 但尚未移出 `m_buffs` 的实例并立即返回，导致第二条同名 Buff 无法被移除（需显式传 `checkBuffFinished: true` 才会跳过已结束实例）。
   - **配置解析特例**：`BuffData.GetOverrideKey` 在 `disableOverride == true` 时返回空串，否则空 `overrideKey` 回退 `buffKey`；`BuffData.EnsureBuffData` 在 `loadFromDB == true` 时整块替换为 `BuffDBUtil` 中的共享模板。
6. **布尔状态区字段布局与 `m_isDamageMissable`**：
   - `Buff` 实例的布尔状态区连续排布于 `0x1F0`–`0x202`：其中 `m_isBuffBeforeFinishInvoking` 位于 `0x1FC`，`m_needRemove` 至 `m_isValid` 依次位于 `0x1FD`–`0x201`，`m_isEpBreakBuff` 位于 `0x202`；
   - `m_isDamageMissable`（`0x1F1`）不参与 `_UpdateIsEnabledIfNotFinished` 的 5 项异常禁用判断。
7. **热更新边界**：
   - 核心方法入口均保留 `XLua.DelegateBridge` 热更新委托槽，线上运行时可由 Lua 热更脚本覆写原生行为。

---

## 7. 底层数据布局与完整枚举

### 7.1 核心类内存字段偏移（`2.8.01` `dump.cs`）

1. **`Buff.BuffContainer`**（[dump.cs L389827](../assets/il2cpp/dump.cs#L389827)）：
   - `0x10`：`Entity <owner>k__BackingField`（宿主实体；`Entity` 上的 `<buffContainer>k__BackingField` 位于 `0x168`）
   - `0x18`：`Buff.SortedDoubleBufferedBuffList m_buffs`（继承 `DoubleBufferedList<ObjectPtr<Buff>>` [dump.cs L112859](../assets/il2cpp/dump.cs#L112859)，基类内部字段：`0x10 m_internalList`、`0x18 m_cachedBuffer`、`0x20 m_eCounter`、`0x28 m_forwardEnumeratorPool`、`0x30 m_backwardEnumeratorPool`）
   - `0x20`：`Dictionary<string, Buff.OverrideGroup> m_buffOverrideMap`
   - `0x28`：`Dictionary<uint, Buff> m_buffUidMap`
2. **`Buff.OverrideGroup`**（[dump.cs L389770](../assets/il2cpp/dump.cs#L389770)）：
   - `0x10`：`PriorityQueue<Buff> m_queue`
   - `0x18`：`BuffData.OverrideType m_type`
   - `0x1C`：`int m_maxStackCnt`
   - `0x20`：`int m_maxValidStackCnt`
3. **`Torappu.Battle.Buff`**（[dump.cs L390793](../assets/il2cpp/dump.cs#L390793)）：
   - **静态字段**：`0x0 s_globalCounter (uint)`、`0x8 ABFLAGS_IS_AUTO_STATUS_RESISTABLE (AbnormalFlag[])`、`0x10 ABFLAGS_ABLE_TO_BE_RESISTED (AbnormalFlag[])`、`0x18 INFINITY_TIME (FP)`、`0x20 s_enableEventReentryGuard (bool)`、`0x28 s_eventReentryLimits (byte[])`、`0x30 s_reentryBlockLogFrame (int)`、`0x34 s_reentryBlockLogsThisFrame (int)`。
   - **归属与属性修饰数组**：`0x10 m_container`、`0x18 m_source (ObjectPtr<Entity>)`、`0x28 m_ability (ObjectPtr<Ability>)`、`0x38 m_sourceProjectile (ObjectPtr<Projectile>)`、`0x48 m_attributeMultipliers (FP[])`、`0x50 m_attributeAdditions (FP[])`、`0x58 m_attributeFinalAdditions (FP[])`、`0x60 m_attributeFinalScalers (FP[])`、`0x68 m_abnormalResistance (FP[])`、`0x70 m_abnormalResistanceMask (long)`。
   - **生命周期与层数**：`0x78 m_data (BuffData)`、`0x80 m_lifeTime (FP)`、`0x88 m_remainingTime (FP)`、`0x90 m_existingTime (FP)`、`0x98 m_triggerCnt (int)`、`0x9C m_stackCnt (int)`、`0xA0 m_maxValidStackCnt (int)`、`0xA4 m_refreshRemainingTimeWhenStackMax (bool)`、`0xA5 m_clearAllStackCntWhenTimeUp (bool)`、`0xA8 m_triggerTimer (PrecisePeriodicTimer)`。
   - **动作、黑板与快照**：`0xB0 m_actions (ActionNode[][])`、`0xB8 m_blackboard (Blackboard)`、`0xC0 m_runtimeAttributesSnapshot (RuntimeAttributesSnapshot)`（长度 `0x130` 字节）。
   - **布尔状态区（`0x1F0`–`0x202`）**：`0x1F0 m_isDurableBuff`、`0x1F1 m_isDamageMissable`、`0x1F2 m_isSilenceable`、`0x1F3 m_isStunnable`、`0x1F4 m_isFreezable`、`0x1F5 m_isStatusResistable`、`0x1F6 m_canSlowDown`、`0x1F7 m_isLevitatable`、`0x1F8 m_isGroundBoundable`、`0x1F9 m_started`、`0x1FA m_isFinished`、`0x1FB m_isActuallyFinished`、`0x1FC m_isBuffBeforeFinishInvoking`、`0x1FD m_needRemove`、`0x1FE m_isActuallyEnabled`、`0x1FF m_isLateEnabled`、`0x200 m_isManuallyEnabled`、`0x201 m_isValid`、`0x202 m_isEpBreakBuff`。
   - **键、掩码、派生、护盾与重入**：`0x208 <key>`、`0x210 <overrideKey>`、`0x218 <instanceUid>`、`0x21C <priority>`、`0x220 <attributeMask>`、`0x228 <abnormalFlagMask>`、`0x230 <abnormalImmuneMask>`、`0x238 <abnormalAntiMask>`、`0x240 <abnormalComboMask>`、`0x248 <abnormalComboImmuneMask>`、`0x250 <effectKey>`、`0x258 <enableInitDirectionFromSource>`、`0x25C <onEventPriority>`、`0x260 <audioSignal>`、`0x268 <triggerable>`、`0x270 m_derivedBuffs`、`0x278 m_shieldMask`、`0x27C <hasShield>`、`0x280 m_eventReentryDepth (byte[])`。
4. **`Context` 与 `Context.Snapshot`**（[dump.cs L393146](../assets/il2cpp/dump.cs#L393146)、[L393366](../assets/il2cpp/dump.cs#L393366)）：
   - `Context.Snapshot`（值类型，`0x100` 字节）：`0x00 source`、`0x08 target`、`0x10 buff`、`0x18 ability`、`0x20 modifier (Modifier, 0x98 bytes)`、`0xB8 projectile`、`0xC0 tile`、`0xC8 mainTarget`、`0xD0 atkInfo (BattleFormula.AttackInfo)`、`0xF8 mainBuff`。
   - `Context` 持有的 10 组栈：`0x10 m_source`、`0x18 m_target`、`0x20 m_buff`、`0x28 m_ability`、`0x30 m_modifier`、`0x38 m_projectile`、`0x40 m_tile`、`0x48 m_atkInfo`、`0x50 m_mainTarget`、`0x58 m_mainBuff`。
5. **`Torappu.BuffData`**（[dump.cs L167618](../assets/il2cpp/dump.cs#L167618)）关键偏移：
   - `0x10 attributes`、`0x18 buffKey`、`0x20 loadFromDB`、`0x21..0x27` 7 项布尔配置位（`isDurableBuff`..`isGroundBoundable`）、`0x28 statusResistable`、`0x30 templateKey`、`0x38 disableOverride`、`0x40 overrideKey`、`0x48 overrideType`、`0x4C maxStackCnt`、`0x50 refreshRemainingTimeWhenStackMax`、`0x51 clearAllStackCntWhenTimeUp`、`0x54 maxValidStackCnt`、`0x58 independentCharacterSource`、`0x68 overrideOnEventPriority`、`0x6C onEventPriority`、`0x78 lifeTimeType`、`0x79 takeSnapshotWhenExtend`、`0x80 durationKey`、`0x88 remainingTimeKey`、`0x90 lifeTime`、`0x94 triggerLifeType`、`0x98 triggerCnt`、`0x9C triggerInterval`、`0xA0 waitFirstTriggerInterval`、`0xA4 firstTriggerInterval`、`0xA8 priority`、`0xB0 priorityBBKeys`、`0xB8 stripBlackboardParamsWithBuffKey`、`0xC0 blackboard`、`0xC8 enableInitDirectionFromSource`。

### 7.2 核心枚举定义

- **`BuffData.OverrideType`**（[dump.cs L167581](../assets/il2cpp/dump.cs#L167581)）：`DEFAULT = 0`, `STACK = 1`, `UNIQUE = 2`, `EXTEND = 3`, `EXTEND_TIME = 4`。（`2.8.01` 中不存在名为 `StackType` 的独立枚举，叠层配置统一由 `OverrideType.STACK` 与 `maxStackCnt` / `maxValidStackCnt` 表达。）
- **`LifeType`**（[dump.cs L1518794](../assets/il2cpp/dump.cs#L1518794)）：`IMMEDIATELY = 0`, `LIMITED = 1`, `INFINITY = 2`, `CUSTOM = 3`。（`BuffData.lifeTimeType` 与 `BuffData.triggerLifeType` 共用此枚举，不存在单独的 `LifeTimeType`。）
- **`BuffData.StatusResistable`**（[dump.cs L167593](../assets/il2cpp/dump.cs#L167593)）：`NO = 0`, `YES = 1`, `AUTOMATIC = 2`。
- **`BuffData.OnEventPriority`**（[dump.cs L167603](../assets/il2cpp/dump.cs#L167603)）：`HIGHER_PRIORITY = 2000`, `HIGH_PRIORITY = 1000`, `DEFAULT = 0`, `LOW_PRIORITY = -1000`, `LOWER_PRIORITY = -2000`, `LOWEST_PRIORITY = -3000`, `TITI_DOZE_PRIORITY = -4000`。
- **`ActionNode.SourceType`**（[dump.cs L576986](../assets/il2cpp/dump.cs#L576986)）：`NONE = 0`, `FROM_BUFF = 1`, `FROM_ABILITY = 2`, `FROM_PROJECTILE = 4`, `FROM_BATTLE_AVG = 8`, `FROM_ENVIRONMENT = 16`, `FROM_VALIDATOR = 32`, `ALL = 63`。
- **`ActionNode.ExecuteCondition`**（[dump.cs L577001](../assets/il2cpp/dump.cs#L577001)）：`ALWAYS = 0`, `PREVIOUS_SUCCEED = 1`, `PREVIOUS_FAILED = 2`。
- **`Nodes.ActionTargetType`**（[dump.cs L577045](../assets/il2cpp/dump.cs#L577045)）：`TARGET = 0`, `SOURCE = 1`, `BUFF_SOURCE = 2`, `BUFF_OWNER = 3`, `MODIFIER_TARGET = 4`, `MODIFIER_SOURCE = 5`, `MAIN_TARGET = 6`, `MAINBUFF_SOURCE = 7`, `PROJECTILE_SOURCE = 8`, `PROJECTILE_TRACETARGET = 9`, `ABILITY_OWNER = 10`, `MODIFIER_ORIGINAL_SOURCE = 11`。
- **`BattleEvent`**（[dump.cs L376897](../assets/il2cpp/dump.cs#L376897)）共 `0..64` 计 `65` 个值；**`Entity.Event`**（[dump.cs L397405](../assets/il2cpp/dump.cs#L397405)）共 `0..49` 计 `50` 个值（`E_NUM = 50`）。

### 7.3 全部 112 种 Buff.Event 枚举表

位置：[dump.cs L390561-L390790](../assets/il2cpp/dump.cs#L390561-L390790)（`TypeDefIndex: 10282`，`0..111` 共 `112` 个事件值，`E_NUM = 112`）。下表标注 `True` 的 13 项在枚举上声明 `[RunActionsWhenDisabled(True)]`；**注意 `72 (ON_OWNER_BEFORE_DEAD)` 存在容器预检特例**——`BuffContainer.OnOwnerBeforeDead` 入口先调要求启用态监听者的 `_CheckBuffsActionValid(72)`，导致宿主无启用态监听者时全部禁用态 Buff 仍会被跳过（见 §3.2）：

| 数值 | 枚举成员名 | 禁用态执行 | 数值 | 枚举成员名 | 禁用态执行 |
|---:|---|---|---:|---|---|
| `0` | `ON_BUFF_START` | `True` | `56` | `ON_BOSS_WAVE_WILL_START` | `False` |
| `1` | `ON_BUFF_FINISH` | `True` | `57` | `ON_LEGION_MODE_DRAW_CARD` | `False` |
| `2` | `ON_BUFF_TRIGGER` | `False` | `58` | `ON_LEGION_MODE_REFRESH_CARD` | `False` |
| `3` | `ON_OWNER_KILLED` | `True` | `59` | `ON_MOTION_MODE_CHANGED` | `False` |
| `4` | `ON_OWNER_FINISH` | `True` | `60` | `ON_SANDBOX_OWNER_RES_CHANGED` | `False` |
| `5` | `ON_BEFORE_APPLYING_MODIFIER` | `False` | `61` | `ON_BEFORE_TARGET_APPLY_MODIFIER` | `False` |
| `6` | `ON_APPLYING_MODIFIER` | `False` | `62` | `ON_ENTER_LEVITATE_STATE` | `False` |
| `7` | `ON_APPLIED_MODIFIER` | `False` | `63` | `ON_BEFORE_EXIT_LEVITATE_STATE` | `False` |
| `8` | `ON_OUTPUT_MODIFIER` | `False` | `64` | `ON_ENTITY_WILL_OVERLAP` | `False` |
| `9` | `ON_TARGET_KILLED` | `False` | `65` | `ON_SKILL_CAST_SUCCEED` | `False` |
| `10` | `ON_TAKE_DAMAGE` | `False` | `66` | `ON_DIRECTION_CHANGED` | `False` |
| `11` | `ON_OUTPUT_DAMAGE` | `False` | `67` | `ON_BEFORE_DIRECTION_CHANGE` | `False` |
| `12` | `ON_OWNER_BORN` | `False` | `68` | `ON_TAKE_EP_DAMAGE` | `False` |
| `13` | `ON_OWNER_LOCATE` | `False` | `69` | `ON_EP_BREAK_START` | `False` |
| `14` | `ON_CALCULATE_DAMAGE` | `False` | `70` | `ON_EP_BREAK_FINISH` | `False` |
| `15` | `ON_EVADE_DAMAGE` | `False` | `71` | `ON_BEFORE_FALLDOWN` | `False` |
| `16` | `ON_ABILITY_START` | `False` | `72` | `ON_OWNER_BEFORE_DEAD` | `True`（容器预检阻断） |
| `17` | `ON_ABILITY_FINISH` | `False` | `73` | `ON_BEING_CALCULATE_DAMAGE` | `False` |
| `18` | `ON_ABILITY_SPELL_ON` | `False` | `74` | `ON_STAGE_END` | `False` |
| `19` | `ON_ABILITY_CAST_ON_TARGET` | `False` | `75` | `ON_UNIT_SWITCH_MODE` | `False` |
| `20` | `ON_SKILL_FINISH` | `False` | `76` | `COOPERATE_PLAYER_DYING` | `False` |
| `21` | `ON_AFTER_OUTPUT_DAMAGE` | `False` | `77` | `COOPERATE_PLAYER_REVIVE` | `False` |
| `22` | `ON_OUTPUT_ATK_OR_HEAL` | `False` | `78` | `ON_ENTER_UNBALANCED_STATE` | `False` |
| `23` | `ON_AFTER_ATTACK` | `False` | `79` | `ON_BEFORE_EP_BREAK_FINISH` | `False` |
| `24` | `ON_BUFF_ENABLE` | `True` | `80` | `ON_TOGGLE_SKILL_START` | `False` |
| `25` | `ON_BUFF_DISABLE` | `True` | `81` | `ON_BEFORE_EP_BREAK_START` | `False` |
| `26` | `ON_BEFORE_ATTACK` | `False` | `82` | `ON_POST_TRY_SET_HP_ZERO` | `False` |
| `27` | `ON_BEFORE_TRY_SET_HP_ZERO` | `False` | `83` | `ON_AFTER_OUTPUT_ELEMENT_DAMAGE` | `False` |
| `28` | `ON_BEFORE_DISAPPEAR` | `False` | `84` | `ON_BEFORE_ABILITY_SPELL_ON` | `False` |
| `29` | `ON_OWNER_KILLED_BY_MAIN_TARGET` | `True` | `85` | `ON_AFTER_OUTPUT_HEAL` | `False` |
| `30` | `ON_ABNORMAL_FLAG_DIRTY` | `False` | `86` | `ON_LEGION_MODE_DANGER_LEVEL_REFRESH` | `False` |
| `31` | `ON_AFTER_CALCULATE_DAMAGE` | `False` | `87` | `ON_HALF_IDLE_TRAP_CHECK_UPGRADE` | `False` |
| `32` | `ON_BUFF_LATE_ENABLE` | `False` | `88` | `ON_HALF_IDLE_KAWA_CLEANED` | `False` |
| `33` | `ON_SKILL_START` | `False` | `89` | `ON_HALF_IDLE_KAWA_POLLUTED` | `False` |
| `34` | `ON_OWNER_REACH_EXIT` | `True` | `90` | `HALF_IDLE_GAIN_EQUIP` | `False` |
| `35` | `ON_OWNER_POST_BORN` | `True` | `91` | `HALF_IDLE_GAIN_TRAP` | `False` |
| `36` | `ON_OTHER_BUFF_START` | `False` | `92` | `ON_OUTPUT_ATK_OR_HEAL_EACH_SPELL` | `False` |
| `37` | `ON_OWNER_BLOCKEE_CHANGED` | `False` | `93` | `ON_PALSY_OVERFLOW` | `False` |
| `38` | `ON_COLLIDE_WITH_HIGHLAND` | `False` | `94` | `ON_TRIGGER_PALSY` | `False` |
| `39` | `ON_BEFORE_EXIT_UNBALANCED_STATE` | `False` | `95` | `ON_SKILL_RETRIGGERED` | `False` |
| `40` | `ON_CALCULATE_CACHED_PROJECTILE_DAMAGE` | `False` | `96` | `ON_AUTO_CHESS_MODE_CHANGED` | `False` |
| `41` | `ON_APPLYING_SKIPPED_MODIFIER` | `False` | `97` | `ON_OWNER_BLOCK_MODE_CHANGED` | `False` |
| `42` | `ON_ABILITY_INTERRUPTED` | `False` | `98` | `ON_OWNER_HP_FULL` | `False` |
| `43` | `ON_BEFORE_APPEAR` | `False` | `99` | `ON_PROJECTILE_SELECT_TARGETS` | `False` |
| `44` | `ON_OWNER_ROOT_TILE_CHANGED` | `False` | `100` | `ON_OWNER_REBORN` | `False` |
| `45` | `ON_OTHER_RESISTABLE_BUFF_START` | `False` | `101` | `ON_SANDBOX_V3_RESOURCE_CNT_CHANGE` | `False` |
| `46` | `ON_BEFORE_TRY_SET_EP_ZERO` | `False` | `102` | `ON_BLOCK_CNT_CHANGE` | `False` |
| `47` | `ON_ES_OVER_ZERO` | `False` | `103` | `ON_SANDBOX_V3_RECIPE_CHANGE` | `False` |
| `48` | `ON_ENTER_MAGICCIRCUIT` | `False` | `104` | `ON_ENTER_GROUND_BOUND_STATE` | `False` |
| `49` | `ON_LEAVE_MAGICCIRCUIT` | `False` | `105` | `ON_BEFORE_EXIT_GROUND_BOUND_STATE` | `False` |
| `50` | `ON_OWNER_DYING` | `True` | `106` | `ON_OTHER_BUFF_LATE_ENABLE` | `False` |
| `51` | `ON_GAME_OVER` | `True` | `107` | `ON_PROJECTILE_BORN` | `False` |
| `52` | `ON_MAKE_ENEMY_UNBALANCED` | `False` | `108` | `ON_PROJECTILE_HIT_TARGET` | `False` |
| `53` | `ON_END_PULLING` | `False` | `109` | `ON_OWNER_BORN_EXIT` | `False` |
| `54` | `ON_BLOCK_DAMAGE` | `False` | `110` | `ON_NIGHTMARE_WAKE` | `False` |
| `55` | `ON_OWNER_OVERLAPPED` | `False` | `111` | `ON_BUFF_BEFORE_FINISH` | `True` |

---

## 8. 参考源码索引

索引基线为 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `Buff.BuffContainer::NewBuff` (`0x6DB390`)<br>`Buff.BuffContainer::EnsureOverrideGroup` (`0x6D8B40`)<br>`Buff.BuffContainer::RemoveBuff` (`0x6ED8A0`)<br>`Buff.BuffContainer::Tick` (`0x6EE650`)<br>`Buff.BuffContainer::TriggerBuffByKeys` (`0x6EEDD0`)<br>`Buff.BuffContainer::_CheckFinishedBuffs` (`0x6F1610`)<br>`Buff.BuffContainer::_FinishAndRemoveBuff` (`0x6F2940`)<br>`Buff.BuffContainer::_FinishBuff` (`0x6F2A30`)<br>`Buff.BuffContainer::ClearWithWhiteList` (`0x6D5E30`)<br>`Buff.BuffContainer::Clear` (`0x6D6A50`)<br>`Buff.SortedDoubleBufferedBuffList::Add` (`0x6FA6E0`)<br>`Buff.SortedDoubleBufferedBuffList::Remove` (`0x6F9820`)<br>`Buff.SortedDoubleBufferedBuffList::ClearInvalidElementsIfNotLoop` (`0x6F9560`)<br>`BattleController::RecycleBuffNextFrame` (`0x665470`)<br>`BattleController::_UpdateDelayToRecycleBuffContainer` (`0x675CC0`)<br>`BattleController::_RecycleBuffContainerImmediatelly` (`0x674990`) | Buff 创建 10 步准入拦截、三索引容器维护、逆序结束结算、双趟清场与 `m_isDurableBuff`/下标 `0` 边界、对象池延迟回收 |
| §1 | `Buff::OnStart` (`0x6C7090`)<br>`Buff::OnEnable` (`0x6C4270`)<br>`Buff::OnDisable` (`0x6C4000`)<br>`Buff::OnTick` (`0x6C75A0`)<br>`Buff::OnLateTick` (`0x6C4E40`)<br>`Buff::MarkFinish` (`0x6C18F0`)<br>`Buff::OnFinish` (`0x6C4A00`)<br>`Buff::OnTrigger` (`0x6C7A60`)<br>`Buff::AddDerivedBuffSafe` (`0x6BFD10`)<br>`Buff::_PreprocessDeltaTime` (`0x6CD970`)<br>`Buff::SubtractRemainingTime` (`0x6C9010`)<br>`Buff::ForceSetLifeTimeAndRemainingTime_Unsafe` (`0x6C12D0`)<br>`Buff::_UpdateIsEnabledIfNotFinished` (`0x6CEC30`)<br>`Buff::DecStackCntOrMarkFinish` (`0x6C0AF0`)<br>`Buff::_MarkAttributeDirty` (`0x6CD540`)<br>`Buff::GetValue` (`0x6C15C0`)<br>`Buff::_LoadAttributesModifier` (`0x6CC7C0`) | 生命周期主流程、三段式 `dt` 缩放、外部直接时长改写、`MarkFinish` 5 步同步时序、5 项异常禁用刷新、属性修饰加载与幂等结束 |
| §2 | `Buff.OverrideGroup::Add` (`0x6F9A60`)<br>`Buff.OverrideGroup::_DoAddInternal` (`0x6F9F30`)<br>`Buff.OverrideGroup::_DoUpdateInternal` (`0x6FA390`)<br>`Buff.OverrideGroup::RefreshPriority` (`0x6F9C10`)<br>`Buff.BuffContainer::GetOverrideKeyCandidate` (`0x6DABA0`)<br>`Buff.BuffContainer::EnsureOverrideIndependentKey` (`0x6D8E10`) | 五种 `OverrideType` 仲裁、队列优先级维护与 `^N` 独立覆盖键后缀拼接 |
| §2 | `Buff::_AddStack` (`0x6CA4F0`)<br>`Buff::_DoUpdateStack` (`0x6CB470`)<br>`Buff::_FillRemainingTime` (`0x6CB890`)<br>`Buff::_ExtendRemainingTime` (`0x6CB5B0`)<br>`Buff::CompareTo` (`0x6C0590`)<br>`Buff::_CalculatePriority` (`0x6CAC60`)<br>`Buff::get_validStackCnt` (`0x6D0C60`)<br>`Buff::get_overridableStackCnt` (`0x6D0310`) | 叠层重算、刷新/延长时间、优先级排序及非叠层 `validStackCnt` 返回 `0` 根因 |
| §3 | `EventPool<Int32Enum>::Emit` (`0x4BC1810`)<br>`EventPoolBase.AddOrRemoveSafeCallbackSet::Emit` (`0x6A8BDD0`)<br>`BattleController::get_eventPool` (`0x6790A0`)<br>`Entity::get_eventPool` (`0x747430`)<br>`Entity::EmitEvent` (`0x735F40`)<br>`Buff::_IsActionValid` (`0x6CC4C0`)<br>`Buff::get_enableEventReentryGuard` (`0x6CFBB0`)<br>`Buff::GetEventReentryLimit` (`0x6C14E0`)<br>`Buff::_CreateEventReentryLimits` (`0x6CB000`)<br>`Buff::_OnEventReentryBlocked` (`0x6CD8B0`) | 双层事件总线、迭代安全回调延迟增删、禁用态白名单过滤与分事件重入深度保护 |
| §3 | `Buff.BuffContainer::_CheckBuffsActionValid` (`0x6F1400`)<br>`Buff.BuffContainer::OnOwnerBeforeDead` (`0x6E78C0`)<br>`Buff.BuffContainer::OnOtherResistableBuffStart` (`0x6E65F0`)<br>`Buff.BuffContainer::OnOtherBuffStart` (`0x6E6340`)<br>`Buff.BuffContainer::OnOtherBuffLateEnable` (`0x6E6090`)<br>`Buff.BuffContainer::OnBeforeTrySetHpZero` (`0x6E0EB0`)<br>`Buff.BuffContainer::OnPostTrySetHpZero` (`0x6E9BD0`)<br>`Buff::OnOwnerFinish` (`0x6C5FA0`)<br>`Buff.BuffContainer::OnEntityWillOverlap` (`0x6E3BE0`)<br>`Buff.BuffContainer::OnProjectileSelectTargets` (`0x6EA560`)<br>`Buff.BuffContainer::OnBeforeTrySetEpZero` (`0x6E0C50`)<br>`Buff.BuffContainer::OnEsOverZero` (`0x6E3F40`)<br>`Buff.BuffContainer::OnSandboxOwnerResChanged` (`0x6EA8F0`)<br>`Buff.BuffContainer::OnAutoChessModeChanged` (`0x6DE710`) | `ON_OWNER_BEFORE_DEAD` 预检反杀、新 Buff 交错派发断路、免死不短路与 `consumer` 透传、退场事件序及隐式黑板写入 |
| §4 | `Buff::Reset` (`0x6C7CB0`)<br>`Buff::_LoadActions` (`0x6CC5A0`)<br>`Buff::FetchDuration` (`0x6C0C50`)<br>`Buff::TakeSnapshotToBuffAttribute` (`0x6C91C0`)<br>`BuffDB::TryGetTemplate` (`0xB72740`)<br>`BuffDB::LoadBuffTemplatesIfNot` (`0xB72620`)<br>`TNodeBuffTemplate::ConvertToBuffTemplate` (`0xB67130`)<br>`BuffData::GetOverrideKey` (`0x237C110`)<br>`BuffData::EnsureBuffData` (`0x237C080`)<br>`Blackboard::AssignByPrefix` (`0x23782F0`)<br>`Blackboard::GetFP` (`0x2379BB0`) | 三层黑板合并、前缀剥离、`BuffTemplate` 扁平化装载与属性快照采样 |
| §5 | `Context::TakeSnapshot` (`0x709130`)<br>`Context.ChangeGuard::Dispose` (`0x706030`)<br>`ActionUtil::RunActions` (`0x1299800`)<br>`ActionUtil::CheckExecute` (`0x1298D70`)<br>`Buff::_RunActions` (`0x6CE230`)<br>`Buff::_RunActionsCore` (`0x6CDDB0`)<br>`Nodes.IfElse::Execute` (`0x1219220`) | 上下文 10 组栈压入/回滚、`ActionNode` 严格短路链与 `IfElse` 返回值透传 |
| §5 | `Nodes.Evade::Execute` (`0x11122B0`)<br>`Nodes.EvadeByRemainingRatio::Execute` (`0x11126A0`)<br>`Nodes.Evade::_VerifyModifier` (`0x1111C50`)<br>`Nodes.DamageScale::Execute` (`0x11735C0`)<br>`Nodes.EpDamageScale::Execute` (`0x1176730`)<br>`Nodes.DamageValueModify::Execute` (`0x1175100`)<br>`Nodes.DamageFixedValueResistance::Execute` (`0x1172430`)<br>`Nodes.BlockElementDamage::Execute` (`0x116E880`)<br>`Nodes.BlockDamage::Execute` (`0x116DBA0`) | 闪避独立乘算掷骰、比例缩放、固定减免归零及元素/常规护盾节点语义 |
| §5.4 | `BuffDBUtil::LoadBuffTemplateDirectly` (`0xB717C0`)<br>`TNodeBuffTemplate::ConvertToBuffTemplate` (`0xB67130`)<br>`TNodeBuffTemplate::GetEventToActionMap` (`0xB671D0`)<br>`TNodeBase.TNodeBaseData::FetchDataRef` (`0x12ADEC0`)<br>`TNodeBase.TNodeBaseData::get_portIDPairDict` (`0x12AE670`) | 双源模板顺序合并（常规池优先）、仅自 `OnEventTNodeData` 容错展平节点图与 `"next"` → `"from"` 尾递归收集 |
| §6 | `Buff.BuffContainer::ContainsBuff` (`0x6D79D0`)<br>`Buff.BuffContainer::ContainsBuffFromCertainCardUid` (`0x6D72F0`)<br>`Buff.BuffContainer::TryGetBuffBlackboardValueByBuffKey` (`0x6EF5C0`)<br>`Buff.BuffContainer::TryGetFirstAbnormalFlagSource` (`0x6F0560`)<br>`Buff.BuffContainer::TryGetFirstAbnormalComboSource` (`0x6F02C0`)<br>`Buff.BuffContainer::RemoveOneBuffByKey` (`0x6EE1E0`) | 启用态查询与黑板 `"card_uid"` 过滤差异、黑板最值 `0` 钳制、异常溯源遇无源断路与同帧连删边界 |
