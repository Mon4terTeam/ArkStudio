# 索敌、可选性与目标选择

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [攻击范围与盲区视野](./range-and-vision.md) · [弹道系统](./projectiles.md) · [阻挡机制与重平衡](../map/blocking.md) · [异常状态与抵抗免疫](../status/abnormal-states.md) · [实体体系与单位状态机](../unit/entity-and-states.md)

本文说明《明日方舟》核心战斗中从候选实体可选性校验、隐匿/迷彩/不可选中区分与 `TargetValidator` 全量校验，到默认仇恨、嘲讽优先、`FilterUtil` 双主键排序与全部 `83` 种过滤权重，再到高阶、阻挡、并发组合、链式与地块选择器（`104` 类）的完整索敌体系。

![索敌管线、双主键排序与目标选择器体系](../diagrams/targeting-selectors.svg)

---

## 1. 索敌管线总览

在 `30 FPS` 逻辑帧推进（`ObjectManager.OnFixedUpdate` / `OnLateFixedUpdate`）中，技能、普攻与光环在预检、前摇或触发点调用 `TargetSelector.FindTargets_DISPOSE`（或 `FindTiles`），依次经过以下阶段输出有序目标列表（受常量 `Consts.MAX_SELECTED_TARGET = 128` 与 `Consts.MAX_SELECTED_TILE = 256` 容量规约）：

1. **空间候选收集**：由 `Range` 子类或 `BlockedSelector` 收集初始实体或地块集合（详见 [攻击范围与盲区视野](./range-and-vision.md)）。
2. **可选性过滤**：经 `TargetSelector.ValidateTarget`、`TargetOptions.VerifyTarget` / `_VerifyAdvanced` 与独立 `TargetValidator` 进行短路校验，剔除不可选中、阵营不符、视野外或异常掩码不匹配的单位。
3. **权重排序与截断**：由 `FilterUtil` 与子类 `OnPostFilter` 按嘲讽、仇恨、距离、血量比例或部署时间等权重排序，按 `maxTargetNum` 截断并交由能力/弹道管线消费。

索敌侧核心家族与枚举规模如下：

| 家族 / 枚举 | 根类型 / 命名空间 | 精确数量 | 结构组成 |
|---|---|---:|---|
| 目标选择器树 | `Torappu.Battle.TargetSelector` | **104** | 基类（1）+ 非 `RangeSelector` 分支（11）+ `RangeSelector` 分支（92，含 `AdvancedSelector` 64 与 `TileSelector` 11） |
| 目标校验器树 | `Torappu.Battle.TargetValidator` | **43** | 基类 `TargetValidator`（1）+ 专项条件子类（42）；另有独立弹道校验器 `ProjectileValidator` |
| 排序过滤枚举 | `FilterUtil.FilterType` / `TileSelector` | **83** / **48+6** | `FilterUtil.FilterType (0~82)`；`TileSelector.FilterType (0~47)` 与 `TileSortType (0~5)` |

> 常见概念区分：**终点最近**对应按路径剩余距离排序的 `FilterUtil.FilterType.DIST_TO_EXIT_ASC (1)`；**坐标最近**对应按当前坐标欧氏距离排序的 `NearestRangeSelector`。

---

## 2. 可选性判定规则

### 2.1 `TargetSelector.ValidateTarget` 三步短路检查

静态入口 `TargetSelector.ValidateTarget(Entity target, Entity owner, bool canSelectCamouflageTarget, ActionPurposeMask purposeMask, bool ignoreMapLayer, bool ignoreHitRange)` 按以下严格顺序执行短路校验：

1. **地图分层（`MapLayer`）**：若 `!ignoreMapLayer`，要求 `owner.mapLayer == target.mapLayer`。
2. **视角/命中范围（`HitRange`）**：若 `!ignoreHitRange`，构造 `Entity.HitRangeOption(owner.gridPos, owner, purposeMask)` 并调用 `target.CheckCanBeHit(option)`，委托给 `Entity.HitRangeManager` 校验所有注册的 `IHitRangeProvider`（如视野迷雾、地形遮挡或固定范围限制）。
3. **迷彩（`CAMOUFLAGE (17)`）阵营分歧**：若 `!canSelectCamouflageTarget && target.isCamouflage`，检查目标是否处于发起者的敌对阵营：
   ```csharp
   if ((ConvertSideType(owner.side, SideType.ENEMY) & target.side) == target.side)
       return false;
   ```
   敌方单位无法选中处于迷彩中的敌对目标，但友方治疗与增益仍可选中迷彩友军。部分溅射或全类型能力会通过 `AbstractAnimatedAbility.get_canSelectCamouflageTarget` 放行迷彩校验。

### 2.2 不可选中、隐藏、隐匿、迷彩与反隐

客户端将**不可选中（`isTargetFree`）**、**隐藏（`isHidden`）**、**隐匿（`INVISIBLE`）**与**迷彩（`CAMOUFLAGE`）**拆分为独立判定通道：

- **`Entity.get_isTargetFree` → `Entity.isTargetFreeWithImmuneFlag`**：
  ```csharp
  isTargetFree = !m_isLocated || isDisappeared
              || HasFlag(TARGET_FREE /* 2 */)
              || HasFlag(INVINCIBLE /* 5 */)
              || HasFlag(INVISIBLE /* 9 */)
              || HasFlag(TOWER_TARGET_FREE /* 32 */);
  ```
- **组合异常态联动**：`AbnormalCombo` 中的 `SLEEPING (0)`（沉睡）、`SHELTERING (1)`（庇护/避难）与 `ISOLATE (2)`（放逐）展开均包含 `INVINCIBLE (5)`，故处于这些状态时自动满足 `isTargetFree == true`；`NIGHTMARE (3)`（噩梦）仅展开 `STUNNED_NO_AMPLIFY_DAMAGE (19)`、不含 `INVINCIBLE (5)`，因此噩梦中的单位仍可被选中与攻击（异常组合展开详见 [异常状态与抵抗免疫](../status/abnormal-states.md)）。
- **`Entity.get_isHidden` 与 `Unit.get_isHidden`**：
  - `Entity.get_isHidden` 返回 `GetAbnormalFlag(HIDDEN /* 4 */) || GetAbnormalFlag(INVINCIBLE /* 5 */)`；
  - `Unit.get_isHidden` 先调用阻挡/显形检查虚函数（被阻挡或显形时直接返回 `false`），否则回退 `Entity.get_isHidden`。

| 状态 / 标志 | 归属判定通道 | 对敌 / 友索敌影响 | 解除 / 穿透条件 |
|---|---|---|---|
| `INVISIBLE (9)`（隐匿） | 进入 `Entity.isTargetFree` | 敌方：不可成为普通索敌与溅射选定目标；友方：默认不可被友方非无视技能选中（受 `ignoreTargetFree` 影响） | 拥有反隐（`CheckAbnormalImmune(9)`）、被阻挡显形或选择器开启无视 |
| `CAMOUFLAGE (17)`（迷彩） | 仅在 `TargetSelector.ValidateTarget` 拦截 | 敌方：不可被敌方常规索敌选中，不阻挡溅射命中；友方：**友方治疗与增益可正常选中** | 反隐或 `canSelectCamouflageTarget == true` |
| `HIDDEN (4)`（隐藏） | 进入 `Entity.get_isHidden` | 敌方与友方均不直接进入 `isTargetFree` | 被阻挡或显形时 `Unit.get_isHidden` 返回 `false` |
| `TARGET_FREE (2)` / `TOWER_TARGET_FREE (32)` | 进入 `Entity.isTargetFree` | 敌方与友方均不可选中（除非开启对应 `ignoreTargetFree`） | 仅由对应忽视选项放行 |
| `INVINCIBLE (5)`（无敌） | 同时进入 `isTargetFree` 与 `isHidden` | 敌方与友方均不可选中 | 仅 `ignoreTargetFree` 可放行选定，`BlockedBaseSelector` 默认仍拦截无敌 |

- **被阻挡强制无视可选性（`BlockedBaseSelector.ValidateTargetFree`）**：当关闭 `checkTargetFree`（即忽略 `TargetFree` 校验）时，仅拦截 `target.isInvincible`，完全无视隐匿、迷彩与其他不可选中标记。
- **空中/地面行动模式掩码与动态裁决（`Entity.isStillMotionTargetFreeWithImmuneFlag`）**：对于同时存在 `GROUND_BOUND (45)`（缚地）与 `LEVITATE (25)`（浮空）的单位，引擎并非比较最后施加时间，而是通过 `Entity._UpdateAbnormalPresentSeq`（由 `Entity._OnAbnormalFlagDirty` 触发）维护 **`0 → 1` 上升沿单调序号锁**——实体持有单调自增序号 `m_nextAbnormalPresentSeq (+0x98)` 及两槽序号 `m_groundBoundPresentSeq (+0xA0)`、`m_levitatePresentSeq (+0xA8)`（其余 44 项 `AbnormalFlag` 不参与序号记录）：
  - 当对应状态由 `false` 首次变为 `true`（即当前槽位序号 `== 0`）时，才分配 `++m_nextAbnormalPresentSeq`；当该状态彻底归零（`false`）时才将对应槽位序号清 `0`；
  - 两者并存时**序号更大（更晚从 `0` 激活为 `1`）的一方胜出**，再与发起者的 `targetMotion` 掩码比对。若已有状态在未彻底断开前被续期或叠挂（如已有缚地 `seq = 1` → 浮空 `seq = 2` 胜出 → 续挂缚地），因原槽位序号非 `0` 而**不会刷新序号**，无法反压后激活的对手状态（详见 [异常状态与抵抗免疫](../status/abnormal-states.md)）。

### 2.3 `TargetOptions` 与 `_VerifyAdvanced` 过滤顺序

`TargetOptions`（大小 `0x70` 字节）通过基础三元组（`targetSide`、`targetMotion`、`targetCategory`）与高级选项 `_VerifyAdvanced(Entity target, bool checkMapLayer)` 按以下严格顺序短路过滤：

1. **地图层校验**：若 `checkMapLayer` 为真，校验 `target.mapLayer == m_mapLayer`。
2. **Buff 黑名单**：遍历 `excludedBuffKeys`，若目标持有任意列表内 Buff（`ContainsBuff`）则剔除。
3. **单位类型过滤**：若 `checkUnitType`，调用 `CheckEntityUnitType` 校验 `unitTypeMask`。
4. **不可选中过滤**：
   - 敌对侧：未开启 `ignoreTargetFree` 时检查 `target.isTargetFree`；若开启 `ignoreTargetFree && onlyIgnoreSomeOfTargetFreeCase` 则改为检查 `IsStillTargetFreeWithImmuneFlag(abnormalFlag, abnormalCombo)`（如仅放行沉睡导致的不可选中）；随后检查 `isMotionTargetFree`。
   - 友方侧：未开启 `ignoreAllyTargetFree` 时检查 `target.isAllyTargetFree`。
5. **异常黑白名单**：分别校验 `excludeSomeAbnormalFlags`（排除含 `excludeAbnormalFlag` 目标）与 `containSomeAbnormalFlags`（仅限含 `containAbnormalFlag` 目标）。
6. **治疗过滤**：当 `(purposeMask & ActionPurposeMask.HEAL(2)) != 0 && !ignoreHealFree` 时检查 `target.isHealFree`。
7. **职业掩码**：调用 `CheckProfessionMask`；`ProfessionCategory.NONE (0)` 等价于 `ALL`，对非 `Character` 友方实体仅当 `professionMask == 0` 时放行。

