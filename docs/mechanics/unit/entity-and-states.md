# 实体体系与单位状态机

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[敌人机制](./enemy.md) · [召唤物、装置与友方机制](./token-and-trap.md) · [天赋体系与模组装配](./talents-and-equips.md) · [攻击节拍、攻速取整与 Spine 同步](./attack-rhythm.md) · [技能系统总览](./skill/index.md) · [帧循环与帧内执行序](../engine/frame-loop.md) · [异常状态与抵抗](../status/abnormal-states.md) · [术语表](../GLOSSARY.md)

《明日方舟》战斗场景中的行动主体由 `VisualObject → BObject → Entity → Unit → Character / Enemy / Token / Trap` 继承体系构成，并通过层级有限状态机 `HierachyStateMachine`、`UnitMode` 多形态容器与假死重生链路驱动单位从部署生成、索敌交战、受控打断到退场回收的完整生命周期。

---

## 1. 实体继承体系与职责分层

### 1.1 继承层级与字段职责

![战斗实体继承体系](../diagrams/core-06-entity-hierarchy.svg)

| 层级类（[dump.cs](../assets/il2cpp/dump.cs)） | 实现接口 / 基类 | 核心字段与职责 |
|---|---|---|
| `VisualObject` | 引擎渲染/坐标基类 | 提供场景节点与本地坐标赋值基础设施 |
| `Torappu.Battle.BObject`（`L389536`） | `VisualObject`、`IComparable<BObject>`、`IReusableObject`、`IPRDRandomEntity` | 管理全战斗唯一无符号编号 `instanceUid`（`0x18`）、阵营 `side`（`SideType`：`ALLY=1, ENEMY=2, NEUTRAL=4`）、`playerSide`（`0x20`）、生命周期标志 `inited`（`0x24`）/ `borned`（`0x25`）/ `isDisappeared`（`0x26`）；提供对象池钩子 `OnAllocate` / `OnRecycle`、`Born`、`BObject.CompareTo`（按 `instanceUid` 升序）及逻辑帧入口 `OnTick(FP)` / `OnLateTick(FP)` |
| `Torappu.Battle.Entity`（`L397669`） | `BObject`、`IComparable<Entity>`、`IGraphicFollowSource` | 持有状态机 `m_stateMachine`（`0x38`）、核心资源 `m_hp`（`0x40`）/ `m_es`（`0x48`）/ `m_sp`（`0x50`，`ObscuredFP`）/ `m_epArray`（`0x80`）、重生次数 `m_respawnCnt`（`0x78`）、属性集 `m_attributes`（`0xB0`）、事件池 `m_eventPool`（`0xB8`）、能力列表 `m_abilities`（`0xE0`）、技力控制器 `m_spController`（`0xF8`）、元素损伤控制器 `m_epController`（`0x100`）、Buff 容器 `buffContainer`（`0x168`）与负血量槽 `minusHp`（`0x180`） |
| `Torappu.Battle.Unit`（`L467331`） | `Entity`、`IEffectSource`、`IProjectileSource`、`IAbilitySource`、`ITalentOwner` 等 | 统一干员与敌人的可视化和战斗壳层，持有动画控制器 `_animator`（`0x1A0`）、多形态数组 `_modes`（`0x1A8`）、常驻能力 `_commonAbilities`（`0x1B0`）、麻痹控制器 `m_palsyController`（`0x1F8`）、当前形态 `m_currentMode`（`0x210`）、动态覆盖能力 `m_overrideAttack`（`0x218`）/ `m_overrideTrigger`（`0x220`）/ `m_overrideCombat`（`0x228`）与天赋列表 `talents`（`0x280`） |
| `Torappu.Battle.Character`（`L458776`） | `Unit`、`IBuildable`、`ILocatable`、`IBlocker` | 我方干员实体，持有替换钩子 `m_replacement`（`0x3E0`）、主技能 `m_skill`（`0x3E8`）、技能数据 `m_skillData`（`0x3F0`）、替身重生数据 `m_rebornData`（`0x3F8`）、屏障上限倍率 `m_maxEsRatio`（`0x450`）与阻挡管理器 `m_blockManager`（`0x540`） |
| `Torappu.Battle.Token`（`L466503`） | `Character` | 复用干员部署、技能与攻击状态机，扩展实体分类 `EntityCategory`（`DEFAULT=1, TRAP_OR_ITEM=2, OBSTACLE=4`）与地块属性改写（支持按形态改写地块高度类型、阻挡通行与阵营归属） |
| `Torappu.Battle.Trap`（`L466906`） | `Token` | 地图装置实体，支持可否撤回（`_withdrawable`）、受击范围 `_hitRangeId`（`0x5C0`）、按地块同步 SP（`_syncSpViaTiles`）、装置隐藏与固定静止检测（`IsStayStill`）及动态切换阵营（`SwitchSide`） |
| `Torappu.Battle.Enemy`（`L462099`） | `Unit`、`IMovable`、`ILocatable`、`IBlocker`、`IPathCostProfileProvider` | 敌方单位实体，通过 `Enemy.AttackWrapper`（选择主攻或 `EnemySkill`，`0x20 m_curSkill`、`0x28 m_curAbility`）与 `Enemy.CombatWrapper`（处理被阻挡近战与技能替换，`0x18 m_pickedAbility`、`0x20 m_pickedSkill`）调度攻击；另持有技能数组 `m_allSkills`（`0x490`）、重生数据 `m_rebornData`（`0x498`）、恐惧/诱导控制器 `m_fearController`（`0x418`）/ `m_attractController`（`0x420`） |

