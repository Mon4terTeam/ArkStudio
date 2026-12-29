# 全局 Buff、环境系统与符文

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [费用、待部署区与再部署](./cost-and-deck.md) · [波次调度、敌人组与胜负](./waves-and-enemies.md) · [代理指挥与操作录制](./auto-replay.md) · [集成战略（肉鸽）战前管线](./roguelike-pipeline.md) · [帧循环与攻击节拍](../engine/frame-loop.md) · [属性系统](../combat/attributes.md) · [Buff 系统](../status/buff-system.md)

本词条描述关卡外与关卡级规则向战斗实体及数值面板注入的三大基础设施：`RuneManager` 战前符文优先级预处理管线、`GlobalBuff` 战中常驻监听与派发系统，以及 `GlobalEnvSystemController` 全局环境与气象/地块/免疫共享系统。

![全局 Buff、环境系统、符文与肉鸽战前预处理管线](../diagrams/core-10-global-buff-runes.svg)

---

## 1. `RuneManager` 战前预处理管线

### 1.1 符文数据源与 `RuneData` 结构

- **统一数据结构 `RuneData`**：包含处理器键 `key`、目标选择器 `selector`（`RuneData.Selector`，涵盖阵营、可部署类型、高台/地面掩码、地图层、干员/敌人/技能/地块/标签/地图标签过滤与排除列表）以及黑板参数 `blackboard`。
- **黑板回填掩码合并语义差异**：从黑板回填至 `RuneData.Selector` 时，`ProfessionCategory`（`+0x10`）与 `BuildableType`（`+0x14`）掩码与黑板解析结果取**按位与交集（`&=`）**；而 `PlayerSideMask`（`+0x18`）与 `SideType`（`+0x1C`）为**直接覆写（`=`）**。
- **三大注入入口（`BattleController._InitRunes`）**：
  1. 关卡原生 `LevelData.runes`（`LegacyInLevelRuneData[]`，按 `CheckValidForDifficulty` 过滤后经 `RuneData.CreateFromLegacy` 转换）；
  2. 关卡可选符文 `LevelData.optionalRunes`（或特定模式通过 `IRuneDataHolder` / `AdvancedRuneHolder` 传入）；
  3. 危机合约/活动词条/六星磨难险地 `IRuneDataHolder`（如 `RuneTable.PackedRuneInput`，含 `id`、`points`、`mutexGroupKey`、`List<RuneData>`；在 [stage_table.json](../assets/client_data/stage_table.json) 中，六星磨难险地关卡 `main_17-01#s` 通过 `AdvancedRuneIdList1` / `AdvancedRuneIdList2` 索引 `SixStarRuneData` 词条），并经 `IGameMode.PreprocessRuneInput` 与 `IGameMode.PreprocessRuneData` 回调允许模式层二次增删（如生息演算天气 `SandboxV3BattleWeatherManager`）。

### 1.2 优先级队列、10 步加载时序与 `RuneLevelExtraOutput`

- **注册与位掩码聚合**：`RuneManager` 构造时调用 `_RegisterRuneClasses()` 填充 `m_runeClasses: Dictionary<string, Type>`。创建符文后存入 `m_runes: PriorityQueue<Rune>`，同时将各 `Rune.targetMask`（`Rune.RuneTarget`）按位 OR 聚合至 `m_targetMask`，供 `ContainsAnyRune(RuneTarget)` 快速短路跳过无效预处理阶段。
- **优先级队列（`Rune.Priorities`）**：`LOW = 100`、`DEFAULT = 500`、`HIGH = 1000`（`Rune.CompareTo` 按 `priorityQueue` 排序）。所有 `*Mul`、部分 `*Max`、`LGlobalBuffAddWithHigherPriority`、`ROtherRuneBlackboardAssign` / `Add` 重写 `priorityQueue`，确保在加法修改器之后或目标创建前按确定性顺序结算；`ROtherRuneBlackboardAssign` / `Add` 与 `RExcludeOtherRune` 位于 `RUNE_DATA_PRE` 阶段（先于所有关卡/单位预处理）。
- **`BattleController.LoadGameWithRune` 严格预处理时序与 `RuneLevelExtraOutput`**：

```text
1. gameMode.PreprocessRuneInput(runeHolder) → _InitRunes(...)
2. RuneManager.PreprocessRuneData() → gameMode.PreprocessRuneData(runeManager) → RuneDataPreprocessFinished()
3. RuneManager.PreprocessBattlePlayerData(playerDataList)
4. options = RuneManager.PreprocessLevelOptions(levelData.options)
   → options = gameMode.PostprocessLevelOptions(options)   // 模式层（肉鸽/保全等）在符文之后覆写
5. extraOutput = RuneManager.PreprocessLevelData(levelData, mapData)
   → 产出 Rune.RuneLevelExtraOutput（动态追加 globalBuffs / globalEnvSystemDatas / levelScriptRuneDatas / 隐藏组开关）
   → 追加 levelData.extraDisableLocations → gameMode.PostprocessRuneExtraData(extraOutput)
6. Map.Init(...) → gameMode.PostprocessMap(map) → BattleOptions.LoadOptions(options, themeController)
7. _CreateAndInitGlobalEnvSystem(extraOutput.globalEnvSystemDatas)
   → LevelScriptManager.LoadAndInitLevelScript(...) → _CreateAndInitGlobalEnvSystem(gameMode.GatherEnvSystems())
8. _CreateAndInitGlobalBuffs(extraOutput.globalBuffs) → _CreateAndInitGlobalBuffs(gameMode.GatherGlobalBuffs())
9. gameMode.PreprocessPlayerData(playerDataList) → _GenerateDeckDict(...) → 初始化部署上限 [0, 99] / 费用 / 生命
10. 单位生成时执行 RuneManager.PreprocessCharacter / PreprocessEnemy
```

### 1.3 `ApplyAdditiveMulAttribute` 加法乘区公式与 `Rune.Verify` 过滤链

- **组内相加、组间相乘公式（`Rune.ApplyAdditiveMulAttribute`）**：`RuneManager.PreprocessCharacter` 在遍历全部干员符文后调用 `Rune.ApplyAdditiveMulAttribute`：
  1. 同一 `groupKey` 内的多个 `CAttributesAdditiveMul` / `EAttributesAdditiveMul` 符文先在 `m_additiveModifierCache[groupKey][attr]` 中做**组内加法累加**；
  2. 结算阶段遍历每个 `groupKey` 字典，对每个属性顺序执行 **`attrVal = TSMath.Clamp(attrVal * groupFactor, fieldMeta.min, fieldMeta.max)`**（组间连乘，每组乘后立即按字段元数据钳制）；
  3. 清空静态缓存。
- **`Rune.Verify` 完整过滤链**：
  - **干员校验**：依次校验职业掩码（`mask != 0 && (prof & mask) == prof`）→ 部署位掩码 → `charId` 白/黑名单 → `VerifyGroupTag` → 分支 `subProfessionId` 黑名单 → `VerifyFilterTag` → `VerifyUnitSide` → `PlayerSideMask` → 可选星级 `rarity` → `VerifyHeightTypeMask`；
  - **敌人校验**：依次校验 `enemyKeyInLevel` 白/黑名单 → `EnemyLevelType` → 种族/标签 → `VerifyFilterTag` → `VerifyUnitSide`。

