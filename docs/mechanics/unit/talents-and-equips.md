# 天赋体系与模组装配

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [实体与状态机](./entity-and-states.md) · [技能装配](./skill/assembly.md) · [Buff 生命周期与 ActionNode](../status/buff-system.md) · [Action.Nodes 动作节点](../status/action-nodes.md) · [异常状态与抵抗免疫](../status/abnormal-states.md) · [属性系统](../combat/attributes.md) · [费用、待部署区与再部署](../stage/cost-and-deck.md)

《明日方舟》的干员天赋以抽象基类 `Torappu.Battle.BasicTalent` 及 54 个派生子类为核心，结合形态容器 `UnitMode`、声明式数据流组件 `UnitDataFlowConfig` 与专属模组系统 `UniEquip`，共同构成从战前数据融合、预制体动态注入、属性白值分层到局内条件启停的完整能力管线。

![干员天赋体系与模组装配管线](../diagrams/unit-talents-and-equips.svg)

---

## 1. 天赋基类、形态挂载与完整装配时序

### 1.1 `BasicTalent` 基类职责与双层归属

`Torappu.Battle.BasicTalent`（`TypeDefIndex: 11212`，[dump.cs](../assets/il2cpp/dump.cs) `L441650`）继承自 `MonoBehaviour`，实现 `IHotfixable`、`IBuffSource` 与 `IEffectSource`，并通过 `[RequireComponent(typeof(Ability))]` 强制绑定同节点核心能力组件 `m_ability`（于 `Awake` `0x9DDE90` 缓存）。`BasicTalent` 本身不直接定义 `OnInit`、`OnBorn` 或 `OnTick`，而是作为配置数据与 `Ability` 之间的适配壳层，由宿主 `Unit` / `Character` 与形态 `UnitMode` 驱动装卸。

战斗单位的天赋组件按节点层级划分为两层：

| 归属层 | 宿主容器与字段 | 收集与归属判定 | 生命周期与生效范围 |
|---|---|---|---|
| **根层（Root）** | `Unit.talents`（`0x280`，`BasicTalent[]`） | `Unit.RecollectTalents()`（`0xB480A0`）以 `GetComponentsInChildren<BasicTalent>(includeInactive: true)` 收集全树组件 | `parentMode == null`（`isRootTalent == true`），跨形态常驻生效，且可在 `_PreprocessTalents` 向主技能提供 `"skill@"` 黑板键 |
| **形态层（Mode）** | `UnitMode.talents`（`0xC8`，`BasicTalent[]`） | `UnitMode._InitTalents()`（`0xB40380`）与 `UnitMode.RecollectTalents()`（`0xB3FCA0`）收集该形态子树并调用 `SetParentMode(mode)` | `parentMode != null`，仅在所属 `UnitMode` 激活时挂载（除非覆写 `affectWhenNotRootTalent`），切形态时随旧形态卸载、新形态挂载 |

> `Unit.talents` 包含单位根层与全部 `UnitMode` 节点下的所有 `BasicTalent` 实例（含未激活物体），因此赋值阶段可由单次遍历覆盖全树，而启停门控则交由后续 `CheckRootOrValidModeTalent` 执行。

### 1.2 从 `Character._AssignData` 到 `BasicTalent.Attach` 的完整装配时序

干员实例化后，数据注入、模组预制体替换、黑板流转与天赋挂载严格按以下顺序执行：

```text
Character._AssignData (0xAC4BB0)
 ├─ 1. 绑定 _traitAbility → m_traitAbility；执行 PreInit / set_data / SetupSkin
 ├─ 2. _PreprocessEquip (0xAC7BC0)
 │     ├─ _EquipProcessTalents (0xAC6720 / 内联) → UniEquipUtil.ReplaceTalentPrefab → RecollectTalents
 │     └─ _EquipProcessTrait (0xAC6920) → UniEquipUtil.AddTraitPrefab → 写回 m_traitAbility
 ├─ 3. _PreprocessTrait (0xAC8750) → 构造 traitTalentData（当 trait.prefabKey 非空）
 ├─ 4. _PreprocessTalents (0xAC8270) → 构建 talentMap；仅非 Dummy 且 isRootTalent 提取 "skill@" 至 skillBlackboard
 ├─ 5. _PreprocessSkill (data.mainSkill)
 ├─ 6. _GetDefaultModeIndex (0xAC6EC0) / _GetDefaultRangeId (0xAC7130)
 ├─ 7. 若 _preprocessData == true 且 m_dataFlowConfig != null → UnitDataFlowConfig.Init (0xB3CD90)
 ├─ 8. _AssignSkill (data.mainSkill, skillBlackboard, talentMap, ...)
 ├─ 9. _AssignTalents (0xAC5560) → 统一赋值 Root 与 Mode 天赋，不符则 MarkInvalid，最后全部 SetActive(false)
 ├─ 10. _AssignTrait (0xAC5970) → 冲突截断 + 仅 isValidRootTalent 处理特性黑板 + 原始黑板算 Delta 覆盖
 └─ 11. AssignDynamicAbility (data.runtimeData.dynamicAbilities)
        │
        ▼
Character.OnInit (0xABE860)
 ├─ 1. Unit.OnInit (0xB46050)
 │     ├─ 遍历 _modes → UnitMode.OnInit → UnitMode._InitTalents (0xB40380) 写入 parentMode
 │     ├─ InitCommonAbilities / InitDynamicAbilities / _TouchBakeMuzzleData
 │     └─ SwitchMode(defaultModeIndex, force:true, isInit:true, restartFSM:false)
 ├─ 2. 初始化 Character.m_skill
 ├─ 3. 遍历 Unit.talents：满足 CheckRootOrValidModeTalent(currentMode) && (!isDummy || attachInDummy) 则 Attach(this)
 └─ 4. _SpawnDeckBuffs()
```

装配链中存在四个关键边界：

1. **`_PreprocessEquip` 的热更与内联结构（`0xAC7BC0`）**：函数先检查自身热更桥；未热更时再检查 `_EquipProcessTalents` 热更桥，若仍为空则直接内联调用 `UniEquipUtil.ReplaceTalentPrefab`（`0xF4CFF0`），将 `data.uniEquips` 中的 `TALENT` 预制体注入单位节点并重建 `talents` 数组；末尾无论是否命中天赋热更，均执行 `_EquipProcessTrait`（`0xAC6920`）调用 `UniEquipUtil.AddTraitPrefab`（`0xF4C200`），并在 `!traitAsTalent` 且返回值非空时写回 `Character.m_traitAbility`（`0x508`）。
2. **`_PreprocessTalents` 的职责范围（`0xAC8270`）**：
   - 将 `data.talents` 按 `td.prefabKey` 写入新建的 `talentMap`（`set_Item` 语义允许同键后写覆盖前写），再合入非空的 `traitTalentData`；
   - **不初始化也不调用 `UnitDataFlowConfig`**，`UnitDataFlowConfig.Init(data, talentMap)` 延后至 `_GetDefaultModeIndex` / `_GetDefaultRangeId` 之后且仅在 `_preprocessData == true` 时调用；
   - 输出 `skillBlackboard` 时，若 `Unit.isDummy == true` 直接返回 `null`；非 Dummy 状态下遍历 `Unit.talents`，**仅对 `isRootTalent == true` 的天赋**在命中 `talentMap` 后调用 `GetSkillBlackboardFromRawData(td)`，通过 `Blackboard.MergeTo` 聚合 `"skill@"` 前缀键。`UnitMode` 子天赋不在此阶段向 `skillBlackboard` 贡献键。
3. **`_AssignTalents` 的统一赋值与失效标记（`0xAC5560`）**：
   - 遍历包含 Root 与全部 `UnitMode` 子天赋的 `Unit.talents`；
   - 依次校验 `talent.CheckValidBySkillIndex(data.mainSkillIndex)`（`0x9DE0F0`，`_checkValidBySkillIndex` 为空则直接返回 `true`，否则要求包含当前技能索引）与 `talentMap.TryGetValue(talent.talentKey, out td)`；
   - 两者均通过时，若 `_preprocessData == true` 则调用 `m_dataFlowConfig.GetDelta(td.blackboard, DataType.TALENT, talent.talentKey)`（`0xB3CAE0`），否则传入 `Delta.NULL`，执行 `talent.AssignData(td, this, delta)`；
   - 任一校验不通过则调用 `BasicTalent.MarkInvalid()`（`0x9DE6B0`），将 `data`（`0x48`）与 `m_owner`（`0x30`）置为 `null`（使 `get_isValid()` 返回 `false`）；
   - 每条天赋处理结束后均统一调用 `GameObjectUtil.SetActiveIfNecessary(talent.gameObject, false)` 保持初始失活。
4. **`BasicTalent.Attach` / `Detach` 本体无内置守卫**：
   - `BasicTalent.Attach(Unit owner)`（`0x9DDDC0`）不校验 `isValid` 或技能索引，直接依次执行 `gameObject.SetActive(true)`、`m_owner = owner`、`DoAttach()`（默认调用 `m_ability.Attach(owner)`）；
   - `BasicTalent.Detach()`（`0x9DE2B0`）同样无前置守卫，直接依次执行 `DoDetach()`、`m_owner = null`、`gameObject.SetActive(false)`；
   - 真正承担合法性门控的是 `_AssignTalents` 中的 `CheckValidBySkillIndex` + `MarkInvalid`，以及 `Character.OnInit` 与形态切换时执行的 `CheckRootOrValidModeTalent(currentMode)`（`0x9DDFA0`，先检查 `isValid` 即 `data != null`，再检查 `parentMode == null || parentMode == mode`）与 `(!isDummy || talent.attachInDummy)`。