### 1.2 出生六步时序与落位单次守卫

1. **`Unit.OnBorn` 六步严格执行序**：单位入场出生时，`Unit.OnBorn` 依次推进 6 个阶段：
   1. 基类 `Entity.OnBorn`：启动状态机 `m_stateMachine.Start(defaultState)` → 派发 `Entity.Event.ON_BORN (0)` → 调用 **`buffContainer.OnOwnerBorn()`**；
   2. `BattleController.RegisterUnit(this)`（将实体注册至全局战斗单位表）；
   3. `AttachCommonAbilities()`（挂载 `_commonAbilities` 常驻能力）；
   4. `AttachRootDynamicAbilities()`（挂载 `m_rootDynamicAbilities` 根动态能力）；
   5. `BattleController.OnUnitBorn(this)`（触发全局 `BattleEvent.ON_UNIT_BORN = 5`）；
   6. **`buffContainer.OnOwnerPostBorn()`**。
   - **可见性边界**：在 `OnOwnerBorn` 触发时点，该单位**尚未注册至 `BattleController` 单位列表，且常驻能力与根动态能力均未挂载**；凡需要通过全局单位表检索自身或依赖常驻/动态能力已就绪的逻辑，须延后至 `OnOwnerPostBorn` 或落位阶段生效。
2. **`Entity.OnLocate` 单次守卫**：`Entity.OnLocate` 以 `m_isLocated` 作为单次执行守卫——仅当 `!m_isLocated` 时置 `m_isLocated = true`，遍历当前已挂载的 `m_abilities` 逐一回调 `OnOwnerLocate`，最后派发 `Entity.Event.ON_LOCATE (3)`。在对象池回收触发 `Entity.OnReset` 清零 `m_isLocated` 之前，整个生命周期最多执行一次。

### 1.3 朝向控制、转向死区与视觉/逻辑朝向解耦

- **普通转向复用 `canMove`（`Entity.FaceTo`）**：`Entity.FaceTo(Vector2 dir, bool force, bool idle)` 先校验 `isFixedRotation`，非固定朝向时再内联判断 `canMove`（`!isStunned && !UNMOVABLE(13) && !UNMOVABLE_PRIVATE(22) && !isFrozen && !isLevitate`）；仅当 `(canFace | force)` 成立时才更新 `m_faceTo` 并触发 `OnFaceChanged`。因此**束缚（`UNMOVABLE = 13`）与自缚（`UNMOVABLE_PRIVATE = 22`）同样阻断普通非强制转向**，而 `force == true` 同时穿透固定朝向与全部硬控/束缚。
- **`0.2` 格目标转向死区（`Entity.FaceToTarget`）**：`Entity.FaceToTarget(Vector2 targetMapPos, bool force, bool idle)` 硬编码距离平方阈值 `FACE_TO_TARGET_MIN_DISTANCE_SQR = 0.04f`（即欧氏距离 `<= 0.2` 格）。当目标与自身距离落入该死区时直接返回，**即便 `force == true` 也不会触发转向**。
- **视觉朝向与逻辑四向解耦（`Unit.OnFaceChanged`）**：基类 `Entity.OnFaceChanged` 会调用 `SetBodyDirection` 修改逻辑四向 `m_direction` 并通知 `BuffContainer.OnBeforeDirectionChange` / `OnDirectionChanged`；但 **`Unit.OnFaceChanged` 覆写该虚方法时未调用基类实现**，仅转发给 `animator.OnFaceChanged` 驱动模型翻转。因此所有干员与敌人执行 `FaceTo` **仅更新视觉朝向 `m_faceTo`，绝不改变逻辑四向 `m_direction` 或触发 Buff 方向变更回调**；只有显式调用 `SetBodyDirection(Direction dir, bool force)` 才会修改逻辑四向（当 `force == true` 且 `dir == m_direction` 时，仅刷新 Transform 朝向并触发虚方法 `OnDirectionChanged()`，跳过 `BuffContainer` 方向回调）。

### 1.4 实体级 Buff 与技力边界行为