### 1.4 91 个 `Torappu.Battle.Runes.Internal.*` 完整分类映射

`RuneManager._RegisterRuneClasses` 统一注册全部 `83` 个具体符文处理器类（另含 `8` 个抽象基类，合计 `91` 个类）及多套历史别名（如 `global_lifepoint` / `level_max_life_point_set` → `LMaxLifePointSet`，`cbuff_attribute` / `char_attribute_mul` → `CAttributesMul`，`ebuff_attribute` / `enemy_attribute_mul` → `EAttribuesMul`；生息演算另增 `SandboxBattleManager.LMultiEnemyKeyReplace`）：

1. **抽象基类（8 个）**：
   - `BasicDeckCardRune`（`L515971`）、`BasicLevelRune`（`L516042`）、`BasicCharacterRune`（`L517094`）、`BasicEnemyRune`（`L517550`）、`BasicEnemySkillRune`（`L517596`，继承 `BasicEnemyRune`）、`BasicMapRune`（`L518065`）、`BasicPreprocessRuneDataRune`（`L518181`）、`BasicDeckRune`（`L518301`）。
2. **符文互预处理（`BasicPreprocessRuneDataRune`，3 个）**：
   - `ROtherRuneBlackboardAssign`（`L518224`，重写 `priorityQueue`）、`ROtherRuneBlackboardAdd`（`L518253`，重写 `priorityQueue`）、`RExcludeOtherRune`（`L518282`）。
3. **关卡选项、全局 Buff、环境与关卡配置（`BasicLevelRune`，31 个）**：
   - **关卡选项（8 个）**：`LInitCostAdd`（`L516070`）、`LDeployCostPostDelta`（`L516097`）、`LCostIncreaseTimeMul`（`L516124`）、`LMaxCostSet`（`L516151`）、`LMaxLifePointSet`（`L516178`）、`LMaxLifePointAdd`（`L516205`）、`LCharacterLimitAdd`（`L516232`）、`LEnemyTauntLevelPow`（`L516259`）；
   - **全局 Buff / 环境 / LevelScript（7 个）**：`LGlobalEnvSystem`（`L516340`，`switchable=true`）、`LGlobalLevelScript`（`L516390`）、`LGlobalBuffNew`（`L516417`）、`LGlobalBuffNewWithUnitVerify`（`L516477`）、`LGlobalBuffMul`（`L516541`，重写 `priorityQueue`）、`LGlobalBuffAdd`（`L516576`）、`LGlobalBuffAddWithHigherPriority`（`L516603`，重写 `priorityQueue`）；
   - **地形/隐藏组/黑板/预置/敌人替换（10 个）**：`LForbidLocation`（`L516286`）、`LLogInfo`（`L516313`）、`LHiddenGroupEnable`（`L516638`）、`LHiddenGroupDisable`（`L516665`）、`LPredefinesInstEnable`（`L516692`）、`LGlobalBlackboardAssign`（`L516719`）、`LLevelConfigBlackboardAdd`（`L516746`）、`LPredefinesTokensRandomSpawnOnTile`（`L516830`）、`LEnemyKeyReplace`（`L516964`）、`LAssignGlobalBlackboardString`（`L517063`）；
   - **BattlePlayerData 编队/手牌（6 个）**：`LInputCardDelete`（`L516773`）、`LPredefinesCardsEnable`（`L516862`）、`LShuffleDeckCost`（`L516896`）、`LDeckCardsEnable`（`L516930`）、`LPredefinesSkillReplace`（`L516991`）、`LInsertTokenCardRune`（`L517025`）。
4. **干员预处理（`BasicCharacterRune`，23 个）**：
   - `CAttributesMul`（`L517140`，重写 `priorityQueue`）、`CAttributesAdditiveMul`（`L517166`）、`CAttributesAdd`（`L517182`）、`CCostMul`（`L517198`，重写 `priorityQueue`）、`CCostAdd`（`L517224`）、`CRespawnTimeMul`（`L517240`，重写 `priorityQueue`）、`CRespawnTimeAdd`（`L517266`）、`CExcludedFromBattle`（`L517282`）、`CDeckCardNumLimit`（`L517298`）、`CDeckCardNumModify`（`L517323`）、`CTokenInitialCntAdd`（`L517348`）、`CSkillCdMul`（`L517364`，重写 `priorityQueue`）、`CSkillCdAdd`（`L517390`）、`CSkillBlackboardAdd`（`L517406`）、`CSkillBlackboardMul`（`L517422`）、`CBlockCntAdd`（`L517438`）、`CBlockCntMax`（`L517454`）、`CTalentBlackbAssign`（`L517470`）、`CGroupTagAdd`（`L517486`）、`CSharedBlackboardAssign`（`L517502`）、`CAttackRangeAssign`（`L517518`）、`CSkillRangeAssign`（`L517534`）、`CDynamicAbilityNew`（`L517845`）。
5. **敌人预处理（`BasicEnemyRune` 13 个 + `BasicEnemySkillRune` 7 个 = 20 个）**：
   - **敌人主体（13 个）**：`EAttribuesMul`（`L517619`，重写 `priorityQueue`）、`EAttributesAdditiveMul`（`L517645`）、`EAttribuesAdd`（`L517661`）、`EAbnormalImmune`（`L517677`）、`EAttackRangeMul`（`L517693`，重写 `priorityQueue`）、`EMassLevelAdd`（`L517719`）、`ETalentBlackboardMul`（`L517735`，重写 `priorityQueue`）、`ETalentBlackboardAdd`（`L517761`）、`ETalentBlackboardMax`（`L517777`，重写 `priorityQueue`）、`ELifeReduceAdd`（`L517803`，重写 `priorityQueue`）、`EDynamicAbilityNew`（`L517829`）、`ESkinAdd`（`L517861`）、`ESkillSpMaxInitAdd`（`L517955`，重写 `priorityQueue`）；
   - **敌人技能（7 个）**：`ESkillRangeMul`（`L517877`，重写 `priorityQueue`）、`ESkillCdMul`（`L517903`，重写 `priorityQueue`）、`ESkillSpCostAdd`（`L517929`，重写 `priorityQueue`）、`ESkillInitCdMul`（`L517981`，重写 `priorityQueue`）、`ESkillInitCdAdd`（`L518007`）、`ESkillBlackboardMul`（`L518023`，重写 `priorityQueue`）、`ESkillBlackboardAdd`（`L518049`）。
6. **地图地块（`BasicMapRune`，3 个）**：
   - `MTileBlackboardMul`（`L518123`，重写 `priorityQueue`）、`MTileBlackboardAdd`（`L518149`）、`MTileBlackboardAssign`（`L518165`）。
7. **牌组与手牌 Buff（`BasicDeckCardRune` 2 个 + `BasicDeckRune` 1 个 = 3 个）**：
   - `DCardBuffByProfessionRune`（`L516010`）、`DCardBuffRuneWithVerify`（`L516026`）、`DCharacterLimitAdd`（`L518348`）。

---

## 2. `GlobalBuff` 战中常驻监听与下发

### 2.1 数据载体与初始化链路

