# 配置、Prefab 装配与黑板注入

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[技能系统总览](./index.md) · [技力（SP）与触发准入](./sp-and-trigger.md) · [生命周期、27 类派生体系与 20 类 Behaviour](./lifecycle-and-subclasses.md) · [Ability 执行桥接与敌方技能](./execution-and-enemy.md) · [实体体系与单位状态机](../entity-and-states.md) · [天赋体系与模组装配](../talents-and-equips.md) · [属性系统与面板乘区](../../combat/attributes.md) · [Buff 生命周期与容器机制](../../status/buff-system.md) · [Action.Nodes 动作节点系统](../../status/action-nodes.md) · [术语表](../../GLOSSARY.md)

《明日方舟》的技能数据从静态配置表出发，经关卡与干员级 Rune 覆写、卡组 Dummy 预附着、单位实例化时的 `UnitDataFlowConfig` 增量计算与 `BasicSkill.AssignData` 黑板合并，最终绑定至 `[uc]skills` 预制体中的 `BasicSkill`、`AbilityStandard`、各类 Behaviour 及 `buff_template_holder` 行为模板；天赋与模组则在同一实例化管线中完成能力与数值挂载。

![技能系统从配置装配到运行生效的端到端管线](../../diagrams/unit-skill-pipeline.svg)

---

## 1. 静态配置层

### 1.1 `character_table.json` 技能槽结构与覆写统计

[character_table.json](../../assets/client_data/character_table.json) 共收录 **1,443** 条角色与召唤物（Token）记录，其中 **1,262** 个条目包含非空 `Skills` 数组，总计 **2,134** 个技能槽。每个技能槽对应运行时结构 `Torappu.CharacterData.MainSkill`（[dump.cs](../../assets/il2cpp/dump.cs) `L170059`），由 5 个固定字段构成：

| 配置键 / 运行时字段 | 偏移 | 职责与覆写语义 |
|---|---:|---|
| **`SkillId`**<br>`skillId` | `0x10` | 关联 [skill_table.json](../../assets/client_data/skill_table.json) 的技能唯一标识（如 `skcom_assist_cost[2]`） |
| **`OverridePrefabKey`**<br>`overridePrefabKey` | `0x18` | 覆写 `skill_table` 中该技能的 `PrefabId`，用于让通用技能 `skcom_*` 挂接干员专属表现/逻辑预制体，或将装置技能指向 `sktok_empty` |
| **`OverrideTokenKey`**<br>`overrideTokenKey` | `0x20` | 覆写该技能关联的召唤物/装置 `TokenId`（如 `token_10035_wisdel_wward`） |
| **`UnlockCond`**<br>`initialUnlockCond` | `0x30` | 技能槽初始解锁条件（`{"Phase": int, "Level": int}`） |
| **`LevelUpCostCond`**<br>`specializeLevelUpData` | `0x28` | 专精 1–3 级升级条件数组 `SpecializeLevelData[]`（含 `unlockCond`、`lvlUpTime`、`levelUpCost`） |

全量技能槽覆写统计如下（`OverridePrefabKey` 与 `OverrideTokenKey` 同时非空的技能槽为 **0** 个）：

- **`OverridePrefabKey != null`**：共 **13** 个技能槽（涉及 **11** 名角色），典型样本包括桃金娘（`char_151_myrtle`：`skcom_assist_cost[2] → skchr_myrtle_1`）、坚雷（`char_260_durnar`：`skcom_atk_up[2] → skchr_durnar_1`）、极境 / 琴柳 / 万顷（`skcom_assist_cost[3] → skchr_*_1`）、泥岩（`char_311_mudrok`：`skcom_def_up[3] → skchr_mudrok_1`）、远牙（`char_430_fartth`：`skcom_quickattack[3] → skchr_fartth_1`）及 `token_10055_phatm2_mndclv`（`sktok_phatm2_mndclv_3 → sktok_empty`）。
- **`OverrideTokenKey != null`**：共 **44** 个技能槽（涉及 **29** 名角色），典型样本包括赫默（`char_108_silent`：`skchr_silent_2 → token_10000_silent_healrb`）、W（`char_113_cqbw`：`skchr_cqbw_2 → token_10008_cqbw_box`）、迷迭香（`char_391_rosmon`：`skchr_rosmon_3 → token_10012_rosmon_shield`）与维什戴尔（`char_1035_wisdel`：`skchr_wisdel_3 → token_10035_wisdel_wward`）。

### 1.2 `skill_table.json` 数据结构、`PrefabId` 复用与跨等级变化