- **`Entity.AddBuffsToIdList` 的 `sourceProjectile` 透传分支**：该方法签名为 `AddBuffsToIdList(idList, data, source, ability, extraBlackboard, extraBlackboard2, sourceProjectile)`。当 `idList != null` 时正常将 `sourceProjectile` 透传给 `Entity.AddBuff`；但当 **`idList == null`** 时，内部调用 `Entity.AddBuff` 的弹道来源参数固定传入 `null`，不透传调用方传入的 `sourceProjectile`。
- **`Entity.UpdateSpData` 无条件覆写 `Entity.maxSp`**：入口直接读取新 `spData.maxSp`（`spCost * maxChargeTime`）并无条件写入 `Entity.set_maxSp(value)`，不受 `onlyUpdateSpCost` 参数门控，随后才将 `onlyUpdateSpCost` 透传给 `m_spController.UpdateSpData`。因此即使 `onlyUpdateSpCost == true`，宿主 `Entity.maxSp` 及 `Entity.DoSetSpInternal` 的 `[0, maxSp]` 上限钳制也会立即同步更新。

---

## 2. 单位状态机与流转规则

![Unit 单位状态机流转总览](../diagrams/core-06-unit-statemachine.svg)

### 2.1 状态机基础调度

战斗状态机基于 `HierachyStateMachine<StateType, DataType, BlackboardType>`（继承自 `Torappu.StateMachine`，`L198124`）：
1. 在 `Entity.OnTick` 中驱动当前激活状态的 `OnTick(FP deltaTime)`；
2. 状态切换通过 `SwitchState` 写入 `m_pendingQueue` 排队，按序调用旧状态 `OnExit` 与新状态 `OnEnter`；
3. 任意出栈/切出请求均受目标状态的 `CheckSwitchOut(int nextState)` 守卫控制（如 `DeadState`、`DyingState`、`RebornState` 及各类硬控状态对退场或高优先级状态的放行约束）；
4. 实体退场时（`Entity.FinishMe`）立即调用 `StateMachine.Stop()` 并将 `isAlive` 置为 `false`，同帧快照内的后续 `Entity.OnTick` 将在状态机检查处跳过动作执行（见 [帧循环与帧内执行序](../engine/frame-loop.md)）。

### 2.2 `Character.States.State` 与 `Enemy.States.State` 全量枚举

- **`Character.States.State`**（`L458005`，共 15 个枚举值）：

| 值 | 枚举名 | 说明 |
|---:|---|---|
| `-1` | `TERMINAL` | 状态机终止态 |
| `0` | `DEFAULT` | 默认初始占位态 |
| `1` | `IDLE` | 待机态（周期检查攻击/近战目标与自动技能） |
| `2` | `ATTACK` | 常规索敌攻击态 |
| `3` | `COMBAT` | 阻挡近战攻击态 |
| `4` | `SKILL` | 技能释放/持续态 |
| `5` | `STUN` | 晕眩态 |
| `6` | `DEAD` | 死亡退场态（持续 `CHARACTER_DEAD_TIME = 1` 秒后回收） |
| `7` | `BORN` | 部署出生态（基准时长 `CHARACTER_BORN_TIME = 1` 秒） |
| `8` | `DISAPPEAR` | 隐身/退隐中立态 |
| `9` | `FROZEN` | 冻结态 |
| `10` | `REBORN` | 假死重生等待态 |
| `11` | `DYING` | 重伤倒计时态（对应 `ba.dying`） |
| `12` | `DIALOG` | 剧情对话锁定态 |
| `13` | `DOZE` | 小睡/睡眠控制态 |

- **`Enemy.States.State`**（`L460304`，共 18 个枚举值）：

| 值 | 枚举名 | 说明 |
|---:|---|---|
| `-1` | `TERMINAL` | 状态机终止态 |
| `0` | `DEFAULT` | 默认初始占位态 |
| `1` | `MOVE` | 沿路径/游标移动态 |
| `2` | `ATTACK` | 常规索敌攻击态 |
| `3` | `COMBAT` | 被阻挡近战交战态 |
| `4` | `STUN` | 晕眩态 |
| `5` | `DEAD` | 死亡态（持续 `ENEMY_DEAD_TIME = 1` 秒） |
| `6` | `BORN` | 出生态（基准时长 `ENEMY_BORN_TIME = 1` 秒） |
| `7` | `REACH_EXIT` | 抵达蓝门/保护目标点退场态 |
| `8` | `REBORN` | 假死/转阶段重生等待态 |
| `9` | `UNBALANCE` | 推拉失衡位移态 |
| `10` | `FALLDOWN` | 坠坑/地形跌落击杀态 |
| `11` | `DISAPPEAR` | 消失态 |
| `12` | `BLINK` | 闪现位移态 |
| `13` | `FROZEN` | 冻结态 |
| `14` | `LEVITATE` | 浮空受控态 |
| `15` | `DIALOG` | 剧情对话锁定态 |
| `16` | `PALSY` | 麻痹打断态 |