`GlobalBuff` 挂载于 `BattleController.m_globalBuffs`，由 `LevelData.GlobalBuffData` 实例化：
- **`LevelData.GlobalBuffData`**：包含 `prefabKey`（经 `BattleFactory.CreateGlobalBuff` 与 `ResourceRouter.GetGlobalBuff` 加载预制体）、`blackboard`（经 `GlobalBuff.ModifyBlackboard` 与预制体参数合并）、`overrideCameraEffect`、`passProfessionMaskFlag`、`professionMask`、`playerSideMask`、`useExtraData`、`extraRuntimeData`（含 `sideType`、`extraValidator` 委托 `GlobalBuff.GlobalBuffExtraValidatorDelegate`、`checkExtraProfession`）以及 `source`（`IGlobalBuffSource`，接收 `OnGlobalBuffInit` 与 `OnGlobalBuffRemoved`，如 `LGlobalBuffNew` / `LGlobalBuffNewWithUnitVerify`）。
- **初始化链路**：`BattleController._CreateAndInitGlobalBuffs` → `CreateAndInitGlobalBuff` → `GlobalBuff.OnInit(LevelData.GlobalBuffData)` → `_FetchDataFromPrefab` & `_OverrideByExtraData`，并通知 `IGameMode.EnableGlobalBuffExtraData`。

### 2.2 目标筛选、跨再部署限额与派发模型

- **单位准入校验（`GlobalBuff.TryAddBuff(Unit, bool isInit)`）**：
  1. `IsTargetSide(targetSide, runtimeTargetSide)` 与 `TargetOptions.VerifyTarget` / `VerifyTargetWithPlayerSide`（注：`TargetOptions.professionMask` 中 `NONE` 等同 `ALL` 即不启用职业过滤；`LevelData.GlobalBuffData` 的 `passProfessionMaskFlag` / `professionMask` / `playerSideMask` 仅在启用对应标志时参与校验）；
  2. 虚方法 `_VerifyTarget(Unit)`（可由子类重写）；
  3. 若存在 `m_extraValidator`，回调 `extraValidator.Invoke(unit, blackboard)`；
  4. **跨再部署共享触发次数限额（`_VerifyBuffAddTimes`）**：当 `m_buffAddLimitedTimes > 0` 时，按 **`Entity.id`（即 `unit.id` 模板 ID 字符串，而非 `instanceUid`）** 在 `m_cachedAddedUnits` 中计数并校验 `< m_buffAddLimitedTimes`，同一干员撤退后再部署共享该全局 Buff 的触发次数上限；
  5. 校验通过后依次挂载 `_buffs: BuffData[]`（依据黑板布尔键决定 `source` 为 `unit` 自身或 `null`，详情见 [Buff 系统](../status/buff-system.md)），将生成的 `buff.instanceUid` 记录入 `m_targetMap[unit]` 并递增 `m_cachedAddedUnits[unit.id]`。
- **移除与清理时序（`GlobalBuff.OnRemoved`，`0x78C1E0`）**：当全局 Buff 被移除时，按以下顺序执行清理：
  1. 遍历 `m_targetMap`（`0x158`），仅对满足 `BattleUtil.ValidAndAlive<Entity>(kvp.Key)` 的存活单位移除其关联 Buff UID 列表 `kvp.Value`；
  2. **`GlobalBuff.OnRemoved`（`0x78C1E0`）移除循环边界**：对存活目标移除 Buff 时，源码在 `entity.RemoveBuffs(kvp.Value)`（整表移除全部 UID）之外包裹了 `for (int i = 0; i < _buffs.Length; ++i)` 循环。当 `_buffs == null` 且 `m_targetMap` 非空时会抛出 `NullReferenceException` 并跳过后续表清理与宿主回调；当 `_buffs.Length == 0`（如子类经自定义通道挂出 Buff 并写入 `m_targetMap`）时循环执行 `0` 次；当 `_buffs.Length == N > 1` 时，每个存活单位重复调用 `entity.RemoveBuffs` 共 `N` 次。
  3. 调用 `m_targetMap.Clear()` 清空目标记录表；
  4. **仅当 `m_buffAddLimitedTimes > 0`（`0xC8`）时**调用 `m_cachedAddedUnits.Clear()`（`0xD0`）；
  5. 若 `m_source != null`（`0x150`），回调 `IGlobalBuffSource.OnGlobalBuffRemoved(this)`（对 `LGlobalBuffNew` 与 `LGlobalBuffNewWithUnitVerify` 走去虚化快路径）。
- **每帧更新与手牌 Buff 派生**：
  - `GlobalBuff.OnTick(FP deltaTime)` 在 `BattleController.OnTick` 帧尾全局效果更新阶段驱动；周期性子类 `GlobalBuffWithInterval` 通过 `PeriodicTimer m_timer` 在 `_AddExtraBuff` 中周期派发 `_extraBuff`。
  - 携带 `_deckBuffs: DeckBuff[]` 的 `GlobalBuff` 通过 `TryGetDeckBuff` 经 `BattleController.TryGetDeckBuffFromGlobalBuff` 向部署手牌注入 `DeckBuff`。
- **关联常规全局机制边界**：`Character.get_maxEs` 定义护盾上限为 `maxHp * Max(m_maxEsRatio, FP.Min)`（由 `Nodes.SetCharacterMaxEs` 修改）；`PropLikeEnemy.DoApplyModifier` 实现“每次受击固定扣 1 血”装置（开启伤害类型过滤时真伤 `PURE = 3` 仍可穿透，其余不匹配类型返回 `false`）；`BattleController.ModifyLifePoint` 允许全局 Buff 通过 `_ApplyGlobalModifier` 拦截目标生命扣血。

### 2.3 21 个战斗子类分类

- **地块绑定类（9 个）**：`AbstractBindingTileGlobalBuff` → `CertainTileGlobalBuff` / `CertainTileAndChoseColTilesGlobalBuff` / `CertainTileWithExtraRangeGlobalBuff` / `RandomTileGlobalBuff` / `RandomTileWithExtraRangeGlobalBuff` / `RandomTileWithCertainKeyGlobalBuff` / `SharedRandomTileGlobalBuff` / `RemovableSharedRandomTileGlobalBuff`。
- **动态/时间缩放类（2 个）**：`DynamicGlobalBuff`（支持 `_keysScaleWithTime` 随时间/波次刷新叠层并与 `LegionGameMode` 危险等级联动）、`GlobalBuffWithInterval`。
- **模式专属类（10 个）**：`Rogue1GlobalCardBuffByLifePoint`（按生命值阈值切换手牌 Buff）、`Rogue6GlobalCardBuffByInventory`（按黑流树海收藏品库存触发手牌 Buff）、`AutoChessTimeOutGlobalBuff`、`BossRushLastWaveNotUseGlobalBuff`、`CooperateCommonGlobalBuff` / `CooperateFortressGlobalBuff`、`StrifeModeGlobalBuff`、`GameCityModeGlobalBuff`、`FunLiveEventDataTransmission`、`Act7FunSpecialConditionGlobalBuff`。

---

## 3. `GlobalEnvSystemController` 与全局环境系统

### 3.1 三层组件结构与双端初始化顺序

