# 集成战略（肉鸽）战前管线

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [全局 Buff、环境系统与符文](./global-buff-and-runes.md) · [费用、待部署区与再部署](./cost-and-deck.md) · [属性系统](../combat/attributes.md) · [Buff 系统](../status/buff-system.md)

集成战略模式由 `GameModeFactory.RoguelikeGameMode` 持有 `Torappu.Battle.Roguelike.RoguelikeBattleManager`，在战前将服务端下发的外部规则、藏品及局内附加 Buff 映射为战斗干员、手牌、敌人、关卡选项、全局 Buff 与环境系统。

---

## 1. 服务端 `unKeepBuff` 下发与 `RoguelikeInput` 映射流程

### 1.1 `unKeepBuff` 读取链路

`RoguelikeDataUtil.GetOutBuffs()` 直接沿玩家内存数据链返回由服务端在战前下发的 `List<RoguelikeBuff>`：

```text
PlayerData.data (+0x128 rlv2)
 → current (+0x10)
 → player (+0x10)
 → pending (+0x28)[0]
 → content (+0x20)
 → battle (+0x20)
 → unKeepBuff (+0x28)
```

- 探索者坍缩、萨卡兹年代、界园岁时、黑流树海气象以及局外成长/思绪/密文版的实际战斗数值均由此链路下发，**`GetOutBuffs()` 不读取 `CurrentData.Module.Chaos / Disaster / Wrath / Weather`**；客户端 `roguelike_topic_table` 中的 `RoguelikeChaosData`、`RoguelikeDisasterData`、`RoguelikeWrathData` 与 `RoguelikeMainWeatherData` 仅包含展示名称、描述与等级。
- **全局坍缩阶位与单个范式等级区分**：`rlv2.current.module.chaos.level` 为全局坍缩阶位（映射 `ChaosEffectRank`），而单个坍缩范式的等级来自 `chaosList` 中具体条目 ID 的 `_a` 后缀及 `RoguelikeChaosData.level`（`0` 或 `1`）；最终进战效果仍以 `unKeepBuff` 中的 Blackboard 数值为准。

### 1.2 `RoguelikeInput` 三路输入与键名路由

`RoguelikeBattleManager` 从 `RoguelikeInput` 消费三路 Buff 输入以及生命/护盾/元数据：
1. **`outerBuffs`**：来自 `RoguelikeDataUtil.GetOutBuffs()`（即 `unKeepBuff`）；
2. **`relicBuffs`**：持有藏品对应的战斗 Buff 列表；
3. **`extraBuffs`**：主题专属附加 Buff（如水月启示、界园钱币经 `RL05SquadStatePlugin.GetTopicExtraBuffs` 生成）。

**`RoguelikeBuff.key` 与战斗 Buff 模板名映射关系**：
- `unKeepBuff[].key` 与藏品 `buffs[].key` 是 `RoguelikeBattleManager.m_relicClasses` 中的**处理器注册键**（如 `global_buff_normal`、`char_attribute_mul`、`level_init_cost_add`）。
- 例如探索者坍缩“非线性移动”的处理器键为 `global_buff_normal`，其 `blackboard.key` 才是 `GlobalBuff` 预制体键 `enemy_attr_final[tag]`，最终在 `buff_template_data` 中路由到 `rogue_3_enemy_attr_final[tag]` 模板。

---

## 2. `RoguelikeBattleManager` 初始化与注入时序

### 2.1 `Init` 实例化顺序与依赖校验

`RoguelikeBattleManager.Init` 按严格次序将三路输入实例化到 `m_relics`：
1. **`outerBuffs`**：全部以 `layer = 1` 创建；
2. **`extraBuffs`**：以各自 `extra.layer` 创建；
3. **`relicBuffs`**：先收集全部持有藏品 ID 列表；若某条 Buff 的黑板包含 `"reliance_relics"`，仅当目标藏品存在于持有列表中时才创建；
4. **`meta.charBuffs`**：实例化绑定 `charUniqueIds` 的 `BasicCharBuff` 存入 `m_charBuffs`；
5. 若存在快照字符串，则将其 Base64 解压至 `RoguelikeBattleSnapshot`。

