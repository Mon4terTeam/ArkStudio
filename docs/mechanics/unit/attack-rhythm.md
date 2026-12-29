# 攻击节拍、攻速取整与 Spine 同步

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[实体体系与单位状态机](./entity-and-states.md) · [技能系统总览](./skill/index.md) · [Spine 动画逻辑与 .skel 关键帧同步](../special/spine-animation-and-skel.md) · [帧循环与帧内执行序](../engine/frame-loop.md) · [定点数与随机流](../engine/fixed-point-and-rng.md) · [伤害、治疗与元素损伤](../combat/damage.md)

《明日方舟》战斗逻辑运行于固定 **30 Hz** 定点数帧循环（单帧步长 `dt = BattleController.deltaPlayTimeFP`，实机十六进制原始值 **`0x08888800`**，即 `Time.fixedDeltaTime = 0.0333333015` 秒）。由于能力冷却计时器、战斗协程快照与 Spine 骨骼事件派发分布在单帧的不同执行阶段，单位的实际攻击周期受攻速钳制、整帧对齐、双轨接力与打断重置规则共同约束。

---

## 1. 攻击间隔公式与动画倍速

### 1.1 `CalculateAttackInterval` 攻速钳制与运算顺序

`BattleFormula..cctor` 定义攻击速度静态常量：`MIN_ATTACK_SPEED = FP(10)`、`MAX_ATTACK_SPEED = FP(600)`、`ATTACK_SPEED_DIVIDER = FP(100.0f)`。`BattleFormula.CalculateAttackInterval(FP baseAttackTime, FP attackSpeed)` 的精确计算逻辑如下：

```csharp
FP clampedAspd = TSMath.Clamp(attackSpeed, MIN_ATTACK_SPEED /* 10 */, MAX_ATTACK_SPEED /* 600 */);
FP speedRate   = clampedAspd / ATTACK_SPEED_DIVIDER;  // 先做 FP 除法 (clampedAspd / 100)
return baseAttackTime / speedRate;                     // 再做 FP 除法 (baseAttackTime / speedRate)
```

即理论攻击间隔为：

$$\text{attackTime} = \frac{\text{baseAttackTime}}{\text{Clamp}(\text{attackSpeed}, 10, 600) / 100}$$

- **运算顺序**：客户端严格先计算 `clampedAspd / 100`，再以 `baseAttackTime` 相除，而非 `baseAttackTime * (100 / clampedAspd)`；在 `Q32.32` 定点数（`FP`）下，两者在部分攻速下可能相差 1 ULP。
- **双层下限**：属性系统对 `ATTACK_SPEED (7)` 的常规默认下限为 `20`（见 [属性系统与面板乘区](../combat/attributes.md)）；仅当存在范围覆写（`OverrideDataRange`）突破 `20` 时，才会触及公式下限 `10`（理论间隔上限为基准间隔的 `10` 倍，下限为 `1/6` 倍）。

### 1.2 动画倍速与攻速动态变化

`AbstractAnimatedAbility.UpdatePlaybackSpeed` 按下式计算动画缩放比 `m_animScale` 与 Spine 播放倍速 `m_spineAnimSpeed`：

$$\text{animScale} = \max\left(\frac{\text{attackTime}}{\text{animDuration}},\; 0.1\right)$$

- `MIN_ANIM_SCALE = 0.1`，对应常规 Spine 播放倍速上限为 10 倍速；若配置 `_maxAnimScale >= 0`，则受其上限约束；当 `owner.slowDown != 1` 时进一步受 `owner.animSlowDown` 缩放。
- 最终输出至 Spine 的播放倍速为 `(1 / m_animScale) * animSpeed`（全局静态限幅 `Consts.MIN_ANIM_SPEED = 0.01`、`Consts.MAX_ANIM_SPEED = 100`）。
- **中途攻速变化（`OnAttackTimeChanged`）**：当攻速或基础攻击间隔在攻击期间发生变化且 `TimeMode == FROM_ATTACK_SPEED (0)` 时，触发 `DoUpdatePlaybackSpeed(0)` 实时刷新 Spine 播放倍速，并对攻击冷却计时器执行 `PeriodicTimer.ResetButKeepProgress(m_cooldownTimer, newInterval)`——按原剩余冷却比例动态折算新的剩余冷却时间，而非清零或保留绝对秒数。

---