5. **`Character._AssignTrait` 的特性黑板处理与数据流隔离（`0xAC5970`）**：
   - **冲突截断**：若 `data.trait.traitAsTalent == true` 且预制体同时绑定了 `_traitAbility != null`，输出错误日志并直接中断特性挂载；
   - **根天赋限定预处理**：仅遍历 **`isValidRootTalent`**（有效根天赋）调用 `talent.ProcessTraitBlackboard(bb)` 预处理特性黑板，形态限定天赋无法参与特性黑板修改；
   - **原始黑板增量覆写**：随后 `UnitDataFlowConfig.GetDelta` 读取的是**未经天赋修改的原始 `data.trait.blackboard`**，并将计算结果合入最终特性黑板——因此数据流增量可覆盖根天赋对同名特性键的修改。

### 1.3 `BasicTalent.AssignData` 数据注入与黑板/范围解析

`BasicTalent.AssignData(TalentData data, Unit owner, UnitDataFlowConfig.Delta modifier)`（`0x9DD8F0`）按固定 7 步完成单个天赋的数值与能力装配：

1. **保存数据源**：将传入 `data` 写入 `this.data`（`0x48`）。
2. **解析 `rangeId`（按优先级回退）**：
   1. 若 `applyTalentRangeBySkill == true` 且 `owner.talentRange` 非空，优先取 `owner.talentRange`；
   2. 否则取 `data.rangeId`（`0x38`）；
   3. 若仍为空，Root 天赋（`parentMode == null`）取 `owner.defaultRangeId`，形态天赋（`parentMode != null`）取 `owner.GetModeRangeId(parentMode, RangeIdUsage.TALENT /*1*/)`。
   - **干员形态范围三级优先级（`Character.GetModeRangeId` `0xABB890`）**：
     1. **主技能覆写（最高优先级）**：当存在 `m_skill`、满足 `SatisfySkillRangeIdModeIndex(mode.index)`、技能 `data.rangeId` 非空，且位掩码包含校验 **`(usage & skill.rangeidUsageType) == usage`** 通过时，返回技能 `rangeId`。`RangeIdUsage` 拆分为 `TALENT = 1`、`ATTACK_OR_COMBAT = 2`、`GENERAL_ABILITY = 4`、`ALL = 7`，使技能可精确控制仅覆写普攻范围而不改变天赋判定范围；
     2. **形态天赋覆写（次优先级）**：顺序遍历 `talents`，返回**首个**满足 `CheckValidModeTalent(mode)` 且 `GetOverrideAttackRangeID()` 非空的天赋范围（先到先得）；
     3. **基类默认回退**：调用 `Unit.GetModeRangeId`。
3. **构建私有黑板 `_CreateBlackboard(data.blackboard, owner)`（`0x9DE9C0`）**：
   - 若 `owner` 为 `Character` 且持有主技能（`hasSkill`）：
     - 若 `applyTalentScale == true`，调用 `_GenerateBlackboardByTalentScale`（`0x9DEC60`），从技能黑板读取 `"scale_delta_to_one"` 或 `"talent_scale"`，结合 `scaleCertainKeyFlag` 与 `scaleCertainKeyList` 对指定键或全量数值键缩放生成新黑板；否则直接 `new Blackboard(data.blackboard)`；
     - 若 `applyBlackboardBySkill == true`，调用 `Blackboard.AssignByPrefix(bb, skill.blackboard, "talent@")`；
     - 若 `applyStrBlackboardBySkill == true`，调用 `Blackboard.AssignValueStrByPrefix(bb, skill.blackboard, "talent@")`；
   - 否则直接克隆 `data.blackboard`。
4. **投射物范围回写**：若 `writeRangeIdToProjectileBlackboard == true` 且私有黑板与 `rangeId` 均非空，向私有黑板写入 `"projectile_range" = rangeId`。
5. **合并 `UnitDataFlowConfig.Delta`**：若 `!UnitDataFlowConfig.Delta.IsNull(modifier)`，调用 `Blackboard.MergeTo(ref blackboard, modifier.blackboard)` 叠加/覆写私有黑板；若 `modifier.rangeId` 非空，直接覆写 `rangeId = modifier.rangeId`。
6. **计算范围半径 `_GetRangeRadius(data, owner)`（`0x9DEE90`）**：先调用 `owner.GetModeRangeRadius(parentMode)` 获取基准半径；若原始 `data.blackboard != null`，再以基准半径为默认值调用 `data.blackboard.GetFloatOrDefault("range_radius", radius)` 覆写（读取对象为原始 `data.blackboard`，不包含上述合并后的私有黑板增量）。
7. **注入同节点 `Ability`**：以 `{ blackboard, signalId = Unit.GenerateTalentSignalId(owner.id, owner.tmplId, talentKey), rangeId, rangeRadius, familyGroup = Ability.FamilyGroup.TALENT (3) }` 构造 `Ability.Options`，调用 `m_ability.SetData(owner, options)`。

此外，通用子类 `Talent` 提供两项向外投送黑板的虚方法：

- **`Talent.GenerateAttackBlackboard(UnitMode mode)`（`0xA086C0`）**：当 `_attackBlackboardModeIndex >= 0` 时，校验 `mode.index` 是否等于 `_attackBlackboardModeIndex` 或包含于 `_extraAttackBlackboardModeIndices`（不满足返回 `null`）；匹配或 `_attackBlackboardModeIndex < 0`（不限形态）时，调用 `Blackboard.GenerateBlackboardWithPrefix(data.blackboard, out result, "attack@")` 提取普攻黑板。
- **`Talent.GetSkillBlackboardFromRawData(TalentData talentData)`（`0xA087F0`）**：当 `_fromRawDataToSkill == false` 时忽略传入参数改用 `this.data`；若 `_influenceSkillBlackboard == true` 且目标黑板非空，提取 `"skill@"` 前缀键返回，否则返回 `null`。

---

## 2. `BasicTalent` 54 子类功能体系全景

在 PC 国服 `2.8.01` 的 `dump.cs`（`L441582–L445396`）中，`BasicTalent` 共有 **54 个派生子类**（连同抽象基类共 55 类；客户端符号表中不存在 `MultiTalent` 或 `CompositeTalent`）。按功能族可划分为五大分支：`常规被动与状态同步（10）`、`重生假死（3）`、`攻击概率强化与复合范围（3）`、`手牌与部署预处理（17）`、`UI/HUD 插件（21）`。

### 2.1 常规被动、状态同步、沉默门控与物理特化（10 类）

| 子类（直接基类） | 核心职责与机制 | 关键字段与入口 |
|---|---|---|
| `Talent`（`BasicTalent`） | 绝大部分干员与模组天赋的通用基类，提供黑板缩放、普攻/技能黑板导出、默认形态与范围覆写 | `_attachInDummy`、`_defaultModeIndex`、`_overrideDefaultRangeId`、`_applyTalentScale`、`_influenceSkillBlackboard`、`GenerateAttackBlackboard`（`0xA086C0`） |
| `ConstrainedTalent`（`Talent`） | 显式 `sealed` 封印 `CheckReborn`、`OnBeforeAttack`、`OnAfterAttack` 与 `ProcessTraitBlackboard`，避免参与高开销轮询 | 无额外字段；四项虚钩子密封实现（`0x9F7680`–`0x9F7840`） |
| `SilenceableTalent`（`Talent`） | 监听宿主异常脏事件，在受 `SILENCED (12)` 影响或进入退场收尾时卸载内部 `m_ability` | `_isSilenceable`（`0x90`）、`m_isManuallyAttached`（`0x91`）、`_UpdateInternalAbilityAttachStatus`（`0xA07F30`） |
| `AppearTalent`（`Talent`） | 监听单位出生与落位事件触发内部能力，适用于“部署后/落位时触发”类天赋 | `_castOnLocate`（`0x90`）、`_OnBorn`（`0x9DD690`）、`_OnLocate`（`0x9DD790`） |
| `AppearSyncedTalent`（`Talent`） | 随单位现身与隐匿/消失状态同步启停内部能力 | `_OnAppearOrDisappear`（`0x9DD090`）、`DoAttach`（`0x9DCC30`） |
| `SkillSyncedTalent`（`Talent`） | 监听宿主技能开启与结束事件，在技能持续期内动态挂载内部能力 | `_OnSkillStart`（`0xA085C0`）、`_OnSkillFinish`（`0xA08530`） |
| `OverrideAttackOrCombatTalent`（`Talent`） | 挂载时以自身能力覆写宿主常规普攻（`attack`）或近战阻挡攻击（`combat`）与触发器 | `_overrideAttack`（`0x90`）、`_overrideCombat`（`0x91`）、`_trigger`（`0x98`）、`DoAttach`（`0xA03450`） |
| `SkillInfluencedTalent`（`Talent`） | `[Obsolete]` 旧式向技能提供黑板的天赋壳层，现已由 `Talent._influenceSkillBlackboard` 取代 | `GetSkillBlackboardFromRawData`（`0xA08190`） |
| `TraitTalent`（`Talent`） | `[Obsolete]` 旧式修改特性黑板的天赋壳层，现已由 `UnitDataFlowConfig` 取代 | `_modifiers`（`0x90`，`TraitModifier[]`）、`ProcessTraitBlackboard`（`0xA0BB40`） |
| `MarblesPhysicalTalent`（`BasicTalent`） | 为弹珠类特殊敌人（`MarblesLikeEnemy`）注入弹性系数与摩擦系数物理参数 | `m_host`（`0x50`）、`m_bounciness`（`0x58`）、`m_friction`（`0x5C`）、`AssignData`（`0x9FEEC0`） |

### 2.2 重生假死与阶段切换（3 类）

| 子类（直接基类） | 核心职责与机制 | 关键字段与入口 |
|---|---|---|
| `RebornTalent`（`Talent`） | 管理濒死假死、多阶段复活预设、Buff 保留白名单、波次复活计数与辅助处理能力 | `_maxRespawnCnt`、`_modeIndex`、`_validWhenContainsBuff`、`_extraRebornDataPresets`、`CheckReborn`（`0xA05B10`） |
| `ManualTriggerRebornTalent`（`RebornTalent`） | 支持外部或手动条件主动触发假死重生流程的扩展重生天赋 | 继承 `RebornTalent` 全部字段；`CanBeManualTriggered`（`0x9FE9D0`）、`CheckReborn`（`0x9FEBA0`） |
| `RallyPointRebornTalent`（`Talent`） | 关联集结点类复活 Buff 并对外提供重生读条进度查询 | `m_rebornBuff`（`0x90`）、`_FetchFirstPassiveBuffUids`（`0xA05190`）、`get_rebornProgress`（`0xA05370`） |