### 2.2 战前与创建期预处理钩子

`RoguelikeBattleManager` 经 `RoguelikeGameMode` 将已实例化的处理器依次注入战斗各阶段（参见 [全局 Buff、环境系统与符文](./global-buff-and-runes.md) 中的 `LoadGameWithRune` 管线）：
- **关卡选项与隐藏组**：改写初始/最大费用、回费倍率、部署位上限、生命扣减与 `m_enabledHiddenGroups` / `m_disabledHiddenGroups`；
- **编队与手牌预处理**：`PreProcessCharacter`（作用于干员原始属性与动态能力）与 `PreprocessDeckCard`（挂载手牌 Buff）；
- **敌人预处理**：`PreprocessEnemy`（改写敌人属性、天赋/技能黑板及动态能力）；
- **全局 Buff 与环境系统导出**：`RoguelikeGameMode.GatherGlobalBuffs()` 调用 `RoguelikeBattleManager.PreprocessGlobalBuff()` 动态生成 `GlobalBuffData` 列表并交付 `BattleController._CreateAndInitGlobalBuffs`（`m_levelData.globalBuffs` 本身不包含这些合并后的条目）；`RoguelikeGameMode.GatherEnvSystems()` 调用 `PreprocessEnvSystems()` 导出 `GlobalEnvSystemData`。

### 2.3 资源依赖型藏品层数动态重算（`_TryRecalculateStackLayerInBattle`）

当处理器黑板配置 `"stack_by_res"` 时，`_TryRecalculateStackLayerInBattle` 读取步长 `step = Max(1, blackboard.GetInt("stack_by_res_cnt"))`，按资源类型返回整除商作为有效叠层：
- 金币 / 源石锭：`gold / step`（`+0x80`）；
- 废料库存：`scrapInventoryCount / step`（`+0x98`）；
- 剩余希望 / 人口：`remainPopulation / step`（`+0x84`）。

---

## 3. 两阶段全局 Buff 合并策略（`GBuff*`）

`RoguelikeBattleManager.PreprocessGlobalBuff` 对 `m_relics` 中全部 `RelicType.GLOBAL_BUFF (4)` 处理器严格执行两轮扫描：第一轮依次调用 `Preprocess(ref inout)`，第二轮依次调用 `LatePreprocess(ref inout)`。

| 处理器类 | 执行阶段 | 叠加合并规则 |
|---|---|---|
| `GBuffNormal` | `Preprocess` | 以 `blackboard["key"]` 为 `prefabKey` 克隆黑板，独立生成一条 `GlobalBuffData` |
| `GBuffStack` | `Preprocess` | 按 `prefabKey` 查找已有 `GlobalBuffData`；命中时调用 `Blackboard.AddBlackboardStrictly` 直接相加合并，未命中时新建并经 `RelicTargetSelector.PreprocessGlobalBuffData` 写入掩码 |
| `GBuffStackBaseOne` | `Preprocess` | 按 `prefabKey` 查找已有 `GlobalBuffData`；命中时调用 `Blackboard.AddBlackboardBaseOneStrictly` 执行 **`1 + Σ(v - 1)`** 合并，未命中时新建并写入掩码 |
| `GBuffWithLayer` | `Preprocess` | 按 `stackLayer` 选取或覆写对应层级参数 |
| `GBuffWithCondition` | `Preprocess` | 调用 `_GetSquadProfessionCnt` 校验编队职业人数条件，满足后注入 |
| `GBuffOverrideBlackboard` | `LatePreprocess` | 不实现 `Preprocess`；在全部 `Preprocess` 处理器产出生效条目之后，通过 `List.FindAll` 查找全部匹配 `prefabKey` 的已生成 `GlobalBuffData`，调用 `Blackboard.Assign` 统一覆写指定 `FP` 键值 |