`TargetOptions` 与各选择器复用的底层 `BattleUtil` 静态校验入口存在以下边界行为：

- **`BattleUtil.VerifyTarget`（`0xB70DE0`）与 `VerifyTargetWithPlayerSide`（`0xB70CE0`）**：`VerifyTarget(Entity target, MotionMask motionMask, EntityCategory category, PlayerSideMask playerSideMask)` 的原生 C# 路径不读取第 4 参数 `playerSideMask`，仅校验 `changeableMotionMode` 与 `category`；按多阵营玩家掩码过滤目标须经同签名的 `VerifyTargetWithPlayerSide`（先校验 `PlayerSideCategories.CheckBelongToMask(target.playerSide, playerSideMask)`，再校验行动模式与实体分类）。
- **`BattleUtil.CheckEntityUnitType`（`0xB6D9B0`）**：对 `UnitTypeMask`（`NONE = 0, CHARACTER = 1, ENEMY = 2, TOKEN = 4, ALL = 7`）按位检验 `(mask & 1) -> entity as Character != null`、`(mask & 2) -> entity as Enemy != null`、`(mask & 4) -> entity as Token != null` 以及 `mask == 7`，再对四项布尔结果取按位或。因 `Token`（及 `Trap`）继承自 `Character`，`CHARACTER (1)` 同时放行召唤物与装置（区别于 `BattleUtil.IsCharacter` 会以职业掩码 `0x27F` 排除 `TOKEN`/`TRAP`）；因 `mask == 7` 直接并入返回值，`ALL (7)` 对 `null` 或已销毁对象恒返回 `true`。
- **`BattleUtil.ConvertSideType`（`0xB6E8D0`）**：`originSide == SideType.NONE (0)` 时原样返回 `convertSide`；当 `originSide != NONE` 时，`ALLY (1)`、`ENEMY (2)`、`BOTH_ALLY_AND_ENEMY (3)` 分别映射为同阵营、敌对阵营及二者并集，其余分支（含 `NEUTRAL (4)`、`NONE (0)`、`ALL (7)`）均落入 `default` 展开为全阵营掩码 `SideTypes.ALL_SIDE_MASK`（`ALL = 7`）。
- **`BattleUtil.CheckTokenWithSameHostRelationship`（`0xB6E0E0`）**：仅校验两 `Character` 非空后直接返回 `lhs.tokenOrHostUid == rhs.tokenOrHostUid`，未校验 `tokenOrHostUid != 0`；两名均无宿主/召唤物关系（`tokenOrHostUid == 0`）的常规干员或独立装置传入时返回 `true`。

### 2.4 `HitRangeManager` 与 `TargetValidator` 全量 43 类目录

- **`Entity.HitRangeManager`**：每个实体挂载独立的 `m_hitRangeManager`（`0x190`），通过 `Register` / `Unregister` 管理 `m_providers`（`Dictionary<string, IHitRangeProvider>`）与 `m_tileHitRangeProviders`（`Dictionary<string, ITileHitRangeProvider>`），并提供 `IsInHitRange`、`IsTargetIn` 与 `IsInTileHitRange` 供 `ValidateTarget` 查询视野与命中遮挡（盲区 3 射线算法详见 [攻击范围与盲区视野](./range-and-vision.md)）。
- **`TargetValidator` 独立校验器（全量 43 类）**：用于光环、连锁与二次过滤。基类 `TargetValidator`（`Validate`：`0xADC890`）持有 `TargetOptions`（`0x70` 字节）、`m_owner` 与 `m_ignoreTargetSide`。其余 `42` 个条件子类按过滤维度归类如下（另设独立弹道校验器 `ProjectileValidator`，`VerifyTarget`：`0xAD7FD0`）：

| 过滤维度 | 子类清单（含 `Validate` RVA） | 判定要点 |
|---|---|---|
| 实体类型与组合逻辑（8） | `AdvancedCharacterValidator`（`0xAB1B80`）、`AdvancedEnemyValidator`（`0xAB26E0`）、`ArkDexAdvancedEnemyValidator`（`0xAB2A20`）、`GroupValidator`（`0xAD20E0`）、`MultiTargetValidator`（`0xAD63D0`）、`SelfValidator`（`0xADB300`）、`SelfConditionalValidator`（`0xADB190`）、`TokenOrHostTargetValidator`（`0xADD410`） | 干员高台/稀有度/技能态、敌人等级/移动/同队、逻辑与或组合、自身与召唤物/宿主关系 |
| 属性、生命、重量与费用（6） | `AttributeTargetValidator`（`0xAB4380`）、`FilterHpTargetValidator`（`0xACF520`）、`TargetHpRatioCompareToValValidator`（`0xADBF90`）、`EnemyMassLevelTargetValidator`（`0xACE8E0`）、`OriginCostTargetValidator`（`0xAD6F30`）、`CharacterSharedBlackboardValueValidator`（`0xAB7870`） | 属性条件数组、HP 绝对值/比例、敌方重量等级、初始部署费用、角色共享黑板键值 |
| Buff、异常、元素损伤与状态（7） | `FilterBuffTargetValidator`（`0xACF090`）、`FilterAbnormalComboTargetValidator`（`0xACEDF0`）、`FilterIsInEpBreakRecoveryValidator`（`0xACF870`）、`FilterSkillDurationTypeTargetValidator`（`0xACFC60`）、`FilterTargetUnitModeValidator`（`0xAD0410`）、`FeverValidator`（`0xACEB90`）、`DeckOverriderValidator`（`0xACE690`） | Buff 黑白名单（含来源与宿主转发）、组合异常态/免疫、元素损伤爆发恢复期、技能持续类型、单位模式、Fever 与卡组覆写 |
| 阻挡、范围、地块与方位（10） | `IsCharacterBlockingValidator`（`0xAD3F00`）、`IsEnemyBlockerValidator`（`0xAD4110`）、`BlockedByTargetWithBuffValidator`（`0xAB64F0`）、`TargetBlockModeValidator`（`0xADBC90`）、`InAttackRangeTargetValidator`（`0xAD37C0`）、`InTokenAttackRangeValidator`（`0xAD3A30`）、`OblvnsAttackRangeValidator`（`0xAD6A00`）、`GridPosInFrontTargetValidator`（`0xAD1240`）、`FilterRootTileTargetValidator`（`0xACF9D0`）、`TargetRootTileValidator`（`0xADC190`） | 阻挡/被阻挡关系、阻挡者 Buff、阻挡行动模式、处于发起者或召唤物攻击范围、前方同向格、所在地块高度与属性 |
| ID、Tag、出生格、冷却与生息演算（11） | `SingleIdTargetValidator`（`0xADB530`）、`MultiIdTargetValidator`（`0xAD5F50`）、`SameIdTargetValidator`（`0xAD84F0`）、`FilterTagTargetValidator`（`0xACFEB0`）、`FilterGroupTagTargetValidator`（`0xACF310`）、`CheckAroundValidator`（`0xACDF30`）、`FilterTargetIsBornInStartTileValidator`（`0xAD00C0`）、`WithCooldownTargetValidator`（`0xADDE80`）、`SandboxV3RecipeValidator`（`0xAD8B40`）、`SameRanchValidator`（`0xAD8FE0`）、`TrapTypeValidator`（`0xAD94C0`） | 单位 ID 黑白名单/同 ID、单位/组 Tag 及周围单位组合、是否从起始格出生、按目标独立记录冷却（`m_targetCooldownDict`）、生息演算 V3 配方/牧场/陷阱类型 |

---

## 3. 默认仇恨与 `FilterUtil` 排序引擎

### 3.1 嘲讽等级与动态仇恨偏移

- **基础嘲讽等级**：`Entity.get_tauntLevel()` 读取 `Attributes` 中的 `AttributeType.TAUNT_LEVEL (20)`，其在 `AttributesData` 上的静态钳制边界为 `[-2, 2]`。
- **动态仇恨偏移接口**：`Entity.IHatredOffsetProvider` 定义 `TryGetHatredOffset(out FP offset)`，`Entity.TryGetHatredOffset` 汇总所有注册偏移量（例如特定活动管理器的动态仇恨修正）。

### 3.2 默认索敌仇恨：路径距离、嘲讽与部署顺序

不同阵营实体的 `get_hatred()` 承担默认索敌优先级的合成逻辑：

1. **敌方单位默认仇恨（`Enemy.get_hatred`）**：由 `Clamp(distToExitTerm) + tauntLevelTerm + hatredOffset` 合成。其中 `distToExit` 由寻路游标实时提供（参见 [地图地块、寻路与多层地图](../map/map-and-pathfinding.md)），距离路径终点越近、`tauntLevel` 越高、正向仇恨偏移越大，最终 `hatred` 越高。
2. **我方单位默认仇恨（`Character.get_hatred` / `Character.UpdateHatred`）与部署顺序**：我方单位默认仇恨由 `Character.UpdateHatred` 按以下精确公式合成：
   ```csharp
   FP baseHatred = TSMath.Clamp(
       (FP)BattleController.s_buildCountInOneFrame + m_createdTime * HATRED_VALUE_PER_FRAME_GAP,
       FP.Zero,
       TAUNT_LEVEL_HATRED_GAP);
   m_hatred = baseHatred + (FP)tauntLevel * TAUNT_LEVEL_HATRED_GAP;
   ```
   其中 `BattleController.s_buildCountInOneFrame (+0x50)` 在同一逻辑帧（`fixedFrameCnt != 0`）内每次部署递增，保证同帧部署多名干员时仍按部署先后严格打破平局（后部署者仇恨更高）；时间与同帧顺序项之和被硬钳制于 `[0, TAUNT_LEVEL_HATRED_GAP]`，因此无论战斗持续多久，部署时间项都**永远不会跨越一个嘲讽等级**。在友方多目标与特定条件排序中，`FilterUtil` 同时使用 `Entity.get_createdTime`（实例创建时间 / 部署顺序，如 `CREATED_TIME_DES`、`LOWLAND_FIRST_CREATED_TIME_DES`，以及主次键实际颠倒的 `HP_RATIO_ASC_CREATED_TIME_DES_FIRST`、`BLOCK_COUNT_ASC_CREATED_TIME_DES_FIRST`，详见 §3.6）作为显式权重或同权决胜依据。
3. **被阻挡优先**：当使用 `Blocked*Selector`（或 `FilterType` 中的 `HATRED_DES_BLOCKED_FIRST`、`HATRED_DES_BLOCKED_BY_OWNER_FIRST`）时，处于被阻挡或被自身阻挡状态的敌人优先于未阻挡范围内目标进入结果集。

### 3.3 `FilterUtil` 单/双主键调度与三档误差容忍

`FilterUtil` 为全部 `83` 种 `FilterType`（枚举 `0` ~ `82`）提供统一排序与截断管线。内部泛型排序引擎 `Filter<TEntity>(..., FilterFunc / FilterFuncWithPriorWeight, FP weightSmallEnoughGap)` 以升序排列，节点 `FilterUtil.WeightedTarget<T>` 携带 `FP priorWeight`、`FP weight` 与 `int volume`。例如仇恨降序映射 `_Filter_HatredDes` 直接返回 `-target.get_hatred()`，取负号后仇恨最高者排在队首。