## 2. 冷却计时器、抬手首帧跳过与双轨攻击周期

### 2.1 `PeriodicTimer` 的帧对齐特性

战斗能力冷却（`Ability.m_cooldownTimer`）使用 `PeriodicTimer` 而非保留负余数的 `PrecisePeriodicTimer`（后者用于自然回费与自然回技力，见 [帧循环与帧内执行序](../engine/frame-loop.md)）：
- `PeriodicTimer.Update` 每帧执行 `m_remainingTime -= dt`；当 `m_remainingTime <= 0`（经 `MathUtil.IsZero` 判定）时**直接将剩余时间钳制归零，丢弃小于 1 帧的负溢出余数**。
- 因此，任意不能整除 `1/30 s` 的理论攻击间隔 `attackTime`，其冷却归零时刻都会向上对齐到整帧，产生攻速档位阶梯。

### 2.2 抬手启动冷却与 `IsOnFirstCastFrame` 首帧跳过

在 `AbilityStandard.CastToTarget` 启动一次攻击时，引擎依次执行：
1. `m_cooldownTimer.Reset(waitFirstPeriod: true)`：将剩余冷却设为 `attackTime`（冷却在抬手瞬间即开始计时）；
2. `Ability.StartCastingInternal()`：将 `m_castStartFrameCnt` 记录为当前逻辑帧号 `fixedFrameCnt`；
3. 启动战斗协程 `_DoCast()` 执行前摇、出伤/弹道生成与后摇。

在单逻辑帧的阶段 3（`Entity.OnTick`）中，**状态机更新（`StateMachine.Tick`）先于能力冷却推进（`Ability.OnTick`）执行**，且 `Ability.OnTick` 会跳过满足 `IsOnFirstCastFrame()`（即 `fixedFrameCnt == m_castStartFrameCnt`）的能力：
- 攻击发起的那一帧（第 0 帧）**不会扣除冷却**；
- 从下一逻辑帧（第 1 帧）起，每次阶段 3 才正常执行一次 `m_cooldownTimer.Update(dt)`。

### 2.3 冷却主导（`k + 1` 帧）vs 动画接力（`max(k, animFrames)` 帧）

设冷却归零所需的 `dt` 扣减次数为 $k = \lceil \text{attackTime} / \text{dt} \rceil$。根据动画/后摇结束帧 $m$ 与 $k$ 的相对关系，实际攻击周期分为两条轨道：

| 轨道 | 触发条件 | 帧内推进过程 | 实际帧间隔 |
|---|---|---|---:|
| **冷却主导** | 动画/后摇在第 $k$ 帧之前结束（`animFrames < k`） | 第 `0` 帧阶段 3 状态机发起第 1 击（同帧能力更新跳过扣减）；第 `1..k` 帧能力更新累计扣 `k` 次，第 `k` 帧冷却归零；因该帧状态机更新已先执行完毕，须等到**第 `k+1` 帧状态机更新**才由 `AttackState.OnTick` 发起第 2 击 | **`k + 1` 帧** |
| **动画接力** | 动画/后摇在第 $m \ge k$ 帧的阶段 6.1（战斗协程）结束（此时冷却已在本帧或更早的阶段 3 归零） | 第 `m` 帧战斗协程结束触发回调 `AttackState.<_StartAttack>b__5_0`，检测到 `ability.isReady == true`，**当即在阶段 6.1 发起第 2 击**（写入 `m_castStartFrameCnt = m`）；第 `m+1` 帧阶段 3 因 `m+1 != m` 正常扣除冷却，第 `m+k` 帧冷却归零后再由阶段 6.1 协程接力 | **`max(k, animFrames)` 帧** |

> 以上原地连击与阶段 6.1 动画接力机制仅适用于干员侧 `Character.States.AttackState`：只要攻击范围内存在有效目标，连续攻击全程停留在 `AttackState` 内通过 `_NextAttackOrExit()` 衔接，不会退回 `IdleState`，不存在状态切换带来的额外 1 帧损耗；仅当目标丢失且超过逃逸时间 `m_nextEscapeTime = fixedPlayTime + remainingTime` 时，才切回 `IdleState`。