- **`GlobalEnvSystemController`**：持有 `m_globalEnvSystems: Dictionary<string, GlobalEnvSystem>` 与 `m_globalEnvSystemsTickList: List<GlobalEnvSystem>`。初始化时通过 `InitIfNot` 绑定 `BattleFactory.CreateGlobalEnvSystem`，调用 `CreateAndInitGlobalEnvSystem` 依次执行 `OnInit` → `PostInit`；运行期支持通过 `GetEnvSystemByKey(..., tryRuntimeLoad = true)` 动态加载（`_RuntimeCreateAndInitGlobalEnvSystem`）。
- **`GlobalEnvSystem.OnInit`**：合并预制体 `_blackboard` 与 `overrideBlackboard`，收集 `EnvEventExecutor[]` 与 `EnvManager[]`，**先初始化全部 `EnvEventExecutor[]`，再初始化全部 `EnvManager[]`**（确保所有事件响应器先就位，再由逻辑管理器发射初始环境状态），最后绑定 `IAutoRelease` 处理器。
- **自动释放机制**：`GlobalEnvSystem` 配置 `_lifeTimeSetting`（`allowAutoLoad` + `autoReleaseBehaviour`）；在 `GlobalEnvSystemController.Tick(FP)` 中推进各系统 `OnTick` 后检查 `CanAutoDispose()`，满足条件时自动从 Tick 列表与字典移除销毁。

### 3.2 `EnvManager[]`、`EnvEventExecutor[]` 与 `OnEnvChanged` 广播

- **`GlobalEnvSystem.EnvManager`（57 个子类）**：逻辑驱动端，通过 `eventGroups`（`BattleEventGroup` 订阅 `BattleEvent`）与 `OnTick(FP)` 监测战场状态（风向、障碍物、污染度、异常免疫、昼夜节点等），并从 `IGameMode.FetchEnvSystemMetaData` 获取模式元数据（`_FetchMetaDataFromGameMode`）。状态变化时调用 `system.OnEnvChanged(...)`（支持按全局字符串、`Tile`、`Entity`、`IList<Tile>`、`IList<Entity>` 或泛型 `OnEnvEvent<T>(T value, string status)`）广播。
  - **实体通道存活与假人分发（`GlobalEnvSystem.OnEnvChanged(Entity, string, Entity)` `0x78EA10`）**：入口先校验 `target != null && target.isValid`（不满足直接返回）。当 `target.alive == true` 时，向全部 `envExecutors` 派发 `OnEnvChanged(status, target, sourceNullable)` 后直接返回；当 `target.alive == false` 时，若 `target is Unit u && u.isDummy`，先向全部 `envExecutors` 派发 `OnEnvChangedOnDummy(u, status)`（丢弃 `sourceNullable`）且**不提前返回**，紧接着继续遍历全部 `envExecutors`，对所有 `allowNotAliveTarget == true`（`EnvEventExecutor._allowNotAliveTarget +0x28`）的执行器再派发一次 `OnEnvChanged(status, target, sourceNullable)`。由此，对于非存活 `isDummy` 单位且开启 `allowNotAliveTarget` 的执行器，同一事件会依次触发两次回调。
- **`GlobalEnvSystem.EnvEventExecutor`（22 个通用子类）**：事件执行端，响应 `OnEnvChanged` / `OnEnvEvent`，按配置状态名驱动：
  - ActionNode 类：`EnvActionToGlobal` / `EnvActionToTile` / `EnvActionToUnit` / `EnvActionToUnitOnTile`；
  - 地块 Buff 监听类：`EnvEnableBuffToTargetsOnTile` / `EnvEnableBuffToTargetsOnTileWithDuration`；
  - 特效与镜头类：`EnvEffectToTile` / `EnvEffectToGridPosition` / `EnvCameraEffect` / `EnvSceneEffectCoverTiles` / `EnvSwitchEffectToTile` / `EnvSetTileGraphicMat`；
  - 音频与分支类：`EnvAudioSignalToTile` / `EnvFeverDuckingMusic` / `EnvToEmitBranch`；
  - 投射物类：`EnvProjectileToEntity`。

### 3.3 典型天气、地块与 Boss 免疫共享实例

- **气象/风向**：`StormManager`（`L421126`，维护 `m_tileContainStormBlocker` 与二维布尔数组 `m_tileInStorm`，监听单位出生/销毁并结合 `_trapTagWhiteList` 阻挡判定风区状态）。
- **污染/瘴气/毒雾/视野**：`PollutedAreaManager`（`L420247`）、`ViewRangeFogManager`（`L421741`）、`HiddenAreaManager`（`L417916`）、`Rogue2InfectionManager`（`L420490`）。
- **Boss 免疫共享与主线/肉鸽控制器**：`AbnormalImmuneShareManager`（`L405693`，`OnTrigger` `0x79A2A0` 解包 `EnvManager.EnvEvent` 并校验 `_registerBossEventName` 为空或相等后，以 `if (!m_boss.isValid)` 锁死单一 Boss 监听源 `m_boss` 并订阅其 `Entity.Event.ON_BUFF_START (16)`，向 `_targetEnemyIds` 白名单单向广播异常免疫状态；在 `m_boss` 存活有效期间静默忽略其他 Boss 注册触发）、`LightningManager`（`L418276`）、`FeverSystemManager`（`L415538`）、`Mainline12SightManager` ~ `Mainline17Manager`、`Rogue4DLC2AmiyManager`、`Rogue4DLC2LastDeployManager`、`Rogue6Boss4BattleManager`。

### 3.4 通用环境触发与地块标记管理器底座

在 [帧循环与攻击节拍](../engine/frame-loop.md) 的阶段 6.2 中，`m_globalEnvSystemController.Tick(dt)` 统一推进所有已注册的 `GlobalEnvSystem`。每个环境系统内部包含驱动侧的 `EnvManager` 与消费侧的 `EnvEventExecutor[]`（如 `EnvActionToTile`、`EnvActionToUnit`、`EnvActionToUnitOnTile`、`EnvActionToGlobal`、`EnvEnableBuffToTargetsOnTile`、`EnvTileInfoMaker`、`EnvTileGraphicMaker`），并经由 `OnEnvChanged` 诸重载与 `OnEnvEvent<T>`（`0x78E360`–`0x78F080`）完成状态广播（宏观装配关系见 §3.1–§3.2）。

与各期活动专属的特化 `EnvManager` 不同，客户端沉淀了 5 个跨关卡复用的底层通用管理器（其中 `EnvTileSelectorManager` 与 `RandomTileSelectorManager` 继承自 `PeriodicTriggerManager`）：

| 管理器类 | 继承关系 | 核心驱动机制 | 关键边界行为 |
|---|---|---|---|
| `PeriodicTriggerManager` | `EnvManager` | `PeriodicTimer` 周期触发 + 可选延迟广播 | 首次触发后强制 `Reset(m_interval, true)`；清空 `target*` 但保留 `candidate*` |
| `EnvTileSelectorManager` | `PeriodicTriggerManager` | 按 `FilterType` 全图筛格 + 监听单位出生 | `EMPTY_BUILDABLE (1)` 执行四重有效性校验；监听 `_OnUnitBorn` |
| `RandomTileSelectorManager` | `PeriodicTriggerManager` | 覆写 `FilterTargets` 执行加权随机单抽 | 不调用基类；选中后线性增减权重并钳制至 `>= 0` |
| `EnvSelectorManager` | `EnvManager` | `PeriodicTimer.Next()` 周期搜敌与后置排序 | 无论候选是否为空均广播 `OnEnvChanged`，随后清空 `m_candidates` |
| `TileMarkManager` | `EnvManager` | 地块层数累加、独立限时过期与阈值差分 | 严格边沿跃迁（假→真）才广播 `statusKey`，逐格更新 `m_tileStatusOld` |