1. **单主键调度（`FilterUtil.Filter`，`0xA73030`）**：
   - 先按 `filterType` 计算误差容忍阈值 `gap = _GetWeightSmallEnoughGap(filterType)`；
   - 当 `filterType == ALL (0)` 时，强行将 `maxNum` 置为 `candidates.Count`（保留全部目标不截断）；
   - 优先查询单权重表 `s_filterFuncs`（`FilterFunc`）；未命中再查询双权重表 `s_filterFuncsWithPriorWeight`（`FilterFuncWithPriorWeight`，同时输出 `priorWeight` 与 `weight`）；分别路由至泛型排序引擎 `Filter<Entity>`，两表均无记录则抛出 `NotImplementedException`。
2. **双主键合成（`FilterUtil.FilterWithFilterByPriorCompFunc`，`0xA72AF0`）**：
   - 当需要把外部比较器 `priorComparison`（如嘲讽等级 `s_compareEntityTauntLevel`）叠加为高于 `FilterType` 的第一主键时，按以下**精确三步**执行：
     1. 以固定上限 **`128`**（`Consts.MAX_SELECTED_TARGET`）调用 `FilterUtil.Filter(candidates, source, 128, filterType)`，先按次主键 `filterType` 完成全量排序而不提前截断；
     2. 调用 `CollectionExtensions.StableBubbleSort<Entity>(candidates, priorComparison, -1)` 以第一主键执行稳定冒泡排序，确保同一第一主键档位内严格保持第一步的次主键顺序；
     3. 最后调用 `CollectionExtensions.Shrink<Entity>(candidates, maxNum)` 截断至目标上限并返回剩余数量。
3. **三档 Tie-Breaker 误差容忍（`FilterUtil._GetWeightSmallEnoughGap`，`0xA7CE60`）**：
   - 当两名候选实体的主权重差值小于所选阈值 `s_curSmallEnoughGap` 时，排序器视二者权重相等并进入 Tie-Breaker（保留相对次序或交由次级比较逻辑）。83 种 `FilterType` 严格划分为三档：

| 容差常量 | 适用 `FilterType` 精确清单 | 数量 |
|---|---|---:|
| `DISTANCE_WEIGHT_SMALL_ENOUGH_GAP` | `DIST_TO_EXIT_ASC(1)`、`DIST_TO_SOURCE_DES(10)`、`DIST_TO_SOURCE_ASC(11)`、`DIST_TO_EXIT_DES(70)`、`PATH_DIST_TO_SOURCE_ASC(76)`、`DIST_TO_SOURCE_ASC_LOWLAND_FIRST(77)` | 6 |
| `HATRED_WEIGHT_SMALL_ENOUGH_GAP` | `HATRED_DES(4)`、`HATRED_DES_FLY_FIRST(6)`、`HATRED_DES_RANGED_FIRST(7)`、`HAAK_ONLY_FORWARD_FIRST_MANHATTAN_ASC(21)`、`PREFER_NOT_IN_EP_BREAK_AND_HATRED_DES(57)`、`PREFER_IN_EP_BREAK_AND_MIN_EP_THEN_HATRED_DES(69)`、`HP_RATIO_NOT_FULL_ASC_FLY_FIRST(75)`、`HATRED_DES_NIGHTMARE_FIRST_THEN_SLEEPING(82)` | 8 |
| `DEFAULT_SMALL_ENOUGH_GAP` | 其余全部 `FilterType`（含 `HATRED_ASC(46)`、`HATRED_DES_BLOCKED_FIRST(33)`、`HATRED_DES_BLOCKED_BY_OWNER_FIRST(59)` 等） | 69 |

### 3.4 双权重范例：交战阻挡优先、未阻挡优先与仅被自身阻挡优先

`FilterFuncWithPriorWeight` 输出 `(out FP weight, out FP priorWeight)` 并以升序排列（`priorWeight` 为第一主键，`weight` 为第二主键，数值越小越靠前）。`Unit` 与 `Enemy` 类中均不存在 `isBlocked` 属性；此类过滤器调用的 `Unit` 虚表 Slot `153`（偏移 `+2768`）实为 **`Unit.get_isInCombat()`**（`Character` 覆写 `0xACBE20`，`Enemy` 覆写 `0xAF8780`）——对 `Enemy` 而言等价于被阻挡/进入近战交战态，而对 `Character` 而言含义为**该干员正在阻挡敌人**。三类阻挡相关仇恨过滤器的精确行为如下：

- **`_Filter_HatredDesBlockedFirst`（`0xA77E50`，对应 `FilterType 33`）**：
  - 将候选实体向下转型为 `Unit`；**非 `Unit` 实体直接返回 `false` 静默剔除**；
  - 若为 `Unit`，调用 `Unit.get_isInCombat()`：`true` 记 `priorWeight = 0`，`false` 记 `priorWeight = 1`；次权重 `weight = -unit.get_hatred()`，返回 `true`。
- **`_Filter_HatredDesUnblockedFirst`（`0xA798B0`，对应 `FilterType 22`）**：
  - 同样将候选实体向下转型为 `Unit`；**非 `Unit` 实体直接返回 `false` 静默剔除**；
  - 若为 `Unit`，调用 `Unit.get_isInCombat()`：`false` 记 `priorWeight = 0`，`true` 记 `priorWeight = 1`；次权重 `weight = -unit.get_hatred()`，返回 `true`。若作用于友方干员候选，该过滤器优先选取当前未在阻挡敌人的干员。
- **`_Filter_HatredDesBlockedByOwnerFirst`（`0xA77BF0`，对应 `FilterType 59`）**：
  - 将候选实体向下转型为 `Enemy`；仅当候选是 `Enemy`、处于被阻挡交战态（`isInCombat == true`）且 `enemy.blocker == source` 时记 `priorWeight = 0`；
  - 否则（包括被其他友方阻挡、未阻挡，甚至非 `Enemy` 实体）一律记 `priorWeight = 1` 且**不剔除候选**；次权重 `weight = -entity.get_hatred()`，始终返回 `true`。

### 3.5 全部 83 种 `FilterUtil.FilterType` 分组索引（`0`~`82`）

| 语义分组 | 数量 | 枚举名称与编号 |
|---|---:|---|
| 仇恨、全量与路径终点距离 | 28 | `ALL(0)`、`DIST_TO_EXIT_ASC(1)`、`HATRED_DES(4)`、`HATRED_DES_FLY_FIRST(6)`、`HATRED_DES_RANGED_FIRST(7)`、`NOT_STUNNED_HATRED_DES(12)`、`HATRED_DES_UNBLOCKED_FIRST(22)`、`HATRED_DES_INVISIBLE_FIRST(24)`、`HATRED_DES_DIST_FARTHER_FIRST(25)`、`HATRED_DES_DIST_NEARER_FIRST(26)`、`HATRED_DES_SLEEPING_FIRST(29)`、`HATRED_DES_IMMUNE_SLEEPING_EXCLUDE(31)`、`HATRED_DES_BLOCKED_FIRST(33)`、`HATRED_DES_COLD_FIRST_THEN_NOT_FROZEN(40)`、`HATRED_ASC(46)`、`ONLY_LEVITATED_HATRED_DES(49)`、`ENEMY_FIRST_HATRED_DES(50)`、`HATRED_DES_LOWLAND_FIRST(51)`、`HATRED_DES_HIGHLAND_FIRST(52)`、`HATRED_DES_ELITE_BOSS_FIRST(53)`、`CROSS_ONLY_WITH_HATRED_DES(54)`、`HATRED_DES_BLOCKED_BY_OWNER_FIRST(59)`、`HATRED_DES_CHARACTER_FIRST(62)`、`DIST_TO_EXIT_DES(70)`、`FILTER_CHAR_BUILDABLE_TYPE_MELEE_FIRST_HATRED_DES(71)`、`HATRED_DES_SLEEPING_LAST(72)`、`HATRED_DES_SLEEPING_LAST_EXCLUDE_SLEEP_IMMUNE(73)`、`HATRED_DES_NIGHTMARE_FIRST_THEN_SLEEPING(82)` |
| 源距离、朝向与网格坐标 | 9 | `DIST_TO_SOURCE_DES(10)`、`DIST_TO_SOURCE_ASC(11)`、`DIRECTIONAL_DIST_TO_SOURCE_ASC(13)`、`HAAK_ONLY_FORWARD_FIRST_MANHATTAN_ASC(21)`、`GRIDPOS_BY_SMALL_COL_BIG_ROW(41)`、`LOWLAND_FIRST_CREATED_TIME_DES(47)`、`TILE_HEIGHT_DES(48)`、`PATH_DIST_TO_SOURCE_ASC(76)`、`DIST_TO_SOURCE_ASC_LOWLAND_FIRST(77)` |
| 生命比例、血量与治疗/抵抗 | 18 | `HP_RATIO_ASC(2)`、`HP_RATIO_NOT_FULL_ASC(3)`、`HP_RATIO_NOT_FULL(5)`、`HP_DES(15)`、`HP_ASC(16)`、`MAX_HP_DES(19)`、`MAX_HP_ASC(20)`、`HP_NOT_FULL_RANDOM(23)`、`HP_RATIO_ASC_CONTAINS_STATUS_RESISTABLE_BUFF_FIRST(30)`、`HP_RATIO_NOT_FULL_ASC_MY_TOKEN_OR_ME_FIRST(36)`、`HP_RATIO_ASC_CREATED_TIME_DES_FIRST(39)`、`HP_RATIO_ASC_CONTAINS_STATUS_RESISTABLE_BUFF(43)`、`HP_RATIO_DES(45)`、`HP_RATIO_ASC_CONTAINS_STATUS_RESISTABLE_BUFF_FIRST_EVEN_HP_FULL(63)`、`HP_RATIO_ASC_BUT_SP_LOSS_DES_FIRST(65)`、`HP_RATIO_ASC_HATRED_DES(74)`、`HP_RATIO_NOT_FULL_ASC_FLY_FIRST(75)`、`HP_RATIO_ASC_DIST_TO_SOURCE_ASC_FIRST(78)` |
| 攻防、法抗、重量、阻挡与元素损伤 | 20 | `DEF_DES(8)`、`DEF_ASC(9)`、`ATK_DES(17)`、`ATK_ASC(18)`、`MASS_DES(27)`、`MASS_ASC(28)`、`EP_DES(32)`、`EP_MIN_ASC_HP_RATIO_ASC_FIRST_NOT_ALL_FULL(37)`、`HP_RATIO_ASC_EP_MIN_ASC_FIRST_NOT_ALL_FULL(38)`、`BLOCK_COUNT_DES(42)`、`MASS_DES_SLEEPING_FIRST(44)`、`BLOCK_CNT_NO_ZERO_DIST_TO_SOURCE_ASC(56)`、`PREFER_NOT_IN_EP_BREAK_AND_HATRED_DES(57)`、`EP_WATER_DES(60)`、`BLOCK_COUNT_ASC_CREATED_TIME_DES_FIRST(61)`、`MAGIC_RESIST_ASC(67)`、`MAGIC_RESIST_DES(68)`、`PREFER_IN_EP_BREAK_AND_MIN_EP_THEN_HATRED_DES(69)`、`MAGIC_RESIST_ASC_DIST_TO_SOURCE_ASC_FIRST(79)`、`ATK_DES_ELITE_BOSS_FIRST(80)` |
| 部署时间、随机与特化机制 | 8 | `RANDOM(14)`、`CREATED_TIME_DES(34)`、`CREATED_TIME_ASC(35)`、`FOOTBALL_SEARCH_TEAMMATE(55)`、`STAY_STILL_RANDOM(58)`、`KALSIT_M3_SELECTOR(64)`、`AMMO_NOT_FULL_ASC_CREATED_TIME_DES_FIRST(66)`、`SP_RATIO_DES_CREATED_TIME_DES_MAX_SP_NON_ZERO_FIRST(81)` |