**敌方攻击态对照（`Enemy.States.AttackState`）**：敌方 `Enemy.States.AttackState`（`OnEnter` `0xAFFF70` / `OnTick` `0xB00290` / `_AttackFinishCallback` `0xB00480`）**不具备**干员侧的原地 `_NextAttackOrExit()` 连击循环与阶段 6.1 动画回调接力机制。敌方单次攻击完成后，`_AttackFinishCallback` 仅通知 `Enemy.OnAfterAttack(ability, isCombat: false, reason)`，`OnTick` 在检测到 `!data.attackAbilityCasted.isCasting` 时必定无条件退回 `MOVE (1)`，随后重新进入 `MoveState` 的移动、阻挡与寻敌判定（详见 [实体体系与单位状态机](./entity-and-states.md)）。

---

## 3. 能力执行管线与前后摇等待策略

### 3.1 `AbilityStandard.<_DoCast>d__91.MoveNext` 状态机流程

能力基础派生树为 `Ability`（`L377629`）→ `AbilityStandard`（`L378402`）→ `EasyToStartAbility`（`L557714`）→ `AbstractAnimatedAbility`（`L557097`）→ `AbstractBasicAttack`（`L548184`）→ `MeleeAttack` / `RangedAttack`。其中 `_DoCast` 协程按 4 个内部状态推进：

```text
State 0（起手）:
  → 遍历 m_behaviours 调用起手回调 → OnEvent(ON_CAST_START=2) → m_isPreCastPhase = true
  → yield return OnWaitForPreDelay()（进入 State 1）
State 1 / 2（出伤与多段循环）:
  → 首次进入 State 1 时：spellCnt = 0，触发 owner.OnBeforeAbilitySpellOn(this)
  → 校验 selectTargetTiming (1/2/3) 刷新目标并执行 ExecuteSpell：
       ├─ DoCastOnTargets → OnCastOnTarget
       │    （执行 ActionNodes / Buffs / Attachments；若 damageMissFlag == true，跳过所有 BuffData.isDamageMissable == true 的 Buff）
       └─ OnOutputAttackOrHeal / OnOutputAttackOrHealEachSpell（触发 SpController 攻击回复；多段攻回仅计首轮 1 次）
  → ++spellCnt；若 CheckAnotherSpell(spellCnt) 为真：yield return OnWaitForTriggerDelta()（进入 State 2 回到循环）
  → 否则：OnEvent(ON_SPELL_END=5)；若 CheckFinished() 未因宿主死亡中止（owner 存活或 _ignoreIfOwnerDead == true），yield return OnWaitForPostDelay()（进入 State 3）
State 3（收尾）:
  → DoFinish(NORMAL_EXIT=0) + BattleController.eventPool.Emit(Event=15, this)
```

`AbilityStandard` 与 `Ability` 在执行管线中存在若干关键边界行为：

- **宿主死亡校验（`AbilityStandard.CheckFinished`，`0x604BD0`）**：当 `isCasting == false` 时直接返回 `true`；否则读取序列化字段 `AbilityStandard._ignoreIfOwnerDead (+0xD0)` 调用 `BattleUtil.ValidAndAlive<Entity>(m_owner, _ignoreIfOwnerDead)`。未通过时立即调用 `FinishIfNot(Ability.FinishReason.OWNER_DEAD = 2, resetCd: false)` 终止协程并返回 `true`。
- **目标更新与 `alwaysIncludeTarget` 绕过校验（`AbilityStandard.UpdateTargets`，`0x608C60`）**：清空 `m_castTargets` 后按 `selectTargetSource` 五路分流（`NONE (0)` 直接短路返回 `true`；`FROM_OWNER (1)`、`INPUT_TARGET (2)`、`INPUT_POINT (3)` 与吸附整数格中心的 `INPUT_GRID_POS (4)` 经 `selector.FindTargets_DISPOSE` 索敌）。随后若 `alwaysIncludeTarget == true` 且 `inputTarget != null && inputTarget.alive` 且结果集尚未包含该目标，当 `m_castTargets.Count > 0` 时先 `RemoveAt(Count - 1)` 挤出末位目标，再将 `inputTarget` 强行追加至末尾——该路径仅校验存活状态，**直接绕过 `TargetSelector.ValidateTarget`**（主目标前摇期间脱离射程、进入隐匿/不可选中或切换地图层，只要存活仍会被强制计入）。
- **空目标双分支（`AbilityStandard.DoOnHasNoTarget`，`0x605610`）**：
  - `allowNoTarget == true`（空放分支）：向 `context.target` 与 `context.mainTarget` 双双压入 `null`，直接执行 `ActionUtil.RunActions(actions, SourceType = 2, this.blackboard)`，忽略传入的 `buffs` 与 `attachments`，返回 `true` 使后续多段循环与后摇继续；
  - `allowNoTarget == false`（失靶中止分支）：立即调用 `FinishIfNot(Ability.FinishReason.TARGET_DEAD = 3, resetCd: false)` 中止本次施放并返回 `false`（触发 `TARGET_DEAD` 冷却裁决并中断剩余多段与后摇）。