### 2.3 攻击概率替换、追加与复合范围（3 类）

| 子类（直接基类） | 核心职责与机制 | 关键字段与入口 |
|---|---|---|
| `ProbReplaceNextAtkTalent`（`Talent`, `Character.IReplacement`） | 攻击前按纯随机掷骰注册自身替换下次攻击，支持按 Buff 黑板实时同步概率与索敌挂钩 | `_trigger`、`_familyMask`、`_probKey`、`_syncProbWithBuffKey`、`OnBeforeAttack`（`0xA047D0`）、`TryHookSearchTarget`（`0xA04C30`） |
| `ProbAdditionNextAtkTalent`（`Talent`） | 攻击前按 `_familyMask` 与纯随机掷骰判定，命中后直接挂载 `m_ability` 追加攻击 | `_familyMask`（`0x90`）、`_probKey`（`0x98`）、`m_prob`（`0xA0`）、`OnBeforeAttack`（`0xA04140`） |
| `ComposedRangeTalent`（`Talent`） | 落位后（或经协程等待落位）将天赋或技能范围动态拼接至指定普攻、技能与能力的 `ComposedRange` | `_useSkillRangeId`、`_range`、`_attachedSkillIds`、`_attachedAbilityNames`、`DoAttach`（`0x9E4C70`） |

### 2.4 手牌、卡组与部署预处理桥接（17 类）

该分支天赋均覆写 `attachInDummy == true`（部分同时覆写 `affectInDeck == true`），在开局手牌构建期经 `Deck.Card.DealDummyTalent` 消费：

| 子类（直接基类） | 核心职责与机制 | 关键字段与入口 |
|---|---|---|
| `DeckTalent`（`BasicTalent`，abstract） | 战前卡组修饰器工厂基类，统一输出 `DeckModifier` | `CreateDeckModifier`（abstract）、`get_attachInDummy`（`0x9FB300`） |
| `DeckBuffTalent`（`DeckTalent`） | 为匹配手牌注入 `DeckBuff` 列表（既改写待部署快照又可随部署透传为实体 Buff） | `_options`（`0x50`）、`_deckBuffs`（`0x58`）、`CreateDeckModifier`（`0x9F7D70`） |
| `DeckTalentToAddMinCostWithBuff`（`DeckBuffTalent`） | 在挂载手牌 Buff 的同时修改全局/卡组费用下限及极值设置 | `_minCostDelta`（`0x60`）、`_minCostExtremeSetting`（`0x68`）、`CreateDeckModifier`（`0x9FA8F0`） |
| `DeckTalentToModifyHealScaleByCost`（`DeckBuffTalent`） | 结合手牌 Buff 与费用上限参数按部署费用缩放治疗系数 | `_maxCost`（`0x60`）、`m_maxCost`（`0x64`）、`CreateDeckModifier`（`0x9FAE60`） |
| `DeckTakeExtraEnemyTalent`（`DeckTalent`） | 通过卡组修饰器向关卡额外引入指定敌人 ID 与等级列表 | `m_enemyIdList`（`0x58`）、`m_enemyLevelList`（`0x60`）、`CreateDeckModifier`（`0x9FA040`） |
| `DeckTalentToAddCardCost`（`DeckTalent`） | 按 `DeckSelector` 筛选手牌并修改其基础部署费用 | `_selector`（`0x50`）、`m_cost`（`0x80`）、`CreateDeckModifier`（`0x9FA340`） |
| `DeckTalentToAddMaxCost`（`DeckTalent`） | 战前增加全局费用上限 `maxCost` | `m_cost`（`0x50`）、`CreateDeckModifier`（`0x9FA6B0`） |
| `DeckTalentToModifyCardData`（`DeckTalent`） | 按干员等级或技能等级覆写卡牌头像标识（`AvatarId`） | `_overrideAvatarIdViaLevel`（`0x50`）、`_overrideAvatarIdViaSkillLevel`（`0x51`）、`CreateDeckModifier`（`0x9FAAB0`） |
| `DeckTalentToModifyRespawnMaxMultiplier`（`DeckTalent`） | 按 `DeckSelector` 修改目标卡牌再部署加费最大倍率上限 | `_selector`（`0x50`）、`m_maxMultiplier`（`0x80`）、`CreateDeckModifier`（`0x9FB0D0`） |
| `DecklikeRuntimeCostTalent`（`BasicTalent`, `ICardMiscModifierTalent`） | 生成运行时费用修饰器与杂项部署修饰器（支持特化部署状态与费用倍率偏移） | `_runtimeCost`、`_costScale`、`_multiplierOffset`、`_advancedCardBuildState`、`CreateDecklikeRuntimeCostModifier`（`0x9FB8F0`） |
| `DeckManagedCardBuffTalent`（`BasicTalent`） | 向 `DeckManagedCardBuffController` 注册托管型 `CardBuff`（支持排除召唤物/装置与按黑板建 Buff） | `_cardBuffKey`、`_manageType`、`_selector`、`_lifeType`、`RegisterDeckManagedCardBuff`（`0x9F8250`） |
| `DeckMiscTalent`（`BasicTalent`, `ICardMiscModifierTalent`） | 构造 `DeckMiscModifier`，控制不占部署位、额外可部署地块类型与地形掩码覆写 | `_dontOccupyDeployCnt`、`_additionBuildableType`、`_additionMask`、`_ignoreBuildableTypeTileTypes`、`CreateDeckRuntimeMiscModifier`（`0x9F8A30`） |
| `CardHoldTalent`（`BasicTalent`，abstract） | 手牌拖拽/持有阶段数据修饰器与卡面特效插件基类 | `_cardEffectPluginName`（`0x50`）、`CreateHoldDataModifier` / `CreateCardEffectPlugin`（abstract） |
| `Thorn2CardTalent`（`CardHoldTalent`） | 持有卡牌期间提供路径可通行次数与移动模式相关的数据修饰与特效插件 | `_passableCnt`（`0x58`）、`_motion`（`0x5C`）、`CreateHoldDataModifier`（`0xA0B780`） |
| `OnlyEffectCardTalent`（`CardHoldTalent`） | 仅挂接纯表现层手牌持有特效插件，不改写复杂逻辑参数 | `CreateHoldDataModifier`（`0xA03310`）、`CreateCardEffectPlugin`（`0xA03170`） |
| `PeriodModifySharedDataBbTalent`（`CardHoldTalent`） | 按周期递增更新共享数据黑板键并钳制上限（提供初始键、步长键与上限键） | `_period`、`_valueKey`、`_addKey`、`_maxKey`、`_initKey`、`CreateHoldDataModifier`（`0xA03960`） |
| `TokenCardBuffConditionAvailableTalent`（`CardHoldTalent`） | 依据指定 `CardBuff` 键与宿主允许标记控制召唤物卡牌的持有可用性 | `_cardBuffKey`（`0x58`）、`_hostAllowMark`（`0x60`）、`CreateHoldDataModifier`（`0xA0B980`） |

### 2.5 UI / HUD 插件与特化机制显示（21 类）

抽象基类 `UIPluginTalent`（`L445351`，`_pluginName 0x50`、`m_plugin 0x58`、`DoAttach 0xA26F50`、`CreatePlugin 0xA26C80`、`FinishPlugin 0xA27050`、`AttachPluginToUI 0xA26AC0`）下共有 20 个派生类，负责将战斗内状态条、手牌角标与玩法专属 HUD 绑定到单位或卡牌界面：

| 分支与子类（直接基类） | 核心职责与机制 | 关键字段与入口 |
|---|---|---|
| **通用卡牌插件（3 类）**<br>`CommonUICardPluginTalent`（`UIPluginTalent`）<br>`CardIconWithNumPluginTalent`（`CommonUICardPluginTalent`）<br>`Svash2Skchr3CardIconPluginTalent`（`CardIconWithNumPluginTalent`） | 管理卡牌界面常驻插件、按 `DeckSelector` / 叠层 `DeckBuff` 键在卡面显示图标与计数，以及银灰（异格）三技能左右卡槽联动图标 | `_isAlwaysAttachedPlugin`、`_iconId`、`_filterStackedDeckBuffKey`、`_deckSelector`、`_deckSelectorRight`、`GetIconNum`（`0x9F61B0` / `0xA266C0`） |
| **技能状态栏（2 类）**<br>`SkillStateHudPluginTalent`（`UIPluginTalent`，abstract）<br>`BuffBlackboardStateHudPluginTalent`（`SkillStateHudPluginTalent`） | 在单位头顶/技能栏绘制状态进度条，支持被原版技能标记压制，或直接读取指定 Buff 黑板键值展示 | `_suppressedByVanillaSkillMark`（`0x68`）、`_buffKey`（`0x70`）、`_blackboardKey`（`0x78`） |
| **干员通用机制 HUD（3 类）**<br>`HunterBulletBarPluginTalent`（`UIPluginTalent`）<br>`EnergyHudPluginTalent`（`UIPluginTalent`）<br>`CommonIdHudPluginTalent`（`UIPluginTalent`） | 分别呈现猎手分支特性子弹条（读 `m_traitAbility` 当前/上限计数）、`EnergyBuffAbility` 能量条以及通用 ID 标识 HUD | `m_traitAbility`（`0x70`）、`_energyBuffAbility`（`0x68`）、`get_currentCnt`（`0x9FDE30`）、`get_maxCnt`（`0x9FDFA0`） |
| **怪猎联动部位与乘骑（3 类）**<br>`Mh2RidingHudPluginTalent`（`UIPluginTalent`）<br>`MhPartHpHudPluginTalent`（`UIPluginTalent`）<br>`MhWeaknessHudPluginTalent`（`UIPluginTalent`） | 处理乘骑值累积与限时乘骑控制、按朝向与形态计算的部位破坏独立血条、以及按受击方向判定的弱点标记 HUD | `_ridingBuffData` / `_maxRidingCount`、`m_partHp` / `_facePosition`、`_weakness` / `_validModeIndices`、`AddRidingValue`（`0x9FF150`）、`_OnApplyedModifier`（`0xA012D0` / `0xA02720`） |
| **活动与物理交互 HUD（7 类）**<br>`Act52SideFireSeedHudPluginTalent`、`Act6FunMainEnemyHudPluginTalent`、`AutoChessShopTrapHudTalent`、`BounceEnemyPhysicalFeatureTalent`、`FootBallHudPluginTalent`、`HlslpSpHudPluginTalent`、`LpeoplFearHudPluginTalent` | 覆盖活动火种、愚人节主敌、卫戍协议商店装置、弹跳与足球物理蓄力/受力矢量 HUD、特殊 SP 比例与恐惧条显示 | `m_fireSeedAbility`、`m_host`（`InteractableBounceEnemy`）、`m_footballEnemy` / `m_forceVectorX/Y`、`get_spRatio`（`0x9FD7E0`）、`get_fearRatio`（`0x9FE900`） |
| **生息演算 HUD（2 类）**<br>`SandboxHudPluginTalent`（`UIPluginTalent`）<br>`SandboxV3HudPluginTalent`（`UIPluginTalent`） | 生息演算早期版本与常驻版本单位专属 HUD 插件挂接 | 继承 `UIPluginTalent` 生命周期，覆写 `LoadPlugin` 与 `_OnHudCreated`（`0xA25890` / `0xA25D20`） |