### 3.6 过滤器特殊边界、连通收集与生息演算权重覆写

#### 3.6.1 双权重过滤器 `*_FIRST` 命名口径差异与连通收集

**`*_FIRST` 枚举名与实际主次键差异**：在 `FilterFuncWithPriorWeight` 中，`priorWeight` 为第一主键、`weight` 为平局决胜的第二主键。常规 `A_B_FIRST` 枚举（如 `37`、`38`、`65`）以 `B` 作 `priorWeight`、`A` 作 `weight`；而以下 4 个过滤器的实际实现以**前面的离散/主要属性**为 `priorWeight`（第一主键），以末尾的 `*_FIRST`（部署时间或距源距离）作为平局决胜的 `weight`（第二主键）：

| `FilterType` 与方法（RVA） | 枚举末尾 `*_FIRST` 项 | 实际 `priorWeight`（第一主键） | 实际 `weight`（平局第二主键） |
|---|---|---|---|
| `39` `HP_RATIO_ASC_CREATED_TIME_DES_FIRST`<br>`_Filter_HpRatioAscCreatedTimeDesFirst`（`0xA7A4F0`） | 部署时间降序 | `hpRatio`（血量比例升序） | `-createdTime`（部署时间降序） |
| `61` `BLOCK_COUNT_ASC_CREATED_TIME_DES_FIRST`<br>`_Filter_BlockCntAscCreatedTimeDes`（`0xA75750`） | 部署时间降序 | `blockCnt`（阻挡数升序） | `-createdTime`（部署时间降序） |
| `78` `HP_RATIO_ASC_DIST_TO_SOURCE_ASC_FIRST`<br>`_Filter_HpRatioAscDistToSourceAsc`（`0xA7A610`） | 距源距离升序 | `hpRatio`（血量比例升序） | `Distance(source, candidate)`（距源距离升序） |
| `79` `MAGIC_RESIST_ASC_DIST_TO_SOURCE_ASC_FIRST`<br>`_Filter_MagicResistAscDistToSourceAscFirst`（`0xA7B890`） | 距源距离升序 | `magicResistance`（法抗升序） | `Distance(source, candidate)`（距源距离升序） |

> <span class="client-bug-badge">客户端 Bug</span> **连通干员 DFS 收集漏标起点（`FilterUtil.CollectLocatedCharacterLinkedWithTarget_DISPOSE`，`0xA718A0`，仅由生息演算佩佩专属模组 `Nodes.BuffAoeTargetForPepeEquipSandbox` 调用）**：按 `GridPosition.GRID_EIGHT_WAYS`（8 邻域含对角线）执行栈式 DFS 收集与 `mainTarget` 连通的干员后经 `FilterUtil.Filter` 过滤。初始化时仅执行 `stack.Add(mainTarget)`，**漏将 `mainTarget` 加入 `visited` 与 `result`**：若 `mainTarget` 周围 8 格内无其他满足 `validator` 的干员，返回空集（缺失 `mainTarget` 自身）；若周围存在其他有效干员，展开邻域时会二次扫回 `mainTarget` 并重复压栈再次遍历其 8 邻域。

#### 3.6.2 特殊过滤器的隐式剔除与权重规则

| `FilterType`（方法与 RVA） | 隐式剔除 / 准入条件 | 实际主次权重与边界行为 |
|---|---|---|
| `13` `DIRECTIONAL_DIST_TO_SOURCE_ASC`<br>`_Filter_DirectionalDistToSourceAsc`（`0xA763D0`） | 朝向投影 `proj < 0`（背后半平面）返回 `false` 静默剔除 | 计算相对位移在 `FOUR_WAYS[source.direction]` 上的 1D 点积投影 `proj`，单权重 `weight = FP(proj)`（非欧氏距离，且归入 `DEFAULT_SMALL_ENOUGH_GAP`） |
| `21` `HAAK_ONLY_FORWARD_FIRST_MANHATTAN_ASC`<br>`_Filter_Haak_Only_ForwardFirstManhattanAsc`（`0xA77790`） | 恒返回 `true`（阿专属） | 按 `GridPosition.Cross(dirGrid, delta) == 0` 仅判共线（未检 `Dot > 0` 正反向）：共线时 `priorWeight = (-10 - tauntLevel) * K + manhattan`（嘲讽压倒曼哈顿距），非共线时 `priorWeight = manhattan`（不计嘲讽）；次键 `-hatred` |
| `24` `HATRED_DES_INVISIBLE_FIRST`<br>`_Filter_HatredDesInvisibleFirst`（`0xA78D90`） | 调用 `IsStillTargetFreeWithImmuneFlag(INVISIBLE=9, E_NUM=4)`，返回 `true`（豁免隐匿后仍不可选中）则直接返回 `false` 剔除 | 即使选择器开启 `ignoreTargetFree` 仍会二次过滤非隐匿不可选中单位；仅 `INVISIBLE (9)` 记 `priorWeight = 0`（不含 `CAMOUFLAGE (17)`），其余记 `1`；次键 `-hatred` |
| `32` `EP_DES`<br>`_Filter_EpSanityDes`（`0xA771D0`） | 恒返回 `true`（硬编码读取 `epArray[1]`） | 仅读取 `ElementType.SANITY (1)` 神经损伤倒计数槽（其余元素无效）；`priorWeight = -epArray[1]`、`weight = -hatred`。因倒计数槽满值为 `maxEp` 归 `0` 触发爆发，升序实际优先**剩余槽最高（累积神经损伤最少）**的目标（`EP_WATER_DES (60)` `0xA77320` 读 `epArray[2]` 同理） |
| `37` / `38` 元素与血量双权重<br>`0xA76FE0` / `0xA7A760` | 仅在 `hpRatio < 1.0 \|\| ep < maxEp` 时放行 | `37` 以 `hpRatio` 为主键、最小剩余 `ep` 为次键；`38` 镜像互换。若目标处于元素爆发恢复期（`isInEpBreakRecovery == true`），二者均强行置 `ep = candidate.get_maxEp()`（视为无损伤），满血爆发恢复期目标会被直接剔除 |
| `43` `HP_RATIO_ASC_CONTAINS_STATUS_RESISTABLE_BUFF`<br>`_Filter_HpRatioAscContainsStatusResistableBuff`（`0xA7A380`） | 必须同时满足持有可状态抵抗 Buff **且 `hpRatio < 1.0`** | 单权重 `weight = hpRatio`，满血中控友军会被直接剔除（对比：`30` 对持有可抵抗 Buff 者无视满血放行，`63` 对全体无视满血放行） |
| `66` `AMMO_NOT_FULL_ASC_CREATED_TIME_DES_FIRST`<br>`_Filter_AmmoNotFullCreatedTimeDesFirst`（`0xA75050`） | 恒返回 `true`（不剔除非弹药或满弹药目标） | `priorWeight` 为 `0/1` 二值而非按剩余弹药数值升序：仅当候选为 `Character`、技能为 `CastSkillWithLimitTimes`、当前处于生效态（`get_isAffecting() == true`）且 `currentProgressSource.canRecoverCnt == true` 时记 `0`，否则记 `1`；次键 `-createdTime`（主次键亦与命名相反） |
| `75` `HP_RATIO_NOT_FULL_ASC_FLY_FIRST`<br>`_Filter_HpRatioNotFullAscFlyFirst`（`0xA7AC60`） | 剔除满血（`hpRatio < 1.0`） | 向下转型为 `Character` 并查 **`character.get_blockMode() == MotionMode.FLY (1)`** 记 `priorWeight = 0`（非 `changeableMotionMode == FLY`），其余记 `1`；次键 `weight = hpRatio` |
| `76` `PATH_DIST_TO_SOURCE_ASC`<br>`_Filter_PathDistToSourceAsc`（`0xA7C510`） | 恒返回 `true`（丢弃 `Map.TryCalculatePathFindingDistance` 的 `bool` 可达返回值，不剔除不可达目标） | 调用 `Map.TryCalculatePathFindingDistance` 时硬编码传入 `MotionMode.WALK (0)` 与 `costProfile = null`（即便发起者或候选目标为飞行单位亦按地面层计算且忽略地形代价）；若不可达路径未覆盖初始值 `distance = 0`，不可达目标将以权重 `0` 排在最前 |

#### 3.6.3 生息演算资源点全局权重覆写

泛型排序引擎 `Filter<TEntity>` 在计算候选权重后调用模式分派钩子 `FilterUtil._SecondFilterInExtraMode`（`0xA7CFF0`）；当 `BattleController.instance.isSandBox == true` 时转发至 `FilterUtil._SecondFilterInSandBox`（`0xA7D0E0`）：

- 若 `source != null` 且候选实体为 `SandboxResTrap`（生息演算采集资源点），将其权重 `weight` 直接覆写为 **`FilterUtil.DEFAULT_MAX_WEIGHT + (source.gridPosition - candidate.gridPosition).manhattan`**。
- 全部 `SandboxResTrap` 因此被压至常规敌方单位之后，且多个资源点之间忽略原 `FilterType` 权重，统一按距发起者的曼哈顿距离升序排序。

---

## 4. 目标与地块选择器体系（104 类）

### 4.1 `TargetSelector` 104 类继承全景与分类

`Torappu.Battle.TargetSelector`（`L453105`）共派生 `104` 类（含基类），按是否挂载 `Range` 组件分为两大分支；另设用于技能/天赋自动触发检测的触发器体系 `TargetTrigger`（`L455766`）及 `SelectorTrigger` / `TileTrigger` / `SpTrigger` / `FeverTrigger`：

- **非 `RangeSelector` 分支（11 类）**：直接按逻辑关系或阻挡列表取目标，不经空间范围扫描，包括 `BlockedSelector` → `BlockedTargetWithIdSelector`、`EnemyHostSelector`、`EnemyOnlyBlockedSelector`、`EnemyTokenSelector`、`NextTargetsInSameMagicCircuitSelector`、`SelfSelector` → `SelfSelectorInCertainCondition`、`TokenOrHostSelector`、`Tiles.RootTileSelector`、`Tiles.RouteNextCheckPointTileSelector`。
- **`RangeSelector` 分支（`L451668`，92 类）**：强制 `[RequireComponent(typeof(Range))]`，维护 `TargetOptions` 并接入 `Range.DoFindTargets_DISPOSE` 与游戏模式后置过滤（`_PostFilterViaGameMode`）。下辖各家族分布如下：