### 2.3 关键状态流转与异常打断边界

1. **出生预置跳过（`Character.States.BornState.OnEnter`）**：对开局预置于地图上的单位跳过出生动画与等待，直接切入 `DIALOG(12)` 或 `IDLE(1)`。
2. **近战阻挡抢占（`Character.States.AttackState.OnTick` / `_CheckSwitchToCombat`）**：处于 `ATTACK(2)` 时，由 `Character.States.AttackState._CheckSwitchToCombat`（`0xADF3D0`）统一判断是否切入 `COMBAT(3)`——方法内部先检验 `data.hasReplacement && data.attack.isCasting`，仅当携带替换能力（如强力击）且正在施法时返回 `false` 予以保护；对于无替换能力的普通普攻，即便正处于 `attack.isCasting == true` 施法中，只要捕获到近战阻挡目标（`_FetchCombatTarget() != null`），仍会优先抢占切入 `COMBAT(3)`。
3. **敌方攻击态流转边界（`Enemy.States.AttackState`）**：与干员侧 `Character.States.AttackState` 不同，敌方 `Enemy.States.AttackState` 不具备原地连击循环与动画回调接力：
   - **入态（`OnEnter` `0xAFFF70`）**：若 `data.isDialogTarget == true`，先折返 `MOVE(1)`（由 `MoveState.OnTick` 切入 `DIALOG(15)`）；仅当从 `DEFAULT(0)` 或 `TERMINAL(-1)` 进入（`lastState <= 0`）时才调用 `_SearchAttackTarget()`，从 `MOVE(1)` / `COMBAT(3)` 切入时直接沿用上游目标调用 `attackWrapper.Cast`。若上述任一步早退并切回 `MOVE(1)`，则跳过 `Unit.OnStartAttack()`，但紧随其后的出态回调 `OnExit`（`0xB00150`）仍会无条件调用 `Unit.OnFinishAttack()`（且在 `attackAbilityCasted != null` 时调用 `InterruptIfNot()`）。
   - **帧步进与结束（`OnTick` `0xB00290` / `_AttackFinishCallback` `0xB00480`）**：攻击期间仅受 4 级硬控按序抢占——浮空 `isActuallyLevitate`（`LEVITATE=14`）> 晕眩 `isStunned`（`STUN=4`）> 冻结 `isFrozen`（`FROZEN=13`）> 麻痹 `isPalsying`（`PALSY=16`）；中途**不检查** `isDialogTarget`、阻挡切近战（`COMBAT`）、恐惧（`isFeared`）或诱导（`isAttracted`）。`_AttackFinishCallback` 仅通知 `Enemy.OnAfterAttack(ability, isCombat: false, reason)` 而不续打下一击，每次施法完毕（`!data.attackAbilityCasted.isCasting`）均无条件退回 `MOVE(1)`。
4. **技能态受控打断（`Character.States.SkillState.OnTick`）**：每帧检测 `!canUseAbility && !skill.canContinueInAbnormal`（结合技能侧 `stateUninterruptible` / `_canUseInAbnormalState` / `_keepSkillStateWhenStunned`），条件满足时立即中断技能并切回 `IDLE(1)`，同时递减 `m_remainingEscapeTime`。
5. **异常状态统一抢占**：`Character.States.BasicState.ShouldSwitchToAbnormalState` 及各状态 `CheckSwitchOut` 统一读取实体的异常状态掩码，优先顺序与免疫规则见 [异常状态与抵抗](../status/abnormal-states.md)。

### 2.4 重伤状态（`DyingState` / `ba.dying`）

`Character.States.DyingState`（对应 `Character.States.State.DYING = 11` 及虚属性 `Unit.isInDyingState`）承接官方战斗词条「重伤」（`ba.dying`，主要见于保全派驻与联机模式 `character_dying` / `cooperate_player[dying]` 模板）：
- 单位进入重伤后移速下降且不可阻挡，进入限时倒计时（标准描述为 `10` 秒后自然死亡/强撤）；
- 倒计时期间被击杀将使击杀者回复数点技力；若在限定时间内满足复活条件，则可经重生恢复战斗。

---

## 3. `UnitMode` 形态系统与形态切换

每个 `Unit` 通过 `UnitMode[] _modes`（`0x1A8`）管理多套战斗形态，并在 `m_currentMode`（`0x210`）记录当前激活实例。

### 3.1 `UnitMode` 封装结构（`L468449`）

单个 `UnitMode` 封装了该形态独立的战斗组件与表现配置：
- **攻击与触发**：`_combat`（`0x38`，近战/阻挡普攻 `Ability`）、`_attack`（`0x40`，常规索敌普攻 `Ability`）、`_attackTrigger`（`0x48`，`TargetTrigger`）。
- **范围显示**：`_rangeToShow`（`0x58`，展示范围 `TargetSelector`）与 `_extraRangesToShow`（`0x60`）。
- **被动与天赋**：`_generalAbilities`（`0x68`，该形态专属被动/光环能力）与 `talents`（`0xC8`，绑定至该形态的 `BasicTalent[]`）。
- **动画与挂接**：`_animatorHooker`（`0x20`，`UnitAnimatorHooker`，控制该形态下的动画名替换或禁切规则）以及 `_overrideStartEffect` / `_overrideDeadEffect`。