---

## 3. 核心特殊天赋机制详解

### 3.1 重生假死管线（`RebornTalent` → `DoFakeDeath` → `RebornState` → `DoReborn`）

当干员生命归零时，假死重生并不经过 `DeadState` 退场与卡牌回收，而是由 `Unit.OnHpZero` 转入 `Character.OnReborn` 驱动假死清理与 `RebornState` 倒计时，最终在 `RebornState.OnTick` 到期时恢复作战：

```text
Character.OnHpZero (0xABE710): 若 state != REBORN(10)
 └─▶ Unit.OnHpZero (0xB45EB0): 若 !skipReborn && Unit.CheckReborn(out rebornData) (0xB41DD0)
      └─▶ Character.OnReborn (0xABEE30) [Slot 188]
           ├─ 写入 Character.m_rebornData (0x3F8)
           ├─▶ Character.DoFakeDeath (0xAB9830) → 清除阻挡 + Unit.DoFakeDeath (0xB42130)
           └─▶ stateMachine.SwitchState(10) → RebornState.OnEnter (0xAFCE10)
                │
                ▼ (逻辑帧步进)
           RebornState.OnTick (0xAFD3F0): 当 m_remainingTime < deltaTime
            └─▶ Character.DoReborn (0xAB9950)
                 ├─▶ Unit.DoReborn (0xB422B0) → 发事件 29、按 maxHp*hpRatio 回血、SwitchMode、加 Buff
                 └─▶ stateMachine.Start() → 触发 RebornState.OnExit (0xAFD250)
```

各阶段精确规则如下：

1. **多天赋轮询截断（`Unit.CheckReborn` `0xB41DD0`）**：按顺序遍历 `Unit.talents`（`0x280`），仅检查 `talent.isAttached == true` 的已挂载天赋；依次调用 `talent.CheckReborn(out rebornData)`，**首个返回 `true` 的天赋立即短路返回**，其余重生天赋不再判定；若无一命中，则清零 `rebornData` 并返回 `false` 进入真实退场。
2. **预设选择与条件校验（`RebornTalent.AssignData` `0xA05440` / `CheckReborn` `0xA05B10`）**：
   - `AssignData` 先从黑板读取 `"duration"`、`"hp_ratio"`、`"max_respawn_cnt"` 与 `"after_wave_cnt"` 构建默认预设 `m_defaultRespawnData`（`0xF8`）并置入 `m_respawnDataList[0]`，再依次追加 `_extraRebornDataPresets`（`0xE0`，若启用 `useMinHpRatio` 读取 `"min_hp_ratio"`，配置 `durationKey` 时读取对应黑板键作为复活时长）；
   - `CheckReborn` 首先校验 `_validWhenContainsBuff`（`0xD8`）：若非空则要求 `owner.ContainsBuff(_validWhenContainsBuff)`；其次校验次数 `m_respawnCnt < m_maxRespawnCnt`（当 `m_maxRespawnCnt < 0` 时视为不限次数）；
   - 通过后同时递增 `this.m_respawnCnt`（`0xEC`）与 `owner.respawnCnt`，若 `m_respawnCnt <= m_respawnDataList.Count` 则取出 **`m_respawnDataList[m_respawnCnt - 1]`**（第 1 次复活取默认预设，第 2 次起依次取额外预设），超出列表长度时回退取 `m_defaultRespawnData`；
   - `_rebornAfterWave`（`0xD1`）与 `m_rebornAfterWaveCnt`（`0xF0`）不在 `CheckReborn` 内部做拦截，而是写入输出的 `Unit.RebornData` 交由外层假死/波次复活逻辑消费。
3. **假死清理（`Character.DoFakeDeath` `0xAB9830` → `Unit.DoFakeDeath` `0xB42130`）**：
   - 干员侧先调用 `m_blockManager.ClearAllBlockees(this)` 释放全部被阻挡敌人（同时保留场上部署占格，不退回待部署区）；
   - 随后 `Unit.DoFakeDeath` 依次执行 `BuffContainer.ClearWithWhiteList(rebornData.buffsRetainedWhenReborn)`（仅保留白名单 Buff，清除其余常规 Buff）、`Entity.ClearHoldEffects()`、`UpdateBodyColor()`，向 `BattleController.eventPool` 发出 `BattleEvent.ON_UNIT_REBORN (43)`，并回调 `BuffContainer.OnOwnerReborn()`。
4. **`RebornState` 状态掩码与恢复（`0xAFCE10` / `0xAFD3F0` / `0xAFD250`）**：
   - **异常状态掩码**：`RebornState` 实现 `Attributes.IAttributesModifier`，在 `OnEnter` 挂载至 `Attributes`、在 `OnExit` 移除。其 `get_abnormalFlagMask()`（`0xAFDF20`）返回常量 **`40`（`0x28 = (1 << 3) | (1 << 5)`）**，仅附加 **`AbnormalFlag.BLOCK_FREE (3)`（不阻挡）** 与 **`AbnormalFlag.INVINCIBLE (5)`（无敌）**；其余四项掩码 `get_abnormalImmuneMask()`（`0xAFDF80`）、`get_abnormalAntiMask()`（`0xAFDE00`）、`get_abnormalComboMask()`（`0xAFDEC0`）、`get_abnormalComboImmuneMask()`（`0xAFDE60`）**全部返回 `0`**（不额外注入隐匿/无法选中或异常免疫，如需此类效果需通过 `rebornData.buffs` 另行施加）；
   - **`OnEnter`（`0xAFCE10`）**：拷贝 `Character.m_rebornData` 至 `m_data`（`0x20`），初始化 `m_remainingTime = m_data.rebornTime`；调用 `_PlayAnimation()`（`0xAFD7C0`）播放 `"Reborn"` 动画并按 `Clamp01(hpRechargeRatio) * rebornTime` 创建血量插值补间 `m_tween`；发出 `Entity.Event.ON_REBORN_AFTER_FAKE_DEATH (28)`（驱动 `RebornTalent._OnRebornAfterFakeDeath` `0xA068C0`）；按 `clearEffectsAfterReborn` 决定将特效记入 `m_effectList` 或一次性创建；
   - **`OnTick`（`0xAFD3F0`）与 `DoReborn`（`0xAB9950` / `0xB422B0`）**：当 `m_remainingTime < deltaTime` 时清零计时并直接调用 `Character.DoReborn` → `Unit.DoReborn`：发出 `Entity.Event.ON_AFTER_REBORN (29)`（驱动 `RebornTalent._OnAfterReborn` `0xA067C0`），调用 `SetHpInternal(maxHp * rebornData.hpRatio, force:true)` 恢复生命，调用 `Unit.SwitchMode(rebornData.modeIndex, force:true, isInit:false, restartFSM:false)` 切换目标形态，并为自身施加 `rebornData.buffs`（传入 `rebornData.blackboard`）；最后 `Character.DoReborn` 调用 `stateMachine.Start()` 重启状态机，从而触发 `RebornState.OnExit`；
   - **`OnExit`（`0xAFD250`）**：中止 `m_tween`、移除自身 `IAttributesModifier`、倒序对 `m_effectList` 调用 `Effect.FinishMe` 并清空，最后调用 `Character._ReactivateMainTriggerCollider()` 重新激活主触发碰撞体。

### 3.2 双层沉默机制（`SilenceableTalent` vs `Buff.m_isSilenceable`）

异常标志 `AbnormalFlag.SILENCED (12)` 在运行时存在**天赋整株卸载**与**Buff 实例禁用**两层正交判定，彼此互不替代：