[skill_table.json](../../assets/client_data/skill_table.json) 按 `SkillDataBundle`（`L193764`：`skillId 0x10`、`iconId 0x18`、`hidden 0x20`、`levels 0x28`）组织 **1,919** 个技能，展开为 **11,401** 条 `SkillDataBundle.LevelData`（`L193743`：`name 0x10`、`rangeId 0x18`、`description 0x20`、`skillType 0x28`、`durationType 0x2C`、`spData 0x30`、`prefabId 0x38`、`duration 0x40 (ObscuredFloat)`、`blackboard 0x58`）。战斗取数时通过 `SkillDataBundle.TryGetSkill`（`0x257AAD0`）与 `_GetPrefabKey`（`0x257ADB0`）合并 `overridePrefabKey`，生成运行时对象 `Torappu.SkillData`（`L193669`：`name 0x10`、`skillId 0x18`、`rangeId 0x20`、`iconId 0x28`、`level 0x30`、`description 0x38`、`skillType 0x40`、`durationType 0x44`、`spData 0x48`、`prefabKey 0x50`、`duration 0x58`、`blackboard 0x60`、`isPrefabKeyOverridden 0x68`、`m_inited 0x69`）。

全表共索引 **1,528** 个唯一 `PrefabId`（其中 **18** 个被多个技能复用），按前缀呈现明显分层：

| 前缀 | 技能数（Lv1） | 唯一 `PrefabId`（被复用数） | 复用规律与典型样本 |
|---|---:|---:|---|
| **`skchr_*`** | 930（9,282 条等级） | 930（0） | 干员专属技能，与预制体严格 1:1 对应 |
| **`sktok_*`** | 920（1,823 条等级） | 587（10） | 召唤物/装置技能高度复用通用壳，如 `sktok_common_acarm`（256 技能）、`sktok_empty`（63）、`sktok_multi_upgrade`（5）、`sktok_npc_inv`（3） |
| **`skcom_*`** | 26（224 条等级） | 11（8） | 通用技能按档位共享预制体，如 `skcom_charge_cost` / `atk_up` / `def_up` / `attack_speed_up` / `heal_up` / `heal_self` / `born_up` 各复用 `[1]/[2]/[3]` |
| **空值** | 43（72 条等级） | — | 无独立技能预制体，由宿主或外层机制接管 |

同一技能在各等级（1–10 级）间的结构性属性变化统计如下：

- **完全不变的字段**：`PrefabId` 跨等级切换 **0** 例、`DurationType` 跨等级切换 **0** 例、`Duration` 符号区间（`< 0` / `== 0` / `> 0`）跨等级变号 **0** 例。
- **存在跨等级切换的字段**：
  - `MaxChargeTime`：**63** 例（随技能等级或专精提升充能层数）；
  - `RangeId`：**7** 例（如 `skchr_swire_1` `x-1 → x-2`、`skchr_otter_1` `0-1 → x-5`、`skchr_asbest_2` `2-5 → 3-13`、`skchr_shwaz_3` `3-2 → 4-1`）；
  - `SkillType`：**2** 例（`sktok_arcgacha` `[1, 2]`、`sktok_mjcsdw` `[0, 2]`）；
  - `SpType`：**1** 例（`sktok_mjcsdw` `[8, 1]`）。

### 1.3 黑板键命名约定与高频代表键

全量 `skill_table.json` 共出现 **1,066** 个去重黑板键名，按命名约定分为四类：

| 命名规则 | 去重键数 | 语义与消费去向 | 典型代表键 |
|---|---:|---|---|
| **含 `@`**<br>子系统/攻击模式 | 316 | 在 `BasicSkill.AssignData` 中经 `GenerateBlackboardWithPrefix("attack@")` 剥离前缀写入 `m_attackBlackboard`，供给特定模式或攻击能力 | `attack@atk_scale`（781 条）、`attack@max_target`（771）、`attack@trigger_time`（320）、`attack@sluggish`（223）、`attack@stun`（192）、`attack@heal_scale`（160） |
| **含 `.`**<br>作用域限定 | 297 | 限定目标 Buff、动作模板或子能力的局部作用域，常与 `[...]` 组合使用 | `indigo_s_2[damage].atk_scale`、`attack@s2c.atk_scale`、`horn_s_3[overload_start].*` |
| **含 `[...]`**<br>标签/子阶段限定 | 208 | 配合 `BuffData.buffKey` 与 `stripBlackboardParamsWithBuffKey = 1` 剥离前缀后注入单个 Buff 局部黑板 | `pinecn_s_2[a].atk`、`blackd_s_2[period].cost` |
| **`ability_*` 前缀**<br>能力几何参数 | 2 | 直接由 `BasicSkill.AssignData` 或范围组件消费 | `ability_range_forward_extend`（207 条）、`ability_range_radius` |

通用高频无前缀基础键包括 `atk`（4,010 条 / 414 技能）、`atk_scale`（2,797 / 299）、`attack_speed`（1,222 / 130）、`def`（1,205 / 128）、`base_attack_time`（1,187 / 119）、`cnt`（697 / 93）、`cost`（652 / 103）、`stun`（585 / 71）、`interval`（536 / 76）、`max_target`（531 / 54）、`duration`（517 / 61）、`max_hp`（420 / 49）、`hp_ratio`（392 / 55）、`prob`（387 / 47）、`heal_scale`（380 / 41）、`talent_scale`（373 / 38）、`force`（367 / 42）与 `block_cnt`（353 / 38）。

---

## 2. 战前覆写与卡组 Dummy 预附着

### 2.1 18 类 Skill / SP / Ability 相关 Rune 覆写