### 3.2 `SwitchMode` 切换流程

形态切换由 `Unit.SwitchMode`（提供 3 个重载：`SwitchMode(int index, bool restartFSM)`、`SwitchMode(int index, bool force, bool isInit, bool restartFSM)` 及底层 `SwitchMode(UnitMode nextMode, bool force, bool isInit, bool restartFSM)`）驱动，常见触发来源包括切换类技能 `ToggleSkill._DoSwitchMode` 与假死重生 `RebornData.modeIndex`：
1. 调用 `Unit.InactiveMode(lastMode)` 解绑并中止旧形态下的能力与 `TargetTrigger`；
2. 更新 `m_currentMode` 并调用 `Unit.ActivateMode(nextMode, lastMode, isInit)` 激活新形态节点、挂载新形态 `_attack` / `_combat` / `_generalAbilities` 与对应天赋；
3. 触发虚钩子 `Unit.OnSwitchMode(next, last, restartFSM)` 刷新范围与动画；
4. 若 `restartFSM == true`，则对 `m_stateMachine` 执行 `Stop` + `Start` 重启状态机（见 [攻击节拍、攻速取整与 Spine 同步](./attack-rhythm.md) 关于冷却清理的联动说明）。

### 3.3 动态普攻与近战覆写（`OverrideAttack` / `OverrideCombat`）

`Unit.OverrideAttack` 与 `Unit.OverrideCombat` 分别写入单指针槽位 `m_overrideAttack (0x218)` / `m_overrideTrigger (0x220)` 与 `m_overrideCombat (0x228)`，**不维护历史栈**：
- **写入（`isClear == false`）**：无条件覆盖写入新能力/触发器，原槽位引用直接丢失（后写胜出）；
- **清除（`isClear == true`）**：仅当当前槽位对象与待清除的 `ability` 引用相等时才置为 `null`。

因此当两个来源（如天赋与技能/环境 Buff）先后覆写同一单位的普攻或阻挡近战时，后写者 B 覆盖先写者 A；若 B 先于 A 结束，清除槽位后单位**直接回退到当前 `UnitMode` 的基础 `_attack` / `_combat`，先写者 A 的覆写不会自动恢复**；若 A 先结束，则因引用不等守卫不会误清 B。

---

## 4. 生命归零、假死与重生链路

当属性管线 `SetHpInternal` 检测到单位 `m_hp <= 0` 时（见 [伤害、治疗与元素损伤](../combat/damage.md)），触发 `Unit.OnHpZero(noSource, skipReborn)`：

```text
if (!skipReborn && this.CheckReborn(out Unit.RebornData rebornData))
    this.OnReborn(rebornData);
else
    base.OnHpZero(noSource, skipReborn); // 进入真死退场链路
```

### 4.1 天赋裁决顺序：`Unit.CheckReborn`

`Unit.CheckReborn` 按列表顺序遍历单位挂载的 `talents`（`BasicTalent[]`）：
- 仅检查当前处于启用状态（`talent.isValid` / 已激活）的天赋；
- 依次调用其虚方法 `CheckReborn(out rebornData)`；
- **首个返回 `true` 的天赋立即胜出并终止遍历**，因此多条重生天赋共存时严格按天赋挂载先后顺序生效。

### 4.2 上游入口 `OnReborn` 与假死阵营差异（`DoFakeDeath`）

`Unit.OnReborn(Unit.RebornData rebornData)` 是 `CheckReborn == true` 后的**上游总入口**：
- **基类默认实现（`Unit.OnReborn`）**：依次调用 `DoFakeDeath(rebornData)` → `DoReborn(rebornData)` → `BattleController.CreateEffects(rebornData.effects)`，未覆写 `OnReborn` 的 `Unit` 子类会在单帧内同步完成假死与复活。
- **我方干员（`Character.OnReborn` / `Character.DoFakeDeath`）**：覆写 `OnReborn` 写入 `m_rebornData`，调用 `Character.DoFakeDeath`（先 `BlockManager.ClearAllBlockees(this)` 释放所有被阻挡敌人，再调 `Unit.DoFakeDeath`）后切入 `Character.States.RebornState`。**干员假死期间保留场上部署位占格，不退回待部署区**。
- **敌方单位（`Enemy.OnReborn` / `Enemy.DoFakeDeath`）**：覆写 `OnReborn` 写入 `m_rebornData`，调用 `Enemy.DoFakeDeath`（先 `Enemy.ReleaseBlock()` 脱离阻挡关系，再调 `Unit.DoFakeDeath`）后切入 `Enemy.States.RebornState`（可配置 `rebornAfterWave` 实现跨波次延迟复活）。