1. **天赋层（`SilenceableTalent`）**：
   - 普通 `Talent` 挂载后不受 `SILENCED (12)` 影响；只有显式使用 `SilenceableTalent` 且 `_isSilenceable == true` 时才会响应沉默。
   - `SilenceableTalent.DoAttach()`（`0xA07880`）先调用 `_UpdateInternalAbilityAttachStatus(isManuallyAttached: true)`，再向 `owner.attributes.onAbnormalFlagDirty` 先 `Remove` 后 `Combine` 注册 `_OnAbnormalFlagPossiblyChanged`（`0xA07EB0`），避免重复订阅。
   - **`_UpdateInternalAbilityAttachStatus(bool isManuallyAttached)`（`0xA07F30`）** 精确按三项卸载条件判定：
     ```csharp
     bool shouldDetach =
         !m_isManuallyAttached
         || (_isSilenceable && (owner == null || owner.isSilenced))
         || (owner != null && owner.isNotAliveAndStartFinishing);
     ```
     当 `shouldDetach == true` 且 `m_ability.isAttached == true` 时调用 `m_ability.Detach()`；当三者全为 `false` 且 `m_ability.isAttached == false` 时调用 `m_ability.Attach(owner)`。

2. **Buff 层（`Buff.m_isSilenceable`）与可抵抗性边界**：

| 对比维度 | 天赋层：`SilenceableTalent` | Buff 层：`Buff.m_isSilenceable` |
|---|---|---|
| **开关配置位置** | 预制体使用 `SilenceableTalent` 且 `_isSilenceable`（`0x90`）为 `true` | `BuffData.isSilenceable`（`0x23`）→ 运行时 `Buff.m_isSilenceable`（`0x1F2`） |
| **沉默触发动作** | `_UpdateInternalAbilityAttachStatus` 调用 `m_ability.Detach()` 整株卸载能力（停止周期计时、光环与攻击前钩子） | `Buff._UpdateIsEnabledIfNotFinished`（`0x6CEC30`）调用 `OnDisable` / `OnEnable` 暂停属性修饰与周期触发，不销毁 Buff 本体 |
| **可抵抗性归属** | `BasicTalent` 无状态抵抗概念；沉默时长是否缩短完全取决于外部施加的沉默 Buff 自身的 `statusResistable` | 同左；外部沉默 Buff 经 `_InitIsStatusResistable`（`0x6CC0B0`）判为可抵抗时，在 `_PreprocessDeltaTime`（`0x6CD970`）加速流逝 |

客户端资产统计显示：在 `[uc]equips.77da25.ab` 全部 **2,289 个**模组预制体（含 **929 个** `BasicTalent` 实例）中，**0 个**使用 `SilenceableTalent`；同时全部 **2,003 / 2,003** 条模组内嵌 `BuffData` 均配置 `isSilenceable = false`、`statusResistable = AUTOMATIC (2)`，即模组附加的能力与内嵌 Buff 默认均不可被沉默。

### 3.3 概率攻击替换与追加（`ProbReplaceNextAtkTalent` / `ProbAdditionNextAtkTalent`）

两类概率攻击强化天赋均在宿主发起攻击前的 `OnBeforeAttack` 钩子内执行判定，且**两者均使用纯随机 `IBattleRandom.Dice(float prob)`，不采用伪随机分布（PRD）**：当 `!(m_prob < 1.0f)`（即 `m_prob >= 1.0f`）时直接跳过掷骰判定命中；当 `m_prob < 1.0f` 时调用 `BattleController.get_randomImp()` 的 `Dice(m_prob)` 执行独立伯努利抽样。

| 对比维度 | `ProbReplaceNextAtkTalent.OnBeforeAttack`（`0xA047D0`） | `ProbAdditionNextAtkTalent.OnBeforeAttack`（`0xA04140`） |
|---|---|---|
| **宿主校验与防自触发** | 要求宿主可转为 `Character`（否则返回 `false`）；若 `oldAbility == m_ability` 直接放行返回 `true` | 直接使用 `BasicTalent.owner`，无强制 `Character` 转换与自触发短路 |
| **过滤与概率来源** | 按 `_familyMask` 过滤 `oldAbility.familyGroup`；若 `_syncProbWithBuffKey`（`0xB0`）非空，优先从缓存 `m_probSyncBuff` 或 `buffContainer.GetFirstBuffByKey` 实时读取 Buff 黑板中 `_probKey` 更新 `m_prob`（缺失则记录错误并回退 `internalBlackboard`） | 按 `_familyMask`（`0x90`）过滤；无 Buff 同步逻辑，直接使用 `AssignData` 阶段读取的固定 `m_prob`（`0xA0`） |
| **掷骰与命中行为** | 纯随机 `IBattleRandom.Dice(m_prob)`（`>= 1.0f` 免骰）；命中后调用 `character.RegisterReplacement(this)`（`Character.IReplacement`）并对 `m_ability` 调用 `ResetCooldown(false)` | 相同的纯随机 `IBattleRandom.Dice(m_prob)`（`>= 1.0f` 免骰）；命中后直接调用 `m_ability.Attach(owner)` 挂载追加攻击能力 |

在干员切入普攻态与索敌阶段，已注册的替换对象 `Character.m_replacement`（`Character.IReplacement`）享有最高索敌劫持权：
- **切态门控（`Character.SwitchToAttackState` `0xAC2D40` → `_CheckCanSwithToAttackState` `0xAC6410`）**：仅当状态机当前处于 `IDLE (1)` 时检查 `_CheckCanSwithToAttackState()`，严格要求 `!isStunned && !isFrozen && _FetchCombatTarget() == null && _SearchAttackTarget()`——即存在近战阻挡目标时会硬性阻断切入远程普攻态；
- **索敌劫持（`Character._SearchAttackTarget` `0xAC8D60`）**：先校验 `hasAttack && canUseAtkOrCbt && attack.isReady`；随后只要 `m_replacement != null`，便优先调用 `m_replacement.TryHookSearchTarget(out bool res)`——一旦返回 `true`，**直接以 `res` 作为最终索敌结果，完全绕过默认 `attackTrigger` 索敌**（既可强制索敌也可强制判定无目标）。

### 3.4 复合攻击范围、手牌天赋桥接与 `UnitDataFlowConfig`

#### （1）复合攻击范围（`ComposedRangeTalent`）

`ComposedRangeTalent.DoAttach()`（`0x9E4C70`）首先从 `internalBlackboard` 读取布尔键 `"enable"`（默认 `true`）；若为 `false` 则仅调用父类 `AppearSyncedTalent.DoAttach()` 而不做范围拼接。当 `"enable" == true` 时：

- 若 `owner.isLocated == true`，立即执行 `_AttachRanges`（`0x9E5500`）：将 `m_isAttached`（`0xD0`）置 `true`，调用 `_PrepareLinkRange()`（`0x9E5D70`）将序列化 `_range`（`0x98`）加入 `m_linkRange`（`0xB8`）并按 `_useSkillRangeId`（`0x90`）选用技能 `rangeId` 或天赋 `data.rangeId` 重置之；随后收集 `UnitMode` 攻击、匹配 `_attachedSkillIds`（`0xA0`）的技能以及 `_attachedAbilityNames`（`0xA8`）能力下的 `ComposedRange` 组件至 `m_ranges`（`0xB0`），逐一调用 `ComposedRange.ResetByRanges(m_linkRange)` 完成动态拼接。
- 若尚未落位，则通过 `BattleController.StartBattleCoroutine` 启动 `_AttachRangesCoroutine()`（`0x9E5450`）挂起至 `m_attachCoroutine`（`0xC0`），等待落位后再执行 `_AttachRanges`。

#### （2）手牌天赋桥接（`Deck.Card.DealDummyTalent`）

在开局手牌预处理管线中，`Deck.Card.DealDummyTalent`（`0x6FCFF0`）遍历干员 Dummy 预制体上的全部 `BasicTalent`，通过 **4 条顺次独立 `if` 分支（非互斥）** 将手牌相关天赋桥接至待部署区：

1. `DeckTalent` → `CreateDeckModifier(card)` 写入 `deckModifiers`；
2. `ICardMiscModifierTalent` → `CreateDeckRuntimeMiscModifier(card, out modifier)` 写入 `miscModifier`（由 `DeckMiscTalent` 与 `DecklikeRuntimeCostTalent` 实现）；
3. `DecklikeRuntimeCostTalent` → `CreateDecklikeRuntimeCostModifier(card)` 写入 `runtimeCostModifiers`；
4. `DeckManagedCardBuffTalent` → `RegisterDeckManagedCardBuff(deck, card)` 注册全牌库托管 `CardBuff`。

其中 `DeckMiscTalent.CreateDeckRuntimeMiscModifier`（`0x9F8A30`）将运行时字段 `m_dontOccupyDeployCnt`（`0x68`）、`m_additionBuildableType`（`0x6C`）、`m_additionMask`（`0x70`）与 `m_ignoreBuildableTypeTileTypes`（`0x74`）打包为 `AdditionalBuildCondition`，构造 `DeckMiscModifier` 写入卡牌杂项修饰器。手牌双容器求值与再部署公式详见 [费用、待部署区与再部署](../stage/cost-and-deck.md)。

#### （3）`UnitDataFlowConfig` 声明式跨源数据流

`UnitDataFlowConfig`（[dump.cs](../assets/il2cpp/dump.cs) `L468658–L468839`）挂载于干员预制体并缓存于 `Character.m_dataFlowConfig`（`0x488`），用于声明式串联 **`TALENT (0)`、`SKILL (1)`、`TRAIT (2)`** 三域黑板与攻击范围，逐步替代旧式 `TraitTalent` 与 `SkillInfluencedTalent`：

- **`Init(BattleCharacterData dataSource, Dictionary<string, TalentData> talentMap)`（`0xB3CD90`）**：遍历序列化配置 `ModifierConfig[] _config`，通过 `ModifierConfig.CreateModifier`（`0xB3A3A0`）读取单源（`FormulaType.TWO = 0`）或双源（`FormulaType.THREE = 1`）黑板值，并可按 `_validateSkillIndices` / `_skillIndices` 限定仅在特定所选技能下生效；若勾选 `_overrideRangeId`，同步提取来源 `rangeId`。
- **`GetDelta(Blackboard blackboardSource, DataType target, string talentKey)`（`0xB3CAE0`）**：筛选 `m_modifiers` 中匹配 `target` 与 `targetTalentKey` 的条目，依次调用 `Modifier.Execute`（`0xB3B520`）→ `_ModifyBlackboard`（`0xB3B5E0`），支持 5 种 `ModifyType` 运算：`ASSIGN (0)`、`ADDITION (1)`、`MULTIPLIER (2)`、`SCALE_TO_ONE (3)`、`ASSIGN_STR (4)`，返回 `UnitDataFlowConfig.Delta`（包含 `blackboard` 与 `rangeId`）供 `BasicTalent.AssignData` 或技能/特性装配消费。

