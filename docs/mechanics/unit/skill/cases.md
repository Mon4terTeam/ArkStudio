# 技能分析示例

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[技能系统总览](./index.md) · [配置、Prefab 装配与黑板注入](./assembly.md) · [技力（SP）与触发准入](./sp-and-trigger.md) · [生命周期、27 类派生体系与 20 类 Behaviour](./lifecycle-and-subclasses.md) · [Ability 执行桥接与敌方技能](./execution-and-enemy.md) · [Action.Nodes 动作节点系统](../../status/action-nodes.md)

本页选取 15 个覆盖不同 `BasicSkill` 派生子类、`BasicSkill.Behaviour`、能力组合器与 BSON 动作节点模式的干员技能，按**配置表（`character_table` / `skill_table`）→ 预制体组件树（`[uc]skills`）→ 运行态调度与 `AbilityStandard` 桥接 → `buff_template_holder` BSON 动作节点落地**的顺序进行结构分析。

---

## 样本总索引

| 技能样本与标识 | 核心类与 Behaviour | 示范机制要点 |
|---|---|---|
| [1. 桃金娘 S1「支援号令·β型」](#_1-桃金娘-s1「支援号令·β型」)<br>`skcom_assist_cost[2]` → `skchr_myrtle_1` | `CastSkill` + `ActiveBuffAbility` + `ThreePartChannelingAnimation` | `OverridePrefabKey` 覆写通用技能预制体、`BLOCK_CNT` 终乘归零停阻挡、`periodic_cost` 周期产费与形态切换 |
| [2. 耀骑士临光 S2「逐夜烁光」](#_2-耀骑士临光-s2「逐夜烁光」)<br>`skchr_nearl2_2` | `AppearSkill` + `CardBuffWithSkill` + `ActiveBuffAbility` + `PassiveBuffAbility` | `Deck` Dummy 阶段 `CardBuffWithSkill` 不占部署位、落地常驻被动触发、叠盾与结束自动退场 |
| [3. 号角 S3「终极防线」](#_3-号角-s3「终极防线」)<br>`skchr_horn_3` | `CastSkillWithSuspendable` + `ActiveBuffAbility` + `BuffToOwnerDuringAbility` | 过载事件 `ON_OVERLOAD (8)` 触发二段、`stripBlackboardParamsWithBuffKey` 黑板剥离、递增流血与主动关闭 |
| [4. 号角 S2「暴风号令」](#_4-号角-s2「暴风号令」)<br>`skchr_horn_2` | `BurstCastSkill` + `ActiveBuffAbility` + `BuffToOwnerDuringAbility` | 弹药制（`DurationType=1`）+ 过载标识 + 主动关闭余弹倾泻（`_buffWhenDiscardWithBullet`） |
| [5. 维什戴尔 S3「爆裂黎明」](#_5-维什戴尔-s3「爆裂黎明」)<br>`skchr_wisdel_3` | `CastSkillWithLimitTimes` + `ActiveBuffAbility` + `SpawnTokenOnTileByIDAbility` | 弹药限次与前摇免打断、`OverrideTokenKey` 召唤物联动、BSON `TriggerAbility` 跨子能力召物与充 SP |
| [6. 山 S2「横扫架势」](#_6-山-s2「横扫架势」)<br>`skchr_f12yin_2` | `ToggleSkill` + `PassiveBuffAbility` | 纯粹开关切换（无 BSON 节点）、双分支扣 SP、`_switchToMode` 切换范围与属性乘区直接读黑板 |
| [7. 浊心斯卡蒂 S2「同葬无光之愿」](#_7-浊心斯卡蒂-s2「同葬无光之愿」)<br>`skchr_skadi2_2` | `CastSkill` + `ActiveAbilityWrapper` + `AuraAbility` + `GlobalAuraAbility` | 永续包装器（`_isInfinity=1`）、动态鼓舞重算、排除免疫校验与全局光环同步召唤物技能 |
| [8. 艾雅法拉 S1「二重咏唱」](#_8-艾雅法拉-s1「二重咏唱」)<br>`skchr_amgoat_1` | `AttachOrDetachSkill` + `PassiveOneOfBuffAbility` | 批量挂载式生命周期、同技能内多套 `stripBB` 黑板段按开启次数切换二段暖机 |
| [9. 瑕光 S1「光芒涌动」](#_9-瑕光-s1「光芒涌动」)<br>`skchr_blemsh_1` | `ReplacementSkill` + `AbilityParallelGroup` + `BuffDuringSkill` + `Heal` | 3 层充能强力击替换普攻、目标死亡退 SP、技能期监听 `ON_ABILITY_SPELL_ON` 按别名触发额外治疗 |
| [10. 缄默德克萨斯 S3「剑雨滂沱」](#_10-缄默德克萨斯-s3「剑雨滂沱」)<br>`skchr_texas2_3` | `MultiAppearSkill` + `AbilitySequenceGroup` + `BuffDuringSkill` + `RangedAttack` | 多次落地重放、三阶段序列组合器、防重触发锁、定时 Tick 触发额外弹道能力 |
| [11. 玛露西尔 S3「爆破魔法」](#_11-玛露西尔-s3「爆破魔法」)<br>`skchr_marcil_3` | `CastSkill` + `ChantBeforeSkill` + `EmptyAnimatedAbility` + `ProjectileToTileAbility` | 两段吟唱（主吟唱 + 可提前释放额外吟唱）、`skill_cost_min_sp` 免满 SP 门槛、魔力扣除与定时轰炸循环 |
| [12. 哈蒂娅 S2「剑角之锋」](#_12-哈蒂娅-s2「剑角之锋」)<br>`skchr_hadiya_2` | `RetriggerableCastSkillWithCost` + `AbilitySequenceGroup` + `ActiveBuffAbility` | 装备应变（`ba.alter`）、首次与二次重触发分档耗费、`ExtendAbilityCooldown` 实时延长时间 |
| [13. 乌尔比安 S3「必须开辟的通路」](#_13-乌尔比安-s3「必须开辟的通路」)<br>`skchr_ulpia_3` | `UlpiaS3CastSkill` + `AbilitySequenceGroup` + `ProjectileToTileWithExtraActionsAbility` | 掷锚移动重部署、血量与技能进度跨重部署持久化、收尾内联 ActionNode 撤回占位并回位 |
| [14. 丰川祥子 S2「满月的舞会」](#_14-丰川祥子-s2「满月的舞会」)<br>`skchr_oblvns_2` | `ToggleSkillWithEndAnimation` + `FeverCommonBehaviour` + `FeverValidator` | 委托 BSON 处理切换（`_useAbilityHandleToggle=1`）、Fever 狂热联动接入与动画/音频双校验 |
| [15. 琳琅诗怀雅 S3「千金一掷」](#_15-琳琅诗怀雅-s3「千金一掷」)<br>`skchr_swire2_3` | `CastSkillWithSuspendable` + `ModifySpDataAfterSkillCast` + `ActiveBuffAbility` | 施放后动态改写 `SpData` 蓄币上限、击杀回 SP、主动关闭读取当前 SP 写回黑板并切模式倾泻 |

---

## 1. 桃金娘 S1「支援号令·β型」

- **配置基线**（`char_151_myrtle` S1 / `skcom_assist_cost[2]`）：`character_table.json` 通过 `OverridePrefabKey = "skchr_myrtle_1"` 将通用产费技能重定向至专属预制体（`isPrefabKeyOverridden = true`，使 `signalId` 使用 `"skchr_myrtle_1"`）。满级（Lv10）：`SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 8.0`、`SpCost = 22`、`InitSp = 13`，黑板 `{"value": 14.0, "interval": 0.57, "cost": 1.0}`。
- **预制体组件树（`skchr_myrtle_1.prefab`）**：

```text
GO skchr_myrtle_1
├─ CastSkill (_rangeIdUsageType=7, _canSwitchDuringBorn=1, _allowNoTarget=1)
├─ ActiveBuffAbility (_attachPassiveBuffsOnDummy=1)
│    ├─ _buffs[0]: bk="myrtle_s_1[a]", tmpl="periodic_cost",
│    │             attrMods=[BLOCK_CNT(5) = 0.0 (formula=FINAL_SCALER)]
│    └─ _buffs[1]: bk="myrtle_s_1[b]", tmpl="switch_mode_restart_fsm",
│                  localBB=[mode=1.0]
└─ ThreePartChannelingAnimation
```

- **生效链路**：
  1. 玩家点击开启后，`CastSkill.UseSkill` 因 `_switchToState = 0` 原地走 `BasicSkill.Cast` → `CastSkill.DoCast`，`_allowNoTarget = 1` 跳过选靶检查，直接对 `ActiveBuffAbility` 调用 `CastDirectly` 并在返回 `true` 后执行 `ReduceSp(22)`。
  2. `ActiveBuffAbility` 挂载两条持续 `8.0s` 的 Buff：`myrtle_s_1[a]` 通过 `BLOCK_CNT` 属性槽的 `FINAL_SCALER = 0.0` 将阻挡数归零，同时由 BSON 模板 `periodic_cost` 在每次 `ON_BUFF_TRIGGER`（周期读黑板 `interval = 0.57s`）执行 `ModifyCost` 回复 `1` 点部署费用；`myrtle_s_1[b]` 由 `switch_mode_restart_fsm` 读局部黑板 `mode = 1.0` 在 `ON_BUFF_START` 切入停攻举旗模式。
  3. 8 秒结束后两条 Buff 退出，`switch_mode_restart_fsm` 在 `ON_BUFF_FINISH` 切回默认模式，阻挡修饰器移除并恢复常规阻挡与攻击。

---

## 2. 耀骑士临光 S2「逐夜烁光」

- **配置基线**（`char_1014_nearl2` S2 / `skchr_nearl2_2`）：满级 `SkillType = 0 (PASSIVE)`、`SpType = 8 (1 << NEVER_USE)`、`Duration = 27.0`、`SpCost = 0`，黑板 `{"atk": 1.6, "times": 4.0, "respawn_time": 1.25, "nearl2_s_2[withdraw][combo].respawn_time": 1.0, "value": 0.25}`。
- **预制体组件树（`skchr_nearl2_2.prefab`）**：

```text
GO skchr_nearl2_2
├─ AppearSkill (_attackBlackboardModeIndex=2, _extraAbilities=[OccupyZero/PassiveBuffAbility])
├─ ActiveBuffAbility (_attachPassiveBuffsOnDummy=1)
│    └─ _buffs[0]: bk="nearl2_s_2", tmpl="nearl2_s_2", durKey="duration",
│                  attrMods=[ATK(1) loadFromBlackboard (formula=DIRECT_MULTIPLIER)]
├─ CardBuffWithSkill (_cardBuffKey="nearl2_s_2[deck]", _lifeType=2, _dontOccupyDeployCnt=1)
└─ Child GO OccupyZero
     └─ PassiveBuffAbility (_attachPassiveBuffsOnDummy=1)
          ├─ _buffs[0]: bk="character_occupy_zero", tmpl="character_occupy_zero"
          └─ _buffs[1]: bk="nearl2_s_2[end]", tmpl="nearl2_s_2[end]"
```

- **生效链路**：
  1. **卡组预处理阶段（部署前）**：`Deck.PreprocessDeck` → `Deck.Card.Init` 调用 `BasicSkill.DealDummySkillBehaviours`，触发全游唯一的 `CardBuffWithSkill.DealAttachInDummy`，将 `_dontOccupyDeployCnt = 1` 的卡牌修饰器写入 `CardBuffModifier[2]`，使待部署区卡牌满足不占部署位条件。
  2. **部署落地阶段**：干员入场时 `_extraAbilities[0]`（`OccupyZero`）挂载两条常驻 Buff：`character_occupy_zero` 在 `ON_BUFF_START` 执行 `SetCharacterDontOccupyDeployCntFlag` 锁定免占部署位；`nearl2_s_2[end]` 通过 `IfElse` 创建对应版本的退场控制 Buff（`nearl2_s_2[withdraw]` 或联动变体）。
  3. **技能生效与自动退场**：`AppearSkill.OnBorn` 自动调用 `DoCast`（不扣 SP 并清零 `m_available`）触发主 `ActiveBuffAbility`，挂载持续 `27.0s` 的 `nearl2_s_2`（叠加 `+160%` 攻击，BSON `ON_BUFF_START` 切入模式 2 并按 `FilterByBlackboardValue` 连续 `CreateBuff` 生成 4 层 `nearl2_s_2[shield]` 护盾）；27 秒到期时 `ON_BUFF_FINISH` 主动调用 `FinishBuffsById` 结束 `nearl2_s_2[withdraw]`，驱动干员自动撤退并应用延长再部署系数。

---

## 3. 号角 S3「终极防线」

- **配置基线**（`char_4039_horn` S3 / `skchr_horn_3`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 24.0`、`SpCost = 35`、`InitSp = 25`，黑板 `{"atk": 0.7, "base_attack_time": -1.8, "horn_s_3[overload_start].atk": 1.4, "horn_s_3[overload_start].interval": 0.2, "horn_s_3[overload_start].hp_ratio": 0.12, "horn_s_3[overload_start].damage_duration": 12.0}`。
- **预制体组件树（`skchr_horn_3.prefab`）**：

```text
GO skchr_horn_3
├─ CastSkillWithSuspendable (_beginAnim="Skill_3_Begin", _switchToState=1,
│                            _canSwitchDuringBorn=1, _allowNoTarget=1, _isOverloadSkill=1)
├─ ActiveBuffAbility (_checkBuffEarlyFinish=1)
│    ├─ _buffs[0]: bk="horn_s_3[switch_mode]", tmpl="horn_s_3[switch_mode]",
│    │             attrMods=[BASE_ATTACK_TIME(8) loadFromBlackboard (DIRECT_ADDITION)]
│    ├─ _buffs[1]: bk="horn_s_3[effect_2]", tmpl="empty"
│    └─ _buffs[2]: bk="horn_s_3[atk]", tmpl="empty",
│                  attrMods=[ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER)]
└─ BuffToOwnerDuringAbility (_startEvent=8 [ON_OVERLOAD], _endEvent=3 [ON_CAST_END])
     ├─ _buffs[0]: bk="horn_s_3[overload_start]", tmpl="horn_s_3[overload_start]",
     │             stripBB=1, attrMods=[ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER)]
     └─ _buffs[1]: bk="horn_s_3[overload_start_effect_2]", tmpl="horn_s_3[overload_switch_effect]"
```

- **生效链路**：
  1. **开启与一段生效**：手动点击后进入 `SkillState` 播放 `Skill_3_Begin`，随后 `ActiveBuffAbility` 挂载 3 条持续 `24.0s` 的 Buff：`horn_s_3[switch_mode]` 将攻击间隔减少 `1.8s` 并经 `ForceCharacterFaceDefaultDirection` 与 `IfElse` 切入对应形态（模式 2/3）；`horn_s_3[atk]` 施加一段 `+70%` 攻击加成。
  2. **过半触发过载**：技能持续至剩余比例越过 `OVERLOAD_RATIO = 0.5`（12 秒）时，`BasicSkill.OverloadIfNecessary` 将 `m_isOverloaded` 置真并调用 `m_ability.OnOverload()`，触发 `AbilityStandard.OnEvent(ON_OVERLOAD = 8)`。
  3. **黑板剥离与二段替换**：监听 `_startEvent = 8` 的 `BuffToOwnerDuringAbility` 挂载 `horn_s_3[overload_start]`，因配置 `stripBB = 1`，系统自动将技能黑板中的 `horn_s_3[overload_start].*` 剥离前缀注入该 Buff 局部黑板（`atk = 1.4` 覆盖为 `+140%` 攻击、`interval = 0.2`、`hp_ratio = 0.12`）。该 Buff 在 `ON_BUFF_START` 先执行 `BleedingDamageIncreasingReset` 并调用 `FinishBuffsById("horn_s_3[atk]")` 移除一段加攻，此后每 `0.2s` 经 `BleedingDamagePerSec(PURE)` 施加递增真实流血伤害。
  4. **主动关闭或自然结束**：过载期间再次点击时，`IsTriggerable` 经 `IsDiscardable()` 回退门放行，`CastSkillWithSuspendable.UseSkill` 停止 `m_ability`；`horn_s_3[switch_mode]` 的 `ON_BUFF_FINISH` 切回默认模式并显式清理两项过载 Buff，`horn_s_3[overload_start]` 的 `ON_SKILL_FINISH` 重置递增流血状态。

---

## 4. 号角 S2「暴风号令」

- **配置基线**（`char_4039_horn` S2 / `skchr_horn_2`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`DurationType = 1 (AMMO)`、`Duration = -1.0`、`SpCost = 25`、`InitSp = 18`，黑板 `{"attack@s2.atk_scale": 2.4, "attack@s2.magic_atk_scale": 0.6, "attack@s2.hp_ratio": 0.6, "attack@s2.trigger_time": 10.0, "hp_ratio": 0.6}`。
- **预制体组件树（`skchr_horn_2.prefab`）**：

```text
GO skchr_horn_2
├─ BurstCastSkill (_showSpAsBulletMode=1, _modeIndex=1, _finishSkillWithProgress=1,
│                  _canDiscardRemainingCount=1, _isOverloadSkill=1, _burstOnOverload=1)
│    └─ _buffWhenDiscardWithBullet[0]: bk="horn_s_2[overload_self_instant]",
│                                      tmpl="horn_s_2[overload_self_instant]"
├─ ActiveBuffAbility (_checkBuffEarlyFinish=1)
│    └─ _buffs[0]: bk="horn_s_2[switch_mode]", tmpl="switch_mode_restart_fsm",
│                  localBB=[mode=1.0]
├─ BuffToOwnerDuringAbility
│    ├─ _buffs[0]: bk="horn_s_2[overload_mark]", tmpl="horn_s_2[overload_switch_effect]"
│    └─ _buffs[1]: bk="horn_s_2[overload_effect]", tmpl="empty"
└─ Child GO Selector
     ├─ SelfSelector
     └─ SelectorTrigger (_minTargetNum=1)
```

- **生效链路**：
  1. **黑板剥离与弹药绑定**：`BasicSkill.AssignData` 将 `attack@s2.*` 剥离至 `m_attackBlackboard`（供模式 1 攻击读取 `s2.trigger_time = 10` 等参数）；`BurstCastSkill`（继承自 `CastSkillWithLimitTimes`）绑定 `_modeIndex = 1` 攻击能力上的 `AbilityEventCounter` 作为进度源。
  2. **弹药消耗与过半过载**：开启后 `ActiveBuffAbility` 经 `switch_mode_restart_fsm` 切入模式 1；每次发射炮弹由 `AbilityEventCounter.DealCountEvent` 扣减计数，消耗至一半时触发 `ON_OVERLOAD (8)` 挂载过载标记与视觉切换 Buff；若自然打空 10 发，`CastSkillWithLimitTimes.OnTick` 检测进度归零后 `ResetCount` 并结束技能。
  3. **主动关闭倾泻余弹**：在余弹未空且满足 `IsDiscardable` 时再次点击，进入 `BurstCastSkill.UseDiscardAbility` 与 `OnDiscard`：先施加 `_buffWhenDiscardWithBullet[0]`（BSON `ON_BUFF_START` 执行 `DamageViaMaxHpRatio(PURE)` 对宿主扣除 `60%` 最大生命值），同时注册 `OnBeforeBurstAttack` 并切换至攻击状态一次性倾泻全部余弹后结束技能。

---

## 5. 维什戴尔 S3「爆裂黎明」

- **配置基线**（`char_1035_wisdel` S3 / `skchr_wisdel_3`）：`character_table.json` 配置 `OverrideTokenKey = "token_10035_wisdel_wward"`。满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`DurationType = 1 (AMMO)`、`Duration = -1.0`、`SpCost = 50`、`InitSp = 40`，黑板 `{"atk": 1.8, "max_cnt": 2.0, "base_attack_time": 2.9, "attack@atk_scale_3": 2.2, "attack@prob": 1.0, "attack@trigger_time": 6.0, "sp": 3.0}`。
- **预制体组件树（`skchr_wisdel_3.prefab`）**：

```text
GO skchr_wisdel_3
├─ CastSkillWithLimitTimes (_showSpAsBulletMode=1, _attackBlackboardModeIndex=3,
│                           _attachSignalIds=1, _extraAbilities=[S3_Spawn/SpawnTokenOnTileByIDAbility],
│                           _beginAnim="Skill_3_Begin", _switchToState=1,
│                           _uninterruptibleOnAbilityPredelay=1, _modeIndex=3,
│                           _finishSkillWithProgress=1, _canDiscardRemainingCount=1)
├─ ActiveBuffAbility (_attachPassiveBuffsOnDummy=1)
│    ├─ _buffs[0]: bk="wisdel_s_3", tmpl="switch_mode_restart_fsm", localBB=[mode=3.0],
│    │             attrMods=[ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER);
│    │                       BASE_ATTACK_TIME(8) loadFromBlackboard (DIRECT_ADDITION)]
│    ├─ _buffs[1]: bk="wisdel_s_3[trigger_spawn]", tmpl="wisdel_s_3[trigger_spawn]"
│    └─ _buffs[2]: bk="wisdel_s_3[token_mark]", tmpl="empty"
└─ Child GO S3_Spawn
     ├─ SpawnTokenOnTileByIDAbility (_tokenId="token_10035_wisdel_wward",
     │                               _addBuffsToSpawnedToken=1, _checkTokenMaxDeployCnt=1,
     │                               _selectTargetTiming=1 [BEFORE_SPELL_START])
     │    └─ _buffsToToken[0]: bk="wisdel_s_3_token[add_sp]", tmpl="wisdel_s_3_token[add_sp]"
     └─ Child GO Selector
          ├─ AutoLoadBoxRange
          └─ TileSelector (_limitTargetNum=1, _maxNum=2, _targetMotion=1)
```

- **生效链路**：
  1. **前摇保护与模式切入**：点击后切入 `SkillState` 播放 `Skill_3_Begin`，因 `_uninterruptibleOnAbilityPredelay = 1`，能力前摇期间 `stateUninterruptible` 为真不被常规控制中断。`ActiveBuffAbility` 挂载 `wisdel_s_3`（`+180%` 攻击、攻击间隔 `+2.9s`、切入模式 3）与辅助 Buff。
  2. **跨子能力召唤与一次性充能**：`wisdel_s_3[trigger_spawn]` 在 `ON_BUFF_START` 执行 `TriggerAbility(abilityName="S3_Spawn")`，调用 `_extraAbilities[0]` 的 `SpawnTokenOnTileByIDAbility` 经 `TileSelector` 最多选 2 个可部署地面格召唤 `token_10035_wisdel_wward`；召唤物落地同时附带 `wisdel_s_3_token[add_sp]`，其 BSON 检查宿主是否持有 `wisdel_s_3[token_mark]`，若持有则为召唤物 `ModifySp` 充能并移除该标记。
  3. **6 发弹药计数与主动关闭**：模式 3 攻击黑板接收剥离后的 `trigger_time = 6.0`、`atk_scale_3 = 2.2`，由 `CastSkillWithLimitTimes` 监听 `AbilityEventCounter` 逐发消耗；支持随时主动点击触发 `DiscardRemainingCountInternal` 丢弃余弹结束技能。

---

## 6. 山 S2「横扫架势」

- **配置基线**（`char_264_f12yin` S2 / `skchr_f12yin_2`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 0.0`、`RangeId = "0-1"`、`SpCost = 5`、`InitSp = 0`，黑板 `{"atk": 0.8, "def": -0.2, "hp_recovery_per_sec_by_max_hp_ratio": 0.07, "block_cnt": 1.0}`。
- **预制体组件树（`skchr_f12yin_2.prefab`）**：

```text
GO skchr_f12yin_2
├─ ToggleSkill (_attackBlackboardModeIndex=1, _rangeIdModeIndex=1, _rangeIdUsageType=7,
│               _beginAnim="Skill_2_Begin", _switchToMode=1, _switchToState=1)
└─ PassiveBuffAbility (_attachPassiveBuffsOnDummy=1)
     ├─ _buffs[0]: bk="f12yin_s_2", tmpl="empty",
     │             attrMods=[DEF(2) loadFromBlackboard (FINAL_SCALER);
     │                       ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER);
     │                       HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO(19) loadFromBlackboard (DIRECT_ADDITION);
     │                       BLOCK_CNT(5) loadFromBlackboard (DIRECT_ADDITION)]
     └─ _buffs[1]: bk="f12yin_s_2[effect]", tmpl="empty"
```

- **生效链路**：
  1. **纯组件驱动、零 BSON 节点**：全预制体无自定义 BSON 行为模板（`tmpl = "empty"`），所有数值直接经 `BuffData.attributes.attributeModifiers` 以 `loadFromBlackboard = 1` 绑定至 `skill_table.json` 黑板，其中防御 `-20%` 使用 `FINAL_SCALER (3)` 乘区，攻击 `+80%` 使用 `DIRECT_MULTIPLIER (1)` 乘区，每秒生命回复比例 `+7%` 与阻挡数 `+1` 使用 `DIRECT_ADDITION (0)` 乘区。
  2. **开/关双分支切换**：首次满 5 SP 点击后进 `SkillState`，`ToggleSkill.DoCast` 先执行 `ReduceSp(5)`，因 `_useAbilityHandleToggle = 0`，直接调用 `_DoSwitchMode` 切入模式 1（同时启用 `_rangeIdModeIndex = 1` 对应的 `RangeId = "0-1"` 缩减射程），随后 `_SetToggledInternal(true)` 将 `PassiveBuffAbility` `Attach` 到宿主并同步触发 `finishCb` 退出 `SkillState`。
  3. **再次点击关闭**：重新蓄满 5 SP 后再次点击，同样先 `ReduceSp(5)`，`_DoSwitchMode` 切回 `m_defaultModeIndex`、`_SetToggledInternal(false)` 将 `PassiveBuffAbility` `Detach`，4 项属性修饰器随即卸载。

---

## 7. 浊心斯卡蒂 S2「同葬无光之愿」

- **配置基线**（`char_1012_skadi2` S2 / `skchr_skadi2_2`）：满级 `SkillType = 2 (AUTO)`、`SpType = 1`、`Duration = -1.0`、`SpCost = 56`、`InitSp = 0`，黑板 `{"atk": 0.6, "def": 0.6, "attack@atk_to_hp_recovery_ratio": 0.2}`。
- **预制体组件树（`skchr_skadi2_2.prefab`）**：

```text
GO skchr_skadi2_2
├─ CastSkill (_attackBlackboardModeIndex=2, _rangeIdUsageType=7,
│             _canSwitchDuringBorn=1, _allowNoTarget=1)
├─ ActiveAbilityWrapper (_isInfinity=1,
│                        _wrappedAbilities=[Aura/AuraAbility, TriggerTokenAura/GlobalAuraAbility])
├─ ThreePartChannelingAnimation
├─ UberEffectEmitter
├─ Child GO Aura
│    ├─ AuraAbility (_removeBuffWhenTargetLeave=1, _targetValidator->FilterBuffTargetValidator)
│    │    ├─ _buffs[0]: bk="skadi2_s_2[atk]", tmpl="atk_to_atk[final_addition]"
│    │    ├─ _buffs[1]: bk="skadi2_s_2[def]", tmpl="def_to_def[final_addition]"
│    │    └─ _passiveBuffs[0]: bk="skadi2_s_2", tmpl="switch_mode_restart_fsm", localBB=[mode=2.0]
│    ├─ AutoLoadBoxRange
│    └─ FilterBuffTargetValidator (_excludeKey=1, 排除 "immune_to_encourage")
└─ Child GO TriggerTokenAura
     ├─ GlobalAuraAbility (_targetValidator->TokenOrHostTargetValidator)
     │    └─ _buffs[0]: bk="skadi2_s_2[trigger_token]", tmpl="skadi2_s[trigger_token]"
     └─ TokenOrHostTargetValidator
```

- **生效链路**：
  1. **自动触发与永续封装**：`SpController` 蓄满 56 SP 后，`CastSkill.OnTick` 检测到 `SkillType = AUTO` 自动触发 `UseSkill`；主能力 `ActiveAbilityWrapper` 配置 `_isInfinity = 1` 对应 `Duration = -1.0`，开启后永久维持直至干员退场。
  2. **鼓舞光环与动态刷新**：`AuraAbility` 的 `_passiveBuffs[0]` 将自身切入模式 2（并将 `attack@atk_to_hp_recovery_ratio = 0.2` 注入模式 2 治疗逻辑），同时持续扫描 `AutoLoadBoxRange` 内通过 `FilterBuffTargetValidator`（排除持有 `immune_to_encourage` 者）的友方单位，挂载 `atk_to_atk[final_addition]` 与 `def_to_def[final_addition]`；两者在每次 `ON_BUFF_TRIGGER` 中通过 `CheckBuffAttributeModifierChanged` 检测宿主面板变化，有变动则 `FinishDerivedBuff` 并 `CreateBuff` 重建最新终加值，单位离场则由 `_removeBuffWhenTargetLeave = 1` 立即移除。
  3. **海嗣联动**：`GlobalAuraAbility` 通过 `TokenOrHostTargetValidator` 锁定海嗣召唤物，挂上 `skadi2_s[trigger_token]`，在 `ON_BUFF_START` 执行 `TriggerAbility(abilityName="Skill")` 同步开启召唤物技能，技能中断或退场时 `ON_BUFF_FINISH` 执行 `InterruptTokenSkill`。

---

## 8. 艾雅法拉 S1「二重咏唱」

- **配置基线**（`char_180_amgoat` S1 / `skchr_amgoat_1`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 25.0`、`SpCost = 35`、`InitSp = 25`，黑板 `{"amgoat_s_1[a].attack_speed": 60.0, "amgoat_s_1[b].attack_speed": 60.0, "amgoat_s_1[b].atk": 0.6}`。
- **预制体组件树（`skchr_amgoat_1.prefab`）**：

```text
GO skchr_amgoat_1
├─ AttachOrDetachSkill (_rangeIdUsageType=7)
└─ PassiveOneOfBuffAbility (_attachPassiveBuffsOnDummy=1)
     ├─ _buffs[0]: bk="amgoat_s_1[a]", tmpl="empty", stripBB=1,
     │             attrMods=[ATTACK_SPEED(7) loadFromBlackboard (DIRECT_ADDITION)]
     └─ _buffs[1]: bk="amgoat_s_1[b]", tmpl="empty", stripBB=1,
                   attrMods=[ATTACK_SPEED(7) loadFromBlackboard (DIRECT_ADDITION);
                             ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER)]
```

- **生效链路**：
  1. **附着/分离周期**：与 `CastSkill` 驱动主动能力不同，`AttachOrDetachSkill.DoCast` 在扣减 `35` SP 后直接遍历内部能力数组调用 `Attach(owner)`，读取 `blackboard["duration"]`（`25.0s`）写入 `m_remainingTime` 并立即同步回调 `finishCb`，随后在 `AttachOrDetachSkill.OnTick` 中独立倒计时，归零时执行 `_DetachSkill` 卸载能力。
  2. **多段黑板剥离与二段切换**：`PassiveOneOfBuffAbility` 内置 `_buffs[0]` 与 `_buffs[1]` 两组互斥被动 Buff，均启用 `stripBB = 1`。首次开启（`m_triggerCnt` 对应第一档）挂载 `amgoat_s_1[a]`，仅剥离 `amgoat_s_1[a].attack_speed = +60`；第二次及以后开启改为挂载 `amgoat_s_1[b]`，剥离 `attack_speed = +60` 与 `atk = +60%`，在零自定义 BSON 节点的情况下完成二段暖机。

---

## 9. 瑕光 S1「光芒涌动」

- **配置基线**（`char_423_blemsh` S1 / `skchr_blemsh_1`）：满级 `SkillType = 2 (AUTO)`、`SpType = 1`、`Duration = 0.0`、`RangeId = "x-4"`、`SpCost = 4`、`MaxChargeTime = 1 → 3`（跨等级递增充能上限），黑板 `{"atk_scale": 2.6, "heal_scale": 1.5, "ct": 3.0}`。
- **预制体组件树（`skchr_blemsh_1.prefab`）**：

```text
GO skchr_blemsh_1
├─ ReplacementSkill (_extraAbilities=[Heal/Heal], _cancelIfSearchTargetFailed=1,
│                    _recoverSpIfTargetDead=1, _rangeToShow->Selector/AdvancedSelector)
├─ AbilityParallelGroup (_abilities=[Attack/MeleeAttack], _timeMode=1)
├─ BuffDuringSkill
│    └─ _buffs[0]: bk="blemsh_s_1_listener[heal]", tmpl="blemsh_s_1_heal",
│                  localBB=[ability_name="blemsh_s_1[heal]"]
├─ Child GO Attack
│    ├─ MeleeAttack (_selectTargetSource=2 [INPUT_TARGET], _animKey="Skill_1", _atkScaleKey="atk_scale")
│    └─ UberEffectEmitter
└─ Child GO Heal
     ├─ Heal (_metadata.namedAsAlias="blemsh_s_1[heal]", _selector->Selector/AdvancedSelector)
     ├─ UberEffectEmitter
     └─ Child GO Selector
          ├─ SelectorTrigger (_minTargetNum=1)
          ├─ AdvancedSelector (_targetSide=1 [ALLY], _limitTargetNum=1, _maxNum=1)
          └─ AutoLoadBoxRange (加载 RangeId="x-4")
```

- **生效链路**：
  1. **充能上限与普攻拦截**：满级 `SpData.maxSp = 4 * 3 = 12`。蓄满一层 SP 后，`ReplacementSkill` 在 `OnTick` 预注册为 `Character.IReplacement`；下一次普攻前 `Character` 触发 `ReplacementSkill.OnBeforeAttack`，扣减 1 层 `4` SP（保留其余已充 SP），并将本次普攻能力替换为 `AbilityParallelGroup` 包装的 `Attack/MeleeAttack`（`atk_scale = 2.6`）；若前摇期间目标死亡，`_recoverSpIfTargetDead = 1` 触发退还 SP。
  2. **跨组件能力别名桥接**：技能起手回调 `OnSkillStart` 通知同 GO 上的 `BuffDuringSkill` 挂载监听 Buff `blemsh_s_1_listener[heal]`（局部黑板注入 `ability_name = "blemsh_s_1[heal]"`）。当 `MeleeAttack` 命中判定触发 `ON_ABILITY_SPELL_ON` 时，`blemsh_s_1_heal` BSON 模板执行 `TriggerAbilityUseSelector`，按能力别名找到 `_extraAbilities[0]` 的 `Heal` 能力，借助其独立的 `x-4` 范围友方选择器治疗一名周围友方（`heal_scale = 1.5`），随后依次执行 `AlwaysNext` 与 `FinishBuff` 立即销毁自身监听。

---

## 10. 缄默德克萨斯 S3「剑雨滂沱」

- **配置基线**（`char_1028_texas2` S3 / `skchr_texas2_3`）：满级 `SkillType = 0 (PASSIVE)`、`SpType = 8`、`Duration = 8.0`、`RangeId = "x-4"`、`SpCost = 0`，黑板 `{"atk_scale": 1.3, "stun": 0.2, "max_target": 4.0, "texas2_s_3[sword].interval": 1.0, "appear.atk_scale": 1.65, "appear.stun": 2.0}`。
- **预制体组件树（`skchr_texas2_3.prefab`）**：

```text
GO skchr_texas2_3
├─ MultiAppearSkill (_attachSignalIds=1, _extraAbilities=[EmitSword/RangedAttack])
├─ AbilitySequenceGroup (_abilities=[1Frame, AppearSwordRain, ModeWithSwordRain])
├─ BuffDuringSkill
│    ├─ _buffs[0]: bk="texas2_s_3[effect_02]", tmpl="switch_mode_restart_fsm", localBB=[mode=3.0]
│    ├─ _buffs[1]: bk="texas2_recast_not_valid", tmpl="texas2_inturrput", localBB=[_duration=0.1]
│    └─ _buffs[2]: bk="texas2_s[effect_03]", tmpl="empty"
├─ Child GO 1Frame / AnimatedActionToOwnerAbility
├─ Child GO AppearSwordRain
│    ├─ MultiMeleeAttack (_selectTargetTiming=1, _atkScaleKey="atk_scale", _activeBuffs=[stun])
│    ├─ BuffDuringCastingFixed (_buffs=[texas2_recast_not_valid, texas2_s_3[create_no_effect_02]])
│    └─ Child GO Selector (ConstBoxRange "x-4" + AdvancedSelector)
├─ Child GO ModeWithSwordRain
│    └─ ActiveBuffAbility (_checkBuffEarlyFinish=1)
│         ├─ _buffs[0]: bk="texas2_s_3[sword]", tmpl="triggerability_tick_trigger",
│         │             stripBB=1, localBB=[ability_name="EmitSword"]
│         └─ _buffs[1]: bk="texas2_s_3", tmpl="texas2_s_3[finish_no_effect_02]"
└─ Child GO EmitSword
     ├─ RangedAttack (_projectileKey="projectile_chr_texas2_s3_sword_rain", _activeBuffs=[stun])
     └─ Child GO Selector (ConstBoxRange "x-4" + AdvancedSelector _maxTargetKey="max_target")
```

- **生效链路**：
  1. **落地与多次重放调度**：部署入场时 `MultiAppearSkill.OnBorn` 首次施放；后续由天赋击杀触发 `MultiAppearSkill.SetPendingToCast` 置位 `m_pendingToCast`，并在 `OnTick` 中先执行 `_StopSkill` 清理前次技能再重新施放。
  2. **技能期打断普攻与三阶段序列**：`OnSkillStart` 驱动 `BuffDuringSkill` 挂载 `texas2_inturrput`（`ON_BUFF_START: InterruptCharacterAttack` 立即打断当前普攻）与切入模式 3，并挂载 `0.1s` 锁 `texas2_recast_not_valid` 防止同帧重入。主能力 `AbilitySequenceGroup` 顺序执行 3 个子能力：`1Frame`（1 帧缓冲）→ `AppearSwordRain`（以 `blackboardPrefix = "appear."` 剥离 `appear.atk_scale = 1.65` 与 `appear.stun = 2.0`，落地双段剑雨造成范围 2 秒晕眩，施放期间由 `BuffDuringCastingFixed` 延长防重入锁）→ `ModeWithSwordRain`。
  3. **持续定时剑雨**：`ModeWithSwordRain` 挂载持续 `8.0s` 的 `texas2_s_3[sword]`，经 `stripBB = 1` 读入 `interval = 1.0s`，每秒在 `ON_BUFF_TRIGGER` 执行 `TriggerAbility(abilityName="EmitSword")` 调用 `_extraAbilities[0]`，对范围内最多 4 名目标发射 `projectile_chr_texas2_s3_sword_rain`（`atk_scale = 1.3`、附带 `0.2s` 晕眩）。

---

## 11. 玛露西尔 S3「爆破魔法」

- **配置基线**（`char_4141_marcil` S3 / `skchr_marcil_3`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`SpData.Increment = 0.0`（不自然回 SP，改由魔力体系供能）、`Duration = -1.0`、`SpCost = 80`、`InitSp = 40`，黑板 `{"chant_duration": 5.0, "extra_chant_duration": 10.0, "skill_cost_min_sp": 8.0, "mana_max": 80.0, "mana_init": 40.0, "sp_cost_extra": 8.0, "atk_scale": 3.9, "interval": 0.45, "stun": 4.0, "trig_cnt": 49.0}`。
- **预制体组件树（`skchr_marcil_3.prefab`）**：

```text
GO skchr_marcil_3
├─ CastSkill (_showSpRatioAsProgress=1, _canCastWithNoSp=1, _switchToState=1, _allowNoTarget=1,
│             _attachSignalIds=1, _extraAbilities=[Boom/ProjectileToTileAbility, BoomStart/ProjectileToTileAbility])
├─ EmptyAnimatedAbility (_selector->Selector/SelfSelector)
├─ BuffToOwnerDuringAbility
│    └─ _buffs[0]: bk="marcil_s_3[boom]", tmpl="marcil_s_3[boom]"
├─ ThreePartChannelingAnimation (_waitForAttachFinishEvent=1)
├─ ChantBeforeSkill (_suspendableWhenExtraChant=1, _finishBuffWhenSkillEnd=1)
│    ├─ _buffsWhenStartChant[0]: bk="marcil_in_chant", tmpl="marcil_in_chant"
│    ├─ _buffsWhenMainChantEnd[0]: bk="marcil_3_main_chant", tmpl="marcil_3_main_chant"
│    └─ _buffsWhenExtraChantEnd[0]: bk="marcil_3_extra_chant", tmpl="marcil_3_extra_chant"
├─ Child GO Boom (ProjectileToTileAbility _projectileKey="projectile_chr_marcil_s3" + BuffToOwner + TileSelector)
└─ Child GO BoomStart (ProjectileToTileAbility _projectileKey="projectile_chr_marcil_s3_mark" + TileSelector)
```

- **生效链路**：
  1. **非满 SP 准入与两段吟唱**：`BasicSkill.AssignData` 从黑板读取 `m_costMinSp = 8`（`skill_cost_min_sp`），配合 `_canCastWithNoSp = 1`，只要魔力（底层存于 SP 槽）达到 `8` 点即可开启。进入 `SkillState` 后 `ChantBeforeSkill.StartChant` 先进入 `5.0s` 主吟唱并挂上 `marcil_in_chant`（周期检查 `CheckHasSp`，魔力不足则 `InterruptCharacterSkill`）。
  2. **主吟唱结束与额外吟唱提前释放**：主吟唱结束挂载 `marcil_3_main_chant`，在 `ON_BUFF_START` 经 `TriggerAbility("BoomStart")` 投射落点标记弹道并调整施法间隔，随后进入 `10.0s` 额外吟唱。因 `_suspendableWhenExtraChant = 1`，玩家在额外吟唱期间再次点击技能图标时，`IsTriggerable` 经 `chantSuspendable` 放行，`CastSkill.UseSkill` 检测 `isInExtraChant == true` 直接调用 `DoStartSkill()` 立刻正式开火；若读满额外吟唱则再挂 `marcil_3_extra_chant` 强化效果。
  3. **定时魔力轰炸循环**：正式释放 `EmptyAnimatedAbility` 后，`BuffToOwnerDuringAbility` 挂载 `marcil_s_3[boom]`：`ON_BUFF_START` 与每 `0.45s` 的 `ON_BUFF_TRIGGER` 反复 `TriggerAbility("Boom")` 发射 `projectile_chr_marcil_s3`（`atk_scale = 3.9`、晕眩 `4.0s`）并 `ModifySp` 消耗魔力；一旦魔力耗尽或次数达到上限即 `FinishBuff`，触发 `ON_BUFF_FINISH` 清理受管弹道、中断能力并生成收尾 Buff `marcil_s_3[boom][finish]`。

---

## 12. 哈蒂娅 S2「剑角之锋」

- **配置基线**（`char_394_hadiya` S2 / `skchr_hadiya_2`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 20.0`、`RangeId = "3-2"`、`SpCost = 26`、`InitSp = 15`，黑板 `{"atk": 1.5, "attack@max_target": 3.0, "cost": 10.0, "retrigger_cost": 15.0, "extra.duration": 15.0}`。
- **预制体组件树（`skchr_hadiya_2.prefab`）**：

```text
GO skchr_hadiya_2
├─ RetriggerableCastSkillWithCost (_attackBlackboardModeIndex=2, _rangeIdModeIndex=2,
│                                  _switchToState=1, _uninterruptibleOnAbilityPredelay=1,
│                                  _retriggerCostKey="retrigger_cost", _maxRetriggerCount=1,
│                                  _retriggerAbility->ExtraBuff/ActiveBuffAbility,
│                                  _emitRetriggerSignal=1)
├─ AbilitySequenceGroup (_abilities=[S2Anim/AnimatedActionToOwnerAbility, S2Buff/ActiveBuffAbility],
│                        _alsoStopSubAbilityAffect=1)
├─ Child GO S2Anim
│    ├─ AnimatedActionToOwnerAbility (_animKey="Skill_2_Begin", _endAnimKey="Skill_2_Idle")
│    └─ BuffToOwner
│         └─ _buffs[0]: bk="hadiya_s_2[buff]", tmpl="hadiya_s_2[buff]",
│                       attrMods=[ATK(1) loadFromBlackboard (DIRECT_MULTIPLIER)]
├─ Child GO S2Buff
│    └─ ActiveBuffAbility (_updateLifetimeWhenSpellStart=1, _checkBuffEarlyFinish=1)
│         └─ _buffs[0]: bk="hadiya_s_2[switch_mode]", tmpl="switch_mode_restart_fsm", localBB=[mode=2.0]
└─ Child GO ExtraBuff
     └─ ActiveBuffAbility
          └─ _buffs[0]: bk="hadiya_s_2[extand_time]", tmpl="hadiya_s_2[extand_time]"
```

- **生效链路**：
  1. **首次耗费开启**：`CastSkillWithCost.IsAvailable` 先校验部署费用 `>= 10`；开启时 `CastSkillWithCost.DoCast` 依次执行 `ReduceSp(26)` 与 `ReduceCost(10)`，随后 `AbilitySequenceGroup` 先播 `S2Anim` 挂上 `+150%` 攻击的 `hadiya_s_2[buff]`，再由 `S2Buff` 切入模式 2（生效 `RangeId = "3-2"` 与 `attack@max_target = 3`）。
  2. **装备应变二次重触发**：技能持续期间，玩家点击重触发按钮经 `PlayerOperationQueue` 投递 `extraInfo = "skill_retrigger"`，`Character.OpTrigSkill` 分流至 `RetriggerableCastSkillWithCost.RetriggerSkill` → `_DoRetrigger`：校验 `m_triggeredCnt < _maxRetriggerCount (1)` 与部署费用 `>= 15`（`retrigger_cost`），扣除 15 费用并递增 `m_triggeredCnt`，随后施放 `_retriggerAbility`（`ExtraBuff`）。
  3. **动态延时与联动清理**：`ExtraBuff` 挂载 `hadiya_s_2[extand_time]`，在 `ON_BUFF_START` 执行 `ExtendAbilityCooldown(abilityName="S2Ability")` 将当前技能时长延长 `15.0s`（`extra.duration`）；当主技能结束时，`hadiya_s_2[buff]` 的 `ON_BUFF_TRIGGER` 检测到 `!CheckCharSkillAffecting` 后自毁，并在 `ON_BUFF_FINISH` 串联清理 `hadiya_s_2[switch_mode]` 与 `hadiya_s_2[extand_time]`。

---

## 13. 乌尔比安 S3「必须开辟的通路」

- **配置基线**（`char_4145_ulpia` S3 / `skchr_ulpia_3`）：`character_table.json` 配置 `OverrideTokenKey = "token_10039_ulpia_block"`。满级 `SkillType = 1 (MANUAL)`、`SpType = 1`、`Duration = 25.0`、`RangeId = "6-1"`、`SpCost = 25`、`InitSp = 20`，黑板 `{"max_hp": 0.8, "atk": 2.6, "atk_scale": 1.6, "stun": 6.0, "projectile_range": 1.8}`。
- **预制体组件树（`skchr_ulpia_3.prefab`）**：

```text
GO skchr_ulpia_3
├─ UlpiaS3CastSkill (_defaultModeIndex=2, _switchToState=1, _uninterruptibleOnAbilityPredelay=1,
│                    _isManuallyDiscardable=1, _respawnBBKey="ulpia_respawn", _restoreBBKey="ulpia_restore",
│                    _extraAbilities=[RespawnEnd/EmptyAnimatedAbility],
│                    _restoreAbility->RespawnEnd/EmptyAnimatedAbility)
├─ AbilitySequenceGroup (_abilities=[BuffAbility/ActiveBuffAbility, AOEAttack/ProjectileToTileWithExtraActionsAbility],
│                        _useLongestAbilityCooldown=1, _alsoStopSubAbilityAffect=1)
├─ Child GO BuffAbility
│    └─ ActiveBuffAbility
│         └─ _buffs[0]: bk="ulpia_s3_buff[self]", tmpl="empty",
│                       attrMods=[MAX_HP(0) +80% (DIRECT_MULTIPLIER); ATK(1) +260% (DIRECT_MULTIPLIER)]
├─ Child GO AOEAttack
│    ├─ ProjectileToTileWithExtraActionsAbility (_animKey="Skill_3_Begin", _projectileKey="projectile_chr_ulpia_s3",
│    │                                           _atkScaleKey="atk_scale", _activeBuffs=[stun])
│    └─ Child GO Selector (AutoLoadBoxRange "6-1" + TileSelector _checkTileHitRange=1)
└─ Child GO RespawnEnd
     ├─ EmptyAnimatedAbility (_animKey="Skill_3_End")
     ├─ BuffToOwnerDuringAbility (_buffs[0]: bk="ulpia_respawn_end", tmpl="empty")
     └─ ActionToOwner (_runActionOnEvent=3 [ON_CAST_END]:
                       WithdrawTokens → AlwaysNext → IfElse 读取 ulpia_located_row/col 移回原位)
```

- **生效链路**：
  1. **掷锚与移动重部署**：开启后 `AbilitySequenceGroup` 先由 `BuffAbility` 叠加 `+80%` 最大生命与 `+260%` 攻击，再由 `AOEAttack` 向前方 `6-1` 范围选定地块发射 `projectile_chr_ulpia_s3`（附带 `1.6` 倍伤害与 `6.0s` 晕眩）；弹道落地后经 `MoveLikeRespawnSkillHelper` 将干员在目标格原地移动重部署，并在原位保留占位召唤物 `token_10039_ulpia_block`。
  2. **跨重部署进度继承**：新生成的干员实例在 `UlpiaS3CastSkill.OnBorn` 读取共享黑板中的 `ulpia_respawn` 标记与剩余进度（`m_respawnSkillProgress`），切入 `_defaultModeIndex = 2` 并由 `UlpiaS3CastSkill.OnTick` 以内部计时器 `m_timer` 接管 `get_remainingProgress` 与 `get_isAffecting`，血量通过 `SyncRespawnedHp` 按比例继承。
  3. **手动提前结束或到期回位**：计时归零或玩家主动关闭（`_isManuallyDiscardable = 1`）时，`UlpiaS3CastSkill._RespawnToLocatedPos` 触发 `_restoreAbility`（`RespawnEnd`）播放 `Skill_3_End`；动画结束触发 `ON_CAST_END (3)`，由 `ActionToOwner` 执行内联 BSON 动作序列：`WithdrawTokens` 撤回原位占位物 → 读取共享黑板中的 `ulpia_located_row` / `ulpia_located_col` → 再次执行移动重部署返回原格位。

---

## 14. 丰川祥子 S2「满月的舞会」

- **配置基线**（`char_4182_oblvns` S2 / `skchr_oblvns_2`）：满级 `SkillType = 1 (MANUAL)`、`SpType = 2 (攻击回复)`、`Duration = -1.0`、`SpCost = 5`、`InitSp = 0`，黑板 `{"attack@attack_speed": 140.0, "attack@atk": 1.1, "attack@passby_delay": 0.5}`。
- **预制体组件树（`skchr_oblvns_2.prefab`）**：

```text
GO skchr_oblvns_2
├─ ToggleSkillWithEndAnimation (_defaultModeIndex=2, _switchToMode=1, _switchToState=1,
│                               _useAbilityHandleToggle=1, _beginAnim="Skill_2_Trans_B",
│                               _endAnim="Skill_2_Trans_B", _appendModeIndexToBeginAudioSignal=1,
│                               _beginAnimValidator->FeverValidator, _audioValidator->FeverValidator,
│                               _extraAbilities=[ExtraAbility0/PassiveBuffAbility])
├─ PassiveBuffAbility (_buffs[0]: bk="oblvns_s_2[eff]", tmpl="empty")
├─ FeverCommonBehaviour (_feverKey="env_033_fever", _skipSkillStateTickJoinFever=1,
│                        _tryJoinFeverOnSkillStart=1)
│    ├─ _buffs[0]: bk="oblvns_s_2[fever_eff]", tmpl="oblvns_s_2[switch][in_fever]", durKey="fever_duration"
│    └─ _buffAfterFever[0]: bk="oblvns_s_2[fever]", tmpl="oblvns_s_2[fever]"
├─ FeverValidator (_feverKey="env_033_fever")
└─ Child GO ExtraAbility0
     └─ PassiveBuffAbility
          ├─ _buffs[0]: bk="oblvns_s_2[join_fever]", tmpl="oblvns_s_2[join_fever]"
          └─ _buffs[1]: bk="oblvns_s_2[switch]", tmpl="oblvns_s_2[switch]"
```

- **生效链路**：
  1. **委托式切换架构**：与山 S2 由 `ToggleSkill._DoSwitchMode` 直接切模式不同，本技能设置 `_useAbilityHandleToggle = 1`，使 `ToggleSkill.DoCast` 跳过内置模式切换，仅扣 SP、翻转 `m_toggled` 并触发 `Character.OnToggleSkillStart()` 事件；实际形态决策完全交由 `_extraAbilities[0]` 常驻挂载的 `oblvns_s_2[switch]` BSON 模板，监听 `ON_TOGGLE_SKILL_START` 与 `ON_BUFF_TRIGGER` 经多层 `IfConditions` 动态切入对应 `UnitMode`（含 Fever 状态下的 `mode = 5`）。
  2. **Fever 狂热联动**：同 GO 上的 `FeverCommonBehaviour` 绑定环境键 `env_033_fever`（`_tryJoinFeverOnSkillStart = 1`）。当队伍 Fever 值蓄满 `450.0` 并开启技能时，经 `FeverSystemManager` 进入 `20.0s` Fever 期间：行为组件自身作为 `IAttributesModifier` 注入 `AbnormalFlag.SKILL_NOT_ACTIVATABLE (24)` 禁止手动重触发，挂载 `oblvns_s_2[switch][in_fever]`（`ON_BUFF_START: SpShowBuff` 接管技力条展示），同时 `_beginAnimValidator` / `_audioValidator` 依据 `FeverValidator` 切换起手表现与音效；Fever 结束时施加 `_buffAfterFever` 在 `ON_BUFF_FINISH` 通过 `TriggerBuffsByKeys` 完成状态回落。

---

## 15. 琳琅诗怀雅 S3「千金一掷」

- **配置基线**（`char_1033_swire2` S3 / `skchr_swire2_3`）：满级 `SkillType = 2 (AUTO)`、`SpType = 1`、`Duration = -1.0`、`RangeId = "1-1"`、`SpCost = 5`、`InitSp = 0`，黑板 `{"atk_scale": 1.5, "force": 1.0, "sp": 10.0}`。
- **预制体组件树（`skchr_swire2_3.prefab`）**：

```text
GO skchr_swire2_3
├─ CastSkillWithSuspendable (_showSpAsBulletMode=1, _attackBlackboardModeIndex=4,
│                            _beginAnim="Skill_3_Begin", _switchToState=1,
│                            _canSwitchDuringBorn=1, _hideRangeToShow=1)
├─ ActiveBuffAbility (_attachPassiveBuffsOnDummy=1)
│    ├─ _buffs[0]: bk="swire2_skill_3", tmpl="swire2_skill_3", localBB=[sp=1.0]
│    └─ _buffs[1]: bk="swire2_skill_on", tmpl="empty"
└─ ModifySpDataAfterSkillCast (_spCost=0 [读取黑板 "sp"=10], _modifySpType=0, _resetWhenSkillEnd=1)
```

- **生效链路**：
  1. **自动进入蓄力态并动态改写 `SpData`**：常规阶段仅需 5 SP，`CastSkill.OnTick` 自动触发开启技能。`OnCastSucceed` 回调同 GO 上的 `ModifySpDataAfterSkillCast`，因 `_spCost = 0` 而从技能黑板读取 `sp = 10.0`，通过 `Entity.UpdateSpData` 动态将宿主技力上限改写为 `10`（同时 `_showSpAsBulletMode = 1` 将 SP 条切换为弹药/金币计数外观）。
  2. **蓄币与击杀回 SP**：`ActiveBuffAbility` 挂载 `swire2_skill_3`（`Duration = -1.0` 永续维持），`ON_BUFF_START` 切入 `mode = 3` 蓄币形态；期间 `ON_TARGET_KILLED` 触发 `ModifySp` 额外补充技力（积攒「金币」层数）。
  3. **主动关闭一次性倾泻**：玩家手动点击关闭技能时，`IsTriggerable` 通过 `CastSkillWithSuspendable.IsDiscardable()` 放行并停止 `ActiveBuffAbility`，触发 `swire2_skill_3` 的 `ON_BUFF_FINISH` 动作链：`AssignCurSpToBB` 读取当前已积攒的 SP 层数 → `ModifyAbilityBlackboard` 与 `ResetAbilityAtkScale` 将层数与倍率写回干员本体能力 `RandomGold` → `ClearCharacterSp` 清空技力 → `SwitchMode(modeIndex = 4)` 切入倾泻形态将全部已蓄层数一次性打出；与此同时 `ModifySpDataAfterSkillCast.OnSkillEnd`（`_resetWhenSkillEnd = 1`）将 `SpData.spCost` 恢复为原始值 `5`。

---

## 参考数据来源索引

| 数据层 | 源文件 | 用途 |
|---|---|---|
| 角色技能槽 | [character_table.json](../../assets/client_data/character_table.json) | 干员技能槽位、`OverridePrefabKey` 与 `OverrideTokenKey` 覆写 |
| 技能等级配置 | [skill_table.json](../../assets/client_data/skill_table.json) | `SkillType`、`SpType`、`DurationType`、`Duration`、`SpData`、`RangeId` 与各等级 `Blackboard` |
| 预制体组件树 | 客户端 `battle/prefabs/[uc]skills.9ad938.ab`（TypeTree 解析） | `BasicSkill` 子类序列化标志、`BasicSkill.Behaviour`、`AbilityStandard`、选择器与 `BuffData` 结构 |
| BSON 动作节点 | [buff_template_data](../../assets/client_anon/buff_template_data) | 各 `BuffData.templateKey` 对应的 `eventToActions` 节点图与事件回调 |
| 类与回调实现 | [dump.cs](../../assets/il2cpp/dump.cs) | `BasicSkill` 派生体系、`BasicSkill.Behaviour` 与 `AbilityStandard` 调度语义 |