### 4.3 `RebornState` 保护、Buff 白名单与 `DoReborn`

1. **假死期保护**：`Character.States.RebornState` 与 `Enemy.States.RebornState` 均实现了 `Attributes.IAttributesModifier`，在假死期间为实体注入无敌/不可选中等异常保护标志（详见 [异常状态与抵抗](../status/abnormal-states.md)）。
2. **Buff 保留规则**：假死切换时依据 `Unit.RebornData.buffsRetainedWhenReborn`（`0x38`）白名单保留指定 `Buff`，其余常规状态按死亡清理规则清除，并挂载 `RebornData.buffs`（`0x18`）与 `effects`（`0x28`）。
3. **重生恢复**：当 `m_remainingTime` 计时归零（或满足 `rebornAfterWaveCnt` 波次条件）后，由 `RebornState.OnTick` 直接调用 `DoReborn`（根据 `RebornData.modeIndex` 同步切换形态，按 `hpRatio` / `hpRechargeRatio` 恢复生命并重启状态机），不再回调上游 `OnReborn`；`Entity.m_respawnCnt`（`0x78`）在重生判定阶段同步递增。

### 4.4 真死退场与击杀归属全链路（`Entity.OnFinish` / `Unit.OnFinish`）

当未进入假死重生时，退场与击杀按以下精确顺序结算：

1. **生命归零前钩子（`Entity.OnHpZero`）**：先调用 `buffContainer.OnOwnerBeforeDead()`，再按 `noSource` 调用 `FinishMe(noSource ? HP_ZERO_WITH_NO_SOURCE(8) : HP_ZERO(2))`。
2. **死亡类原因判定（`Entity.OnFinish` 内联 `IfReasonIsDeath`）**：仅当 `reason` 属于 **`{HP_ZERO(2), FALLDOWN(3), DEADLIKE_WITHDRAW(5), HP_ZERO_WITH_NO_SOURCE(8)}`** 之一时进入击杀分支（`REACH_EXIT(1)`、`WITHDRAW(4)`、`SILENT_WITHDRAW(6)`、`REPLACED(9)`、`RESPAWN_SELF(10)` 及 `MOVE_LIKE_RESPAWN_*(11/12)` 均不进入）：
   - 从 `BattleController.context.entityStack.Peek()` 取出当前上下文栈顶实体作为击杀者 `killer`；
   - 若 `killer` 为 `Character`，写入角色击杀统计；若 `reason == FALLDOWN(3)`，写入坠坑击杀统计；
   - 若 `killer != null`，立即执行 **`killer.buffContainer.OnTargetKilled(this)`**，随后派发 `Entity.Event.ON_DEATH (1)`。
   - **关键时序与边界**：击杀者执行 `OnTargetKilled` 时，**受害者身上的全部 Buff 尚未被清除**，可直接读取受害者的标记与异常状态；同时，坠坑（`3`）、类死亡撤退（`5`）及无来源归零（`8`）只要结算瞬间 `entityStack` 栈顶非空，同样会触发击杀者 `OnTargetKilled` 并计入击杀统计。
3. **全原因统一清理（`Entity.OnFinish` 后续）**：对全部退场原因按序执行 `buffContainer.OnOwnerFinish(reason, killer)` → `buffContainer.Clear(true)` → `ClearAbilities()` → `ClearHoldEffects()` → `EPController.OnFinish()` → `EmitEvent(ON_FINISH = 2)`。
4. **单位层收尾（`Unit.OnFinish`）**：在 `Entity.OnFinish` 之后依次执行 `animator.OnFinish()` → `InactiveMode(m_currentMode)` → 清空 `m_overrideAttack / m_overrideTrigger / m_overrideCombat` 与高度缓存 → 隐藏阴影（除非 `_hideShadowOnRecycle == true`）与碰撞体精灵 → 仅当 **`!isDummy`** 时调用 `BattleController.OnUnitFinished(this, reason)`。

---

## 5. 枚举、字段偏移与常量

### 5.1 `Torappu.Battle.Entity.FinishReason`（`L397463`）

| 值 | 枚举名 | 语义 |
|---:|---|---|
| `0` | `NONE` | 无 / 默认 |
| `1` | `REACH_EXIT` | 敌方进入蓝门 |
| `2` | `HP_ZERO` | 生命归零击杀 |
| `3` | `FALLDOWN` | 坠落地形击杀 |
| `4` | `WITHDRAW` | 主动撤退 |
| `5` | `DEADLIKE_WITHDRAW` | 类死亡撤退 |
| `6` | `SILENT_WITHDRAW` | 静默撤退（不触发退场音效/部分死亡回调） |
| `7` | `OTHER` | 其他原因 |
| `8` | `HP_ZERO_WITH_NO_SOURCE` | 无来源生命归零 |
| `9` | `REPLACED` | 被替换退场 |
| `10` | `RESPAWN_SELF` | 自身重生类退场 |
| `11` | `MOVE_LIKE_RESPAWN_SELF` | 移动类重部署（自身触发） |
| `12` | `MOVE_LIKE_RESPAWN_EXTERNAL` | 移动类重部署（外部触发） |