#### 3.4.1 `PeriodicTriggerManager`：周期触发与延迟广播底座

`PeriodicTriggerManager`（`TypeDefIndex: 10830`）提供“周期计时 → 刷新候选 → 过滤目标 → 广播环境事件”的通用骨架，包含 `candidateTiles`（`0x60`）、`targetTiles`（`0x68`）、`candidateEntities`（`0x70`）、`targetEntities`（`0x78`）四组缓冲列表以及 `m_intervalTicker`（`0x88`，`PeriodicTimer`）。

- **黑板仅在 `Init` 阶段缓存**：`Init(GlobalEnvSystem)`（`0x8C2DC0`）从黑板解析 `_triggerEventBB`（`0x48`）、`_delayTriggerIntervalBB`（`0x50`）、`_delayTriggerEventBB`（`0x58`）与周期参数，缓存到 `m_triggerEvent`（`0x98`）、`m_delayTriggerInterval`（`0xA0`）、`m_delayTriggerEvent`（`0xA8`）与 `m_interval`（`0x90`），并依据 `_waitFirstPeriod`（`0x40`）初始化计时器。运行期的 `OnTick` 与 `OnTrigger` 不再回读黑板。
- **首次触发后的周期重整（`OnTick`，`0x8C3020`）**：每帧校验 `m_intervalTicker.isValid` 后调用 `m_intervalTicker.Update(deltaTime)`。到达触发点时，立即执行 `m_intervalTicker.Reset((FP)m_interval, true)`（`0x1E4A9B0`）——即便初始化时 `_waitFirstPeriod == false` 令首次触发提前，首次触发后仍统一重整为完整周期等待；随后按顺序调用虚方法 `UpdateCandidates()`（Slot 19）与 `OnTrigger()`（Slot 20）。
- **目标清空与延迟广播（`OnTrigger`，`0x8C32F0`）**：
  1. 先清空 `targetTiles` 与 `targetEntities`，但**保留 `candidateTiles` 与 `candidateEntities`**（供未在 `UpdateCandidates` 重建候选的子类复用）；
  2. 调用虚方法 `FilterTargets()`（Slot 21）填充目标列表；
  3. 立即调用 `EmitEvent(m_triggerEvent)`（`0x8C2C50`）向 `GlobalEnvSystem` 广播主事件；
  4. 当 `m_delayTriggerInterval > 0.0f` 时，构造回调 `<OnTrigger>b__21_0`（`0x8C3470`，内部发射 `m_delayTriggerEvent`），交由 `AsyncUtil.InvokeFixedDelayGlobal(cb, m_delayTriggerInterval)` 注册延迟广播；当间隔 `<= 0` 时不注册延迟调用。

#### 3.4.2 `EnvTileSelectorManager`：空置可部署地块筛选与出生联动

`EnvTileSelectorManager`（`TypeDefIndex: 10760`）继承自 `PeriodicTriggerManager`，通过 `_tileFilterType`（`0xC0`，`EnvTileSelectorManager.FilterType`）在 `UpdateCandidates()`（`0x883190`）中采集地块候选集：

- 方法入口先调用 `base.UpdateCandidates()` 并清空 `candidateTiles`，随后按行、列遍历全图 `row ∈ [0, map.height)`、`col ∈ [0, map.width)`：
  - **`FilterType.ALL (0)`**：只要 `map.GetTile(row, col) != null` 即纳入 `candidateTiles`。
  - **`FilterType.EMPTY_BUILDABLE (1)`**：必须同时通过以下**四重校验**才纳入候选集：
    1. `tile != null`；
    2. `BattleController.instance.gameMode.CheckTileValid(row, col)` 返回 `true`（模式级地块有效性检查）；
    3. `tile.buildableType != BuildableType.NONE`（`!= 0`，具备可部署属性）；
    4. `tile.GetCharacter() == null`（当前格上未部署干员或角色实体）。
  - **其余枚举值**：直接返回，候选集保持为空。
- 此外，该类重写 `get_eventGroups`（`0x8836D0`）注册单位出生回调 `_OnUnitBorn`（`0x8834D0`），可结合 `_entityIdList`（`0xB8`）筛选指定单位出生事件或触发 `_bornEvent`（`0xB0`），并配合重写的 `FilterTargets()`（`0x8830C0`）完成目标输出。

#### 3.4.3 `RandomTileSelectorManager`：加权随机抽格与动态权重钳制

`RandomTileSelectorManager`（`TypeDefIndex: 10838`）同样继承自 `PeriodicTriggerManager`，维护加权地块表 `m_weightedTiles`（`0xB0`，元素类型 `WeightedTile : IItemWithWeight`，含 `tile` `0x10` 与 `weightValue` `0x18`）以及单次选中后的权重增量 `m_weightChangedWhenPick`（`0xB8`，在 `Init` `0x8CFAD0` 中自黑板键 `"weight_changed"` 读取）。

- **独立抽样路径（`FilterTargets`，`0x8CF8D0`）**：覆写实现**不调用 `base.FilterTargets()`**，也不读取基类的 `maxTarget` 或 `candidateTiles`，而是直接调用 `BattleController.randomImp.UniformWithWeight<WeightedTile>(m_weightedTiles)` 抽取 **1 个** `WeightedTile`，将其 `picked.tile` 加入 `targetTiles`。
- **线性权重增减与下限钳制**：当 `m_weightChangedWhenPick != 0.0f` 时，对本次抽中的地块执行线性修正与非负钳制：
  ```csharp
  picked.weightValue += m_weightChangedWhenPick;
  if (picked.weightValue < 0.0f)
      picked.weightValue = 0.0f;
  ```
  配置负值可逐次降低已中格权重直至归零以防止连续选中同一地块，配置正值则可放大特定格权重；下限钳制保证权重分布不出现非法负值。

#### 3.4.4 `EnvSelectorManager`：周期单位筛选与全量状态同步

`EnvSelectorManager`（`TypeDefIndex: 10757`）直接继承 `EnvManager`，用于按固定周期对在场实体执行条件过滤、排序截断并向环境系统派发目标列表：

- **准备就绪回调**：通过 `get_eventGroups`（`0x882C80`）监听 `OnGameReady`（`0x882240`），用于初始化阶段逻辑及按等级触发 `_cameraEffect`（`0xB0`，`EffectSetting[]`）。
- **周期步进与派发（`OnTick`，`0x8824D0`）**：
  1. 校验 `m_intervalTicker.isValid`（`0xC8`）并调用 `m_intervalTicker.Update(deltaTime)`；
  2. 到期后调用 **`m_intervalTicker.Next()`**（Slot 7）推进下一周期，与 `PeriodicTriggerManager` 调用 `Reset(m_interval, true)` 的重整策略有所区别；
  3. 调用虚方法 `SelectTargets(m_candidates)`（`0x882720`，内部经 `VerifyTarget` 与 `IsCharacter` 检查 `_targetOptions` 及 `_characterWithProfessionOnly`）；
  4. 内联执行 `OnPostFilter`（`0x882420`），调用 `FilterUtil.Filter(m_candidates, null, _maxTargetNum, _postFilter)` 完成排序与人数截断；
  5. 调用 `system.OnEnvChanged((IList<Entity>)m_candidates, _entityToStatus)`（`0x78E360`），随后立即清空 `m_candidates`。