- **坐标施放入口并发边界（`AbilityStandard.CastToInputPosition`，`0x604400`）**：除 `CastToTarget` 与 `CastDirectly` 外，该入口**跳过 `isReady`、`isAttached`、`isCasting` 与冷却就绪校验**（仅在 `!allowNoTarget` 时检查 `ValidAndAlive(m_owner)`，`allowNoTarget == true` 时仅判 `m_owner.Lock() != null`），通过前置检查后即重置冷却并直接启动新 `_DoCast` 协程——在冷却或施放期间调用会并发拉起额外的 `_DoCast`。
- **攻击结束事件不跑动作节点（`AbilityStandard.OnAttackFinished`，`0x606990`）**：响应 `Entity.Event.ON_ATTACK_FINISHED_EVENT (20)`，受 `isAttackFinished (+0x135)` 单次触发锁守卫；触发时调用 **`OnEvent(Event.ON_ATTACK_FINISH = 6, runAction: false)`**，因此永不执行 `GetEventActions(6)` 中的 `ActionNode`，仅通知 `m_behaviours[i].OnEvent(6)` 并播放 `ON_ATTACK_FINISH` 音效。
- **PRD 伪随机哈希单布尔锁存（`Ability.GetPRDEntityHash`，`0x60BBA0`）**：通过单一布尔锁存位 `m_isPRDEntityHashAllocated (+0xC1)` 缓存 `m_prdEntityHash (+0xC4)`，不按 `PRDRandomCategory` 分槽。仅当首次调用满足 `owner != null && category == PRDRandomCategory.B_OBJECT_ABILITY (1)` 时，才从 `owner` 分配确定性层级 PRD 哈希；若在 `owner == null`（挂载前/解绑后）或传入其他 `category` 时发生首次调用，将回落至非确定性的 `Object.GetHashCode()` 并永久锁存，直至显式调用 `ResetPRDEntity()` 复位。

### 3.2 事件驱动与定长帧等待（`EasyToStartAbility`）

`EasyToStartAbility` 支持两种前后摇等待分支：
1. **事件驱动（`_waitForAttackEvent = true`）**：`OnWaitForPreDelay` 挂起等待 Spine 动画事件触发的 `Entity.Event.ON_ATTACK_EVENT (19)`，并通过 `WaitForNextEvent(ev, maxWaitingTime)` 设置超时兜底。由于 `CoroutineSimulator.SimulateTick` 位于单帧**阶段 6.1**（战斗协程推进），而 Spine 姿态计算与事件派发位于**阶段 6.3–6.4**，在某一帧阶段 6.4 派发的 `ON_ATTACK_EVENT` 会置位等待标志，由**下一逻辑帧的阶段 6.1** 恢复协程并执行出伤。
2. **定长帧等待（`_waitForAttackEvent = false` 及常规后摇 `OnWaitForPostDelay`）**：调用 `AsyncUtil.WaitForFixedSeconds`，采用**银行家舍入（四舍六入五成双）**将时长换算为整数逻辑帧，且**保底至少 1 帧**：
   $$N = \max\left(1,\; \text{MathUtil.RoundToInt}\left(\frac{\text{time}}{\text{dt}}\right)\right)$$
3. **动态变速影响**：中途攻速变化会立即更新 Spine 播放倍速，因此**事件驱动的前摇会实时变速**（Spine 事件提前或延后触发）；而已进入 `WaitForFixedSeconds` 的固定帧计数**不会在中途重新计算**。

### 3.3 攻击起手命中率掷骰（`damageMissFlag`）