命名空间 `Torappu.Battle.Runes.Internal`（`L515972–L518063`）包含 **18** 个与技能、SP 或动态能力相关的 Rune 类。它们均继承自 `Torappu.Battle.Runes.Rune`（`L515587`，持有 `rData 0x10` 与 `valid 0x18`），自身无实例字段，参数全部直接从 `rData.blackboard` 读取：

| 分组与基类 | 包含类与核心入口（RVA） | 覆写作用域 |
|---|---|---|
| **关卡预设替换**<br>`BasicLevelRune`（1 类） | `LPredefinesSkillReplace`（`PreprocessBattlePlayerData` `0xDA92D0`、`PreprocessLevelData` `0xDA96A0`、`PreprocessLevelOptions` `0xDA99E0`） | 关卡预设阶段替换目标实例的技能索引 `skillIndex` |
| **干员侧技能 Rune**<br>`BasicCharacterRune`（7 类） | `CSkillCdMul`（`0xDA0730`）、`CSkillCdAdd`（`0xDA0540`）、`CSkillBlackboardAdd`（`0xDA0300`）、`CSkillBlackboardMul`（`0xDA0420`）、`CSkillRangeAssign`（`0xDA0980`）、`CSharedBlackboardAssign`（`0xDA0190`）、`CDynamicAbilityNew`（`0xD9F820`） | 通过 `DoPreprocessChar(ref CharacterInOut, Character)` 在角色数据预处理阶段改写干员 `mainSkill`、共享黑板或 `runtimeData.dynamicAbilities` |
| **敌方侧技能 Rune**<br>`BasicEnemySkillRune`（基类 + 7 子类）与 `BasicEnemyRune`（2 类） | `BasicEnemySkillRune`（`Verify` `0xD9DC70`、`DoPreprocessEnemy` `0xD9DA70`）；7 子类：`ESkillRangeMul`（`0xDA2370`）、`ESkillCdMul`（`0xDA1FB0`）、`ESkillSpCostAdd`（`0xDA2610`）、`ESkillInitCdMul`（`0xDA2190`）、`ESkillInitCdAdd`（`0xDB82A0`）、`ESkillBlackboardMul`（`0xDB8130`）、`ESkillBlackboardAdd`（`0xDB8030`）；另 2 类：`ESkillSpMaxInitAdd`（`0xDA27E0`）、`EDynamicAbilityNew`（`0xDA1A60`） | `BasicEnemySkillRune` 在 `DoPreprocessEnemy` 中过滤并分发至 `DoPreprocessEnemySkill(ESkillData, Enemy)`；`ESkillSpMaxInitAdd` 与 `EDynamicAbilityNew` 直接作用于敌方实体数据 |

> 集成战略模式下，`Torappu.Battle.Roguelike.Internal` 另定义了藏品侧动态能力注入类 `CDynamicAbilityNew`（`0xDB7C20`，`L520475`）与 `EDynamicAbilityNew`（`0xDF6940`，`L520829`）。

两个典型 Rune 的精确执行逻辑如下：

1. **`CSkillCdMul.DoPreprocessChar`（`0xDA0730`）**：读取 `character.get_data().mainSkill`（`BattleCharacterData+0x110`），若非空则从 `rData.blackboard` 读取 float 键 `"scale"`。函数解包 **`mainSkill.spData.spCost`**（`SpData+0x34`，`ObscuredInt`），按 `scale` 缩放并经 `UnityEngine.Mathf` 区间取整后写回 `spCost`。该方法修改的目标是技力消耗 `spCost`，而非初始技力 `initSp`（`SpData+0x48`），且不使用传入的 `inOut` 参数。
2. **`LPredefinesSkillReplace.PreprocessLevelData`（`0xDA96A0`）**：从 Rune 黑板读取 `"key"`、`"char"` 与整数 `"skill"`；若 `"key"` 与 `"char"` 同时为空则输出错误日志并返回。随后遍历 **`levelData.predefines.tokenInsts`**（`+0x18`）与 **`levelData.hardPredefines.tokenInsts`**（`+0x18`），不遍历 `characterInsts`、`characterCards` 或 `tokenCards`。对每个 `PredefinedCharacter` 实例，当 `inst.GetAliasId() == key` 或 `inst.inst.characterKey == char` 时，将其 `skillIndex`（`+0x30`）覆写为 `"skill"`。

### 2.2 卡组预处理与 `CardBuffWithSkill.DealAttachInDummy`

在战斗开局构建手牌与待部署区时，卡组通过 Dummy 预览预制体将卡牌级效果提前注入 `Deck.Card`，不依赖干员实际部署下场：

```text
Deck.PreprocessDeck (0x70CF40)
 └─ Deck.Card.Init (0x6FE300 / TokenCard.Init 0x72B320)
     └─ TouchPrefab (CharacterCard 0x718FA0 / TokenCard 0x72C480)
         └─ 闭包 <Init>b__0(Character) (0x72D620)
             ├─ Deck.Card.OnFetchDataFromPrefab (0x6FE810)
             ├─ Deck.Card._PreprocessRunes (0x702290)
             ├─ Deck.Card.DealDummyTalent (0x6FCFF0)
             └─ BasicSkill.DealDummySkillBehaviours(Deck, Deck.Card) (0x9C71C0)
                 └─ m_behaviours[i].DealAttachInDummy(Deck, Deck.Card) (Slot 14, 0x9CF950)
```