### 5.2 关键数据结构字段偏移

- **`Torappu.Battle.BObject`**（`L389536`）：`0x18 <instanceUid>k__BackingField`、`0x1C <side>k__BackingField`、`0x20 <playerSide>k__BackingField`、`0x24 <inited>k__BackingField`、`0x25 <borned>k__BackingField`、`0x26 <isDisappeared>k__BackingField`。
- **`Torappu.Battle.Entity`**（`L397669`）：`0x38 m_stateMachine`、`0x40 m_hp`、`0x48 m_es`、`0x50 m_sp (ObscuredFP)`、`0x78 m_respawnCnt`、`0x80 m_epArray`、`0xB0 m_attributes`、`0xB8 m_eventPool`、`0xE0 m_abilities`、`0xF8 m_spController`、`0x100 m_epController`、`0x168 <buffContainer>k__BackingField`、`0x180 <minusHp>k__BackingField`。
- **`Torappu.Battle.Unit`**（`L467331`）：`0x1A0 _animator`、`0x1A8 _modes`、`0x1B0 _commonAbilities`、`0x1F8 m_palsyController`、`0x210 m_currentMode`、`0x218 m_overrideAttack`、`0x220 m_overrideTrigger`、`0x228 m_overrideCombat`、`0x280 <talents>k__BackingField`。
- **`Torappu.Battle.UnitMode`**（`L468449`）：`0x20 _animatorHooker`、`0x38 _combat`、`0x40 _attack`、`0x48 _attackTrigger`、`0x58 _rangeToShow`、`0x68 _generalAbilities`、`0xC8 <talents>k__BackingField`。
- **`Torappu.Battle.Character`**（`L458776`）：`0x3E0 m_replacement`、`0x3E8 m_skill`、`0x3F0 m_skillData`、`0x3F8 m_rebornData`、`0x450 m_maxEsRatio`、`0x540 m_blockManager`。
- **`Torappu.Battle.Enemy`**（`L462099`）：`0x418 m_fearController`、`0x420 m_attractController`、`0x490 m_allSkills`、`0x498 m_rebornData`；附 `Enemy.AttackWrapper`（`0x20 m_curSkill`、`0x28 m_curAbility`）与 `Enemy.CombatWrapper`（`0x18 m_pickedAbility`、`0x20 m_pickedSkill`）。
- **`Torappu.Battle.Unit.RebornData`**（`L467202`）：`0x00 modeIndex`、`0x04 keepAlive`、`0x08 rebornTime (FP)`、`0x10 hpRatio (FP)`、`0x18 buffs`、`0x20 blackboard`、`0x28 effects`、`0x30 hpRechargeRatio (FP)`、`0x38 buffsRetainedWhenReborn`、`0x40 clearEffectsAfterReborn`、`0x41 rebornAfterWave`、`0x44 rebornAfterWaveCnt`。

### 5.3 客户端常量

- **`Torappu.Battle.Consts`**（`L376664`）：`CHARACTER_DEAD_TIME = 1`、`CHARACTER_BORN_TIME = 1`、`ENEMY_DEAD_TIME = 1`、`ENEMY_BORN_TIME = 1`、`CHARACTER_RESPAWN_COST_MULTIPLIER = 0.5`、`CHARACTER_RESPAWN_COST_MAX_MULTIPLIER = 2`。
- **`Torappu.Battle.Defaults`**（`L376766`）：`WITHDRAW_COST_RECOVER_RATIO = 0.5`、`MAX_WITHDRAW_COST_RATIO_OF_RAW_COST = 1`。

---