`AbstractBasicAttack.OnCastStart`（`0xF6E900`）在**每次普攻/基础攻击起手（前摇之前）**一次性掷骰，而非按目标或按弹道分别掷骰：
- 通过虚表 Slot 116 调用 **`get_damageType()`** 读取主伤害类型 `DamageType`（而非 `Modifier.SourceAttackType` 类型的 `attackType`）：当 `damageType == DamageType.PHYSICAL (1)` 时读取 `owner.damageHitratePhysical`，当 `damageType == DamageType.MAGICAL (2)` 时读取 `owner.damageHitrateMagical`，其余主伤害类型（`PURE`、`HEAL`、`ELEMENT`、`NONE`）保持默认 `hitrate = 1.0`。该判定**不检查 `extraDamageType`**（例如主伤害为 `PURE` 而 `extraDamageType` 为 `PHYSICAL` 时不触发命中率掷骰）。
- 仅当 `hitrate < 1` 时调用 `BattleController.randomImp.Dice(hitrate)`（纯随机，不走 PRD 伪随机）；`hitrate >= 1` 时**不消耗 RNG 序列**。
- 掷骰结果写入 `Ability.damageMissFlag`（`0xB8`），并在 `AbstractBasicAttack.OnCastEnd`（`0xF6E880`）复位为 `false`。`RangedAttack.CreateProjectile` 将其继承至 `Projectile.damageMissFlag (0x198)`；命中时 `Entity._VerifyAbilityDamageMiss` 拦截并取消伤害（`CancelReason.MISS = 2`），同时 `AbilityStandard.OnCastOnTarget` 跳过所有 `BuffData.isDamageMissable (+0x22) == true` 的附加 Buff（详见 [伤害、治疗与元素损伤](../combat/damage.md)）。非继承 `AbstractBasicAttack` 的纯技能 `ActionNode` 不触发此掷骰。

---

## 4. Spine 动画的逻辑帧推进与批量结算

1. **与渲染帧解耦**：战斗单位的 Spine 动画不通过 Unity 渲染帧 `SpineAnimator.Update` 推进（该函数仅处理视野显隐裁剪与非确定性的 `BakeMuzzleController`）。实际推进发生在阶段 6.3 的 `Unit.OnLateTick` → `SpineAnimator.OnTick(dt)` 与阶段 6.4 的 `SpineAnimatorBatchUpdater.FlushPose()`。
2. **并行姿态计算与主线程顺序派发**：`SpineAnimatorBatchUpdater._ApplyPendingPose`（经 `TryDeferPose` 收集待结算实例）在达到批处理数量阈值时，先禁用事件队列排空，使用 `Parallel.For` 并行计算骨骼姿态（`ApplySpinePose`），随后回到主线程按列表顺序重新启用并调用 `DrainSpineEventQueue()`，通过 `SpineAnimator._OnEvent` 顺序派发 `ON_ATTACK_EVENT (19)`、`ON_ATTACK_FINISHED_EVENT (20)` 等事件。
3. **额外帧合并（`isAdditionalFrame`）**：仅当 `ManualFrameTick` 显式传入额外帧标记置位 `isAdditionalFrame = true`（实测常规 `BattleController.FixedUpdate` 在 `2x` 追帧时**不会**置位 `m_additionalFrame`）且远程配置 `spineTickInAdditionalFrame` 为 `false` 时，`SpineAnimator._TryGetSpineTickDelta` 才会跳过本次骨骼更新并将 `dt` 累加至 `m_skipTickTime`，待非额外帧时一次性以 `dt + m_skipTickTime` 合并推进。

---

## 5. 攻击打断、目标死亡策略与形态切换冷却重置

### 5.1 能力结束原因 `Ability.FinishReason`（`L377617`）

| 值 | 枚举名 | 语义 |
|---:|---|---|
| `0` | `NORMAL_EXIT` | 正常完成（前后摇与出伤全部走完） |
| `1` | `INTERRUPTED` | 被控制、切换技能状态或节点强制打断 |
| `2` | `OWNER_DEAD` | 施法者退场/死亡 |
| `3` | `TARGET_DEAD` | 前摇/施法期间目标死亡或失效 |
| `4` | `PALSY` | 被麻痹层数打断 |

### 5.2 各打断与切换场景下的冷却处理