| 家族 | 数量 | 代表类（含 `dump.cs` 行号）与核心用途 |
|---|---:|---|
| 通用高阶与条件变体 | 64 | `AdvancedSelector`（`L447300`）及其 63 个子类：含 `BlockedBaseSelector` 族 10 类、二次筛选族 3 类（`SecondaryFilterAdvancedSelector` `L451873` 等），以及 50 个条件/干员/模式专精变体（如 `L447609`~`L448663` 的 `AdvancedSelectorWithAbnormalFlag`、`AdvancedSelectorWithBuffStackcount`、`AdvancedSelectorWithNoObstacleToTarget`、`AdvancedSelectorWithElementBreak`、`AdvancedSelectorWithRandomTarget` 等） |
| 链式弹射家族 | 4 | `ChainedSelector`（`L449461`）→ `ChainedSelectorWithTargetFreeUnit`、`ChainedSelectorWithFilter`（`L449547`）、`ChainedSelectorWithSelectorGroup`（`L449676`） |
| 组合选择家族 | 4 | `GroupSelector`（`L450724`）→ `SecondaryFilterGroupSelector`、`ParallelGroupSelector`、`SequenceGroupSelector`；聚合多个子选择器（`_rangeSelectorsList`），支持 `_distinctTargets` 去重与全局 `_maxNum` 截断 |
| 随机与最近家族 | 4 | `RandomSelector`（`L452000+`，在合法目标中随机选取 `_selectNum` 个，支持 `_excludeSelf` 与 `_alwaysAppendSelf`）→ `BlockedOrRandomSelector` / `BlockedRandomSelector`；`NearestRangeSelector` |
| 地块选择家族 | 11 | `TileSelector`（`L453985+`）及 10 个子类（含 `MostCharacterSurroundTileSelector`、`MostUnitSurroundTileSelector`、`FilterAttackRangeCoverTileSelector`、`BobbTileSelector` 等空间密度/攻击范围覆盖/目标关联子类） |
| 其他专精范围选择器 | 4 | `AdvancedProjectileSelector`、`EmpgrdTalentSelector`、`EmptyRangeSelector`、`InputTargetOnlySelector` |

### 4.2 `AdvancedSelector` 与 `SecondaryFilterAdvancedSelector`

- **`AdvancedSelector.OnPostFilter`（`0xA33070`）**：
  - 同时支持通过 `_targetOptionHookedKeys` 读取黑板动态覆写目标选项（`_UpdateTargetOptionsByBlackboard`），以及通过 `IExcludeTarget` 维护运行时排除列表。后过滤严格按以下 4 步执行：
    1. **排除发起者**：当目标侧含友方（`(_targetSide & 1) != 0`）且开启 `_excludeOwner (0x10C)` 并且 `owner != null` 时，先从候选列表移除 `owner`；
    2. **确定排序参照源 `sortSource`**：默认取 `owner`；若开启 `_abilityInputTargetAsSortSource (0x114)` 且 `_CheckAbilityInputTargetValid()` 通过，则从 `AbilityStandard.inputTarget` 锁出输入目标作为 `sortSource`；
    3. **带嘲讽末排路径**：若开启 `_sortByTauntAtLast (0x10D)`，将降序嘲讽比较器 `_CompareEntityTauntLevel`（`s_compareEntityTauntLevel`）作为 `priorCompFunc` 传入 `FilterUtil.FilterWithFilterByPriorCompFunc(candidates, sortSource, maxTargetNum, _postFilter, s_compareEntityTauntLevel)`。虽然字段名为 `_sortByTauntAtLast`，但 `tauntLevel` 在实际执行中是作为**第一主键**在 `FilterType` 权重之前、且在 `maxTargetNum` 截断之前生效的，高嘲讽目标优先抢占入选名额；
    4. **常规路径**：直接调用 `FilterUtil.Filter(candidates, sortSource, maxTargetNum, _postFilter)`。
- **`SecondaryFilterAdvancedSelector.OnPostFilter`（`0xA92B00`）**：
  - 支持 6 种二次条件 `SecondaryFilterType`：`FLY_FIRST (0)`、`RANGED_APPLYWAY_FIRST (1)`、`SPECIFIED_FILTER_TAG (2)`、`SPECIFIED_BUFF (3)`、`SPECIFIED_BUFF_PAIR_OR (4)`、`MELEE_APPLYWAY_FIRST (5)`；
  - 先调用 `FilterUtil.Filter(candidates, owner, 128, _postFilter)` 完成全量主排序；若 `_excludeEnemyInRootTileAtFirst (0x168)` 非空，倒序剔除所在格存在符合 `_CheckEnemies` 敌人的候选单位；
  - 随后根据目标上限与嘲讽配置分流：
    - **多目标或开启嘲讽末排（`maxTargetNum > 1 || _sortByTauntAtLast` / `keepHatredOrder`）**：单趟顺序扫描，将每个通过 `_CheckSecondFilter` 的元素与队首第一个非满足者（写入游标 `writeIdx` 处）执行**原地两两交换**并递增 `writeIdx`（因此满足二次条件者按原序聚于队首，但被换出的未满足元素尾部相对次序可能发生变化）；随后若开启偏移 `+269` 开关（`_sortByTauntAtLast`），再以嘲讽比较器执行 `StableBubbleSort`；
    - **单目标且无嘲讽末排（`maxTargetNum <= 1 && !_sortByTauntAtLast`）**：只要列表中存在至少一个满足 `_CheckSecondFilter` 的目标，即倒序删除全部不满足者；若全员均不满足，则不做删除直接回退主排序结果；
  - 末尾统一调用 `Shrink(candidates, maxTargetNum)` 截断。

### 4.3 阻挡选择器家族（`Blocked*Selector`）

| 选择器子类 | 核心入口（RVA） | 精确执行流程与边界条件 |
|---|---|---|
| `BlockedSelector` | `DoFindTargets_DISPOSE`（`0xA69900`） | 直接继承 `TargetSelector`（不依赖 `Range` 组件），直接读取 `IBlocker.blockedEnemies` 并经 `ValidateTarget` 输出。 |
| `BlockedAndAdvancedSelector` | `DoFindTargets_DISPOSE`（`0xA38370`） | 仅保留既被阻挡又在 `AdvancedSelector` 范围内的目标（交集）。 |
| `BlockedOrAdvancedSelector` | `DoFindTargets_DISPOSE`（`0xA39950`） | 严格执行两阶段填充：先取 `limit = maxTargetNum`（若开启 `_limitedMaxTargetNumToBlockedCnt`，按 `owner` 当前 `blockCnt` 经 `BattleUtil.LimitMaxNumToBlockCnt(..., _allowZeroBlockCntLimit)` 钳制）。**阶段 1（阻挡优先）**：若 `owner` 可行动且 `blocker != null`，按 `blocker.blockedEnemies` 顺序经 `ValidateTarget` 收入结果集；**若已达 `limit` 则立即返回，不扫描攻击范围也不走 `OnPostFilter`**。**阶段 2（范围补位）**：不足 `limit` 时调用基类 `RangeSelector.DoFindTargets_DISPOSE` 补位（由其 `ValidateTarget` 跳过已入列阻挡目标）。 |
| `BlockedOrAdvancedSelectorWithRestPostSort` | `OnPostFilter`（`0xA39180`） | 作用于 `BlockedOrAdvancedSelector` 范围补位阶段的剩余候选：1) 以 `128` 上限执行 `FilterUtil.Filter`；2) 若 `_postSortTag` 非空，按该 Tag 优先稳定冒泡；3) 若 `_excludeBuffKey` 非空，倒序剔除持有者；4) 若 `_hasPriorAbnormalFlag` 为真，按 `_priorAbnormalFlag` 优先稳定冒泡；5) 若 `_sortByTauntAtLast` 为真，按嘲讽稳定冒泡；6) 计算含阻挡上限钳制的 `limit` 后 `Shrink`。 |
| `BlockedTargetAdvancedSelector` | `OnPostFilter`（`0xA6AC40`） | 先执行基类 `AdvancedSelector.OnPostFilter`；随后倒序剔除全部非 `Enemy` 或当前未被阻挡的单位；若开启 `_pickMyTokenFirst (0x148)` 且持有 `m_character`，用缓存的 `_EntityCompare` 稳定冒泡将被自身召唤物阻挡的目标提前；最后若开启 `_shrinkInTheEnd (0x140)`，再按 `_shrinkNum (0x144)` 二次截断。 |

### 4.4 并发组合、链式跳跃与最近目标选择器

- **`ParallelGroupSelector.DoFindTargets_DISPOSE`（`0xA8EFD0`）**：
  - 依次遍历 `_selectorGroup` 中所有非空子选择器并调用 `FindTargets_DISPOSE(pos)`：
    - **默认并集模式（`_passOnlyIfSatisfyAll (0xF1) == false`）**：将每个子选择器的输出按去重顺序追加进汇总列表；
    - **交集模式（`_passOnlyIfSatisfyAll == true`）**：仅第 `0` 个子选择器写入初始候选；从第 `1` 个子选择器起，倒序遍历汇总列表并移除未出现在当前子选择器结果中的实体；
  - 全部子选择器合并结束后统一调用自身 `OnPostFilter` 执行全局排序、ID 排除与截断。
- **`ChainedSelector.DoFindTargets_DISPOSE`（`0xA6E8C0`）**：
  - 以入参坐标 `pos` 在 `_range` 内搜敌并调用 `ChainedSelectorUtil.FindNearestTarget(list, pos)` 取首跳；若首跳为空则直接返回空集；
  - 读取 `m_maxTarget`，若配置了 `_maxTargetModifier (0xD8)`（`ChainSelectorMaxTargetModifier`）则以 `(m_maxTarget, firstTarget, owner)` 动态修正总跳数 `maxTarget`；
  - 将首跳加入 `m_targets`，再循环 `maxTarget - 1` 次：每次以 `m_targets.Last().mapPosition` 为圆心重新扫描 `_range`（友方侧且 `_excludeOwner` 为真时先移除 `owner`），调用 `FindNearestTarget` 择出下一跳（内部查重 `m_targets` 并受 `_fixAllowRepetitionIfNoTarget` 允许重复弹射开关控制）；返回 `null` 即提前断链；最后将 `m_targets` 拷入结果并执行 `OnPostFilter`。
- **`ChainedSelectorWithFilter.DoFindTargets_DISPOSE`（`0xA6C2D0`）**：
  - **起跳点机制**：不经距离最近选取，而是调用 `Map.TryGetCharacterByPos(GridPosition.FromVectorPosition(pos), out char)` 直接以起跳格上的干员作为第 0 个节点加入 `m_targets`（该格无干员时返回空集）；
  - **免费跳（`freeJump`）补偿**：对首节点调用 `_IsFreeJump`（校验 `_freeJumpValidator`），若非免费跳则剩余可跳次数 `rem = m_maxTarget - 1`，若为免费跳则保持 `rem = m_maxTarget`；
  - 后续循环 `for (i = 0; i < rem; ++i)`：以 `m_targets.Last().mapPosition` 为圆心搜敌，调用 `_PickTarget` 按 `_filterType` 与 `_extraValidator` 择优并查重；返回 `null` 即断链；**若新选中的节点满足 `_IsFreeJump`，执行 `--i` 抵消本次循环计数消耗**，继续向后跳跃传导。
- **`NearestRangeSelector._CompareTarget`（`0xA81470`）**：
  - 执行精确三级决胜：1) 距起测坐标距离升序（`MathUtil.LT` / `GT`）；2) 同距时仇恨值 `get_hatred()` 降序；3) 同距同仇恨时比较实体内部序号（偏移 `+0x18`）升序。

### 4.5 地块选择器：`TileSelector`（48 种过滤与 6 种排序）

`TileSelector` 的单格校验与候选后处理由 `ValidateTile`、`_DoCheckTileHitRange` 与 `OnPostFilter` 协同完成：