- **空列表同步语义**：无论本次筛选结果是否为空（即使 `m_candidates.Count == 0`），`OnEnvChanged` 均会被调用，确保下游执行器能够及时清空旧目标状态。其子类 `Act6FunSelectorManager`（`TypeDefIndex: 10725`）在此基础上覆写 `OnTick`、`SelectTargets` 与 `VerifyTarget`，追加移动锚点特效与附加 Buff 筛选以实现扫描式选敌。

#### 3.4.5 `TileMarkManager`：地块层数计数、独立过期与边沿跃迁

`TileMarkManager`（`TypeDefIndex: 10854`）以编码后的格点索引 `code = GridPosition.Encode(pos)` 为键，维护当前标记计数 `m_tileStatus`（`0x38`，`Dictionary<int, int>`）、上次差分快照 `m_tileStatusOld`（`0x40`）、本帧脏格集合 `m_changedPositions`（`0x48`，`HashSet<int>`）以及限时倒计时列表 `m_tileTickTimeList`（`0x50`，`List<TileTickTime>`）。

- **层数累加与独立过期条目（`MarkTileWithTime`，`0x8DB460`）**：
  - 写入时先确保 `m_tileStatus` 中存在 `code`（缺失则初始化为 `0`），再执行**增量累加** `m_tileStatus[code] += value`（支持正负增量，非覆盖写入），并将 `code` 加入 `m_changedPositions`。
  - 随后向 `m_tileTickTimeList` 追加一条独立的 `TileTickTime { time, code, value }`。同一地块被多次施加限时标记时，**各条倒计时彼此独立存在，不合并也不刷新先前条目的剩余时间**；在每帧 `OnTick`（`0x8DB840`）中，`_TickTiles(deltaTime)`（`0x8DBDC0`）负责逐条递减并在到期时回扣对应 `value`、再次标脏该格。
- **严格边沿跃迁检测（`_EmitStatusIfNeed`，`0x8DB910`）**：
  - 紧接 `_TickTiles` 之后执行，遍历 `m_changedPositions` 中的每个脏格 `code`，读取 `oldVal = m_tileStatusOld[code]`（无键视作 `0`）与 `newVal = m_tileStatus[code]`。
  - 遍历规则列表 `_markSettings`（`0x30`，元素含 `value`、`compareType`、`statusKey`），通过 `cmp = MathUtil.GetCompareFuncFP(setting.compareType)` 执行严格边沿判定：
    ```csharp
    if (!cmp((FP)oldVal, (FP)setting.value) && cmp((FP)newVal, (FP)setting.value))
    {
        Tile tile = Map.instance.GetTile(GridPosition.Decode(code));
        system.OnEnvChanged(tile, setting.statusKey);
    }
    ```
  - 只有当比较条件**由 `false` 跃迁为 `true`** 时才向 `GlobalEnvSystem` 广播对应的 `statusKey`；若 `oldVal` 已满足条件则不重复触发，若由 `true` 跌落为 `false` 亦不会自动撤回，必须依赖额外配置的反向 `TileMarkSetting`（例如 `LT` / `EQ` 规则）触发反向状态键。
  - 单个脏格的全部规则检查完毕后，函数将快照更新为 `m_tileStatusOld[code] = newVal`。`_EmitStatusIfNeed` 内部不清空 `m_changedPositions`，脏集合清理由外层 `OnTick` 统一收尾。
- **读写桥接与体系边界**：技能/Buff 可经动作节点 `Nodes.ChangeEnvSystemWithTiles`（`0x1281DF0`）或 `Nodes.TriggerEnvSystem`（`0x12801C0`）向 `GlobalEnvSystem` 写入环境状态，下游 `EnvTileInfoMaker`（`0x789D00`）与 `EnvTileGraphicMaker`（`0x789AD0`）等执行器消费广播出的 `statusKey`。与之相对，`ProjectileTileMarkBehaviour`（`0x95C2B0`）直接修改 `Tile.tileInfo` 位掩码（`TileInfoMask`），不经过 `TileMarkManager`；活动专属的 `Act49SidePrintingManager` 与 `DsdevrMarkTileAuraAbility` 亦属独立体系。

---

## 4. 数据布局、枚举与常量

### 4.1 `BattleController`、`GlobalBuff`、`TargetOptions` 与 `GlobalEnvSystem` 偏移

| 类 / 结构体 | 偏移 | 类型 | 字段名 | 语义说明 |
|---|---:|---|---|---|
| `BattleController` | `0x68` | `List<GlobalBuff>` | `m_globalBuffs` | 当前关卡激活的 `GlobalBuff` 实例列表 |
| `BattleController` | `0x70` | `GlobalEnvSystemController` | `m_globalEnvSystemController` | 全局环境系统总控器 |
| `BattleController` | `0x100` | `RuneManager` | `m_runeManager` | 关卡符文管理器 |
| `BattleController` | `0x178` | `IGameMode` | `m_gameMode` | 模式钩子 |
| `BattleController` | `0x238` | `BattleGlobalBlackboard` | `m_globalBlackboard` | 7 通道全局黑板（`CHARACTER/ENEMY/LEVEL/ROGUELIKE/AUTOCHESS/COOPERATE/SANDBOXV3`） |
| `LevelData.GlobalBuffData` | `0x10` / `0x18` / `0x20` | `string` / `Blackboard` / `string` | `prefabKey` / `blackboard` / `overrideCameraEffect` | 预制体键、参数黑板、覆写镜头特效 |
| `LevelData.GlobalBuffData` | `0x28` / `0x2C` / `0x30` | `bool` / `ProfessionCategory` / `byte` | `passProfessionMaskFlag` / `professionMask` / `playerSideMask` | 职业与玩家阵营掩码过滤 |
| `LevelData.GlobalBuffData` | `0x31` / `0x38` / `0x40` | `bool` / `ExtraRuntimeData` / `IGlobalBuffSource` | `useExtraData` / `extraRuntimeData` / `source` | 扩展运行时验证器与宿主回调 |
| `GlobalBuff` | `0x18` / `0x20` / `0x90` / `0xA0` | `string` / `TargetOptions` / `BuffData[]` / `DeckBuff[]` | `_key` / `_options` / `_buffs` / `_deckBuffs` | 键、目标选项、挂载 Buff 与手牌 Buff |
| `GlobalBuff` | `0x98` / `0xA8` / `0xB0` | `string` / `SideTypeIndex` / `Delegate` | `_overrideCameraEffect` / `_sourceType` / `m_extraValidator` | 镜头特效、来源阵营与额外验证委托 |
| `GlobalBuff` | `0xC8` / `0xD0` | `int` / `Dictionary<string, int>` | `m_buffAddLimitedTimes` / `m_cachedAddedUnits` | 跨再部署次数上限与按 `unit.id` 计数表 |
| `GlobalBuff` | `0xD8` / `0xDC` / `0xE0` | `bool` / `SideTypeIndex` / `TargetOptions` | `m_checkExtraProfession` / `m_sourceType` / `m_options` | 额外职业检查与运行时目标选项 |
| `GlobalBuff` | `0x150` / `0x158` / `0x160` / `0x168` | 引用 / `uint` | `m_source` / `m_targetMap` / `blackboard` / `instanceUid` | 宿主、目标实例字典、黑板与 UID |
| `TargetOptions` | `0x00` / `0x04` / `0x08` / `0x0C` | 枚举 / `bool` | `targetSide` / `targetMotion` / `targetCategory` / `enableAdvancedOptions` | 阵营、运动模式、目标类别与高级选项 |
| `TargetOptions` | `0x0D`–`0x11` | `bool` | `ignoreTargetFree` / `ignoreAllyTargetFree` / `ignoreHealFree` / `ignoreMotionMode` / `ignoreTargetSide` | 忽略限制标志 |
| `TargetOptions` | `0x14`–`0x18` / `0x20` | `ulong` / `string[]` | `excludeAbnormalFlag` / `containAbnormalFlag` / `excludedBuffKeys` | 异常状态与排除 Buff 键过滤 |
| `TargetOptions` | `0x28` / `0x2C` / `0x30` / `0x34` | 掩码 / `bool` | `purposeMask` / `professionMask` / `checkUnitType` / `unitTypeMask` | 用途、职业（`NONE` 等同 `ALL`）与单位类型掩码 |
| `TargetOptions` | `0x58` / `0x68` | 快照 / 掩码 | `m_sourceSnapshot` / `m_sourcePlayerSideMask` | 来源快照与来源玩家阵营掩码 |
| `GlobalEnvSystem` | `0x18` / `0x20` / `0x28` / `0x30` | 数组 / 字典 / 处理器 | `m_envExecutors` / `m_envManagers` / `m_envManagerMap` / `m_autoReleaseHandler` | 执行器、管理器与自动释放处理器 |
| `GlobalEnvSystem` | `0x40` / `0x48` / `0x50` / `0x58` / `0x60` | 黑板 / 配置 | `m_blackboard` / `m_id` / `_sideType` / `_blackboard` / `_lifeTimeSetting` | 黑板、系统 ID、阵营与生命周期配置 |