| 场景 | 触发路径 | 对攻击冷却（`m_cooldownTimer`）的影响 |
|---|---|---|
| **常规受控打断**（晕眩/冻结/麻痹等） | `Ability.InterruptIfNot()` → `DoFinish(INTERRUPTED=1, resetCd=false)` | **保留当前冷却进度**，不重置也不清零 |
| **前摇期目标死亡打断** | `Ability.FinishIfNot(TARGET_DEAD=3, resetCd=false)` → `EasyToStartAbility._CheckNeedResetCooldown` | 若剩余冷却落入配置的容差策略（`HALF_FRAME` / `ONE_FRAME` / `EPSILON`），则 `Reset(false)` **清零冷却**；否则保留当前冷却 |
| **节点 `InterruptCharacterAttack`**（`_resetCD = true`） | `Ability.UpdateCooldownWhenFinish(1, true)` | 调用 `Reset(true)`，**重新进入满额冷却** |
| **节点 `InterruptCharacterAttack`**（`_resetAndClearCD = true`） | `Ability.ResetCooldown(false)` | 调用 `Reset(false)`，**冷却直接清零** |
| **切换 `UnitMode` 形态** | `Unit.SwitchMode` → `InactiveMode` → `ActivateMode` → `OnSwitchMode` | 旧形态能力解绑中止，新形态能力重新挂载，且若 `restartFSM == true` 则状态机执行 `Stop` + `Start` 重启 |
| **进出 `SkillState`** | `AttackState.OnExit` 调用 `InterruptIfNot()` | 中断当前普攻动作，但 `SkillState` 本身**不清零普攻冷却**（除非技能同步切换 `UnitMode` 或执行 `_resetAndClearCD` 节点） |

---

## 6. 数值算例

### 6.1 `baseAttackTime = 1.00s` 在不同攻速下的帧间隔

按实机 `dt = 0x08888800`（`0.0333333015s`）在 Q32.32 定点数上计算：

| 攻速（`ASPD`） | `attackTime`（`FP`） / 帧比值 | 冷却归零帧数 `k` | 冷却主导（`k + 1`） / 动画接力（`animFrames = k`） |
|---:|---|---:|---|
| `100` | `1.000000s`（`30.000` 帧） | `30` 帧 | `31` 帧 / `30` 帧 |
| `105` | `0.952381s`（`28.571` 帧） | `29` 帧 | `30` 帧 / `29` 帧 |
| `107` | `0.934579s`（`28.037` 帧） | `29` 帧 | `30` 帧 / `29` 帧 |
| `110` | `0.909091s`（`27.273` 帧） | `28` 帧 | `29` 帧 / `28` 帧 |
| `111` | `0.900901s`（`27.027` 帧） | `28` 帧 | `29` 帧 / `28` 帧 |
| `112` | `0.892857s`（`26.786` 帧） | `27` 帧 | `28` 帧 / `27` 帧 |

上表中 `ASPD = 105` 与 `107` 的冷却归零帧数 `k` 同为 `29`；`ASPD = 110` 与 `111` 同为 `28`；提升至 `112` 时 `k` 降至 `27`。

### 6.2 慢速单位逐帧追踪（`baseAttackTime = 2.80s`，`ASPD = 100`，动画 `1.0s`）

- **第 0 帧**：阶段 3 状态机更新发起第 1 击（`rem = 2.80s`，`m_castStartFrameCnt = 0`）；同帧随后的能力冷却推进因 `IsOnFirstCastFrame() == true` 跳过冷却扣减。
- **第 1 ~ 30 帧**：阶段 3 能力冷却推进累计扣除 30 次 `dt`；第 30 帧阶段 6 动画结束时 `rem ≈ 1.80s > 0`，干员留在 `AttackState` 等待（不退回 `IdleState`）。
- **第 84 帧**：阶段 3 状态机更新时冷却仍大于 0；随后的能力冷却推进扣除第 84 次 `dt` 后 `rem` 钳制归零，冷却就绪。
- **第 85 帧**：阶段 3 状态机更新检测到 `ability.isReady == true`，立即发起第 2 击。实际攻击间隔为 `85` 帧（约 `2.833s`）。

---

## 7. 枚举与数据结构字段偏移