- **发起者侧与目标侧命中范围校验**：
  - `TileSelector.ValidateTile(Tile tile)`（`0xAA2DB0`）在 `owner != null && !_ignoreHitRange (+0x198)`（默认 `false`）时，以发起者坐标与目标格构造 `Entity.HitRangeOption` 并前置调用 `owner.IsTargetInHitRange(option)`（校验发起者侧注册的 `IHitRangeProvider`），未通过直接返回 `false`；通过后再调用 `TileSelector.Options.Verify(tile)`（`0xA9F0B0`）校验地块可部署性、通行性、高台类型与黑板标记。
  - `TileSelector._DoCheckTileHitRange(Entity target)`（`0xAA4320`）为独立的目标侧 `ITileHitRangeProvider` 校验通道：仅当开启 `_checkTileHitRange (+0x199)`（默认 `false`）时生效（`owner == null` 时直接拦截返回 `true`），以 `owner.gridPosition`、`owner.side` 与 `ability?.purposeMask` 调用 `target.IsInTileHitRange(option, checkTargetEligibility: false)` 并取反返回。该校验仅由 `CheckEnemies`（`0xAA1830`）与 `_CheckEntities`（`0xAA3110`）调用，不被 `_CheckCharacter`、`CheckEnemiesWithCertainKey`、`_CheckHatredEnemyOnTile` 或 `_CheckHatredEntityOnTile` 调用。
- **`TileSelector.OnPostFilter(List<Tile>)`（`0xAA1A90`）6 步管线**：
  1. **黑名单地块剔除**：开启 `_ignoreBlackList (+0x18B)`（默认 `false`）时，倒序移除 `tileKey` 命中 `SharedConsts.SPAWN_ON_TILE_BLACKLIST` 的地块；
  2. **排除发起者所在格**：开启 `_excludeOwnerRootTile (+0x19A)`（默认 `false`）时，移除 `owner.rootTile`；
  3. **主过滤**：调用虚方法 `get_filterType()` 与 `_DoFilter(candidates, filterType)`；
  4. **额外过滤器级联**：若 `_extraFilterTypeList (+0x190)` 非空，按序对每项 `FilterType` 再次调用 `_DoFilter(candidates, extraFilter)`；
  5. **常驻排序**：开启 `_alwaysSort (+0x189)`（默认 `false`）时，在全部 `_DoFilter` 之后调用 `_SortTiles(candidates)`；
  6. **末端洗牌与截断**：仅当 `candidates.Count > m_maxTileNum` 时进入——若 `!_alwaysSort && _alwaysRandomInTheEnd`（`+0x18A`，默认初始化为 `true`），先以 `BattleController.randomImp.Range(i, Count)` 对全表执行原地 Fisher-Yates 洗牌，最后调用 `CollectionExtensions.Resize<Tile>(candidates, m_maxTileNum)` 截断；当 `Count <= m_maxTileNum` 时不触发末端洗牌。

#### 4.5.1 `TileSelector._DoFilter`（`0xAA4560`）48 种 `FilterType` 分类与核心分支

`TileSelector._DoFilter` 在单一大 `switch` 中分发全部 `48` 种 `TileSelector.FilterType (0~47)`。核心代表分支如下：

- **随机兜底优先（`BETTER_CHARACTER(3)`、`BETTER_ENEMY(6)`）**：先调用 `BattleController.randomImp.Shuffle<Tile>` 随机打乱全部候选格，再单趟把满足 `_CheckCharacter` 或 `CheckEnemies` 的地块 `Swap` 到队首，最后 `Shrink(m_maxTileNum)`——确保有单位地块必优先且内部随机，无单位地块时以随机空地补足。
- **含碰撞体仇恨优先与近邻补位（`BETTER_ENEMY_WITH_COLLIDER(7)`、`HATRED_ENTITY_WITH_COLLIDER_FALLBACK_OWNER(10)`）**：`7` 先倒序剔除已有干员地块，将含敌地块前移并在含敌切片内调用 `FilterUtil.FilterTileWithinSliceInplace(..., _CheckHatredEnemyOnTile)` 升序排序（不足 `Min(count, m_maxTileNum)` 时以 `owner.mapPosition` 检索实体并定位最近地块补足）；`10` 对应调用 `_CheckHatredEntityOnTile`。二者聚合多目标地块时均存在以下特征：
  - `_CheckHatredEnemyOnTile`（`0xAA3210`）遍历 `tile.GetEnemies()` 中所有非空敌人，`_CheckHatredEntityOnTile`（`0xAA35C0`）遍历 `tile.GetEntities_DISPOSE()` 中所有非空实体，**均不经过 `TargetOptions.VerifyTarget`、`isTargetFree`、`alive` 或 `_DoCheckTileHitRange` 校验**；
  - 两者先对目标仇恨取负（`-hatred`），随后在聚合同一地块内多名目标时均使用 **`FP.op_GreaterThan(-hatred, weight)`** 更新代表权重，因此同格最终取到的是 **`max(-hatred) = -min(hatred)`（同格最低仇恨目标）** 代表该格参与升序排序；高仇恨与低仇恨目标同处一格时，该格代表权重会被同格低仇恨目标拉低。
- **正前方直线筛选（`DIST_DES_IN_FRONT_LINE(12)`、`FIXED_DIST_IN_FRONT_LINE_FALLBACK_FARTHEST(18)`、`DIST_DES_FRONT_FIRST(29)`）**：
  - `12` 与 `18` 仅对非 `NONE (4)` 朝向的 `Character` 生效：保留自身格及满足 `MapUtil.ParseDirectionStrict(tilePos - ownerPos) == owner.direction` 的正前方直线格，随后 `12` 按距发起者降序排序，`18` 以 `StableBubbleSort` 优先 `_fixedDistance` 格、不足时回退最远格并 `Shrink`；
  - `29` 调用 `StableBubbleSort`（比较器 `<_SortTiles_DistDesFrontFirst>b__118_0`，`0xAA2210`）后 `Shrink`：主排序键为候选格方向向量与 `SharedConsts.FOUR_WAYS[owner.direction]`（不校验 `INVALID(4)`）的夹角升序（`MathUtil.OldVertionVector2DotAngle` 较小者优先），同夹角下次排序键为距 `owner.mapPosition` 距离降序（远处优先）。构造方向向量时，左入参 `tileX` 仅减去 `owner.mapPosition.x`（未减去 `.y`，实传 `(tileX.x - owner.x, tileX.y)`），右入参 `tileY` 同时减去 `.x` 与 `.y`（实传 `(tileY.x - owner.x, tileY.y - owner.y)`），当 `owner.mapPosition.y != 0` 时左右入参语义不对称。
- **拥挤度双权重（`ENEMY_MINIMA_S2(14)`、`ENEMY_MINIMA_S3(15)`）**：过滤迷彩与条件后，分别以 `_CheckMostCrowedThenHatredCharacterOnTile`（最密集优先）与 `_CheckLeastCrowedThenHatredCharacterOnTile`（最稀疏优先）经双权重 `FilterTileWithinSliceInplace` 排序截断。

全部 `48` 种 `TileSelector.FilterType (0~47)` 按语义归类如下：

| 语义类别 | 数量 | 枚举名称与编号 |
|---|---:|---|
| 单位存在性与基础优先 | 12 | `ALL(0)`、`ONLY_CHARACTER(1)`、`EXCEPT_CHARACTER(2)`、`BETTER_CHARACTER(3)`、`ONLY_ENEMY(4)`、`EXCEPT_ENEMY(5)`、`BETTER_ENEMY(6)`、`BETTER_ENEMY_WITH_COLLIDER(7)`、`NO_CHARACTER_AND_ENEMY(16)`、`BETTER_ENEMY_REACHABLE(20)`、`EXCEPT_BUILD_RANDOM(21)`、`NO_CHARACTER_AND_NEAREST(27)` |
| 仇恨、阻挡与拥挤度优先 | 6 | `HATRED_ENTITY_WITH_COLLIDER_FALLBACK_OWNER(10)`、`ENEMY_MINIMA_S2(14)`、`ENEMY_MINIMA_S3(15)`、`HATRED_CHARACTER(24)`、`HATRED_CHARACTER_BLOCKED_FIRST(26)`、`ENEMY_WITH_BUFF(33)` |
| 朝向直线、距离、四邻与随机 | 10 | `SURROUND_OWNER_RALLY_POINT(9)`、`DIST_DES_IN_FRONT_LINE(12)`、`FIXED_DIST_IN_FRONT_LINE_FALLBACK_FARTHEST(18)`、`NEAREST_TO_TRACETARGET(19)`、`RANDOM(23)`、`DIST_DES_FRONT_FIRST(29)`、`EXCLUDE_OWNER_ROOTTILE(34)`、`FILTER_DIST_RANDOM(35)`、`SURROUND_CHARACTER_FOUR_TILES(39)`、`SURROUND_FOUR_TILES_EXCEPT_CHARACTER(40)` |
| 地块键、陷阱、黑板与可部署性 | 7 | `ONLY_CERTAIN_TILE_KEY(8)`、`TILE_PROJECTILE_TRAP_VALID_AND_NO_CHARACTER(13)`、`EXCEPT_ENEMY_WITH_CERTAIN_KEY(38)`、`TILE_PROJECTILE_TRAP_VALID_AND_CERTAIN_KEY(41)`、`TILE_KEY_IN_TILE_KEY_PERFERED_LIST(42)`、`FILTER_TILE_BLACKBOARD_KEY(45)`、`OWNER_RESPAWN_SELF_BUILDABLE(47)` |
| 角色技能与活动/生息演算特化 | 13 | `NEARL2_SKILL_3(11)`、`DUSK_EQUIP_003(17)`、`MLYSS_WTRMAN_SUMMON(22)`、`SANDBOX_ANIMAL_REACHABLE(25)`、`ULPIA_SKILL_3(28)`、`SANDBOX_ANIMAL_REACHABLE_SPECIAL(30)`、`SANDBOX_EXCEPT_HIDE_AREA(31)`、`ACT37SIDE_EQUIP(32)`、`ANGEL2_S3(36)`、`ANGEL2_S3_Linear(37)`、`KALTS2_SKILL_3(43)`、`SANDBOX_V3_PLANTING_SKILL(44)`、`MCGRAF_SKILL_3(46)` |

#### 4.5.2 6 种地块排序策略（`TileSelector._SortTiles`，`0xAADA80`）

| `TileSortType` | 排序算法 | 精确行为与随机打乱时机 |
|---|---|---|
| `DONT_SORT (0)` | 无操作 | 保持原列表顺序 |
| `DIST_TO_OWNER_ASC (1)` | `LegacySortUtil.LegacySort<Tile>` | 按距发起者距离升序（沿用旧版非稳定排序以兼容早期关卡/技能手感） |
| `DIST_TO_OWNER_ASC_FIXED (2)` | `StableBubbleSort<Tile>` | 修复版稳定距发起者距离升序 |
| `CLOCKWISE_PART_RANDOM (3)` | `Shuffle` → `StableBubbleSort` | 先经 `BattleController.randomImp.Shuffle<Tile>` 全量洗牌，再按顺时针分区稳定排序（分区间严格顺时针，同分区内随机） |
| `DIST_TO_MAP_CENTER_DES (4)` | `StableBubbleSort<Tile>` | 取 `Map.transform.localPosition` 为中心点，按距地图中心距离降序 |
| `MANHATTAN_OWNER_DIR_CENTER_PERFERED (5)` | `_StableRandomShuffle` → `StableBubbleSort` | 先稳定随机打乱，再按曼哈顿距离且偏好发起者朝向中轴线排序 |