#### （4）召唤物宿主联动攻击力（`Character.TryGetAtkAsHostBased` `0xAC31F0`）

依赖宿主攻击力结算的召唤物天赋或技能统一经 `Character.TryGetAtkAsHostBased` 读取基准攻击力，遵循零攻熔断与手牌快照回退两项边界：
1. **三重前置门控与零攻熔断**：要求同时满足 `data.tokenOrHostUniqueId != 0`、`data.isToken == true` 且 **`!MathUtil.IsZero(this.atk)`**；若召唤物自身当前攻击力被减益削至 `0`，**直接熔断返回 `false` 并输出 `0`**（即使宿主满攻亦不生效）；
2. **在场实时值与离场手牌快照回退**：经 `UnitManager.GetFirstCharacterByUid(tokenOrHostUniqueId)` 查找宿主——宿主在场时返回宿主实时 `Entity.atk`（含场上全部 Buff 修正）；宿主未在场或已撤退时**静默回退至 `Deck.FindCard(tokenOrHostUniqueId).attributes.atk`**（手牌区面板快照，含卡组级 Buff 修正但不含离场前的场上 Buff）。

---

## 4. 模组系统（`UniEquip`）数据融合、预制体注入与白值分层

### 4.1 资产规模、目标类型分布与标签过滤

基础数据表 [character_table.json](../assets/client_data/character_table.json) 共收录 **1,443** 条单位记录（956 条含天赋、1,342 个天赋槽、2,848 条天赋候选、248 条特性候选）；客户端原生 `uniequip_table` 收录 **932** 个模组（406 个 `INITIAL` 初始模组与 **526** 个 `ADVANCED` 专属升级模组，覆盖 406 名干员与 78 个分支职业）。

全量解码客户端原生 `battle_equip_table`（526 个专属模组）的结果如下：

- **统一三阶结构**：全部 **526 个**模组均严格包含 Lv.1 / Lv.2 / Lv.3 共 3 阶，合计 **1,578** 个 `BattleEquipPerLevelPack` 阶段包与 **3,416** 个 `BattleUniEquipData` 部件（其中 1,768 个部件含非空 `resKey`，138 个部件标记 `isToken = true`）；
- **属性白值全覆盖**：**526 / 526（100%）** 个模组均包含 `attributeBlackboard`（跨 1,578 个阶段项中高频键为 `atk` 1,408、`max_hp` 1,142、`def` 623、`attack_speed` 204、`cost` 27、`magic_resistance` 24、`respawn_time` 18、`block_cnt` 15）；另有 **22** 个模组（54 个阶段项）包含 `tokenAttributeBlackboard` 召唤物属性增量；
- **天赋改写分布**：按 `EquipTalentData.talentIndex` 去重统计，**514 个**模组包含原天赋替换/升级（`talentIndex >= 0`），**198 个**模组包含新增天赋（`talentIndex < 0`）；
- **唯一特例**：`uniequip_003_rosmon`（迷迭香 α 模组）在 Lv.2 与 Lv.3 为全表唯一使用 `OVERWRITE_BATTLE_DATA (6)` 的条目，用于写入 `game_tag_meta="roguelike"` 与 `extra_profession="caster"`。

6 种 `UniEquipTarget` 在各等级阶段的部件数量分布如下：

| `UniEquipTarget`（枚举值） | Lv.1 / Lv.2 / Lv.3 | 合计 | 典型用途 |
|---|---:|---:|---|
| `TRAIT (1)` | 281 / 282 / 283 | **846** | 加载并挂载特性预制体（带 `resKey`），同步覆写特性黑板与描述 |
| `TRAIT_DATA_ONLY (2)` | 99 / 99 / 99 | **297** | 仅改写特性数据/黑板/描述，不加载特性预制体 |
| `TALENT (3)` | 149 / 367 / 388 | **904** | 新增或替换天赋预制体（带 `resKey`）及对应 `EquipTalentData` |
| `TALENT_DATA_ONLY (4)` | 9 / 445 / 444 | **898** | 仅改写原天赋 `TalentData` 黑板/描述，复用干员本体预制体 |
| `DISPLAY (5)` | 157 / 156 / 156 | **469** | 仅用于界面条件或效果说明，不注入战斗组件 |
| `OVERWRITE_BATTLE_DATA (6)` | 0 / 1 / 1 | **2** | 覆写战斗元数据（仅 `uniequip_003_rosmon` Lv.2/3 使用） |

对客户端模组预制体包 `[uc]equips.77da25.ab` 进行全量 TypeTree 映射解析，共包含 **2,289** 个 `.prefab` 预制体与 **4,350** 个 `MonoBehaviour` 组件（零未解析），其中 1,762 个预制体含 `Ability`、527 个含 `BattleUniEquipSetting`（特效预加载清单）、**929** 个挂载 `BasicTalent`（覆盖 10 个具体子类：`Talent` 842、`DecklikeRuntimeCostTalent` 24、`DeckBuffTalent` 18、`DeckMiscTalent` 12、`SkillSyncedTalent` 10、`AppearTalent` 10、`SkillInfluencedTalent` 6、`DeckManagedCardBuffTalent` 3、`DeckTalentToAddCardCost` 2、`ProbAdditionNextAtkTalent` 2；842 个 `Talent` 组件全部配置了 `_overwriteTalentKey`）。

部件生效前需经过 **`UniEquipUtil.CheckFilter(BattleUniEquipData part, bool isToken)`（`0xF4C850`）** 的三重过滤（`BattleDataConverter._ConvertInternal` 亦内联执行完全一致的逻辑）：
1. 校验 `part.isToken == isToken`（分离干员本体与召唤物部件）；
2. 若当前未处于战斗实例（`!BattleController.hasInstance`），直接放行返回 `true`；
3. 若 `validInGameTag` 非空，必须严格等于 `BattleInOut.instance.input.gameTagMeta.gameTag`（全表含 `roguelike` 80 部件、`sandbox` 26 部件）；若 `validInMapTag` 非空，要求 `BattleController.instance.mapData.tags` 包含该标签（含 `rogue_6` 11 部件、`rogue_yan` 8 部件）。

### 4.2 数据融合双路径：战斗构建期 vs UI 展示期

客户端对模组天赋数据的融合在**战斗构建期**与**UI 面板展示期**采用两套独立实现：

| 对比维度 | 战斗数据构建期（`AddEquipTalentData` + `_ConvertInternal`） | UI 面板计算期（`TryGetCurrentTalentData`） |
|---|---|---|
| **核心方法与 RVA** | `UniEquipUtil.AddEquipTalentData`（`0xF4BA70`）→ `BattleDataConverter._ConvertInternal`（`0xB37FF0`） | `UniEquipUtil.TryGetCurrentTalentData`（`0xF4DD20`）+ `CheckIfEquipGainNewTalent`（`0xF4CB20`） |
| **覆盖判定键** | **按 `prefabKey` 匹配**（`AddEquipTalentData` 不判断 `talentIndex` 正负，仅在 `prefabKey` 冲突时输出 Error 日志后一律追加） | **严格按 `EquipTalentData.talentIndex`（`0x68`）裁决**：`talentIndex >= 0` 直接替换 `talentDatas[i]`；`talentIndex < 0` 追加至末尾 |
| **本体旧天赋处理** | `_ConvertInternal` 遍历基础天赋，遇同 `prefabKey` 则**跳过添加原基础天赋**；若模组为 `TALENT (3)`，深拷贝并将模组天赋 `prefabKey` 重命名为 **`prefabKey + "_override"`**；若为 `TALENT_DATA_ONLY (4)`，保留原 `prefabKey` | 取首个 `upgradeDescription` 非空的模组天赋执行替换或追加，末尾经 `CheckIfCharTalentHideOnUI` 过滤隐藏天赋 |

`TALENT (3)` 将模组数据重命名为 `prefabKey + "_override"` 的设计直接配合了预制体装配链：新注入的模组预制体通过 `_overwriteTalentKey` 精确命中 `"<key>_override"` 数据，而干员本体预制体上残留的旧组件在 `_AssignTalents` 中因查不到原 `prefabKey` 被调用 `MarkInvalid()` 失活，从而在不破坏原预制体层级的前提下完成无冲突切换。

### 4.3 特性与天赋预制体注入（`AddTraitPrefab` / `ReplaceTalentPrefab`）

1. **特性预制体单槽约束（`UniEquipUtil.AddTraitPrefab` `0xF4C200`）**：
   - 遍历 `equips` 中满足 `target == UniEquipTarget.TRAIT (1)` 且 `TryGetOverrideTraitData` 命中的部件，调用 `_DoAddTrait`（`0xF4F660`）加载 `resKey` 并挂至 `parent`，触发 `onEquipProcessed` 回调。
   - **同一单位最多只允许挂载 1 个 `TRAIT` 预制体**：函数内部通过已挂载标记防护，一旦第 2 个 `TRAIT` 部件尝试挂载，立即打印错误日志 `"Trait res is empty or already has a equip trait assigned before, resKey: ..."` 并直接 **`return null`**。