- **`Torappu.Battle.Ability.Category`**（`L377607`）：`NONE = 0`, `PASSIVE = 2`, `ACTIVE = 4`。
- **`Torappu.Battle.Ability.FamilyGroup`**（`L377577`）：`ATTACK = 0`, `COMBAT = 1`, `SKILL = 2`, `TALENT = 3`, `GENERAL = 4`, `E_NUM = 5`。
- **`Torappu.Battle.Abilities.AbstractAnimatedAbility.TimeMode`**（`L557086`）：`FROM_ATTACK_SPEED = 0`, `FROM_ANIMATION = 1`, `SPECIFIED = 2`, `LOAD_FROM_BLACKBOARD = 3`。
- **`Torappu.Battle.Ability`**（`L377629`）：`0x28 _selector`、`0x50 m_owner`、`0x60 m_isCasting`、`0x64 m_castStartFrameCnt`、`0x70 m_cooldownTimer (PeriodicTimer)`、`0x88 blackboard`、`0xB8 <damageMissFlag>k__BackingField`、`0xBC <abilityFinishReason>k__BackingField`、`0xC1 m_isPRDEntityHashAllocated`、`0xC4 m_prdEntityHash`。
- **`Torappu.Battle.AbilityStandard`**（`L378402`）：`0xD0 _ignoreIfOwnerDead`、`0xD8 m_castTargets`、`0x135 isAttackFinished`。
- **`Torappu.Battle.Abilities.AbstractAnimatedAbility`**（`L557097`）：`0x180 _timeMode`、`0x1B8 _cooldown`、`0x1C8 _preDelay`、`0x1CC _escapeTime`、`0x1E0 _maxAnimScale`、`0x1E8 m_preDelay (FP)`、`0x1F0 m_attackTime (FP)`、`0x1F8 m_animScale`、`0x1FC m_spineAnimSpeed`。

---