---

## 5. 场景算例

### 算例 1：高嘲讽插队与迷彩敌我分歧

设一名单目标物理干员（`maxTargetNum = 1`，`_sortByTauntAtLast = true`，`FilterType = HATRED_DES`，`canSelectCamouflageTarget = false`）攻击范围内存在 3 名敌方单位：

- **敌人 A**：`distToExit = 0.5`（极近终点，故基础 `hatred` 最高），无迷彩，`tauntLevel = 0`。
- **敌人 B**：`distToExit = 3.2`（`hatred` 低于 A），持有 `CAMOUFLAGE (17)`，`tauntLevel = 1`。
- **敌人 C**：`distToExit = 4.0`（`hatred` 最低），无迷彩，`tauntLevel = 1`。

管线执行结果如下：
1. **可选性过滤**：敌人 B 因 `CAMOUFLAGE (17)` 且与干员处于敌对阵营，在 `TargetSelector.ValidateTarget` 第 3 步被短路剔除（若此时有一名友方医疗对 B 施放治疗，B 可通过敌对检查而正常被治疗选中）。
2. **排序与截断**：剩余候选 `{A, C}` 进入 `AdvancedSelector.OnPostFilter`。由于 `_sortByTauntAtLast = true`，`_CompareEntityTauntLevel` 作为第一主键 `priorCompFunc` 先于 `HATRED_DES` 比较：`C.tauntLevel (1) > A.tauntLevel (0)`。
3. **最终选中**：截断 `maxTargetNum = 1` 后选中 **敌人 C**。若 `tauntLevel` 先按 `FilterType` 截断后再排，则会选中 A，这与实际第一主键机制相反。

### 算例 2：`BlockedOrAdvancedSelector` 两阶段截断与不破隐边界

设一名近卫干员阻挡数 `blockCnt = 2`，使用 `BlockedOrAdvancedSelector`（`maxTargetNum = 2`，关闭 `checkTargetFree`）：

- 当前干员阻挡了 **敌人 X**（隐匿 `INVISIBLE (9)`，被阻挡前曾被特殊规则强行阻挡）与 **敌人 Y**（普通地面敌）；攻击范围内另有距离终点更近的 **敌人 Z**（`distToExit = 0.2`，未被阻挡）与 **敌人 W**（处于 `SLEEPING (0)` 沉睡无敌态，且被某种机制挂入阻挡列表）。
- **执行流程**：
  1. 阶段 1 检查阻挡列表：`BlockedBaseSelector.ValidateTargetFree` 在关闭 `checkTargetFree` 时仅拦截 `isInvincible`。敌人 W 因 `SLEEPING(0)` 展开包含 `INVINCIBLE(5)` 被拦截；敌人 X（仅 `INVISIBLE(9)`）与敌人 Y 均通过校验并填入结果集。
  2. 此时结果集已达到 `maxTargetNum = 2`，阶段 1 直接返回 `{X, Y}`，不再进入阶段 2 搜索未阻挡但距离终点更近的敌人 Z。

---

## 6. 数据结构、枚举与参考源码索引

### 6.1 `Torappu.Battle.TargetOptions` 字段偏移（`L452972`，总长 `0x70` 字节）

| 偏移 | 类型 | 字段名 | 语义说明 |
|---|---|---|---|
| `0x00` | `SideType` | `targetSide` | 目标阵营掩码 |
| `0x04` | `MotionMask` | `targetMotion` | 移动方式掩码（地面/飞行） |
| `0x08` | `EntityCategory` | `targetCategory` | 实体分类掩码 |
| `0x0C` | `bool` | `enableAdvancedOptions` | 启用高级选项 |
| `0x0D` | `bool` | `ignoreTargetFree` | 无视不可选中 |
| `0x0E` | `bool` | `ignoreAllyTargetFree` | 无视友方不可选中 |
| `0x0F` | `bool` | `ignoreHealFree` | 无视不可治疗 |
| `0x10` | `bool` | `ignoreMotionMode` | 忽略地面/飞行模式匹配 |
| `0x11` | `bool` | `ignoreTargetSide` | 忽略阵营过滤（等价 `ALL`） |
| `0x12` | `bool` | `excludeSomeAbnormalFlags` | 排除含指定异常目标 |
| `0x13` | `bool` | `containSomeAbnormalFlags` | 仅限含指定异常目标 |
| `0x14` | `AbnormalFlag` | `excludeAbnormalFlag` | 排除异常枚举 |
| `0x18` | `AbnormalFlag` | `containAbnormalFlag` | 要求异常枚举 |
| `0x20` | `string[]` | `excludedBuffKeys` | Buff 排除列表 |
| `0x28` | `ActionPurposeMask` | `purposeMask` | 行为目的掩码 |
| `0x2C` | `ProfessionCategory` | `professionMask` | 职业掩码（`NONE` 等价 `ALL`） |
| `0x30` | `bool` | `checkUnitType` | 是否校验单位类型 |
| `0x34` | `UnitTypeMask` | `unitTypeMask` | 单位类型掩码 |
| `0x38` | `bool` | `onlyIgnoreSomeOfTargetFreeCase` | 仅无视特定异常导致的 `TargetFree` |
| `0x3C` | `AbnormalFlag` | `abnormalFlag` | 特定放行异常标记 |
| `0x40` | `AbnormalCombo` | `abnormalCombo` | 特定放行组合异常（如沉睡） |
| `0x44` | `MapLayer` | `m_mapLayer` | 来源地图分层 |
| `0x48` | `SideType` | `m_sourceSide` | 来源阵营 |
| `0x54` | `SideType` | `m_targetSideMask` | 解析后的目标阵营掩码 |
| `0x58` | `KeyValuePair<PtrObjRef<Entity>, SourceSnapshot>` | `m_sourceSnapshot` | 来源实体快照（记录 `sourceMotionMode`） |
| `0x68` | `PlayerSideMask` | `m_sourcePlayerSideMask` | 多人/协作玩家阵营掩码 |

### 6.2 核心枚举定义

- **`SideType`（`L376827`）**：`NONE = 0, ALLY = 1, ENEMY = 2, BOTH_ALLY_AND_ENEMY = 3, NEUTRAL = 4, ALL = 7`
- **`MotionMode` / `MotionMask`（`L1519082` / `L1519092`）**：`MotionMode: WALK = 0, FLY = 1`；`MotionMask: NONE = 0, WALK_ONLY = 1, FLY_ONLY = 2, ALL = 3`
- **`EntityCategory`（`L376841`，`[Flags]`）**：`NONE = 0, DEFAULT = 1, TRAP_OR_ITEM = 2, OBSTACLE = 4`
- **`ActionPurposeMask`（`L377028`）**：`NONE = 0, DAMAGE = 1, HEAL = 2, EP_DAMAGE = 4, EP_HEAL = 8`
- **`ProfessionCategory`（`L1519379`，`[Flags]`）**：`NONE = 0, WARRIOR = 1, SNIPER = 2, TANK = 4, MEDIC = 8, SUPPORT = 16, CASTER = 32, SPECIAL = 64, TOKEN = 128, TRAP = 256, PIONEER = 512`（`ALL = 1023, CHARACTER = 639`）