### 客户端原生配置样例（[roguelike_table.json](../assets/client_data/roguelike_table.json)）

- `outbuff_gold`（等级 5）：`key = "immediate_reward"`，`blackboard = [{key: "id", valueStr: "gold"}, {key: "count", value: 5.0}]`；
- `relic_55`：`key = "global_buff_normal"`，`blackboard = [{key: "key", valueStr: "enemy_atk_down"}, {key: "atk", value: -0.07}]`；
- `relic_83`：`key = "global_buff_stack_base_one"`，`blackboard = [{key: "key", valueStr: "enemy_damage_scale[phy]"}, {key: "damage_scale", value: 1.15}]`；
- `relic_92`：`key = "global_buff_stack"`，`blackboard = [{key: "key", valueStr: "modify_sp[born]"}, {key: "sp", value: 6.0}]`。

---

## 4. 59 个 `Torappu.Battle.Roguelike.Internal.*` 处理器完整分类映射

`RoguelikeBattleManager._RegisterRelicClasses` 共注册 `57` 个具体处理器类（另有 `2` 个抽象基类 `BasicLevelRelic` 与 `BasicLevelPredefineRelic`，合计 `59` 个类，`dump.cs` `L519967`–`L521242`）：

1. **基类（2 个）**：
   - `BasicLevelRelic`（`L519967`）、`BasicLevelPredefineRelic`（`L519986`）。
2. **关卡选项与预置（`BasicLevelRelic` 15 个 + `BasicLevelPredefineRelic` 1 个 = 16 个）**：
   - `LCharacterLimitAdd`（`L520005`）、`LCharacterLimitAddByLayer`（`L520024`）、`LInitCostAdd`（`L520043`）、`LInitCostAddByLayer`（`L520062`）、`LInitCostAddBySquad`（`L520081`）、`LMaxCostSet`（`L520108`）、`LMaxCostAdd`（`L520127`）、`LMaxLifePointAdd`（`L520146`）、`LCostIncreaseTimeMul`（`L520165`）、`LLifePointModifyAddition`（`L520184`）、`LLifePointModifyScale`（`L520203`）、`LHiddenGroupEnable`（`L520222`）、`LHiddenGroupEnableByLayer`（`L520241`）、`LHiddenGroupDisable`（`L520261`）、`LAddEnemyData`（`L520280`）、`LInsertTokenInst`（`L520299`）。
3. **干员/编队属性与能力（`BasicCharacterRelic` 族，20 个）**：
   - `CAttributeAdd`（`L520322`）、`CAttributeMul`（`L520341`）、`CCostAdd`（`L520360`）、`CAttributeFinalScaler`（`L520379`）、`CAttributeAddByLayer`（`L520398`）、`CAttributeMulByLayer`（`L520417`）、`CAttributeMulByProb`（`L520436`）、`CAttributeFinalScalerByLayer`（`L520455`）、`CDynamicAbilityNew`（`L520474`）、`CDynamicAbilityNewAtRoot`（`L520493`）、`CSkillCostMul`（`L520512`）、`CSquadAttributeMul`（`L520531`）、`CSquadAttributeAdd`（`L520558`）、`CSquadAttributeMulEx`（`L520585`）、`CSquadAttributeAddEx`（`L520605`）、`CRandomTargetAttribute`（`L520625`）、`CSpecificTargetAttributeCost`（`L520693`）、`CRandomTargetAttributeByLayer`（`L520715`）、`CSharedData`（`L520734`）、`CRandomTargetAttributeRandomMulti`（`L520753`）。
4. **敌人属性与技能（`BasicEnemyRelic`，6 个）**：
   - `EAttributeMul`（`L520790`）、`EAttributeAdd`（`L520809`）、`EDynamicAbilityNew`（`L520828`）、`ETalentBlackboardAssign`（`L520847`）、`ESkillBlackboardAssign`（`L520866`）、`ESkillAttributeDataAssign`（`L520885`）。