### 4.2 `Rune` 体系枚举、常量与 `RuneData` 布局

- **`Rune.RuneTarget` 位掩码（`L515496`）**：`NONE = 0`、`LEVEL_OPTIONS = 1`、`CHARACTER = 2`、`ENEMY = 4`、`LEVEL_DATA = 8`、`MAP = 16`、`CARD = 32`、`BATTLE_PLAYER_DATA = 64`、`RUNE_DATA_PRE = 128`、`DECK_DATA = 256`。
- **`Rune.Priorities`（`L515513`）**：`LOW = 100`、`DEFAULT = 500`、`HIGH = 1000`。
- **`RuneManager.PreloadRuneKey` 常量（`L515832`）**：
  - `ENV_SYSTEM_NEW = "env_system_new"`
  - `GLOBAL_BUFF_NEW = "env_gbuff_new"`
  - `ENV_LEVEL_SCRIPT_NEW = "env_level_script_new"`
  - `GLOBAL_BUFF_NEW_WITH_VERTIFY = "env_gbuff_new_with_verify"`
  - `GLOBAL_BUFF_ADD_WITH_HIGHER_PRIORITY = "env_gbuff_add_with_higher_priority"`
  - `RUNE_INSERT_TOKEN_CARD = "insert_token_card"`
  - `RUNE_CHAR_DYNAMIC_ABILITY_NEW = "char_dynamic_ability_new"`
- **`RuneData`（`L188400`）**：`key`（`0x10`）、`selector`（`0x18`）、`blackboard`（`0x20`）、`m_inited`（`0x28`）。
- **`RuneData.Selector`（`L188361`）**：`professionMask`（`0x10`）、`buildableMask`（`0x14`）、`playerSideMask`（`0x18`）、`mapLayerMask`（`0x19`）、`sideType`（`0x1C`）、`charIdFilter`/`Exclude`（`0x20`/`0x28`）、`enemyIdFilter`/`Exclude`（`0x30`/`0x38`）、`enemyLevelTypeFilter`（`0x40`）、`enemyActionHiddenGroupFilter`（`0x48`）、`skillIdFilter`（`0x50`）、`tileKeyFilter`（`0x58`）、`groupTagFilter`（`0x60`）、`filterTagFilter`/`Exclude`（`0x68`/`0x70`）、`subProfessionExcludeFilter`（`0x78`）、`mapTagFilter`（`0x80`）、`heightTypeMask`（`0x88`）。

### 4.3 跨模块边界与运行时依赖

- 逻辑帧循环帧尾全局效果更新阶段调度框架见 [帧循环与攻击节拍](../engine/frame-loop.md)；基础属性面板与乘区结算见 [属性系统](../combat/attributes.md)；`GlobalBuff` 派发后的 Buff / ActionNode 执行见 [Buff 系统](../status/buff-system.md)；关键类保留 xLua `__Hotfix*` 委托槽位以支持热更新逻辑覆写。

---