2. **天赋预制体双阶段替换与追加（`UniEquipUtil.ReplaceTalentPrefab` `0xF4CFF0`）**：
   - **键名映射 `_TryGetUniequipTalentKey(string rawKey, out bool isRootTalent)`（`0xF50090`）**：
     - 若 `rawKey` 以 `"_root"` 结尾（如 `"11_root"`），剥离 `"_root"` 并加前缀 `"e"`，返回 **`renamedTalentKey = "e11"`，`isRootTalent = true`**；
     - 否则直接返回 **`"e" + rawKey`**（如 `"11"` → `"e11"`），**`isRootTalent = false`**。
   - **阶段 1（按组件名替换）**：清空静态表 `s_talentOwner`；仅处理 `target == TALENT (3)` 的部件。先遍历 `unit.talents`（提取 `modeIdx = parentMode != null ? parentMode.index : -1`），再遍历全部 `unitModes[j].talents`：只要组件 **`UnityEngine.Object.name == rawKey`** 且满足 `validModeIndices`（为空或包含 `modeIdx`），即调用 `_DoReplaceSingleTalent`（`0xF4F800`）在其父节点下实例化模组预制体并命名为 `renamedTalentKey`，标记 `replaced = true` 并将所属 `ITalentOwner` 登记至 `s_talentOwner`。
   - **阶段 2（未命中时按层级追加）**：若 `replaced == false`：
     - 当 `isRootTalent == true` 时，直接调用 `_DoAddSingleTalent`（`0xF4F2F0`）挂载到 `charDirection`（`Character.directionTransform`），并登记 `unit`；
     - 当 `isRootTalent == false` 时，遍历 `unitModes`，对所有满足 `validModeIndices` 且该形态 `talents` 中尚未存在名为 `renamedTalentKey` 组件的形态，挂载到 `mode._bodyTransform`（为空则退回 `mode.transform`），并登记 `mode` 与 `unit`。
   - **重建索引**：遍历 `s_talentOwner` 统一调用 `ITalentOwner.RecollectTalents()`，使新注入的 `BasicTalent` 在随后的 `_PreprocessTalents` 与 `_AssignTalents` 中可见。

### 4.4 模组白值分层（`s_finalEquipAdditions` / `equipAddValue`）

模组的基础属性加成不通过 `BasicTalent` 或 `Buff` 注入，而是由属性计算器在战前面板装配阶段独立累加：

1. **`AttributesCalculator.FetchUniEquipAttributeAddition`（`0x1AC8D40`）**：遍历干员携带的 `UniqueEquipPair`，通过 `UniEquipUtil.TryGetUniEquipPackData`（`0xF4EF40`）读取对应等级的 `BattleEquipPerLevelPack`：干员本体（`!isToken`）读取 `pack.attributeBlackboard`（`0x20`），召唤物（`isToken`）读取 `pack.tokenAttributeBlackboard[charKey]`（`0x28`）。
2. **`AttributesCalculator.FetchEquipAttributesAdd`（`0x1AC8C00`）**：遍历全部 38 个 `AttributeType`（`0..37`），将黑板中存在的浮点键值累加到静态数组 `s_finalEquipAdditions`（`0x28`），并同步置位 `attributeMask`。
3. **最终加法层公式（`AttributesCalculator.TryGetFinalData` `0x1AC97E0` → `_CalculateFinalAttribute` `0x1ACA250`）**：
   $$\text{final} = \text{Clamp}\Big(\big((\text{rawValue} + \text{addition}) \times \max(0,\text{multiplier}) + \text{finalAddition}\big) \times \text{finalScaler} + \text{equipAddValue},\ \text{range}\Big)$$
   模组白值参数 `equipAddValue` 位于 `multiplier` 与 `finalScaler` 全部结算完成之后的**独立最外层加法层**（紧接最终 `Clamp`），不参与局外面板（如战前外部 Buff）的百分比乘算。

> **算例**：设某干员原始攻击 `rawValue = 800`，信赖与潜能等基础加算 `addition = 100`，战前外部 Buff 提供 `multiplier = 1.2`（`+20%`）、`finalAddition = 0`、`finalScaler = 1.0`，3 阶专属模组提供 `atk = 85`（写入 `equipAddValue`）。则战前最终面板为：
> $$((800 + 100) \times 1.2 + 0) \times 1.0 + 85 = 1080 + 85 = 1165$$
> 若错误地将 `85` 计入 `addition` 层，结果会变成 $(800 + 100 + 85) \times 1.2 = 1182$。进入战斗后，该 `1165` 面板作为单位基础白值再参与局内技能与光环的动态 Buff 乘区计算（详见 [属性系统](../combat/attributes.md)）。

---

## 5. 数据布局、枚举与跨模块边界

### 5.1 核心类字段偏移

| 所属类型（`dump.cs` 行号） | 字段偏移 | 类型与字段名 | 职责说明 |
|---|---|---|---|
| `BasicTalent`（`L441650`） | `0x18` / `0x20` / `0x28`<br>`0x30` / `0x38` / `0x40` / `0x48` | `string _overwriteTalentKey`、`bool _overwriteParentRangeId`、`List<int> _checkValidBySkillIndex`<br>`Unit m_owner`、`Ability m_ability`、`UnitMode parentMode`、`TalentData data` | 覆写键、技能下标过滤、宿主与同节点能力引用、形态归属与配置数据 |
| `SilenceableTalent`（`L443371`） | `0x90` / `0x91` | `bool _isSilenceable`、`bool m_isManuallyAttached` | 沉默开关与期望手动挂载状态 |
| `RebornTalent`（`L443229`） | `0x90` / `0x94` / `0x98`<br>`0xC4` / `0xC8` / `0xD1` / `0xD4`<br>`0xD8` / `0xE0` / `0xE8` / `0xEC`<br>`0xF0` / `0xF8` / `0x140` / `0x148` | `int _maxRespawnCnt`、`int _modeIndex`、`bool _keepAlive`<br>`float _hpRechargeRatio`、`List<string> _buffsRetainedWhenReborn`、`bool _rebornAfterWave`、`int _rebornAfterWaveCnt`<br>`string _validWhenContainsBuff`、`List<AdvancedRebornData> _extraRebornDataPresets`、`int m_maxRespawnCnt`、`int m_respawnCnt`<br>`int m_rebornAfterWaveCnt`、`Unit.RebornData m_defaultRespawnData`、`List<Unit.RebornData> m_respawnDataList`、`ObjectPtr<Ability> m_handleAbility` | 复活次数与多阶段预设、白名单保留 Buff、波次复活字段与辅助处理能力 |
| `Character.States.RebornState`（`L458584`） | `0x18` / `0x20` / `0x68` / `0x70` | `FP m_remainingTime`、`Unit.RebornData m_data`、`ITweenHandler m_tween`、`List<Effect> m_effectList` | 假死剩余计时、重生快照、血量补间与待清理特效列表 |
| `UnitDataFlowConfig`（`L468822`）<br>`Delta`（`L468720`） | `0x18` / `0x20`<br>`Delta: 0x00 / 0x08` | `ModifierConfig[] _config`、`List<Modifier> m_modifiers`<br>`Blackboard blackboard`、`string rangeId` | 跨源黑板流规则表及单次计算输出的黑板与范围增量 |
| `BattleEquipPerLevelPack`（`L174577`）<br>`BattleUniEquipData`（`L174558`）<br>`EquipTalentData`（`L196418`） | `0x10 / 0x18 / 0x20 / 0x28`<br>`0x10 / 0x18 / 0x1C / 0x20 / 0x28`<br>`0x58 / 0x60 / 0x68 / 0x70` | `equipLevel`、`parts`、`attributeBlackboard`、`tokenAttributeBlackboard`<br>`resKey`、`target`、`isToken`、`validInGameTag`、`validInMapTag`<br>`displayRangeId`、`upgradeDescription`、`talentIndex`、`validModeIndices` | 模组分阶包、部件过滤与预制体键、天赋覆盖索引与生效形态约束 |

### 5.2 关键枚举定义

| 枚举类型（`dump.cs` 行号） | 成员与数值 | 语义说明 |
|---|---|---|
| `Torappu.UniEquipTarget`（`L174543`） | `NONE = 0`、`TRAIT = 1`、`TRAIT_DATA_ONLY = 2`、`TALENT = 3`、`TALENT_DATA_ONLY = 4`、`DISPLAY = 5`、`OVERWRITE_BATTLE_DATA = 6` | 控制模组部件走特性/天赋预制体注入、纯数据覆写、UI 展示或战斗元数据覆写 |
| `UnitDataFlowConfig.DataType`（`L468671`） | `TALENT = 0`、`SKILL = 1`、`TRAIT = 2` | 标识数据流的来源域与目标域 |
| `UnitDataFlowConfig.FormulaType`（`L468681`） | `TWO = 0`、`THREE = 1` | 单源公式（`source → target`）或双源合并公式（`source + source2 → target`） |
| `UnitDataFlowConfig.ModifyType`（`L468659`） | `ASSIGN = 0`、`ADDITION = 1`、`MULTIPLIER = 2`、`SCALE_TO_ONE = 3`、`ASSIGN_STR = 4` | 黑板键赋值、加法、乘法、归一缩放与字符串赋值 |
| `RangeIdUsage` | `TALENT = 1`、`ATTACK_OR_COMBAT = 2`、`GENERAL_ABILITY = 4`、`ALL = 7` | 技能范围覆写的用途位掩码门控 |

### 5.3 跨模块边界汇总

1. **与实体状态机的边界**：干员假死期间通过 `RebornState` 注入 `BLOCK_FREE | INVINCIBLE`（`40`），释放阻挡但不退回待部署区，也不触发撤退返费；状态机完整枚举与其他异常抢占规则见 [实体与状态机](./entity-and-states.md)。
2. **与技能装配的边界**：仅 `isRootTalent == true` 且非 Dummy 的天赋在 `_PreprocessTalents` 向主技能提供 `"skill@"` 黑板键；反向读取技能黑板（`"talent_scale"` / `"scale_delta_to_one"` / `"talent@"`）与技能范围覆写（`applyTalentRangeBySkill`）则发生在 `BasicTalent.AssignData`。技能侧完整消费链见 [技能装配](./skill/assembly.md)。
3. **与 Buff/异常系统的边界**：`SilenceableTalent` 控制整株 `Ability` 装卸，而 `Buff.m_isSilenceable` 控制单个 Buff 启停；模组预制体 2,003 条内嵌 Buff 均不可沉默且状态抵抗为 `AUTOMATIC (2)`。详见 [Buff 生命周期与 ActionNode](../status/buff-system.md) 与 [异常状态与抵抗免疫](../status/abnormal-states.md)。
4. **与手牌/部署系统的边界**：`DeckTalent`、`DeckMiscTalent`、`DecklikeRuntimeCostTalent`、`DeckManagedCardBuffTalent` 与 `CardHoldTalent` 均通过 `attachInDummy == true` 在开局 Dummy 预制体阶段向 `Deck.Card` 注册修饰器，详见 [费用、待部署区与再部署](../stage/cost-and-deck.md)。