### 6.3 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)；`TargetValidator` 全量 42 个条件子类的 `Validate` RVA 见 §2.4 目录表。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `ObjectManager::OnFixedUpdate` (`0x95B5B0`)<br>`ObjectManager::OnLateFixedUpdate` (`0x95B7E0`) | 逻辑帧前序更新调度<br>逻辑帧后置更新与对象状态推进 |
| §2.1 | `TargetSelector::FindTargets_DISPOSE` (`0xA98400`)<br>`TargetSelector::ValidateTarget` 实例 (`0xA98810`)<br>`TargetSelector::ValidateTarget` 静态 (`0xA98C90`) | 目标检索主入口<br>实例校验入口<br>`MapLayer` / `HitRange` / `CAMOUFLAGE` 三步短路检查 |
| §2.2 | `Entity::get_isTargetFree` (`0x74A330`)<br>`Entity::isTargetFreeWithImmuneFlag` (`0x74CA80`)<br>`Entity::get_isHidden` (`0x749610`)<br>`Entity::get_isCamouflage` (`0x748E70`)<br>`Entity::_OnAbnormalFlagDirty` (`0x743630`)<br>`Entity::_UpdateAbnormalPresentSeq` (`0x744160`)<br>`Entity::isStillMotionTargetFreeWithImmuneFlag` (`0x74C820`)<br>`Unit::get_isHidden` (`0xB4ED90`)<br>`BlockedBaseSelector::ValidateTargetFree` (`0xA38BA0`)<br>`AbstractAnimatedAbility::get_canSelectCamouflageTarget` (`0xFC1740`) | 不可选中总控属性<br>计入 `TARGET_FREE / INVINCIBLE / INVISIBLE / TOWER_TARGET_FREE`<br>`HIDDEN \|\| INVINCIBLE` 聚合<br>迷彩状态读取<br>异常标志标脏转发（仅追踪 `GROUND_BOUND` 与 `LEVITATE`）<br>`0 → 1` 上升沿单调序号锁（仅槽位为 `0` 时分配自增序号，断开归 `0`）<br>比较 `m_groundBoundPresentSeq (+0xA0)` 与 `m_levitatePresentSeq (+0xA8)` 裁决行动模式<br>被阻挡/显形时直接返回 `false`<br>忽略 `TargetFree` 时仅拦截 `isInvincible`<br>溅射/全类型能力迷彩放行 |
| §2.3 | `TargetOptions::Init` (`0xA978D0`)<br>`TargetOptions::VerifyTarget` (`0xA97AF0`)<br>`TargetOptions::_VerifyAdvanced` (`0xA97F70`)<br>`BattleUtil::VerifyTarget` (`0xB70DE0`)<br>`BattleUtil::VerifyTargetWithPlayerSide` (`0xB70CE0`)<br>`BattleUtil::CheckEntityUnitType` (`0xB6D9B0`)<br>`BattleUtil::ConvertSideType` (`0xB6E8D0`)<br>`BattleUtil::CheckTokenWithSameHostRelationship` (`0xB6E0E0`) | 选项初始化<br>基础三元组校验入口<br>7 步短路高级过滤流程<br>原生路径忽略 `playerSideMask`，仅校验行动模式与实体分类<br>先验 `PlayerSideMask` 再验行动模式与实体分类<br>`CHARACTER(1)` 放行召唤物与装置；`ALL(7)` 对 `null` 恒返回 `true`<br>非空源对 `NEUTRAL`/`NONE` 落入 `default` 展开为 `ALL=7`<br>直接比对 `tokenOrHostUid` 相等，未校验 `!= 0` |
| §2.4 | `Entity.HitRangeManager::Register` (`0x760220`)<br>`Entity.HitRangeManager::Unregister` (`0x760490`)<br>`Entity.HitRangeManager::IsInHitRange` (`0x75F9B0`)<br>`Entity.HitRangeManager::IsTargetIn` (`0x75FF40`)<br>`Entity.HitRangeManager::IsInTileHitRange` (`0x75FC90`)<br>`TargetValidator::SetData` (`0xADC7A0`)<br>`TargetValidator::Validate` (`0xADC890`)<br>`ProjectileValidator::VerifyTarget` (`0xAD7FD0`) | 注册 `IHitRangeProvider`<br>注销 `IHitRangeProvider`<br>命中范围总体校验<br>目标实体命中范围校验<br>地块命中范围校验<br>校验器数据注入<br>独立校验器核心虚方法<br>独立弹道校验器入口 |
| §3.1–3.2 | `Entity::get_tauntLevel` (`0x74C430`)<br>`Entity::TryGetHatredOffset` (`0x742300`)<br>`Act56Side` 仇恨偏移实现 (`0x877320`)<br>`Enemy::get_hatred` (`0xAF79E0`)<br>`Enemy::get_distToExit` (`0xAF7130`)<br>`Character::get_hatred` (`0xACB5A0`)<br>`Character::UpdateHatred` (`0xAC3FD0`) | 读取 `TAUNT_LEVEL (20)` 嘲讽等级<br>汇总 `IHatredOffsetProvider` 动态偏移<br>具体关卡活动仇恨偏移提供者<br>合成 `Clamp(distToExitTerm) + tauntLevelTerm + hatredOffset`<br>寻路游标提供的终点剩余距离<br>我方单位仇恨值读取<br>我方默认仇恨精确公式（`s_buildCountInOneFrame` 同帧递增与 `[0, TAUNT_LEVEL_HATRED_GAP]` 钳制） |
| §3.3–3.4 | `FilterUtil::Filter` (`0xA73030`)<br>`FilterUtil::FilterWithFilterByPriorCompFunc` (`0xA72AF0`)<br>`FilterUtil::Filter<TEntity>` (`0x47BB260` / `0x47BB890`)<br>`FilterUtil::_Filter_HatredDes` (`0xA79B00`)<br>`FilterUtil::_GetWeightSmallEnoughGap` (`0xA7CE60`)<br>`FilterUtil::_Filter_HatredDesBlockedFirst` (`0xA77E50`)<br>`FilterUtil::_Filter_HatredDesUnblockedFirst` (`0xA798B0`)<br>`FilterUtil::_Filter_HatredDesBlockedByOwnerFirst` (`0xA77BF0`)<br>`Character::get_isInCombat` (`0xACBE20`)<br>`Enemy::get_isInCombat` (`0xAF8780`) | `ALL(0)` 全量保底、单/双权重表路由与泛型排序分发<br>128 全量次主键预排 + 第一主键稳定冒泡 + 末端 `Shrink`<br>单权重 / 双权重泛型排序引擎<br>返回 `-target.get_hatred()` 实现降序排前<br>距离（6）、仇恨（8）、默认（69）三档容差精确映射<br>非 `Unit` 剔除与 `Unit.get_isInCombat()` 交战优先双权重编码<br>非 `Unit` 剔除与 `Unit.get_isInCombat()` 未交战优先双权重编码<br>不剔除非敌单位且仅自身阻挡优先双权重编码<br>`Character` 交战态（正在阻挡敌人）覆写实现<br>`Enemy` 交战态（被阻挡）覆写实现 |
| §3.6 | `FilterUtil::CollectLocatedCharacterLinkedWithTarget_DISPOSE` (`0xA718A0`)<br>`FilterUtil::_Filter_HpRatioAscCreatedTimeDesFirst` (`0xA7A4F0`)<br>`FilterUtil::_Filter_BlockCntAscCreatedTimeDes` (`0xA75750`)<br>`FilterUtil::_Filter_HpRatioAscDistToSourceAsc` (`0xA7A610`)<br>`FilterUtil::_Filter_MagicResistAscDistToSourceAscFirst` (`0xA7B890`)<br>`FilterUtil::_Filter_PathDistToSourceAsc` (`0xA7C510`)<br>`FilterUtil::_Filter_DirectionalDistToSourceAsc` (`0xA763D0`)<br>`FilterUtil::_Filter_Haak_Only_ForwardFirstManhattanAsc` (`0xA77790`)<br>`FilterUtil::_Filter_HatredDesInvisibleFirst` (`0xA78D90`)<br>`FilterUtil::_Filter_EpSanityDes` (`0xA771D0`)<br>`FilterUtil::_Filter_EpWaterDes` (`0xA77320`)<br>`FilterUtil::_Filter_EpMinAscHpRatioAscFirstNotAllFull` (`0xA76FE0`)<br>`FilterUtil::_Filter_HpRatioAscEpMinAscFirstNotAllFull` (`0xA7A760`)<br>`FilterUtil::_Filter_HpRatioAscContainsStatusResistableBuff` (`0xA7A380`)<br>`FilterUtil::_Filter_AmmoNotFullCreatedTimeDesFirst` (`0xA75050`)<br>`FilterUtil::_Filter_HpRatioNotFullAscFlyFirst` (`0xA7AC60`)<br>`FilterUtil::_SecondFilterInExtraMode` (`0xA7CFF0`)<br>`FilterUtil::_SecondFilterInSandBox` (`0xA7D0E0`) | 8 邻域连通 DFS 漏将 `mainTarget` 加入 `visited`/`result`<br>`39`/`61`/`78`/`79` 主次键与 `*_FIRST` 命名颠倒<br>`76` 硬编码 `WALK(0)` 且丢弃不可达 `bool` 返回值<br>`13` 背后半平面 `< 0` 静默剔除<br>`21` 共线注入 `(-10 - tauntLevel) * K`<br>`24` 二次剔除非隐匿不可选中且不含迷彩<br>`32`/`60` 倒计数槽方向（`SANITY`/`WATER`）<br>`37`/`38` 元素爆发恢复期强覆写 `maxEp`<br>`43` 强制校验 `hpRatio < 1.0` 剔满血<br>`66` `0/1` 二值优先且要求 `isAffecting`<br>`75` 查 `Character.blockMode == FLY`<br>生息演算 `SandboxResTrap` 权重覆写为 `DEFAULT_MAX_WEIGHT + manhattan` |
| §4.1–4.3 | `RangeSelector::DoFindTargets_DISPOSE` (`0xA91090`)<br>`RangeSelector::FindTiles` (`0xA914C0`)<br>`RangeSelector::_PostFilterViaGameMode` (`0xA922A0`)<br>`AdvancedSelector::OnPostFilter` (`0xA33070`)<br>`AdvancedSelector::_CompareEntityTauntLevel` (`0xA33B80`)<br>`AdvancedSelector::ValidateTarget` (`0xA338A0`)<br>`AdvancedSelector::_UpdateTargetOptionsByBlackboard` (`0xA33E10`)<br>`SecondaryFilterAdvancedSelector::OnPostFilter` (`0xA92B00`)<br>`BlockedSelector::DoFindTargets_DISPOSE` (`0xA69900`)<br>`BlockedSelector::ValidateTarget` (`0xA6A6C0`)<br>`BlockedOrAdvancedSelector::DoFindTargets_DISPOSE` (`0xA39950`)<br>`BlockedOrAdvancedSelector::ValidateTarget` (`0xA3A060`)<br>`BlockedOrAdvancedSelectorWithRestPostSort::OnPostFilter` (`0xA39180`)<br>`BlockedAndAdvancedSelector::DoFindTargets_DISPOSE` (`0xA38370`)<br>`BlockedAndAdvancedSelector::ValidateTarget` (`0xA389B0`)<br>`BlockedTargetAdvancedSelector::OnPostFilter` (`0xA6AC40`) | 范围目标检索<br>范围地块检索<br>游戏模式后置过滤<br>排己、输入目标作参照源与嘲讽第一主键分流<br>嘲讽等级降序比较器<br>通用选择器校验<br>按 `_targetOptionHookedKeys` 覆写选项<br>多目标原地交换前置、单目标存在即剔除回退与 `StableBubbleSort`<br>读取 `IBlocker.blockedEnemies`<br>阻挡选择器目标校验<br>阻挡名额钳制、阻挡优先提前返回与范围补位<br>阻挡或范围校验<br>补位候选 Tag 优先、Buff 排除、异常优先与嘲讽级联排序<br>阻挡与范围交集检索<br>阻挡与范围交集校验<br>剔除未阻挡目标、自身召唤物阻挡优先与末端二次截断 |
| §4.4–4.5 | `GroupSelector::DoFindTargets_DISPOSE` (`0xA7D470`)<br>`GroupSelector::OnPostFilter` (`0xA7D720`)<br>`ParallelGroupSelector::DoFindTargets_DISPOSE` (`0xA8EFD0`)<br>`ChainedSelector::DoFindTargets_DISPOSE` (`0xA6E8C0`)<br>`ChainedSelectorUtil::FindNearestTarget` (`0xA6BDE0`)<br>`ChainedSelectorWithFilter::DoFindTargets_DISPOSE` (`0xA6C2D0`)<br>`NearestRangeSelector::_CompareTarget` (`0xA81470`)<br>`TileSelector::ValidateTile` (`0xAA2DB0`)<br>`TileSelector.Options::Verify` (`0xA9F0B0`)<br>`TileSelector::_DoCheckTileHitRange` (`0xAA4320`)<br>`TileSelector::CheckEnemies` (`0xAA1830`)<br>`TileSelector::_CheckEntities` (`0xAA3110`)<br>`TileSelector::OnPostFilter(List<Tile>)` (`0xAA1A90`)<br>`TileSelector::_DoFilter` (`0xAA4560`)<br>`TileSelector::_CheckHatredEnemyOnTile` (`0xAA3210`)<br>`TileSelector::_CheckHatredEntityOnTile` (`0xAA35C0`)<br>`TileSelector::<_SortTiles_DistDesFrontFirst>b__118_0` (`0xAA2210`)<br>`TileSelector::_SortTiles` (`0xAADA80`) | 组合选择器聚合检索<br>组合去重与全局截断<br>子选择器并集去重 / `_passOnlyIfSatisfyAll` 交集过滤与全局后排<br>逐跳动态圆心最近选敌、最大跳数修正器与断链<br>按跳数圆心查找最近下一跳目标<br>起跳格干员起链与 `freeJump` 抵消循环计数传导<br>距离升序 → 仇恨降序 → 实例序号升序三级决胜<br>前置发起者侧 `owner.IsTargetInHitRange` 校验（受 `_ignoreHitRange` 门控）与 `Options.Verify`<br>地块可部署性/通行性/高台校验<br>目标侧 `ITileHitRangeProvider` 校验（受 `_checkTileHitRange` 门控，仅由 `CheckEnemies`/`_CheckEntities` 调用）<br>敌人列表校验（调用 `VerifyTarget` 与 `_DoCheckTileHitRange`）<br>实体列表校验（调用 `VerifyTarget` 与 `_DoCheckTileHitRange`）<br>6 步地块后过滤管线（黑名单、排己格、主过滤、额外级联、常驻排序、超限末端洗牌截断）<br>48 种地块过滤大 `switch`（随机兜底、直线前方、拥挤度双权重与技能特化）<br>取 `-hatred` 后按 `>` 聚合取同格最低仇恨敌人（不经 `VerifyTarget`/`isTargetFree`/`_DoCheckTileHitRange`）<br>取 `-hatred` 后按 `>` 聚合取同格最低仇恨实体（不经 `VerifyTarget`/`isTargetFree`/`_DoCheckTileHitRange`）<br>先夹角升序后距源降序；左入参 `tileX` 仅减 `owner.x`、右入参 `tileY` 同时减 `owner.x`/`.y`<br>6 种 `TileSortType`（`LegacySort`、`StableBubbleSort` 与先洗牌后稳定排序） |