## 5. 参考源码索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1–§1.2 | `BattleController::LoadGameWithRune` (`0x65D610`)<br>`BattleController::_LoadGameInternal` (`0x6702F0`)<br>`BattleController::_InitRunes` (`0x66FF10`)<br>`RuneData::CreateFromLegacy` (`0x2573FB0`)<br>`RuneData::_PopulateAdditionalFiltersFromBlackboard` (`0x2574190`)<br>`RuneData::_PopulateAdditionalMasksFromBlackboard` (`0x2574570`)<br>`IGameMode::PreprocessRuneInput` (`0xCE8760`)<br>`IGameMode::PreprocessRuneData` (`0xCE8700`)<br>`SandboxBattleManager::LMultiEnemyKeyReplace` (`0xF50360`) | 符文加载、`RuneData` 黑板掩码合并与模式预处理入口 |
| §1.2–§1.4 | `RuneManager::_RegisterRuneClasses` (`0xDACE90`)<br>`RuneManager::PreprocessRuneData` (`0xDAC0C0`)<br>`RuneManager::PreprocessLevelOptions` (`0xDABEB0`)<br>`RuneManager::PreprocessLevelData` (`0xDABC80`)<br>`RuneManager::PreprocessCharacter` (`0xDAB6D0`)<br>`RuneManager::PreprocessEnemy` (`0xDABAC0`)<br>`RuneManager::PreprocessTile` (`0xDAC580`)<br>`RuneManager::PreprocessDeckData` (`0xDAB8E0`)<br>`RuneManager::PreprocessCardBuff` (`0xDAB510`) | 83 个符文类注册与战前/单位创建期各阶段预处理 |
| §1.2–§1.4 | `Rune::CompareTo` (`0xDB0120`)<br>`Rune::ApplyAdditiveMulAttribute` (`0xDAE510`)<br>`Rune::Verify`（干员 `0xDB1D70` / 敌人 `0xDB2220`）<br>`ROtherRuneBlackboardAssign::get_priorityQueue` (`0xDBB980`)<br>`ROtherRuneBlackboardAdd::get_priorityQueue` (`0xDBB4C0`)<br>`RExcludeOtherRune::Preprocess` (`0xDBAD70`)<br>`LGlobalBuffMul::get_priorityQueue` (`0xDA51C0`)<br>`LGlobalBuffAddWithHigherPriority::get_priorityQueue` (`0xDA4C40`) | 优先级排序、组内相加组间连乘（乘后 Clamp）与目标过滤链 |
| §1.4 | `CAttributesMul::get_priorityQueue` (`0xD9EB40`)<br>`CCostMul::get_priorityQueue` (`0xD9F380`)<br>`CRespawnTimeMul::get_priorityQueue` (`0xDA0130`)<br>`CSkillCdMul::get_priorityQueue` (`0xDA0920`)<br>`EAttribuesMul::get_priorityQueue` (`0xDA1910`)<br>`EAttackRangeMul::get_priorityQueue` (`0xDA16B0`)<br>`ETalentBlackboardMul::get_priorityQueue` (`0xDA3010`)<br>`ETalentBlackboardMax::get_priorityQueue` (`0xDA2EB0`)<br>`ELifeReduceAdd::get_priorityQueue` (`0xDA1D90`)<br>`ESkillSpMaxInitAdd::get_priorityQueue` (`0xDA29C0`)<br>`ESkillRangeMul::get_priorityQueue` (`0xDA25B0`)<br>`ESkillCdMul::get_priorityQueue` (`0xDA2130`)<br>`ESkillSpCostAdd::get_priorityQueue` (`0xDA2780`)<br>`ESkillInitCdMul::get_priorityQueue` (`0xDA2310`)<br>`ESkillBlackboardMul::get_priorityQueue` (`0xDB8240`)<br>`MTileBlackboardMul::get_priorityQueue` (`0xDBAD10`) | 重写 `priorityQueue` 的乘区/极值类符文处理器 |
| §2.1–§2.3 | `BattleController::_CreateAndInitGlobalBuffs` (`0x66CBC0`)<br>`BattleController::CreateAndInitGlobalBuff` (`0x652AE0`)<br>`BattleController::TryGetDeckBuffFromGlobalBuff` (`0x66B2B0`)<br>`BattleFactory::CreateGlobalBuff` (`0x967E30`)<br>`ResourceRouter::GetGlobalBuff` (`0x9899C0`)<br>`IGameMode::EnableGlobalBuffExtraData` (`0xCE62F0`)<br>`GlobalBuff::ModifyBlackboard` (`0x78BAC0`)<br>`GlobalBuff::OnInit` (`0x78BC20`)<br>`GlobalBuff::_FetchDataFromPrefab` (`0x78D110`)<br>`GlobalBuff::_OverrideByExtraData` (`0x78D1D0`)<br>`GlobalBuff::TryAddBuff` (`0x78C530`)<br>`GlobalBuff::TryRemoveBuff` (`0x78CC90`)<br>`GlobalBuff::OnRemoved` (`0x78C1E0`)<br>`GlobalBuff::IsTargetSide` (`0x78B9B0`)<br>`GlobalBuff::_VerifyTarget` (`0x78D4E0`)<br>`GlobalBuff::TryGetDeckBuff` (`0x78CAB0`)<br>`GlobalBuff::OnTick` (`0x78B4C0`)<br>`GlobalBuff.GlobalBuffExtraValidatorDelegate::Invoke` (`0x78B110`)<br>`GlobalBuffWithInterval::_AddExtraBuff` (`0x78B520`)<br>`DynamicGlobalBuff::OnTick` (`0x76FD70`)<br>`TargetOptions::VerifyTarget` (`0xA97AF0`)<br>`TargetOptions::VerifyTargetWithPlayerSide` (`0xA979F0`) | `GlobalBuff` 预制体创建、黑板合并、`unit.id` 跨再部署次数限额、移除清理（含 `OnRemoved` 外层 `_buffs.Length` 冗余循环缺陷与 `OnGlobalBuffRemoved` 回调）、周期派发与手牌 Buff 提取 |
| §2.2 | `Character::get_maxEs` (`0xACC610`)<br>`Nodes.SetCharacterMaxEs::Execute` (`0x11657E0`)<br>`PropLikeEnemy::DoApplyModifier` (`0xB29570`)<br>`BattleController::ModifyLifePoint` (`0x660720`) | 屏障上限、次数盾真伤穿透与全局扣血拦截 |
| §3.1–§3.3 | `BattleController::_CreateAndInitGlobalEnvSystem` (`0x66CEC0`)<br>`BattleFactory::CreateGlobalEnvSystem` (`0x968020`)<br>`GlobalEnvSystemController::InitIfNot` (`0x7B3490`)<br>`GlobalEnvSystemController::CreateAndInitGlobalEnvSystem` (`0x7B2EA0`)<br>`GlobalEnvSystemController::PostInit` (`0x7B3820`)<br>`GlobalEnvSystemController::_RuntimeCreateAndInitGlobalEnvSystem` (`0x7B4400`)<br>`GlobalEnvSystemController::_FetchMetaDataFromGameMode` (`0x7B2BA0`)<br>`GlobalEnvSystemController::Tick` (`0x7B3D40`)<br>`GlobalEnvSystem::OnInit` (`0x78F320`)<br>`GlobalEnvSystem::OnPostInit` (`0x78F7A0`)<br>`GlobalEnvSystem::OnTick` (`0x78FA50`)<br>`GlobalEnvSystem::CanAutoDispose` (`0x78D960`)<br>`GlobalEnvSystem::OnEnvChanged(Entity, string, Entity)` (`0x78EA10`)<br>`AbnormalImmuneShareManager::OnTrigger` (`0x79A2A0`) | 环境系统创建、执行器先于管理器初始化、动态加载与自动释放销毁；实体通道非存活 `isDummy` 先 `OnEnvChangedOnDummy` 后对 `allowNotAliveTarget` 二次派发；单一 Boss 监听源锁死与单向广播异常免疫 |
| §3.4 | `PeriodicTriggerManager::Init` (`0x8C2DC0`)<br>`PeriodicTriggerManager::OnTick` (`0x8C3020`)<br>`PeriodicTriggerManager::OnTrigger` (`0x8C32F0`)<br>`PeriodicTriggerManager::EmitEvent` (`0x8C2C50`)<br>`EnvTileSelectorManager::UpdateCandidates` (`0x883190`)<br>`EnvTileSelectorManager::FilterTargets` (`0x8830C0`)<br>`EnvTileSelectorManager::_OnUnitBorn` (`0x8834D0`)<br>`RandomTileSelectorManager::Init` (`0x8CFAD0`)<br>`RandomTileSelectorManager::FilterTargets` (`0x8CF8D0`)<br>`EnvSelectorManager::OnTick` (`0x8824D0`)<br>`EnvSelectorManager::SelectTargets` (`0x882720`)<br>`EnvSelectorManager::OnPostFilter` (`0x882420`)<br>`TileMarkManager::MarkTileWithTime` (`0x8DB460`)<br>`TileMarkManager::OnTick` (`0x8DB840`)<br>`TileMarkManager::_TickTiles` (`0x8DBDC0`)<br>`TileMarkManager::_EmitStatusIfNeed` (`0x8DB910`) | 5 个通用环境管理器：周期重整与延迟广播、空置可部署四重筛格、加权随机单抽与非负权重钳制、周期搜敌全量同步、地块计数独立过期与严格边沿跃迁广播 |