- **`BasicSkill.DealDummySkillBehaviours`（`0x9C71C0`）**：直接读取 `m_behaviours`（`0xD8`）并按长度顺序调用每个元素的 `DealAttachInDummy(deck, card)`（依赖 `Awake` 已初始化非空数组）。
- **`CardBuffWithSkill.DealAttachInDummy`（`0xD8B880`）**：在全部 20 个 `BasicSkill.Behaviour` 子类中，只有 `CardBuffWithSkill`（`L514052`）重写了此虚方法。执行步骤为：
  1. 获取 `deck.managedCardBuffController`，分配长度为 **3** 的 `Deck.Card.CardBuffModifier[]` 数组；
  2. 以 `_additionBuildableType`（`0x30`）与 `_additionalBuildableMask`（`0x34`）构造 `AdditionalBuildCondition`，连同 `_dontOccupyDeployCnt`（`0x2C`）实例化 `MiscSettingModifier`（`ignoreRespawningState = false`、`dontOccupyMaxDeployCnt = false`、`notValidToBuild = false`）；
  3. 将该 `MiscSettingModifier` 写入数组索引 **`[2]`**（索引 `[0]` 与 `[1]` 保持 `null`）；
  4. 以 `_cardBuffKey`（`0x20`）、`_lifeType`（`0x28`）、`cardAnimOnPlay = null` 和修饰器数组构造 `Deck.Card.CardBuff`，调用 `managedCardBuffController.RegisterCardBuff(card, cardBuff)` 注册卡牌级 Buff。
- **Dummy 预览被动隔离（`PassiveSkill.OnInit`，`0x9ED280`）**：部署拖拽或卡组预处理创建的预览实体满足 `Unit.isDummy == true`。`PassiveSkill.OnInit` 仅在 `!ability.isAttached && (_attachInDummy || !isDummy)` 时才调用 `ability.Attach(owner)`，从而默认避免被动技能能力在 Dummy 实体上生效。

---

## 3. `Character` 实例化、数据流与黑板合并链

### 3.1 `Character._PreprocessSkill` 与技能预制体实例化

在 `Character._AssignData`（`0xAC4BB0`）初始化干员实体时，依次经由 `_PreprocessSkill` 与 `_AssignSkill` 完成技能预制体创建与数据注入：

1. **`Character._PreprocessSkill(SkillData data)`（`0xAC7E20`）**：
   - 若 `data == null` 直接返回。
   - 调用 `data.InitIfNot()`（`0x257B310`）与 `data.get_isValid()`（`0x257B4F0`）。**若 `!data.isValid`**，函数仍将 `this.m_skillData`（`0x3F0`）赋值为该无效 `data`，但不创建 `m_skill`（`0x3E8` 保持 `null`）即直接返回。
   - 若 `data.isValid == true`，调用 `BattleController.instance.CreateSkill(data)`（`0x659320`，内部转由 `BattleFactory.CreateSkill` `0x968510` 实例化预制体）并写入 `m_skill`（注：`_PreprocessSkill` 内联了热更委托判断并直接调用 `BattleController.CreateSkill`，未通过虚槽 238 走 `Character.CreateSkill` `0xAB9770`）。
   - 若返回的 `m_skill == null`，抛出 `Torappu.ResourceException(data.prefabKey, "Failed to load!")`。
   - 将 `m_skill.transform` 挂载到 `this.directionTransform` 下（若 `directionTransform == null` 则挂到 `this.transform`），调用 `Torappu.Misc.Reset(m_skill.transform)` 重置本地变换，最后写入 `this.m_skillData = data`。

### 3.2 `Character._AssignSkill` 与 `UnitDataFlowConfig.GetDelta`

`UnitDataFlowConfig`（`L468822`）用于将干员自身天赋、特性或技能的黑板数值与 `rangeId` 按规则流向目标子系统（支持 `ASSIGN = 0`、`ADDITION = 1`、`MULTIPLIER = 2`、`SCALE_TO_ONE = 3`、`ASSIGN_STR = 4` 五种运算及 `_overrideRangeId` 覆写）。

1. **`Character._AssignSkill(skillData, externalBlackboard, talentMap)`（`0xAC5290`）**：
   - 先将 `this.m_talentRange`（`0x3C8`）重置为 `string.Empty`。
   - 当 `m_skill != null` 时：
     - **仅当 `this._preprocessData`（`0x393`）为 `true` 时**，调用 `m_dataFlowConfig.GetDelta(skillData.blackboard, UnitDataFlowConfig.DataType.SKILL /*1*/, null)` 计算增量 `Delta`；若 `_preprocessData == false`，则跳过 `m_dataFlowConfig` 并传入默认空 `Delta`。
     - 虚调用 `m_skill.AssignData(skillData, this, externalBlackboard, ref delta)`（`BasicSkill` Slot 51）。
     - **在 `AssignData` 之后、`PostprocessData` 之前**，检查 `m_skill.blackboard` 中键 `"talent_range_flag"`：若存在且 float 值 `> 0.0f`，则将 `this.m_talentRange` 写为 `skillData.rangeId`（`0x20`）。
     - 最后调用 `m_skill.PostprocessData(talentMap)`（`0x9CB4C0`）。