---

## 6. 参考源码索引

所有类定义、行号与 RVA 均对应 PC 国服 `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `Character::_AssignData` (`0xAC4BB0`)<br>`Character::_PreprocessEquip` (`0xAC7BC0`)<br>`Character::_EquipProcessTalents` (`0xAC6720`)<br>`Character::_EquipProcessTrait` (`0xAC6920`)<br>`Character::_PreprocessTrait` (`0xAC8750`)<br>`Character::_PreprocessTalents` (`0xAC8270`)<br>`Character::_GetDefaultModeIndex` (`0xAC6EC0`)<br>`Character::_GetDefaultRangeId` (`0xAC7130`)<br>`Character::GetModeRangeId` (`0xABB890`)<br>`Character::_AssignTalents` (`0xAC5560`)<br>`Character::_AssignTrait` (`0xAC5970`)<br>`Character::OnInit` (`0xABE860`) | 干员数据注入严格时序、模组预制体接入、Root 天赋 `"skill@"` 提取、`RangeIdUsage` 范围三级覆写、统一赋值、仅根天赋处理特性黑板与原始黑板 `Delta` 覆盖及 `OnInit` 门控挂载 |
| §1 | `Unit::OnInit` (`0xB46050`)<br>`Unit::RecollectTalents` (`0xB480A0`)<br>`UnitMode::_InitTalents` (`0xB40380`)<br>`UnitMode::RecollectTalents` (`0xB3FCA0`) | 全树 `BasicTalent` 收集、形态节点 `parentMode` 绑定与默认形态切换 |
| §1 | `BasicTalent::Awake` (`0x9DDE90`)<br>`BasicTalent::AssignData` (`0x9DD8F0`)<br>`BasicTalent::Attach` (`0x9DDDC0`)<br>`BasicTalent::Detach` (`0x9DE2B0`)<br>`BasicTalent::MarkInvalid` (`0x9DE6B0`)<br>`BasicTalent::CheckValidBySkillIndex` (`0x9DE0F0`)<br>`BasicTalent::CheckRootOrValidModeTalent` (`0x9DDFA0`)<br>`BasicTalent::_CreateBlackboard` (`0x9DE9C0`)<br>`BasicTalent::_GenerateBlackboardByTalentScale` (`0x9DEC60`)<br>`BasicTalent::_GetRangeRadius` (`0x9DEE90`) | `rangeId` 优先级、私有黑板缩放与前缀注入、`Delta` 合并、`FamilyGroup.TALENT (3)` 注入及无内置守卫的 `Attach`/`Detach` |
| §1 / §2 | `Talent::GenerateAttackBlackboard` (`0xA086C0`)<br>`Talent::GetSkillBlackboardFromRawData` (`0xA087F0`)<br>`ConstrainedTalent::CheckReborn` (`0x9F7680`) | `"attack@"` / `"skill@"` 黑板导出与封印虚钩子 |
| §3.1 | `Character::OnHpZero` (`0xABE710`)<br>`Unit::OnHpZero` (`0xB45EB0`)<br>`Unit::CheckReborn` (`0xB41DD0`)<br>`RebornTalent::AssignData` (`0xA05440`)<br>`RebornTalent::CheckReborn` (`0xA05B10`)<br>`Character::OnReborn` (`0xABEE30`)<br>`Character::DoFakeDeath` (`0xAB9830`)<br>`Unit::DoFakeDeath` (`0xB42130`)<br>`Character::DoReborn` (`0xAB9950`)<br>`Unit::DoReborn` (`0xB422B0`) | 生命归零触发重生短路判定、预设列表选择、假死清阻挡与白名单留 Buff、复活回血与切形态 |
| §3.1 | `Character.States.RebornState::OnEnter` (`0xAFCE10`)<br>`Character.States.RebornState::OnTick` (`0xAFD3F0`)<br>`Character.States.RebornState::OnExit` (`0xAFD250`)<br>`Character.States.RebornState::_PlayAnimation` (`0xAFD7C0`)<br>`Character.States.RebornState::get_abnormalFlagMask` (`0xAFDF20`)<br>`Character.States.RebornState::get_abnormalImmuneMask` (`0xAFDF80`)<br>`Character.States.RebornState::get_abnormalAntiMask` (`0xAFDE00`)<br>`Character.States.RebornState::get_abnormalComboMask` (`0xAFDEC0`)<br>`Character.States.RebornState::get_abnormalComboImmuneMask` (`0xAFDE60`) | 假死态 `40 (BLOCK_FREE \| INVINCIBLE)` 掩码、零免疫掩码、`OnTick` 触发 `DoReborn` 与 `OnExit` 清理 |
| §3.2 | `SilenceableTalent::DoAttach` (`0xA07880`)<br>`SilenceableTalent::DoDetach` (`0xA07B30`)<br>`SilenceableTalent::_UpdateInternalAbilityAttachStatus` (`0xA07F30`)<br>`SilenceableTalent::_OnAbnormalFlagPossiblyChanged` (`0xA07EB0`)<br>`Buff::_UpdateIsEnabledIfNotFinished` (`0x6CEC30`)<br>`Buff::_InitIsStatusResistable` (`0x6CC0B0`)<br>`Buff::_PreprocessDeltaTime` (`0x6CD970`) | 天赋层三条件整株装卸与 Buff 层禁用/状态抵抗加速流逝边界 |
| §3.3 | `ProbReplaceNextAtkTalent::OnBeforeAttack` (`0xA047D0`)<br>`ProbReplaceNextAtkTalent::TryHookSearchTarget` (`0xA04C30`)<br>`ProbAdditionNextAtkTalent::OnBeforeAttack` (`0xA04140`)<br>`Character::SwitchToAttackState` (`0xAC2D40`)<br>`Character::_CheckCanSwithToAttackState` (`0xAC6410`)<br>`Character::_SearchAttackTarget` (`0xAC8D60`) | 纯随机 `IBattleRandom.Dice`、Buff 黑板同步概率、替换注册与追加攻击；干员切普攻态门控及 `m_replacement.TryHookSearchTarget` 索敌完全劫持 |
| §3.4 | `ComposedRangeTalent::DoAttach` (`0x9E4C70`)<br>`ComposedRangeTalent::_AttachRangesCoroutine` (`0x9E5450`)<br>`ComposedRangeTalent::_AttachRanges` (`0x9E5500`)<br>`ComposedRangeTalent::_PrepareLinkRange` (`0x9E5D70`)<br>`Deck.Card::DealDummyTalent` (`0x6FCFF0`)<br>`DeckMiscTalent::CreateDeckRuntimeMiscModifier` (`0x9F8A30`)<br>`Character::TryGetAtkAsHostBased` (`0xAC31F0`) | 复合攻击范围动态拼接、四路手牌 Dummy 桥接、部署位/地形杂项修饰；召唤物宿主联动攻击力零攻熔断与手牌快照回退 |
| §3.4 | `UnitDataFlowConfig::Init` (`0xB3CD90`)<br>`UnitDataFlowConfig::GetDelta` (`0xB3CAE0`)<br>`UnitDataFlowConfig.ModifierConfig::CreateModifier` (`0xB3A3A0`)<br>`UnitDataFlowConfig.Modifier::Execute` (`0xB3B520`)<br>`UnitDataFlowConfig.Modifier::_ModifyBlackboard` (`0xB3B5E0`) | 声明式跨 `TALENT`/`SKILL`/`TRAIT` 黑板流运算与 `rangeId` 传递 |
| §4 | `BattleDataConverter::_ConvertInternal` (`0xB37FF0`)<br>`UniEquipUtil::CheckFilter` (`0xF4C850`)<br>`UniEquipUtil::AddEquipTalentData` (`0xF4BA70`)<br>`UniEquipUtil::TryGetCurrentTalentData` (`0xF4DD20`)<br>`UniEquipUtil::CheckIfEquipGainNewTalent` (`0xF4CB20`)<br>`UniEquipUtil::TryGetUniEquipPackData` (`0xF4EF40`)<br>`UniEquipUtil::AddTraitPrefab` (`0xF4C200`)<br>`UniEquipUtil::_DoAddTrait` (`0xF4F660`)<br>`UniEquipUtil::ReplaceTalentPrefab` (`0xF4CFF0`)<br>`UniEquipUtil::_TryGetUniequipTalentKey` (`0xF50090`)<br>`UniEquipUtil::_DoReplaceSingleTalent` (`0xF4F800`)<br>`UniEquipUtil::_DoAddSingleTalent` (`0xF4F2F0`) | 模组三重过滤、战斗期 `"_override"` 重命名 vs UI 期按 `talentIndex` 覆盖、单特性预制体约束与天赋双阶段替换/追加 |
| §4.4 | `AttributesCalculator::FetchUniEquipAttributeAddition` (`0x1AC8D40`)<br>`AttributesCalculator::FetchEquipAttributesAdd` (`0x1AC8C00`)<br>`AttributesCalculator::TryGetFinalData` (`0x1AC97E0`)<br>`AttributesCalculator::_CalculateFinalAttribute` (`0x1ACA250`) | 模组 `attributeBlackboard` / `tokenAttributeBlackboard` 读取及外层独立最终加法层 `equipAddValue` 结算 |