5. **全局 Buff（`BasicRelic` 子类，6 个）**：
   - `GBuffNormal`（`L520904`）、`GBuffStack`（`L520930`）、`GBuffStackBaseOne`（`L520956`）、`GBuffWithLayer`（`L520982`）、`GBuffOverrideBlackboard`（`L521024`）、`GBuffWithCondition`（`L521050`）。
6. **手牌 Buff（`BasicDeckCardRelic`，3 个）**：
   - `DCardBuff`（`L521081`）、`DMutationEffectBuff`（`L521100`）、`DCandleEffectBuff`（`L521119`）。
7. **杂项与环境系统（`BasicMiscRelic` 5 个 + `BasicRelic` 1 个 = 6 个）**：
   - `MShuffleDeckCost`（`L521139`）、`MShuffleCharAtk`（`L521158`）、`MInsertTokenCard`（`L521177`）、`MRandomInsertTokenCard`（`L521204`）、`MMessageList`（`L521223`）、`MAddEvnSystem`（`L521242`，源码拼写为 `MAddEvnSystem`，对应 `RelicType.ENV_SYSTEM`）。

---

## 5. 数据布局、枚举、常量与运行时依赖

### 5.1 核心类字段偏移（`2.8.01` [dump.cs](../assets/il2cpp/dump.cs)）

| 类 / 结构体 | 偏移 | 类型 | 字段名 | 语义说明 |
|---|---:|---|---|---|
| `RoguelikeBattleManager` | `0x10` | `Dictionary<string, Type>` | `m_relicClasses` | 注册的 57 个处理器类型表 |
| `RoguelikeBattleManager` | `0x28` / `0x30` | `List` | `m_relics` / `m_charBuffs` | 藏品/外部 Buff 实例列表与干员专项 Buff 列表 |
| `RoguelikeBattleManager` | `0x38` / `0x40` | `ListSet<string>` | `m_enabledHiddenGroups` / `m_disabledHiddenGroups` | 隐藏组启用/禁用集合 |
| `RoguelikeBattleManager` | `0xA0` / `0xA8` / `0xB0` | 对象引用 | `m_input` / `m_output` / `m_validator` | 肉鸽输入、输出与条件校验器 |
| `RoguelikeBattleManager` | `0xB8` / `0xC0` / `0xC8` | 列表/字典 | `m_attributeAdditions` / `m_attributeMultipliers` / `m_attributeFinalScalers` | 属性加算、乘算与最终缩放缓存 |
| `RoguelikeBattleManager` | `0xD0` / `0xD8` | 修改器 | `m_lifePointModifierAddition` / `m_lifePointModifierScale` | 目标生命修改加算与缩放 |
| `RoguelikeInput` | `0x10` / `0x18` / `0x20` | `List<RoguelikeBuff>` | `outerBuffs` / `relicBuffs` / `extraBuffs` | 外围、藏品与额外三路输入 Buff |
| `RoguelikeInput` | `0x28` / `0x2C` / `0x30` / `0x38` | `int` / `Meta` | `hp` / `maxHp` / `shield` / `meta` | 生命、最大生命、护盾与元数据 |
| `PlayerRoguelikePendingEvent.BattleContent` | `0x28` | `List<RoguelikeBuff>` | `unKeepBuff` | 服务端战前下发外围 Buff 列表 |
| `BattleController` | `0x178` | `IGameMode` | `m_gameMode` | 模式钩子（含 `RoguelikeGameMode`） |

### 5.2 枚举与常量定义