2. **`UnitDataFlowConfig.GetDelta(blackboardSource, target, talentKey)`（`0xB3CAE0`）**：
   - 新建空 `Blackboard` 与 `string.Empty` 初始化返回结构体 `Delta`。
   - 遍历 `m_modifiers`（`0x20`）：当 `target != DataType.TALENT (0)`，或 `(!string.IsNullOrEmpty(mod.targetTalentKey) && talentKey == mod.targetTalentKey)` 时，调用 `Modifier.Execute(ref mod, ref result, blackboardSource, target)`（`0xB3B520`）执行目标类型匹配与黑板/范围合并。

### 3.3 `BasicSkill.AssignData` 11 步装配序与黑板优先级

`BasicSkill.AssignData(SkillData data, Character owner, Blackboard externalBlackboard, UnitDataFlowConfig.Delta modifier)`（`0x9C5E10`，Slot 51）按以下精确顺序完成数据注入与子组件绑定：

1. **绑定宿主与原始数据**：写入 `m_data = data`（`0xB0`）与 `m_owner = owner`（`0xA8`）。
2. **合并外部黑板**：若 `externalBlackboard != null`，执行 `this.blackboard = Blackboard.Union(data.blackboard, externalBlackboard)`；否则直接将 `data.blackboard` 赋给 `this.blackboard`（`0x118`）。
3. **解析初始范围**：`rangeId = (data.rangeId != null) ? data.rangeId : owner.defaultRangeId`（此处仅判 `!= null`，未用 `IsNullOrEmpty`）。
4. **读取范围半径**：若 `this.blackboard != null`，通过 `GetFloatOrDefault` 读取 `"ability_range_radius"`；否则取 `-1.0f`。
5. **应用 `UnitDataFlowConfig.Delta`**：若 `!modifier.IsNull()`：
   - 若 `modifier.blackboard != null`，再次执行 `this.blackboard = Blackboard.Union(this.blackboard, modifier.blackboard)`；
   - 若 `!string.IsNullOrEmpty(modifier.rangeId)`，覆写 `rangeId = modifier.rangeId`。
   - 由此确立技能黑板的三层覆盖优先级：**`SkillData.blackboard` ＜ `externalBlackboard` ＜ `UnitDataFlowConfig.Delta.blackboard`**。
6. **解析 `signalId`（`_GenerateSignalId`）**：若 `!data.isPrefabKeyOverridden || string.IsNullOrEmpty(data.prefabKey)`，取 `data.skillId`（`0x18`）；否则取 `data.prefabKey`（`0x50`）。
7. **写回 `attack@duration`**：若 `_writeDurationToAttackBlackboard`（`0x49`）为 `true` 且 `this.blackboard != null`，读取 `"duration"`（默认 `FP(-1)`）；若 `"attack@duration"` 尚不存在且 `duration > 0`，则写入 `this.blackboard["attack@duration"] = duration`。
8. **装配主 `m_ability` 与 `_extraAbilities`**：
   - 以 `{ blackboard = this.blackboard, signalId, rangeId, rangeRadius, familyGroup = this.familyGroup }` 构造 `Ability.Options`，调用 `m_ability.SetData(owner, options)`（`0x60C8D0`），并绑定 `m_ability.onCastStart = OnSkillStart` 与 `m_ability.onCastFinish = OnCastFinish`（Slot 79）；
   - 遍历 `_extraAbilities`（`0x50`）中的每个非空元素：若 `_attachSignalIds`（`0x4A`）为 `true`，构造 `signalId = "{0}.extra.{1}"`，否则传 `string.Empty`，分别调用 `extraAbility.SetData(owner, options)`（附加能力不绑定 `onCastStart` / `onCastFinish`）。
9. **读取覆盖参数与状态复位**：同步 `m_playCharWordWithPassiveType = _playCharWordWithPassiveType`，置 `m_waitForSkillEnd = false`；从黑板读取 `"skill_max_trigger_time"`（默认 `_maxTriggerTime`）写入 `m_maxTriggerTime`（`0xCC`），读取 `"skill_cost_min_sp"`（默认 `-1`）写入 `m_costMinSp`（`0x9C`）。
10. **剥离生成 `m_attackBlackboard`**：调用 `this.blackboard.GenerateBlackboardWithPrefix(ref m_attackBlackboard, "attack@")` 生成 `m_attackBlackboard`（`0xB8`）。由于步骤 7 发生在此之前，写回的 `"attack@duration"` 会一并剥离为 `m_attackBlackboard["duration"]`。
11. **初始化校验器与 Behaviours**：依次调用 `_beginAnimValidator?.SetData(owner, this.blackboard, false)`、遍历 `m_behaviours` 调用 `m_behaviours[i].AssignData(this.blackboard)`（Slot 5），以及 `_availableValidator?.SetData(owner, this.blackboard, false)`。