## 8. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `BattleFormula::CalculateAttackInterval(FP, FP)` (`0x6B9530`)<br>`BattleFormula::.cctor` (`0x6BB340`) | `[10, 600]` 攻速钳制与先除 100 再除间隔的定点顺序 |
| §1 | `AbstractAnimatedAbility::UpdatePlaybackSpeed` (`0xFC1020`)<br>`AbstractAnimatedAbility::OnAttackTimeChanged` (`0xFC0870`) | `MIN_ANIM_SCALE = 0.1`、播放倍速与中途变速按比例折算冷却 |
| §2 | `PeriodicTimer::Update` (`0x1E4AD70`)<br>`PeriodicTimer::Next` (`0x1E4A6F0`)<br>`PeriodicTimer::get_isReady` (`0x1E4AF50`)<br>`PeriodicTimer::ResetButKeepProgress` (`0x1E4A810`) | 归零钳制、`MathUtil.IsZero` 与变速进度折算 |
| §2 | `PrecisePeriodicTimer::UpdateMultiple` (`0x1E4B920`)<br>`PrecisePeriodicTimer::Update` (`0x1E4BA40`)<br>`PrecisePeriodicTimer::Next` (`0x1E4B870`)<br>`PrecisePeriodicTimer::get_isReady` (`0x1E4BB90`) | 保留负溢出、`rem += period`、无长期帧漂移对照基准 |
| §2 | `AbilityStandard::CastToTarget` (`0x6046B0`)<br>`Ability::StartCastingInternal` (`0x60CA30`)<br>`Ability::IsOnFirstCastFrame` (`0x60BE30`)<br>`Ability::get_isReady` (`0x60DD50`)<br>`Ability::OnTick` (`0x60C280`) | 抬手启动冷却、`m_castStartFrameCnt` 记录与首帧跳过扣减 |
| §2 | `Character.States.AttackState::OnEnter` (`0xADEB40`)<br>`Character.States.AttackState::OnTick` (`0xADEF30`)<br>`Character.States.AttackState::OnExit` (`0xADED30`)<br>`Character.States.AttackState::_StartAttack` (`0xADF7C0`)<br>`Character.States.AttackState::_NextAttackOrExit` (`0xADF680`)<br>`Character.States.AttackState::<_StartAttack>b__5_0` (`0xADF200`)<br>`Enemy.States.AttackState::OnEnter` (`0xAFFF70`)<br>`Enemy.States.AttackState::OnTick` (`0xB00290`)<br>`Enemy.States.AttackState::_AttackFinishCallback` (`0xB00480`) | 干员冷却主导（`k+1`）与阶段 6.1 动画接力（`max(k, animFrames)`）双轨模型；敌方无原地连击与回调接力，单次攻击结束无条件退回 `MOVE (1)` |
| §3 | `AbilityStandard::<_DoCast>d__91::MoveNext` (`0x6331D0`)<br>`AbilityStandard::ExecuteSpell` (`0x605C40`)<br>`AbilityStandard::DoCastOnTargets` (`0x604F10`)<br>`AbilityStandard::OnCastOnTarget` (`0x607020`)<br>`AbilityStandard::CheckFinished` (`0x604BD0`)<br>`AbilityStandard::UpdateTargets` (`0x608C60`)<br>`AbilityStandard::DoOnHasNoTarget` (`0x605610`)<br>`AbilityStandard::CastToInputPosition` (`0x604400`)<br>`AbilityStandard::OnAttackFinished` (`0x606990`)<br>`Ability::GetPRDEntityHash` (`0x60BBA0`) | 能力起手、多段出伤、攻回触发与 `isDamageMissable` Buff 跳过；`_ignoreIfOwnerDead` 宿主死亡中止；`alwaysIncludeTarget` 末位挤出与校验绕过；空目标双分支；`CastToInputPosition` 跳过就绪校验并发拉起；`ON_ATTACK_FINISH (6)` `runAction: false`；PRD 哈希单布尔锁存 |
| §3 | `EasyToStartAbility::<OnWaitForPreDelay>d__20::MoveNext` (`0xFCDE30`)<br>`EasyToStartAbility::<OnWaitForPostDelay>d__21::MoveNext` (`0xFCD6E0`)<br>`EasyToStartAbility::<WaitForNextEvent>d__19` (`0xFCE6B0`)<br>`AsyncUtil::WaitForFixedSeconds(FP)` (`0x694010`)<br>`AsyncUtil::WaitForFixedSeconds(float)` (`0x693EC0`)<br>`CoroutineSimulator::SimulateTick` (`0x691460`) | 事件驱动等待与银行家舍入定长帧（保底 1 帧）、协程快照推进 |
| §3 | `AbstractBasicAttack::OnCastStart` (`0xF6E900`)<br>`AbstractBasicAttack::OnCastEnd` (`0xF6E880`)<br>`MeleeAttack::get_damageType` (`0xF800A0`)<br>`RangedAttack::get_damageType` (`0xF9B110`)<br>`Entity::get_damageHitratePhysical` (`0x7466F0`)<br>`Entity::get_damageHitrateMagical` (`0x746650`)<br>`RangedAttack::CreateProjectile` (`0xF991B0`)<br>`RangedAttack::OnCastOnTarget` (`0xF9A1A0`) | 起手按 `get_damageType()`（Slot 116，不检查 `extraDamageType`）判定物理/法术命中率掷骰写入 `damageMissFlag` 与弹道继承 |
| §4 | `Unit::OnLateTick` (`0xB46280`)<br>`SpineAnimator::OnTick` (`0x645810`)<br>`SpineAnimator::_TryGetSpineTickDelta` (`0x64A1B0`)<br>`SpineAnimator::ApplySpinePose` (`0x6427C0`)<br>`SpineAnimator::Update` (`0x648950`)<br>`SpineAnimator::_OnEvent` (`0x649350`) | 阶段 6.3 逻辑帧推进、`isAdditionalFrame` 跳帧合并与渲染解耦 |
| §4 | `SpineAnimatorBatchUpdater::TryDeferPose` (`0x63FEC0`)<br>`SpineAnimatorBatchUpdater::FlushPose` (`0x63FB30`)<br>`SpineAnimatorBatchUpdater::_ApplyPendingPose` (`0x6401B0`) | 阶段 6.4 并行姿态计算与主线程顺序派发事件 |
| §5 | `Ability::InterruptIfNot` (`0x60BDA0`)<br>`Ability::FinishIfNot` (`0x60B580`)<br>`Ability::UpdateCooldownWhenFinish` (`0x60CF30`)<br>`EasyToStartAbility::_CheckNeedResetCooldown` (`0xFCBD30`) | `FinishReason (0..4)` 处理与目标死亡冷却容差策略 |
| §5 | `Nodes.InterruptCharacterAttack::Execute` (`0x1116510`)<br>`Unit::SwitchMode(UnitMode, bool, bool, bool)` (`0xB49660`)<br>`Unit::InactiveMode` (`0xB445B0`)<br>`Unit::ActivateMode` (`0xB409F0`)<br>`Unit::OnSwitchMode` (`0xB47130`) | `_resetCD` vs `_resetAndClearCD`、形态切换解绑重挂与重启状态机 |