## 6. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `BObject::Born` (`0x6B5E90`)<br>`BObject::OnAllocate` (`0x6B6260`)<br>`BObject::OnRecycle` (`0x6B6340`)<br>`BObject::CompareTo` (`0x6B5ED0`) | 战斗对象池生命周期、`instanceUid` 无符号升序比较 |
| §1 / §2 | `Entity::OnTick` (`0x73E3F0`)<br>`Entity::FinishMe` (`0x736BA0`) | 逻辑帧步进、退场停止状态机与 `isAlive` 置位 |
| §1 | `Token::get_initSideType` (`0xB31D90`)<br>`Trap::SwitchSide` (`0xB34C90`) | 召唤物与装置初始阵营及运行时阵营切换 |
| §1.2 | `Entity::OnBorn` (`0x73B520`)<br>`Unit::OnBorn` (`0xB45620`)<br>`Entity::OnLocate` (`0x73CAA0`) | 单位出生 6 步注册时序（`OnOwnerBorn` 早于单位注册与能力挂载）及 `m_isLocated` 单次守卫 |
| §1.3 | `Entity::FaceTo` (`0x736750`)<br>`Entity::FaceToTarget` (`0x736630`)<br>`Entity::SetBodyDirection` (`0x73FF40`)<br>`Entity::OnFaceChanged` (`0x73C250`)<br>`Unit::OnFaceChanged` (`0xB45950`) | 束缚阻断非强制转向、`0.2` 格目标转向死区与 `Unit` 视觉/逻辑朝向解耦 |
| §1.4 | `Entity::AddBuffsToIdList` (`0x732F20`)<br>`Entity::UpdateSpData` (`0x742BA0`) | `idList == null` 分支丢弃 `sourceProjectile`；无条件覆写 `Entity.maxSp` |
| §2 | `StateMachine::Start` (`0x26A2830`)<br>`StateMachine::Tick` (`0x26A29A0`)<br>`StateMachine::SwitchState` (`0x26A2990`) | 状态机启停、帧驱动与 `m_pendingQueue` 排队切换 |
| §2 | `Character.States.BasicState::ShouldSwitchToAbnormalState` (`0xADFC30`)<br>`Character.States.BornState::OnEnter` (`0xADFF80`)<br>`Character.States.AttackState::OnTick` (`0xADEF30`)<br>`Character.States.AttackState::_CheckSwitchToCombat` (`0xADF3D0`)<br>`Character.States.SkillState::OnTick` (`0xAFE2C0`)<br>`Character.States.DyingState::OnEnter` (`0xAE3560`)<br>`Character.States.DyingState::CheckSwitchOut` (`0xAE34F0`) | 异常态抢占校验、预置单位跳过出生、`hasReplacement && attack.isCasting` 阻挡抢占拦截、技能受控打断与重伤状态 |
| §2 | `Enemy.States.AttackState::OnEnter` (`0xAFFF70`)<br>`Enemy.States.AttackState::OnTick` (`0xB00290`)<br>`Enemy.States.AttackState::OnExit` (`0xB00150`)<br>`Enemy.States.AttackState::_AttackFinishCallback` (`0xB00480`) | 敌方攻击态条件索敌、4 级硬控抢占、单次施法结束无条件退回 `MOVE(1)` 与早退仍调 `OnFinishAttack` 边界 |
| §2 / §1 | `Character::Withdraw` (`0xAC4750`)<br>`Enemy::OnTick` (`0xAEC3E0`)<br>`Enemy::TriggerEnemySkill` (`0xAEFA30`) | 主动撤退、敌方逻辑帧更新与敌方技能触发 |
| §3 | `Unit::SwitchMode(int, bool)` (`0xB499F0`)<br>`Unit::SwitchMode(int, bool, bool, bool)` (`0xB49900`)<br>`Unit::SwitchMode(UnitMode, bool, bool, bool)` (`0xB49660`)<br>`Unit::InactiveMode` (`0xB445B0`)<br>`Unit::ActivateMode` (`0xB409F0`)<br>`Unit::OnSwitchMode` (`0xB47130`)<br>`ToggleSkill::_DoSwitchMode` (`0x9F20F0`)<br>`Unit::OverrideAttack` (`0xB47470`)<br>`Unit::OverrideCombat` (`0xB475B0`) | 多形态切换、能力解绑重挂、状态机重启及单槽无栈普攻/近战覆写 |
| §4 | `Unit::OnHpZero` (`0xB45EB0`)<br>`Unit::CheckReborn` (`0xB41DD0`)<br>`Unit::OnReborn` (`0xB464F0`)<br>`Unit::DoFakeDeath` (`0xB42130`)<br>`Unit::DoReborn` (`0xB422B0`) | 生命归零判定、顺序遍历天赋裁决、上游入口 `OnReborn` 及假死重生基类链路 |
| §4 | `Character::DoFakeDeath` (`0xAB9830`)<br>`Character::DoReborn` (`0xAB9950`)<br>`Character::OnReborn` (`0xABEE30`) | 干员覆写 `OnReborn` 清阻挡、保留占格进 `RebornState` 及倒计时后 `DoReborn` |
| §4 | `Enemy::DoFakeDeath` (`0xAE6490`)<br>`Enemy::DoReborn` (`0xAE6590`)<br>`Enemy::OnReborn` (`0xAEB590`) | 敌方覆写 `OnReborn` 脱阻挡进 `RebornState`、跨波次复活与 `DoReborn` 恢复 |
| §4.4 | `Entity::OnHpZero` (`0x73C8B0`)<br>`Entity::OnFinish` (`0x73C380`)<br>`Unit::OnFinish` (`0xB45B40`) | `IfReasonIsDeath` `{2,3,5,8}` 击杀归属、击杀回调早于清 Buff 与单位退场收尾 |