`CastSkill.AssignData`（`0x9D1E50`）在调用 `base.AssignData` 之后，仅执行两项扩展：若 `_trigger`（`0x120`）非空则调用 `_trigger.SetData(this.blackboard)`，并将缓存字段 `m_hideRangeToShow`（`0x145`）同步为序列化字段 `_hideRangeToShow`（`0x131`）。`BasicSkill.AssignData` 与 `CastSkill.AssignData` 均不读写 `_attackBlackboardModeIndex`（`0x2C`）。

### 3.4 `BasicSkill.OnInit` 与 `Character._PostProcessSharedBlackboard`

- **`BasicSkill.OnInit()`（`0x9C99D0`，Slot 60）**：负责重置运行态字段并将初始化转发至行为组件，具体包括：将 `m_registeredAsModifier`（`0xC8`）置 `false`、`m_triggerCnt`（`0x90`）清零、`m_isOverloaded`（`0x9A`）置 `false`；将 `m_beginAnim`、`m_beginAnimDown` 与 `m_rangeIdModeIndex` 还原为预制体序列化默认值；随后遍历 `m_behaviours` 调用 `Behaviour.OnInit()`（Slot 11）。组件收集与修饰器注册不在此函数中执行（`m_behaviours` 收集发生于 `Awake` `0x9C6AC0` 等初始化前置阶段）。
- **`Character._PostProcessSharedBlackboard()`（`0xAC7A70`，Slot 240）**：读取 `data.shared.blackboard`（`BattleCharacterData.SharedData+0x38`）中的布尔键 `"disable_click_character_info"`（`data` 或 `data.shared` 为空时取 `false`），写入 `m_dynamicallyDisableClickCharacterInfo`（`0x538`），并调用 `m_disableClickState.SetState(DisableClickCharacterInfoReasonMask.RUNE /*5*/, value)` 同步干员点击信息面板的屏蔽状态。该方法不修改 `m_skill` 或 `SkillData`。

---

## 4. `[uc]skills` 预制体组件树与 BSON 模板桥接

### 4.1 预制体解包规模与组件发现机制

技能资源包 `[uc]skills.9ad938.ab` 共注册 **1,574** 个技能预制体（`skchr_*` 952、`sktok_*` 608、`skcom_*` 11、`skill_*` 3），包含 **3,033** 个 `GameObject`、**3,033** 个 `Transform` 与 **7,378** 个 `MonoBehaviour`，覆盖 **239** 个 C# 脚本类。

- **`BasicSkill` 挂载规律**：全包共 **1,575** 个 `BasicSkill` 实例（涵盖 24 个子类）。除 `sktok_tooltree.prefab` 根 GO 无 `BasicSkill`、在其子 GO `Enemy` 与 `Ally` 各挂载 1 个 `PassiveSkill` 外，其余 1,573 个预制体均在根 GO 上挂载唯一 1 个 `BasicSkill` 子类（高频为 `CastSkill` 919、`PassiveSkill` 170、`AppearSkill` 163、`ReplacementSkill` 69、`ReplacementSkillFixed` 66、`AttachOrDetachSkill` 42、`CastSkillWithLimitTimes` 36、`CastSkillWithCost` 32、`CastSkillWithSuspendable` 29）。
- **`BasicSkill.Behaviour` 运行时发现**：在序列化数据中，`BasicSkill` 不以显式引用数组保存行为组件，而是由运行时通过同 GO 上的 `GetComponents` 收集并填充 `m_behaviours`（`0xD8`）。高频 Behaviour 包括 `BuffDuringSkill`（66）、`BuffAfterSkill`（57）、`SandboxV3RecipeHolder`（22）、`FeverCommonBehaviour`（11）、`SkillSubTalents`（11）、`ReadySkillEffect`（11）、`ChantBeforeSkill`（4）与 `ModifySpDataAfterSkillCast`（3）。
- **`Ability` 与索敌组件规模**：技能预制体中共挂载 **2,267** 个 `AbilityStandard` 子类实例（58 类，高频为 `ActiveBuffAbility` 793、`PassiveBuffAbility` 191、`MeleeAttack` 142、`EmptyAnimatedAbility` 124、`RangedAttack` 123、`EmptyAbility` 120、`AnimatedActionToTargetAbility` 103、`AuraAbility` 83、`GlobalAuraAbility` 83），并配合 **741** 个 Range、**813** 个 Selector、**257** 个 TargetValidator、**321** 个 Trigger 及 **25** 个 ToggleChecker 组件。

### 4.2 `BuffData` 模板引用与 BSON 桥接

全量技能预制体的 `MonoBehaviour` 中共包含 **2,751** 个 `BuffData` 结构体（分布于 `_buffs`、`_passiveBuffs`、`_activeBuffs`、`_buffsToToken` 等数组）：