- **`BasicRelic.RelicType`**（`L518855`）：`NONE = 0`、`LEVEL_OPTIONS = 1`、`CHARACTER = 2`、`GLOBAL_BUFF = 4`、`ENEMY = 8`、`CARD = 16`、`LEVEL_PREDEFINE = 32`、`MISC = 64`、`ENV_SYSTEM = 128`。
- **`RoguelikeBattleManager` 关键常量**（`L518497`）：
  - `RELIC_DYNAMIC_ABILITY_KEY = "char_ability_new"`
  - `ENEMY_RELIC_DYNAMIC_ABILITY_KEY = "enemy_ability_new"`
  - `RELIC_INSERT_TOKEN_KEY = "misc_insert_token_card"`
  - `RELIC_RANDOM_INSERT_TOKEN_KEY = "misc_random_insert_token_card"`
  - `RELIC_INSERT_TOKEN_INST = "level_insert_token_inst"`
  - `RELIC_DYNAMIC_ABILITY_KEY_AT_ROOT = "char_ability_new_at_root"`
  - `RELIC_CHAR_SHARED_DATA = "char_shared_data"`
  - `RELIC_BUFF_STACK_RES_KEY = "stack_by_res"`
  - `RELIC_BUFF_STACK_RES_CNT_KEY = "stack_by_res_cnt"`
  - `RELIC_BUFF_RELIANCE_RELICS = "reliance_relics"`
  - `CONDITIONKEY = "condition_key"`
  - `CONDITIONVALUE = "condition_value"`
- **`RoguelikeRelicValidator` 常量**（`L518469`）：
  - `VALIDATION_PREFIX = "validator."`
  - `ROGUELIKE_EVENTTYPE = "roguelike_event_type"`
  - `ROGUELIKE_SKY_ZONE_EVENTTYPE = "roguelike_sky_zone_event_type"`

### 5.3 运行时依赖

- **服务端动态下发**：探索者坍缩、萨卡兹年代、界园岁时、黑流树海气象等机制的具体战斗数值由服务端在战前下发至 `pending[0].content.battle.unKeepBuff`，不存放于客户端静态配置表中；
- **热更新扩展**：关键类保留 xLua `__Hotfix*` 委托槽位以支持热更新逻辑覆写。

---

## 6. 参考源码索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1–§1.2 | `RoguelikeDataUtil::GetOutBuffs` (`0x289F550`)<br>`RL05SquadStatePlugin::GetTopicExtraBuffs` (`0x24064A0`) | 读取 `pending[0].content.battle.unKeepBuff` 与界园钱币 `extraBuffs` 生成入口 |
| §2.1–§2.3 | `RoguelikeBattleManager::Init` (`0xDBE8C0`)<br>`RoguelikeBattleManager::_RegisterRelicClasses` (`0xDC1860`)<br>`RoguelikeBattleManager::_TryRecalculateStackLayerInBattle` (`0xDC2320`)<br>`RoguelikeBattleManager::PreProcessCharacter` (`0xDBF620`)<br>`RoguelikeBattleManager::PreprocessDeckCard` (`0xDBF800`)<br>`RoguelikeBattleManager::PreprocessEnemy` (`0xDBF9C0`)<br>`RoguelikeBattleManager::PreprocessGlobalBuff` (`0xDBFD60`)<br>`RoguelikeBattleManager::PreprocessEnvSystems` (`0xDBFB10`)<br>`RoguelikeGameMode::GatherGlobalBuffs` (`0xD24FE0`)<br>`RoguelikeGameMode::GatherEnvSystems` (`0xD24F50`) | 三路输入实例化、57 处理器注册、资源动态叠层重算与模式接口桥接 |
| §3 | `GBuffNormal::Preprocess` (`0xDF7370`)<br>`GBuffStack::Preprocess` (`0xDF7D10`)<br>`GBuffStackBaseOne::Preprocess` (`0xDF7990`)<br>`GBuffWithLayer::Preprocess` (`0xDF88A0`)<br>`GBuffWithCondition::Preprocess` (`0xDF8090`)<br>`GBuffWithCondition::_GetSquadProfessionCnt` (`0xDF86A0`)<br>`GBuffOverrideBlackboard::LatePreprocess` (`0xDF7610`) | 独立克隆、直接相加、BaseOne 叠加、职业人数条件及二阶段黑板覆写 |