| 维度 | 统计结果 | 装配与运行语义 |
|---|---|---|
| **`templateKey` 指向**<br>（2,749 非空 / 1,110 唯一键） | **1,110 / 1,110（100%）** 指向 `buff_template_holder._templates`（9,325 条）；**0 / 1,110** 来自 `buff_table.json`（115 条） | 每个模板定义 `effectKey`、`onEventPriority` 与 `eventToActions` 动作节点图（详见 [Buff 生命周期与容器机制](../../status/buff-system.md) 与 [Action.Nodes 动作节点系统](../../status/action-nodes.md)） |
| **高频 `templateKey`** | `empty`（692）、`switch_mode_restart_fsm`（307）、`switch_mode`（133）、`suicide`（31）、`charge_cost`（29）、`periodic_cost`（25）、`instant_kill`（24） | `switch_mode_restart_fsm`（307 例）与 `switch_mode`（133 例）是技能期切换干员 `UnitMode` 的主要实现载体 |
| **局部黑板与前缀剥离** | `local blackboard` 非空 **734** 条；`stripBlackboardParamsWithBuffKey = 1` 共 **117** 条；`isDurableBuff = 1` 共 **13** 条；`blackboardPrefix` 全空（0 / 2,751） | `local blackboard` 常用于传入固定参数（如 `mode=2.0/3.0` 或监听目标 `ability_name`）；开启 `stripBlackboardParamsWithBuffKey` 时按 `buffKey` 剥离技能黑板中的 `skill_id[tag].param` 注入该 Buff；属性修饰器则通过 `loadFromBlackboard = 1` 直接读取 `atk`/`def`/`attack_speed` 等标准键 |

### 4.3 三类典型预制体组件拓扑

1. **主动多目标攻击 + 附带己方 Buff**（`skchr_texas_2.prefab`，对应 `SkillType=1, SpType=1, Duration=0.0, RangeId="x-1"`）：

```text
GO skchr_texas_2
├─ CastSkill                    [_rangeIdUsageType=7, _allowNoTarget=1]
├─ MultiRangedAttack            [_atkScaleKey="atk_scale" ◀── Blackboard["atk_scale"]]
│    ├─ _selector ────────────▶ GO Selector/AdvancedSelector
│    └─ _activeBuffs[0]         [buffKey="stun", templateKey="empty", abnormalFlags=[0], durationKey="stun"]
├─ BuffToOwner                  [_buffs[0]: templateKey="charge_cost" ◀── Blackboard["cost"]]
├─ UberEffectEmitter            [_castEffects: "texas_skill_01_start", ...]
└─ Child GO Selector
     ├─ AutoLoadBoxRange        [_useBlackboardRangeId=0 → 读取技能 RangeId="x-1"]
     └─ AdvancedSelector        [_maxTargetKey="max_target"]
```

2. **永续光环封装 + 多子域校验**（`skchr_skadi2_2.prefab`，对应 `SkillType=2, SpType=1, Duration=-1.0`）：

```text
GO skchr_skadi2_2
├─ CastSkill                    [_attackBlackboardModeIndex=2, _switchToState=0]
│                               ▲ 技能黑板中 "attack@*" 剥离后写入 m_attackBlackboard
├─ ActiveAbilityWrapper         [_isInfinity=1 ◀── Duration=-1.0]
│    └─ _wrappedAbilities ────▶ [GO Aura/AuraAbility, GO TriggerTokenAura/GlobalAuraAbility]
├─ ThreePartChannelingAnimation / UberEffectEmitter
├─ Child GO Aura
│    ├─ AuraAbility
│    │    ├─ _buffs             ["skadi2_s_2[atk]" → "atk_to_atk[final_addition]",
│    │    │                      "skadi2_s_2[def]" → "def_to_def[final_addition]"]
│    │    ├─ _passiveBuffs[0]   [templateKey="switch_mode_restart_fsm", local blackboard: mode=2.0]
│    │    └─ _targetValidator ▶ FilterBuffTargetValidator [_excludeKey=1, _buffs=["immune_to_encourage"]]
│    ├─ AutoLoadBoxRange
│    └─ FilterBuffTargetValidator
└─ Child GO TriggerTokenAura
     ├─ GlobalAuraAbility       [_buffs[0]: templateKey="skadi2_s[trigger_token]"]
     └─ TokenOrHostTargetValidator
```

3. **替换普攻 + 技能期状态监听 + 额外治疗触发**（`skchr_blemsh_1.prefab`，对应 `SkillType=2, SpType=1, Duration=0.0, RangeId="x-4"`）：

```text
GO skchr_blemsh_1
├─ ReplacementSkill             [_extraAbilities ▶ [GO Heal/Heal], _rangeToShow ▶ GO Heal/Selector]
├─ AbilityParallelGroup         [_abilities ▶ [GO Attack/MeleeAttack]]
├─ BuffDuringSkill              [_buffs[0]: buffKey="blemsh_s_1_listener[heal]", templateKey="blemsh_s_1_heal",
│                                local blackboard: ability_name="blemsh_s_1[heal]"]
├─ Child GO Attack
│    ├─ MeleeAttack             [_atkScaleKey="atk_scale" ◀── Blackboard["atk_scale"]]
│    └─ UberEffectEmitter
└─ Child GO Heal
     ├─ Heal                    [_metadata.namedAsAlias="blemsh_s_1[heal]", _selector ▶ GO Selector]
     ├─ UberEffectEmitter
     └─ Child GO Selector
          ├─ SelectorTrigger / AdvancedSelector [_maxTargetKey="max_target"]
          └─ AutoLoadBoxRange   [_useBlackboardRangeId=0 → 读取 RangeId="x-4"]
```

---

## 5. 天赋与模组挂载

干员根层/形态层天赋（`BasicTalent`）与专属模组特性、天赋及白值（`UniEquipUtil`）在 `Character._AssignData` 同一装配管线中完成注入，完整机制与 RVA 索引见 [天赋体系与模组装配](../../unit/talents-and-equips.md)（信号标识由 `Unit.GenerateTalentSignalId` `0xB437A0` 生成）。
挂载于技能预制体、随技能启停动态生效的附带子天赋组件 `SkillSubTalents`（`BasicSkill.Behaviour`）见 [技能生命周期、派生体系与 Behaviour 扩展](./lifecycle-and-subclasses.md#32-全部-20-个-basicskillbehaviour-子类清单)。

---

## 6. 参考源码索引

所有类定义、行号与 RVA 均源自 [dump.cs](../../assets/il2cpp/dump.cs)（`2.8.01`）。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `SkillDataBundle::TryGetSkill` (`0x257AAD0`)<br>`SkillDataBundle::_GetPrefabKey` (`0x257ADB0`)<br>`SkillData::InitIfNot` (`0x257B310`)<br>`SkillData::get_isValid` (`0x257B4F0`) | 静态表按等级与 `overridePrefabKey` 构建 `SkillData` 与有效性判定 |
| §2 | `CSkillCdMul::DoPreprocessChar` (`0xDA0730`)<br>`CSkillCdAdd::DoPreprocessChar` (`0xDA0540`)<br>`CSkillBlackboardAdd::DoPreprocessChar` (`0xDA0300`)<br>`CSkillBlackboardMul::DoPreprocessChar` (`0xDA0420`)<br>`CSkillRangeAssign::DoPreprocessChar` (`0xDA0980`)<br>`CSharedBlackboardAssign::DoPreprocessChar` (`0xDA0190`)<br>`CDynamicAbilityNew::DoPreprocessChar` (`0xD9F820`) | 干员侧技能 Rune 预处理；`CSkillCdMul` 按 `"scale"` 缩放 `spData.spCost (0x34)` |
| §2 | `LPredefinesSkillReplace::PreprocessLevelData` (`0xDA96A0`)<br>`BasicEnemySkillRune::DoPreprocessEnemy` (`0xD9DA70`)<br>`BasicEnemySkillRune::Verify` (`0xD9DC70`)<br>`ESkillSpMaxInitAdd::DoPreprocessEnemy` (`0xDA27E0`)<br>`EDynamicAbilityNew::DoPreprocessEnemy` (`0xDA1A60`) | 关卡预设仅遍历 `tokenInsts` 覆写 `skillIndex (0x30)`；敌方技能与 SP Rune 分发 |
| §2 | `Deck::PreprocessDeck` (`0x70CF40`)<br>`Deck.Card::Init` (`0x6FE300`)<br>`BasicSkill::DealDummySkillBehaviours` (`0x9C71C0`)<br>`CardBuffWithSkill::DealAttachInDummy` (`0xD8B880`)<br>`PassiveSkill::OnInit` (`0x9ED280`) | 卡组 Dummy 预附着链、`CardBuffModifier[2]` 注册卡牌 Buff 与 Dummy 被动隔离 |
| §3 | `Character::_PreprocessSkill` (`0xAC7E20`)<br>`Character::CreateSkill` (`0xAB9770`)<br>`BattleController::CreateSkill` (`0x659320`)<br>`BattleFactory::CreateSkill` (`0x968510`) | 技能预制体实例化、无效 `SkillData` 处理、`ResourceException` 与节点挂载 |
| §3 | `Character::_AssignSkill` (`0xAC5290`)<br>`UnitDataFlowConfig::GetDelta` (`0xB3CAE0`)<br>`UnitDataFlowConfig.Modifier::Execute` (`0xB3B520`)<br>`Character::_PostProcessSharedBlackboard` (`0xAC7A70`) | `_preprocessData` 门控的数据流覆写、`"talent_range_flag"` 回写与点击屏蔽状态同步 |
| §3 | `BasicSkill::Awake` (`0x9C6AC0`)<br>`BasicSkill::AssignData` (`0x9C5E10`)<br>`BasicSkill::PostprocessData` (`0x9CB4C0`)<br>`BasicSkill::OnInit` (`0x9C99D0`)<br>`CastSkill::AssignData` (`0x9D1E50`) | 11 步黑板合并与 `attack@` 剥离、`Ability.SetData` 装配、运行计数复位与 `_trigger` 绑定 |
