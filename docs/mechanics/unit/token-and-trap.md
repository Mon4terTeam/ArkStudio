# 召唤物、装置与友方机制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[实体体系与单位状态机](./entity-and-states.md) · [敌人机制](./enemy.md) · [费用、待部署区与再部署](../stage/cost-and-deck.md) · [阻挡机制与重平衡](../map/blocking.md) · [可选性与索敌仇恨](../targeting/target-selection.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

《明日方舟》战斗场上除了常规干员与敌方单位，还存在三类高频登场的非干员单位：**干员召唤物**（`token_*`）、**地图装置与站桩 NPC**（`trap_*`）以及**可沿路径行动的我方 / 中立单位**（如护送平民、友方剧情单位与特殊中立目标）。这三类单位在客户端底层分属两条继承分支：不具备寻路移动能力的召唤物与机关挂接在 `Character → Token → Trap` 链路上，复用干员的部署、状态机与技能框架；而需要在地图上按路线行进的非干员单位，则统一以具备移动控制器与路径游标的 `Enemy` 为底座，借助阵营位掩码与配置规则接入战局。

![召唤物、地图装置与可行动友方单位概览](../diagrams/unit-token-and-trap.svg)

---

## 1. 干员召唤物（`Token`）机制

### 1.1 定位、继承体系与基础规则

干员召唤物由干员携带入场或经技能、天赋生成，在底层以 `Torappu.Battle.Token`（继承自 `Character`）作为标准基类。由于直接继承 `Character`，召唤物完整共享常规干员的状态机（待机、攻击、阻挡近战、技能、异常受控等）、属性管线与 `UnitMode` 多形态体系，但同样不包含路径移动组件，部署后固定驻守于所在格点。

与常规干员相比，`Token` 体系在基础规则上有四项核心差异：
- **默认撤退零返费**：`Token` 覆写了 `get_allowWithdrawGainCost()` 恒返回 `false`，屏蔽了 `Character.Withdraw` 中的费用返还流程（详尽撤退返费公式见 [费用、待部署区与再部署](../stage/cost-and-deck.md)）。
- **独立的部署位占格开关**：召唤物是否消耗干员部署上限，由预制体字段 `Character._occupiedRemainingCharacterCnt`、运行时修饰标志 `m_dontOccupyDeployCnt` 与基础占格体积 `m_originRemainingChrCntVolume` 共同控制。强站场战斗召唤物（如 Mon3tr、麦哲伦无人机、令的“弦惊”）通常设为占 `1` 个部署位；陷阱、诱饵与纯辅助衍生物（如罗宾夹子、夜莺幻影、维什戴尔“魂灵之影”）则设为不占部署位。
- **出生初始化类别（`Token.OnBorn`）**：召唤物落地出生时，`Token.OnBorn` 将预制体序列化的初始实体分类 `_category` 写入运行时可变字段 `m_category`，随后调用 `Character.OnBorn()`；地块属性改写不在此函数中执行，而是由地块入格注册与形态切换流程驱动。
- **少数特例的根类选择**：并非所有 `token_*` 预制体都以 `Token` 为根类。例如夜莺“幻影”（`token_10003_cgbird_bird`）直接挂载 `Character` 根类；而缪尔赛思的“流形”（`token_10030_mlyss_wtrman`）直接以 `RallyPoint`（继承 `Trap → Token`）为根类，从而原生具备假死留场与切换形态重新复制的能力。

### 1.2 宿主绑定与退场联动

玩家在实战中熟悉“干员撤退或被击倒后，待部署区的召唤物卡锁死，场上的召唤物往往也会随之离场”。在客户端底层，宿主与召唤物的关系由**数据关联、手牌锁闭与在场动作驱动**三层机制分别承接：

1. **数据与实例查找（`Character.FetchHost`）**：
   - 卡牌与实体数据层通过 `BattleCharacterData.isToken`、`tokenOrHostKey` 与 `tokenOrHostUniqueId` 建立双向引用。
   - 运行时召唤物调用 `Character.FetchHost()` 查找宿主时，引擎遍历 `BattleController.instance.unitManager.characters`，排除 `null` 与 `isToken == true` 的条目，返回首个满足 **`candidate.tokenOrHostUid == this.cardUid`** 的干员实例；若宿主已离场不在活跃列表中，则返回 `null`。反向查找归属召唤物则使用 `Character.FetchTokenOrHost`。
2. **待部署手牌锁闭（`Deck.TokenCard.OnHostRecycled`）**：
   - 当宿主干员撤退或阵亡回收时，手牌层回调 `Deck.TokenCard.OnHostRecycled()`。该函数并不直接修改卡牌状态枚举，而是仅执行 **`this.m_hostIsAlive = false`**，由手牌可用性属性统一阻止部署；待宿主再次部署入场后，再由 `OnHostSpawned()` 解除锁闭。
3. **在场召唤物的随宿主退场机制**：
   - `Token` 基类**没有**硬编码的 `killWithHost` 字段，在场召唤物不会由引擎自动无条件销毁，而是由宿主干员的能力或天赋在退场事件中显式调用动作节点执行：
     - **`Nodes.KillTokens`**：调用 `Character.FetchTokenOrHost` 收集归属单位（单次收集硬上限 `128`），按可选的 `_checkContainsBuff` 与 `_checkModes` 过滤后，对目标逐一执行 `Entity.Suicide`（静默忽略护盾类拦截）；例如罗宾退场时通过 `die_to_kill_token` 清除场上夹子。
     - **`Nodes.WithdrawTokens`**：同样收集上限 `128` 的归属单位，仅对 `Token` 实例按可选 Buff 过滤后调用 `Character.Withdraw`（透传 `_switchToDeadState`、`_force`、`manual: false` 与日志标志）；例如凯尔希退场时经 `kalts_t_withdraw_token` 强制撤回 Mon3tr。
     - 召唤物自身也可以在能力条件中调用 **`Nodes.IsSummonerAlive`**，主动检测宿主是否仍在场以触发惩罚、自毁或状态切换。

### 1.3 受疗规则、索敌避让与实体分类（`EntityCategory`）

同样是我方召唤物，为何 Mon3tr 只能被凯尔希治疗、多数召唤物吃不到仅限干员的团队光环、而罗宾夹子既不会被敌人普攻打碎也不需要挂无敌？这些差异统一由选敌器 `TargetOptions`（`VerifyTarget` / `_VerifyAdvanced`）的多重掩码门控决定（详见 [可选性与索敌仇恨](../targeting/target-selection.md)）：

- **职业掩码天然区隔干员与召唤物**：在 `ProfessionCategory` 位掩码中，8 大常规干员职业的并集 `ProfessionCategories.CHARACTER = 639`（`0x27F`）**天然排除了 `TOKEN (128)` 与 `TRAP (256)`**。因此凡是限定了干员职业掩码的增益光环或治疗，都会自动跳过召唤物，除非技能显式开放 `TOKEN` 掩码或将 `professionMask` 置为 `NONE (0)`（不限职业）。此外部分技能还会开启 `checkUnitType` 校验 `UnitTypeMask`（`CHARACTER = 1`、`ENEMY = 2`、`TOKEN = 4`）。
- **治疗豁免（`HEAL_FREE`）与定向穿透**：当技能意图 `purposeMask` 包含 `HEAL (2)` 时，只要目标携带 `AbnormalFlag.HEAL_FREE (7)`，常规医疗都会将其排除。例如 Mon3tr 常驻 `mon3tr_c_healfree` 挂载 `HEAL_FREE`，但凯尔希的普攻与三个技能的 `RangedHeal` 均开启了 **`_ignoreHealFree = 1`** 并搭配 `TokenOrAdvancedSelector`，从而实现“仅凯尔希可单向治疗 Mon3tr”。
- **利用 `EntityCategory` 自然避开敌方索敌**：客户端用 `EntityCategory` 将实体分为 `DEFAULT (1)`、`TRAP_OR_ITEM (2)` 与 `OBSTACLE (4)` 三类。以罗宾的“夹子”（`token_10013_robin_mine`）为例，它身上**并未**挂载 `TARGET_FREE` 异常状态，而是直接将预制体根部的 `_category` 设为 **`TRAP_OR_ITEM (2)`**。由于常规敌方普攻选择器仅筛取 `_targetCategory = DEFAULT (1)`，夹子便天然不会被敌人视作攻击目标。同时，罗宾夹子预制体的手牌策略实为 `_cardPolicy = DEFAULT (0)`，其多发堆叠与充能上限由配置表的 `MaxDeckStackCnt`（精 0/1/2 分别为 `5 / 7 / 9`）、宿主天赋初始发放及宿主 `CastTokenSkill`（`_stopSpWhenTokenIsFull = 1`）协同驱动。

### 1.4 叠放部署（`OverlapLike`）与合体机制对比

游戏中存在两类视觉上都像“往场上已有单位上叠加或融合”的玩法，但在客户端底层分属两条截然不同的实现路径：

#### 路径 A：真叠放部署管线（`OverlapLike`）

允许玩家把一张卡直接拖放到已有干员或装置所在格上，**不生成新的独立实体**，而是将 Buff 或镜像效果注入格上既有目标，整个过程经过四段协同管线：

1. **地块准入（`Tile.VerifyOverlap`）**：校验地块开放叠放标志 `m_enableOverlap` 与手动限制 `m_onlyManuallyOverlap`（若限制仅手动叠放，则要求 `spawnManually == true`；同格槽位上限不在此函数内判定）。
2. **目标匹配（`BuildCondition.OverlapOptions.VerifyOverlap`）**：首先要求 `source != null` 且 `m_isOverlapTakeEffect == true`。方法内部维护局部布尔累加器，**初值为 `0`**：
   - 在原生代码中，若未开启 `_isAllConditionOR`（即配置为 `AND` 组合），后续各项正条件均与 `0` 做按位与而恒为假；只有开启 `_isAllConditionOR == true` 时，正条件才会按“或”规则累加通过；
   - 依次校验三组正条件：① 宿主/召唤物血缘关系（`target.tokenOrHostUid == source.uniqueId || target.cardUid == source.tokenOrHostUniqueId`）；② 源 ID 白名单与动态引用计数表（`_verifySourceIds`、`m_additionalSourceIdRefCounts`、`m_additionalSourceUidRefCounts`）；③ 源职业掩码（`BattleUtil.CheckProfessionMask`）；
   - 最后执行排除黑名单（`_excludeSourceIds` 与 `m_additionalExcludeSourceIds`），**不受 OR/AND 影响，命中即一票否决**。
3. **成功注入与回调（`Token.OnEntityOverlapLikeOperationSucceed`）**：复核地块与朝向合法性后，不创建新单位，而是从 `_willBuildOverlapBuffSource` 取出 `GetActiveBuffs()`，基于 `data.trait` 构造黑板；若开启朝向写入（`assignDirectionToBB`），则向黑板写入 `"direction"` 键值。随后调用 `Entity.AddBuffs` 将这批 Buff 挂载到格上既有单位 `targetTile.GetCharacter()`，并在 `spawnDetailsTracker` 中标记 `isOverlapLikeOperation = true` 及可选的新手牌状态（`_updateCardStateAfterOverlapLikeSpawn` / `_newCardStateAfterOverlapLikeSpawn`）。必须至少成功挂载 `1` 个 Buff 才判定操作成功。典型如集结点装置**空壳（`trap_221_ftshad`）**，通过监听 `ON_ENTITY_WILL_OVERLAP (64)` 将叠放其上的干员属性、攻击范围与朝向镜像复制到场上另一具空壳。
4. **手牌结算（`Deck._DealWithOverlapLike`）**：确认 `isOverlapLikeOperation == true` 后，若未开启 `ignoreRespawn`，调用 `card.Draw` 扣减可用次数并走抽牌/再部署计时；随后调用 `FinishCardBuffsOnSpawned` 与 `FinishDeckBuffsOnSpawned` 清理本次部署消耗的卡牌与卡组单次 Buff，并通知手牌栏刷新。

#### 路径 B：落地触发型合体（以令的“弦惊”为例）

令的 3 技能召唤物“弦惊”（`token_10020_ling_soul3`）**并未**启用 `isTryingOverlapCharacater` 叠放管线。它的双龙合体采用落地自动检索融合实现：
- 新部署的小龙处于 `Default` 形态（持有 `ling_soul3_default`），落地触发 `ON_OWNER_BORN (12)` 激活 `Evolution_Trigger`（`AbilityFirstSucceedGroup`）；
- 优先搜索同宿主且持有 `ling_soul3_default` 的另一条小龙（若不在默认规则内，则备选在 `x-5` 范围内查找面向自己的另一条小龙）；
- 命中后调用 **`Nodes.TransferRemainingCharacterCntVolume`**，将自身占用的 `1` 个部署位配额转移并累加到目标小龙身上，使合体后的大龙总计占用 **`2` 个部署位**（退场时一并返还 `2` 个部署位）；与此同时，目标切换至 `Evolution` 形态并全满回血，新落地的小龙挂载 `ling_soul3_evolution_die` 退场并触发令的天赋回技力与加攻。

### 1.5 静态阻挡道具召唤物（`PropLikeStaticBlockToken`）

`PropLikeStaticBlockToken` 直接继承自 `Token`，用于具备独立阻挡检索与严格受击计数的静态阻挡型召唤物，其核心机制由两项覆写构成：

- **独立寻阻与满血重置（`_SearchBlockee`）**：在未完成检查或强制刷新时，先解除并清空全部旧阻挡关系、将动态阻挡计数 `m_blockCnt` 归零；若自身非 `isBlockFree`，先执行 `hp = hp + maxHp`（配合上限钳制回满血量），再通过 `FilterUtil.FilterWithVolumne_DISPOSE`（最大容量 `128`）结合 `_CheckBlockable` 筛选可阻挡敌人，累加 `enemy.blockVolume` 至 `m_blockCnt` 并逐一注册阻挡。
- **极端排他的受击过滤（`DoApplyModifier`）**：
  - 非 `HP (0)` 类型修饰器中，**仅放行元素损伤 `EP (5)`**，其余（如 `SP`）直接返回 `false`；
  - 对 `HP (0)` 修饰器，先要求来源必须是 `Enemy` 且**正处于自身 `blockedEnemies` 阻挡列表内**——这意味着我方治疗、环境伤害、非敌人来源以及未被其阻挡的远程/近战敌人攻击都会被完全免疫；
  - 通过校验的负向伤害（`finalDelta < 0`）无视原始伤害值，统一执行固定 **`-1`** 扣血，并将 `modifier.realDelta` 覆写为 `-1`。

### 1.6 典型召唤物样本对照

| 召唤物（客户端 ID） | 根类与占格 / 堆叠 | 索敌与治疗特征 | 核心机制与宿主联动 |
| --- | --- | --- | --- |
| Mon3tr（`token_10002_kalts_mon3tr`） | `Token`｜占 `1` 位、`UNIQUE (1)`、再部署 `35/30/25s` | 常驻 `HEAL_FREE`，仅凯尔希借 `_ignoreHealFree = 1` 单向治疗 | 不在凯尔希攻击范围内时 `kalts_t_1[def_zero]` 使防御最终乘算归零；宿主退场时经 `WithdrawTokens` 撤回；非撤退击倒触发真伤晕眩亡语并经 `RechargeToken` 返卡 |
| “弦惊”（`token_10020_ling_soul3`） | `Token`｜初始占 `1` 位、合体占 `2` 位、`DEFAULT (0)` | 常规近战可受疗，`DEFAULT (1)` 类别 | 不走 `OverlapLike`，落地 `ON_OWNER_BORN` 触发 `Evolution_Trigger`，借 `TransferRemainingCharacterCntVolume` 合并双龙部署位并切入 `Evolution` 形态 |
| 流形（`token_10030_mlyss_wtrman`） | **`RallyPoint`**｜高低台均可、占 `0` 位、可撤回 | 初始 `TRAP_OR_ITEM (2)` 不可阻挡，复制后切回 `DEFAULT (1)` | 主动技 `CastSkillWithSuspendable` 可复制待部署区干员（近战偷攻防，远程攻满 `10` 次生无敌分身）；归零前拦截 `ON_BEFORE_TRY_SET_HP_ZERO` 退回假死充能态并保留 `16` 个核心 Buff |
| 罗宾“夹子”（`token_10013_robin_mine`） | `Token`｜占 `0` 位、`DEFAULT (0)`、`MaxDeckStackCnt = 5/7/9` | 无 `TARGET_FREE`，靠 `_category = TRAP_OR_ITEM (2)` 自然避开敌方普攻 | 禁落于敌占格（`_excludeOccupiedByWalkEnemy = 1`）；触发 `AdvancedSelectorBaseOnOwnerTile` 束缚/推击后挂 `robin_token[withdraw]` 自撤；宿主退场时 `KillTokens` 清场 |
| 夜莺“幻影”（`token_10003_cgbird_bird`） | **`Character`**｜占 `0` 位、阻挡 `0` | 嘲讽 `TauntLevel = 1`、`75` 法抗、`30%` 物闪、常驻 `HEAL_FREE` | 直接以干员基类组装的纯诱饵单位，落地后挂载周期掉血每秒自损 `3%` 最大生命，专职吸引敌方远程与法术火力 |
| 麦哲伦无人机（`token_10005_mgllan_drone1`） | `Token`｜高低台均可、占 `1` 位、`DEFAULT (1)` | 常驻 `DISARMED`（不普攻），落地自带 `12/14/20/22s` 隐匿 `INVISIBLE` | 宿主开技能时经全局光环派发 `switch_mode` 切入输出形态，技能结束时由宿主触发无人机自回收并返还部署卡 |
| 魂灵之影（`token_10035_wisdel_wward`） | `Token`｜高低台均可、占 `0` 位、`MaxDeckStackCnt = 1` | 常驻 `HEAL_FREE`，自身向周围 `8` 格符合条件友方提供 `CAMOUFLAGE`（迷彩） | 仅可部署于维什戴尔攻击范围内（`limitByHostAttackRange = 1`）；主动技用 `AdvancedSelectorWithHostOrTokenRange` 借用宿主攻击范围索敌挂残影，技能结束随机回 `0–2` 点 SP |

---

## 2. 地图装置与站桩 NPC（`Trap` 体系）

### 2.1 `Trap` 继承体系与 6 个直接派生子类

地图装置与各类站桩机关在底层统一继承自 `Torappu.Battle.Trap`（继承链：`Character → Token → Trap`）。`Trap` 在 `Token` 的基础上扩展了装置专属控制字段：独立撤退开关 `_withdrawable` 与 `_ignoreParentWithdrawable`、装置阻挡半径平方 `_blockRadiusSquare`、组合筛选标签 `_filterTag`、技力条四态显隐开关、跨地块技力同步 `_syncSpViaTiles` 与集合 `m_syncSpList`、方向关联的受击范围格 `_hitRangeId` / `m_hitRangeGrids`、永久免阻挡优化 `_alwaysBlockFreeOptimize`、自定义初始血量比例 `_customInitHpRatio`、自定义回收延迟 `_customRecycleDelay` 以及运行时可变阵营 `m_sideType`。

在初始化入口 `Trap.OnInit` 中，引擎首先调用 `Character.OnInit`，将 `m_sideType` 初始化为 `Token.get_initSideType()`；随后若开启 `_syncSpViaTiles` 则建立绑定地块的共享技力集合，并在末尾调用 `_ResetHitRangeGrids()` 按当前朝向刷新受击范围网格。

与基础生命周期配套，装置基类还实现了以下两项受击与复位行为边界：
- **方向受击范围双重门控（`Trap.IsInHitRange`，`0xB34220`）**：覆写 `Entity.IsInHitRange(HitRangeOption options)` 执行两级判定——首先校验基类 `Entity.IsInHitRange(options)`，未通过则直接短路返回 `false`；随后检查虚属性 `hitRangeId`，若为空则返回 `true`，否则要求攻击来源格点 `options.pos` 落入随装置当前朝向旋转生成的 `m_hitRangeGrids`（`0x5D8`）集合内方可命中或选中。运行期装置转向时，`Trap.OnDirectionChanged`（`0xB343B0`）在调用 `Character.OnDirectionChanged()` 后会立即执行 `_ResetHitRangeGrids()`（`0xB34F40`）重算旋转受击格。
- **对象池复位边界（`Trap.OnReset`，`0xB348A0`）**：`Trap` 未覆写 `OnFinish` 或 `OnRecycle`，`OnReset` 仅重置 `m_sideType = SideType.NONE (0)`、`fogHideUIFlag = false`、`m_dynamicallyDisableUIHub = false` 并调用基类 `Token.OnReset`，**不会**将自身从共享 `m_syncSpList`（`0x5E8`）中移除或将该引用置空，也**不会**清空 `m_hitRangeGrids`（`0x5D8`）（`m_hitRangeGrids` 依赖下次 `OnInit` 调用 `_ResetHitRangeGrids()` 覆盖；开启 `_syncSpViaTiles` 的装置在回收后其引用仍保留在原绑定组共享的 `m_syncSpList` 中，且 `Trap.SetSpInternal` 遍历同步时不对元素做存活校验）。

客户端中 `Trap` 共派生出 **6 个直接子类**（其中 `BossHudTrap` 另含 1 个二级子类 `GiantTrap`）：

| 直接派生子类 | 核心机制与关键覆写 | 代表单位与定位 |
| --- | --- | --- |
| `BossHudTrap`<br>└─ `GiantTrap`（二级子类） | 实现 `IUseGiantBossInfoPanel` 挂载全屏巨型血条或 SP 预警条；`GiantTrap` 扩展多格占位注册与方向碰撞箱适配（详见 [敌人机制](./enemy.md)） | 伦蒂尼姆城防副炮（`trap_058_gunctrl`）、复仇黑手（`trap_092_vgctrl`）、大型多格生态设施 |
| `MapDependentTrap` | 覆写 `OnAwake`，按当前关卡/地图主题调用 `_CheckNeedToLoadSkin` 与 `_TryLoadSkin` 动态替换 `"Graphic"` 外观预制体 | 障碍物（`trap_001_crate`）、指挥终端（`trap_008_farm`）、L-44“留声机”（`trap_014_tower`） |
| `PropLikeTrap` | 覆写 `DoApplyModifier`：非 `HP` 或正向/零值 `HP`（允许治疗）走基类；任何负向 `HP` 伤害无视来源是否被阻挡，统一固定扣血 **`-1`**（`realDelta = -1`） | 自助饮品机（`trap_246_bigbtle`，配合受击回 SP 累计触发效果） |
| `RallyPoint` | 集结点基类，与 `RallyPointRebornTalent` 联动：`SwitchCategory` 按 `_retainedBuffsWhenDead` 白名单清 Buff，切入 `TRAP_OR_ITEM (2)` 集结态时广播 `ON_RALLYPOINT_DEAD (29)` 并回调地块 `OnRallyPointLikeFakeDeath`；`Withdraw` 在可战斗默认态（`inDefaultMode`）下改为执行 `SetHpInternal(0)` 进假死循环，仅处于集结态（`inRallyPointMode`）时才按撤退类型真正离场 | 空壳（`trap_221_ftshad`）、缪尔赛思“流形”（`token_10030_mlyss_wtrman`） |
| `SandboxResTrap` | 旧版生息演算资源采集点，覆写 `SetHpInternal` 按血量阈值扣减剩余存量并经 `DropItems` 向 `SandboxGameMode` 结算资源掉落 | 早期生息演算采集资源点（如 `trap_409_xbwood`） |
| `SandboxV3ResTrap`（`sealed`） | 新版生息演算资源点，融合 `SetHpInternal` 掉落与可选 `PropLikeTrap` 固定扣血；每次血量归零时若仍有剩余采集次数，挂载 `UNDEADABLE + INVINCIBLE + HEAL_FREE + TARGET_FREE` 进入可恢复不可选中态并产出资源，直至次数耗尽才真正销毁 | 杂木林（`trap_516_xb2wod`）、巨大岩石（`trap_517_xb2stn`） |

### 2.2 交互模式一：路障与地块属性改写

在需要改变地形高度、禁止部署或引导敌人绕路的关卡中，路障类装置通过 `TokenMode` / `TrapMode` 携带的 `Tile.Options` 实时覆写所在格属性，并在退场时按初始快照执行回滚（详细通行图与路线重算链路见 [地图地块、SPFA 寻路与多层地图](../map/map-and-pathfinding.md)）：

1. **部署与形态切换改写（`Tile.RefreshTileOptionsViaToken`、`Tile.RefreshOptionsOnly` 与 `Token.OnSwitchMode`）**：
   - 当装置开启 `_rewriteTileOptions` 时，`Tile.RefreshTileOptionsViaToken` 拷贝当前形态的 `tileOptions`：若未开启 `rewriteTileAdvancedBuildMask`，则保留地块原有的高级建造掩码；若开启 `rewriteTileHeightType` / `rewriteTileHeight`，则直接写入目标高度类型与叠放高度 `m_tokenOverlapHeight`。
   - 随后调用 `Tile.TryUpdateOptions` 校验通行掩码、可部署类型与“全堵路禁令”（受 `_ignoreBlockAnyRoutes` 控制）。一旦检测到放置该路障会堵死全部敌方路径，立即通过事件池广播 **`BattleEvent.ON_BLOCK_ANY_ROUTES (23)`** 并返回 `false` 拒绝更新。
   - 若装置在战斗中切换形态，`Token.OnSwitchMode` 按 `_rewriteTileHeightTypeOnMode` 分支调用 **`Tile.RefreshOptionsOnly`**（`0x91B820`）或重新走 `RefreshTileOptionsViaToken` / `TryUpdateOptions`：`Tile.RefreshOptionsOnly` 会直接以传入的 `Tile.Options` 24 字节全量覆写 `m_cachedOptions` 而不刷新通行图与路线，仅在传入非空 `token` 且启用 `rewriteTileOptions` 时再经 `RefreshTileOptionsViaToken` 同步；若启用 `_setTileGraphicDirtyWhenSwitchMode`，同步刷新地块附加图形与地图可部署脏标记。
2. **退场还原流程（`Tile.OnCharacterFinished` 与 `Tile.RestoreOptionsOnlyViaToken`）**：
   - 路障被拆毁或撤退时，`Tile.OnCharacterFinished`（`0x919970`）内联执行 `OnTokenFinished` 调用 **`Tile.RestoreOptionsOnlyViaToken(token)`**（`0x91C7C0`），随后若单位为 `Trap` 则广播 **`BattleEvent.ON_TRAP_POST_FINISH (59)`**，再依次执行 `OnCharacterLeave` 并将其从 `m_buildSlots` 移除。
   - 在 `RestoreOptionsOnlyViaToken` 中，若装置开启了 `rewriteTileOptions`，引擎先暂存当前的显隐状态、高级建造掩码、通行掩码与可部署类型，随后调用 `RewriteOptions(m_originOptions)` 将地块刷回初始快照并刷新通行图与路线；最后逐项按保留标志（`!rewriteTileAdvancedBuildMask`、`keepCurrentPassableMask`、`keepCurrentBuildableType`）回写 `m_cachedOptions`，并在 `rewriteTileHeightType` 为真时将 `heightType` 还原且把 `m_tokenOverlapHeight` 归零。
   - **`Tile.RestoreOptionsOnlyViaToken`（`0x91C7C0`）通行掩码与流场更新顺序**：当装置启用 `keepCurrentPassableMask`（如障碍物 `trap_001_crate`）时，将 `m_cachedOptions.passableMask` 写回旧值的步骤位于 `RewriteOptions(m_originOptions)` 之后，且不再调用 `Map.UpdatePassableMap` 或 `Map.UpdateRoutes`。若地块在放置装置前曾被其他机制改写过 `passableMask`（与 `m_originOptions.passableMask` 不同），装置退场后会导致地块自身通行属性与全局通行图/SPFA 流场脱同步（且 `rewriteTileHeightType` 还原时不重建 `BoxCollider2D`）。
3. **典型样本——障碍物（`trap_001_crate`）**：
   - 根类为 `MapDependentTrap`，配置 `_sideType = ALLY (1)`、**`_category = OBSTACLE (4)`**、`_withdrawable = 1`、占 `0` 部署位、`BlockCnt = 3`。
   - 其 `TrapMode@Default` 开启 `_rewriteTileOptions = 1` 与 **`_keepCurrentPassableMask = 1`**——它并不把地面格改成绝对禁行墙，而是保留地面可通行掩码，同时启用 **`overrideObstacleLikeMoveCost = 1`** 大幅抬高寻路代价来诱导敌人绕路；并因 `_ignoreBlockAnyRoutes = 0` 禁止彻底封死所有路径，而一旦地形或动态路线使敌人无路可绕，敌人便可行进至箱子前将其视为障碍并攻击摧毁。

### 2.3 交互模式二：主动技能装置与站桩友方 NPC

可点击释放主动技能的地图装置（如指挥终端、蓄电池、各类防卫炮）完全复用了干员的手动技能操作链路：

- **点击释放链路**：玩家选中装置并点击技能按钮，触发 `UICharacterMenuPanel.OnSkillButtonClicked` → `BattleController.PlayerOp_TrigSkill` → `BattleController._OpTrigSkillInternal` → **`Character.OpTrigSkill`**。
- **双分支分派（`Character.OpTrigSkill`）**：确认 `hasSkill` 为真后，检查参数 `triggerKey` 是否等于 **`"skill_retrigger"`**——命中则走再触发/手动关闭分支（校验 `IsOpRetriggerable` 并调用 `RetriggerSkill`），否则走常规触发分支（校验 `IsOpTriggerable` 并调用 `UseSkill`）；执行成功后写入 `BattleLogger.LogManualSkill`。

不同交互强度的装置在技能载体上分化清晰：
- **手控耗费型——指挥终端（`trap_008_farm`）**：根类 `MapDependentTrap`，`_sideType = ALLY (1)`、`_withdrawable = 0`，挂载 `CastSkillWithCost` 主动技能 `sktok_farm`（手动开启、`SpCost = 120`、激活需扣除 `20` 点部署费用），开启后切形态获得高额双抗、每秒回血并将全队部署上限 **`MAX_DEPLOY_COUNT +1`**。装置常驻 `HEAL_FREE + ALLY_TARGET_FREE`，且天赋在 `ON_OWNER_FINISH (4)` 调用 `ModifyLifePoint(-1)`，因此被敌方击毁会直接扣除 `1` 点目标生命。
- **自动无费型——源石祭坛（`trap_011_ore`）**：根类 `Trap`，`_sideType = ENEMY (2)`、`_category = TRAP_OR_ITEM (2)`、常驻 `INVINCIBLE + HEAL_FREE`，改写所在格为仅限飞行通行；挂载自动触发的 `CastSkill`（`sktok_ore`，`SpCost = 7`，无费用消耗），周期性对周围 `x-1` 格敌我双方（`_targetSide = BOTH_ALLY_AND_ENEMY (3)`）造成 `500` 点真实伤害。
- **纯光环无技能型——便携式补给站（`trap_009_battery`）**：无主动技能与技力条，直接借天赋 `AuraAbility` 每 `4` 秒为周边干员回复 `3` 点 SP。
- **站桩友方 NPC——盾卫（`trap_024_npcsld`）与根类对照**：盾卫以 `Trap` 为根类，配置 `_sideType = ALLY (1)`、`_category = DEFAULT (1)`、占 `0` 部署位、`_withdrawable = 0`（不可撤回）、`BlockCnt = 3`，常驻 `HEAL_FREE` 拒绝医疗治疗，并经被动技将嘲讽等级 `TAUNT_LEVEL` 提高 `+1`，以地图预置实例身份复用 `MeleeAttack` 承伤抗线。与之对照，同在装置命名空间下的“猎潮的骑士”（`trap_079_allydonq`）则直接挂载 **`Character`** 根类，配置攻回强力击作为独立站桩友方作战。

### 2.4 交互模式三：阵营夺取与跨地块共享 SP

地图上可被敌我争夺控制权的机关，在客户端中存在**两种不同的阵营切换实现**，同时配套了跨地块技力同步机制：

1. **形态翻转内部选择器（物理阵营不变）——以 L-44“留声机”（`trap_014_tower`）为例**：
   - 留声机为 `MapDependentTrap`，全程保持物理阵营 **`_sideType = ENEMY (2)`**、`_category = TRAP_OR_ITEM (2)` 与 `INVINCIBLE` 无敌状态，**从未调用 `Trap.SwitchSide`**，因此我方干员既不会对其治疗，敌方也不会将其视作普通友方目标普攻。
   - 其技力上限 `100`、初始 `50`、无自然回复；天赋光环以 `professionMask = 767`（全 8 职业干员与召唤物）检测周围我方单位，每秒为其充能 `+1` SP，而敌方相关攻击或机制则扣减 SP。
   - 当技力回满（`spRatio >= 1.0`）时切换至 **`TrapMode@Ally`**，内部将攻击选择器 `_targetSide` 设为 `1`（相对自身 `ENEMY` 的同侧，即攻击敌方）、将治疗选择器 `_targetSide` 设为 `2`（相对异侧，即治疗我方）；当技力归零（`spRatio <= 0.0`）时切换至 **`TrapMode@Enemy`**，两组选择器掩码完全对调（改为攻击我方、治疗敌方）。
2. **真实物理阵营切换（`Trap.SwitchSide` / `Nodes.SwitchSide`）**：
   - 部分较新的机制装置（如 `trap_winfire` 相关交互机关）会在技能或 Buff 动作树中调用 `Nodes.SwitchSide` 触发 **`Trap.SwitchSide(SideType newSide)`**。
   - 若 `newSide != NONE (0)`，该方法改写 `Trap.m_sideType` 并调用 `Unit.SwitchSide` 更新 `BObject.side`、地图层与广播 `ON_UNIT_SWITCH_SIDE`。需要注意，`Trap.SwitchSide` 本身不主动清除旧 Buff 或重算地块属性，相关视觉与索敌联动由新阵营值及事件监听自行完成。
3. **跨地块共享 SP（`_syncSpViaTiles`）**：
   - 当装置开启 `_syncSpViaTiles` 时，`Trap.OnInit` 会调用 `Map.instance.GetBindingTiles(rootTile)` 获取绑定地块组，并让同组内的关联装置**共用同一个 `m_syncSpList` 引用**（若尚无已建集合则新建并加入自身）。
   - 此后当组内任意装置调用 `Trap.SetSpInternal(value, force)` 修改技力时，函数不再仅修改自身，而是遍历 `m_syncSpList` 对全体关联实体统一调用 `Entity.DoSetSpInternal(entity, value, force: false)` 完成跨地块技力同步（同步扩散时 `force` 参数恒传 `false`）。

### 2.5 交互模式四：多格合并与邻接变形机关

针对需要多个独立装置拼接为大型建筑或连通外观的特殊关卡，客户端在全局环境系统下提供了两套专用管理器：

- **多格装置合并（`TrapCompositeManager`）**：监听单位出生事件 `_OnUnitBorn`，当矩形/网格范围内满足 `_filterTag` 条件的原料装置齐备时，触发 **`_CompositeTraps`**。该函数先从最后落地的装置黑板 `m_lastTrap.sharedData.blackboard` 中读取目标卡组 ID `"char_id"`，再遍历 `rangeData.grids`（若 `isRotated` 为真则按方向旋转）求出字典序最小坐标偏移 `minOffset`，以 `rectMapPos - minOffset` 定位主锚点地块；接着在所属卡组中查找目标卡牌，调用 `Deck.SpawnCharacterOrToken(..., freely: true, ignoreAdvancedBuildableMask: true, ignoreHostAlive: true)` 免费生成多格复合大装置，并将全部原料装置转入 `m_removedTraps` 移除。
- **邻接变形拼接（`TransformableTileTrapManager`）**：监听单位出生与退场事件，经 `_DealNeighbors` 按 `PartRule`（邻格偏移、`TargetValidator` 与优先级）检测周边同类或特定装置分布，并调用 `_SwitchMeshChangeableAnimator` 切换网格部件显隐，实现城墙、管道、轨道等自适应无缝拼接外观。

---

## 3. 可行动的非干员我方 / 中立单位（走 `Enemy` 底座）

### 3.1 为什么它们位于 `enemy_database.json`

从第 1、2 章可以看到，`Character → Token → Trap` 整条干员/装置继承链实现了部署、阻挡与地块改写，却**没有**挂载移动控制器（`IMovable`）与路线游标（`DirectionCursor`）。因此，只要一个非干员单位需要在地图上沿预设路线行进——无论是护送关卡里的乌萨斯平民、叙拉古平民、斗士塔露拉、矿工游击队，还是特殊机制里的心烛与阵营对抗单位——客户端一律以 **`Torappu.Battle.Enemy`**（或其专用子类）作为实体底座，并将其基础数值与标签统一存放在 `enemy_database.json` 中。

### 3.2 阵营映射与运行时切换（`SideTypeIndex` → `SideType`）

无论在关卡配置表还是 `enemy_database.json` 中，都不存在显式的 `sideType` 字段。可行动非干员单位的阵营由预制体配置或子类覆写决定，并在初始化时统一转换为位掩码：

1. **初始阵营映射（`Enemy.Init`）**：
   - `Enemy` 在预制体上序列化了索引字段 `_sideTypeIndex`（枚举 `SideTypeIndex`：`ALLY = 0`、`ENEMY = 1`、`NEUTRAL = 2`），经虚方法 `get_sideTypeIndex()` 返回。
   - 单位生成执行 `Enemy.Init` 时，通过 `Misc.IndexConvertToBinaryMask(idx)` 将索引转换为 `SideType` 位掩码：**`0 → 1 (ALLY)`、`1 → 2 (ENEMY)`、`2 → 4 (NEUTRAL)`**，随后传入 `BObject.PreInit` 与 `Entity.Init` 写入 `BObject.side`。
2. **运行时切换阵营（`Nodes.SwitchSide`）**：
   - 战斗中可通过动作节点 `Nodes.SwitchSide` 动态调用 `SwitchSide(side)` 改写实体的阵营归属（支持从黑板 `"value"` 或节点字段 `_sideType` 读取）。
   - 当目标为 `Enemy` 时，该节点还支持两项额外联动：开启 `_alwaysShowEnemyHp` 可令其常驻显示血条；开启 **`_markEnemyKilled`** 会立即调用 `scheduler.MarkEnemyKilled` 将其计为已击杀，并调用 `enemy.MarkUnharmful()` 置为无害。需注意，`Nodes.SwitchSide` 不会改写单位的阻挡阵营掩码 `blockSideMask`。

### 3.3 四大核心交互规则

围绕“可行动的友方/中立单位如何与干员、敌方及保护目标点互动”，客户端底层给出了四条精确边界：

#### 规则 1：为什么我方干员不阻挡护送单位，而部分敌方能与它们交战

阻挡阵营合法性由 **`BlockManager._CheckBlockMask(Entity entity, IBlocker iBlocker)`** 裁决：
- 首先要求 `entity.side != SideType.NONE (0)`；
- 随后按阻挡者类型取出其 `blockSideMask`，执行精确位包含判定：**`(blockSideMask & entity.side) == entity.side`**。

我方干员的 `blockSideMask` 为 `ENEMY (2)`，面对 `ALLY (1)` 或 `NEUTRAL (4)` 阵营单位时按位与结果均为 `0`，因此**我方干员绝不会阻挡护送平民或友方行动单位**，它们可以直接穿过干员防线。至于这些单位会不会被敌方阻挡，则取决于自身是否挂载 `BLOCK_FREE (3)` 以及敌我双方的阻挡掩码配置：
- 乌萨斯平民（`enemy_3001_upeopl`）与斗士塔露拉（`enemy_3002_ftrtal`）均挂载了 `mark_neutral[effect]`（内含 `BLOCK_FREE`），故敌方无法阻挡它们；
- 叙拉古平民（`enemy_3004_speople`）与矿工游击队（`enemy_3010_mcreep`）均未挂载 `BLOCK_FREE`，其中矿工游击队还显式配置了 `enemy_mcreep_able_to_be_blocked` 与 `MeleeAttack`，会与敌方正面近战接敌。

#### 规则 2：为什么常规医疗能治疗 `ALLY` 友方 `Enemy`，而中立单位需要“反向自疗”

在 **`TargetOptions._VerifyAdvanced`** 的逐级门控中，引擎依次检查地图层、排除 Buff、单位类型掩码、阵营免选中（`TARGET_FREE` / `ALLY_TARGET_FREE`）、特定异常状态以及 `HEAL_FREE`，并在末尾对职业掩码（`professionMask`）执行了一项关键分支：
- 当候选目标**不是 `Character`（即目标为 `Enemy`）**且 **`target.side == SideType.ALLY (1)`** 时，直接返回 **`professionMask == 0`（`ProfessionCategory.NONE`）**。
- 这意味着：对于真正处于 `ALLY (1)` 阵营的行动单位，**不限职业的常规医疗（`professionMask == NONE`）可以正常选中并治疗它**；而任何限定了职业（哪怕是包含全体 8 职业干员的 `639`）的光环或治疗技能都会自动将其跳过。

然而在实战样本中，乌萨斯平民、叙拉古平民、斗士塔露拉与矿工游击队在预制体上大多配置为 **`_sideTypeIndex = 2`（`NEUTRAL = 4`）**，常规医疗的 `targetSide = ALLY (1)` 根本无法将其纳入选敌池。为了解决“需要让玩家用医疗干员保住矿工游击队”的关卡设计需求，**矿工游击队（`enemy_3010_mcreep`）**采用了**反向自疗机制**：
- 预制体自带 `GetHeal [GlobalAuraAbility]`，以 `AdvancedCharacterValidator(professionMask = 8 [MEDIC])` 主动搜索全图医疗干员；
- 每 `1` 秒执行 `mcreep_t[get_heal]`：检查自身未满血（`hpRatio < 1.0`）且自身所在主地块位于该医疗干员的攻击范围内（`CheckUnitRootTileInTargetAttackRange`），一旦命中便直接读取该医疗干员的 `ATK` 属性，对自己执行 `FixedValueHeal` 回复生命。

#### 规则 3：护送单位进蓝门为什么不扣血、中途阵亡为什么扣血

这两项表现分别由 `DefaultGameMode` 的进点与终结回调决定：
- **进蓝门免扣血（`DefaultGameMode.OnEnemyReachExit`）**：原生实现并不检查 `enemy.side`，而是无条件调用 `BattleController.instance.ModifyLifePoint(-enemy.lifePointReduce, enemy, 0, true)`。护送单位进蓝门不扣目标生命，直接源于其在配置表中设 **`LifePointReduce = 0`**（传入 `-0`），并辅以波次 `IsUnharmfulAndAlwaysCountAsKilled` 或 `NotCountInTotal` 确保不卡关卡结算。
- **中途阵亡惩罚（`DefaultGameMode.OnEnemyFinished`）**：默认游戏模式下 `OnEnemyFinished` 原生函数体为空实现，**并不在游戏模式层硬编码“友方阵亡扣血”**，全部阵亡惩罚均由单位自身的死亡天赋/Buff 驱动：
  - **乌萨斯平民（`enemy_3001_upeopl`）**：天赋挂载 `upeople_t`，仅监听 `ON_OWNER_KILLED (3)`（不监听进门事件 `ON_OWNER_REACH_EXIT (34)`），阵亡时执行 `Nodes.ModifyLifePoint(-1)` 扣 `1` 点目标生命；
  - **斗士塔露拉（`enemy_3002_ftrtal`）**：复用同套死亡模板，阵亡扣减 **`2` 点**目标生命；
  - **叙拉古平民（`enemy_3004_speople`）**：不直接扣除目标生命，其 `speople_t` 在存活期间每秒使复仇黑手（`trap_092_vgctrl`）减少 `1` 点 SP，而在阵亡（`ON_OWNER_KILLED`）时一次性为其充能 **`+40` SP**。

#### 规则 4：中立特殊单位与阵营对抗子类

在标准 `Enemy` 之外，客户端还为特殊中立单位与红蓝对抗玩法派生了专用子类：
- **中立化专用类 `EnemyLikeNeutral`（心烛 `enemy_5601_entlec`）**：覆写 `isEnemyLikeNeutral => true`，配置 `_sideTypeIndex = 2 (NEUTRAL)`、`_blockVolume = 0` 与 **`_canNotExit = 1`**（禁止进蓝门），并列入击杀统计黑名单。其常驻被动同时施加 **`TARGET_FREE (2)`、`ALLY_TARGET_FREE (15)`、`UNMOVABLE_PRIVATE (22)`、`BLOCK_FREE (3)`** 四重隔离，使常规敌我均无法选中或阻挡；在受击回调中校验伤害来源必须持有隐德来希专属标记（`char_etlchi_self_mark`），否则直接取消伤害，命中则将物理伤害同步转发至宿主。
- **动态阵营对抗类 `TeamSideEnemy` / `TeamSideEnemyGiantBoss` / `ArkDexEnemy`**：在促融共竞等阵营对抗模式中，运行时按所属阵营动态覆写 `get_sideTypeIndex()` 返回 `ALLY` 或 `ENEMY`，并借助追踪游标（`BaseTraceTargetAbility`）脱离固定路径主动搜寻并攻击对立阵营单位。

### 3.4 典型可行动非干员单位与站桩 NPC 对照

| 单位（客户端 ID） | 根类与阵营配置 | 阻挡与治疗规则 | 进点与阵亡机制 |
| --- | --- | --- | --- |
| 乌萨斯平民（`enemy_3001_upeopl`） | `Enemy`｜`_sideTypeIndex = 2 (NEUTRAL)`、`LPR = 0` | 常驻 `mark_neutral[effect]` 含 `BLOCK_FREE`；常规干员不打、不阻挡、不治疗 | 进蓝门不扣血；中途阵亡经 `upeople_t`（`ON_OWNER_KILLED`）直接扣 `1` 点目标生命 |
| 叙拉古平民（`enemy_3004_speople`） | `Enemy`｜`_sideTypeIndex = 2 (NEUTRAL)`、`LPR = 0` | 无 `BLOCK_FREE`，带 `TauntLevel = 1` 吸引敌方集火；常规医疗不直接治疗 | 进蓝门不扣血；存活时每秒扣复仇黑手 `1` SP，阵亡时为复仇黑手充能 `+40` SP |
| 斗士塔露拉（`enemy_3002_ftrtal`）<br>对照敌对版 `enemy_3002_ftrtal_s` | `Enemy`｜护送版 `NEUTRAL (2)`、`BOSS`、`LPR = 0`；敌对版 `ENEMY (1)`、`NeverTrigger` | 护送版带 `BLOCK_FREE` 不可阻挡，半血切 `HalfState` 主动用火球攻击敌方 | 进蓝门不扣血；护送版被敌方击倒经 `ftrtal_t` 扣 `2` 点目标生命 |
| 矿工游击队（`enemy_3010_mcreep`） | `Enemy`｜`_sideTypeIndex = 2 (NEUTRAL)`、`NotCountInTotal`、`LPR = 0` | 无 `BLOCK_FREE` 且可与敌方近战互阻；靠 `GetHeal` 光环反向检索范围内医疗干员读取其 `ATK` 自疗 | 进蓝门记录日志不扣血；自带抗影驱动与恐惧每秒掉血 `200` 机制 |
| 心烛（`enemy_5601_entlec`） | **`EnemyLikeNeutral`**｜`_sideTypeIndex = 2 (NEUTRAL)`、`_canNotExit = 1` | 四重隔离（`TARGET_FREE + ALLY_TARGET_FREE + UNMOVABLE_PRIVATE + BLOCK_FREE`），仅放行隐德来希标记伤害 | 不可进蓝门且不计入击杀统计，所受物理伤害同步转发至宿主并设最小倍率保底 |
| 对照（站桩）：盾卫（`trap_024_npcsld`） | **`Trap`**｜`_sideType = 1 (ALLY)`、`_category = 1 (DEFAULT)`、占 `0` 位 | 不可撤回、`BlockCnt = 3` 阻挡敌方、嘲讽 `+1`、常驻 `HEAL_FREE` 不可受疗 | 非移动单位，地图预置部署并复用干员近战攻击框架承伤 |

---

## 4. 核心字段偏移与参考源码索引

### 4.1 核心枚举与类字段偏移

以下枚举值与 x64 IL2CPP 实例字段偏移均核验自客户端 `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 枚举名（`dump.cs` 行号） | 成员与精确数值 | 机制职责 |
| --- | --- | --- |
| `SideTypeIndex`（`L376816`） | `ALLY = 0`、`ENEMY = 1`、`NEUTRAL = 2` | `Enemy._sideTypeIndex` 预制体序列化索引 |
| `SideType`（`L376827`，`[Flags]`） | `NONE = 0`、`ALLY = 1`、`ENEMY = 2`、`BOTH_ALLY_AND_ENEMY = 3`、`NEUTRAL = 4`、`ALL = 7` | `BObject.side`、索敌 `targetSide` 与阻挡 `blockSideMask` 位掩码 |
| `EntityCategory`（`L376841`，`[Flags]`） | `NONE = 0`、`DEFAULT = 1`、`TRAP_OR_ITEM = 2`、`OBSTACLE = 4` | `Token.m_category` 与 `RallyPoint.SwitchCategory` 分类掩码 |
| `ProfessionCategory`（`L1519379`，`[Flags]`） | `NONE = 0`、`WARRIOR = 1`、`SNIPER = 2`、`TANK = 4`、`MEDIC = 8`、`SUPPORT = 16`、`CASTER = 32`、`SPECIAL = 64`、`TOKEN = 128`、`TRAP = 256`、`PIONEER = 512` | `ProfessionCategories.CHARACTER = 639` 排除 `TOKEN \| TRAP` |
| `UnitTypeMask`（`L1518948`） | `CHARACTER = 1`、`ENEMY = 2`、`TOKEN = 4`、`ALL = 7` | `TargetOptions.unitTypeMask` 单位大类过滤掩码 |
| `ActionPurposeMask`（`L377028`） | `DAMAGE = 1`、`HEAL = 2`、`EP_DAMAGE = 4`、`EP_HEAL = 8` | 技能意图掩码，配合 `HEAL_FREE (7)` 校验 |
| `Deck.Card.CardPolicy`（`L393764`） | `DEFAULT = 0`、`UNIQUE = 1`、`QUEUED = 2` | 召唤物与装置卡牌在待部署区的生成与排队策略 |

| 类型（`dump.cs` 行号） | 核心字段偏移 | 用途说明 |
| --- | --- | --- |
| `Torappu.Battle.Token`（`L466503`） | `0x570 _sideType`、`0x574 _category`、`0x578 _cardPolicy`、`0x57C`–`0x57F`（`_alwaysShowHp` / `_alwaysHideHp` / `_alwaysHideSp` / `_forceUseAllyHud`）、`0x580 _rewriteTileOptions`、`0x581 _rewriteTileHeightTypeOnMode`、`0x582 _rewriteTileHeightTypeOnModeBySelf`、`0x583 _ignoreBlockAnyRoutes`、`0x584 _setTileGraphicDirtyWhenSwitchMode`、`0x585 _hideTileOptions`、`0x586 _isInfinity`、`0x590 _willBuildOverlapBuffSource`、`0x598 _assignDirectionToBBWhenTryingOverlap`、`0x599 _updateCardStateAfterOverlapLikeSpawn`、`0x59C _newCardStateAfterOverlapLikeSpawn`、`0x5A0 _tokenCanBeOverlapDontAddTileBuff`、`0x5A4 m_category` | 召唤物初始阵营/分类、手牌策略、地块属性改写、叠放注入 Buff 来源与运行时可变类别；其中 `0x5A0 _tokenCanBeOverlapDontAddTileBuff` 由 `BuffTile.CheckTargetInBlackList`（`0x901110`）消费，仅对 `Token` 实例生效，为真时拒绝挂载地块 Buff |
| `PropLikeStaticBlockToken`（`L465748`） | `0x5A8 m_checkedBlock`、`0x5AC m_blockCnt`、`0x5B0 m_cachedCheckBlockable` | 静态阻挡道具召唤物的独立阻挡状态、动态阻挡数与筛选委托缓存 |
| `Torappu.Battle.Trap`（`L466906`） | `0x5A8 _withdrawable`、`0x5A9 _ignoreParentWithdrawable`、`0x5AC _blockRadiusSquare`、`0x5B0 _filterTag`、`0x5B8`–`0x5BB` 技力条四态显隐开关、`0x5BC _syncSpViaTiles`、`0x5BD`–`0x5BE` UI Hub 开关、`0x5C0 _hitRangeId`、`0x5C8 _alwaysBlockFreeOptimize`、`0x5C9 _customInitHpRatio`、`0x5CC _initHpRatio`、`0x5D0 _customRecycleDelay`、`0x5D4 _overrideRecycleDelay`、`0x5D8 m_hitRangeGrids`、`0x5E0 m_sideType`、`0x5E8 m_syncSpList` | 地图装置撤退控制、标签筛选、跨地块同步 SP 集合、方向受击范围格与运行时阵营 |
| `Torappu.Battle.RallyPoint`（`L465845`） | `0x5F8 _retainedBuffsWhenDead`、`0x600 _showFullHpOnBorn`、`0x601 m_isFirstReborn`、`0x608 rallyPointRebornTalent` | 集结点假死白名单 Buff、出生满血显示与集结重生天赋引用 |
| `MapDependentTrap` / `SandboxResTrap` / `SandboxV3ResTrap` | `MapDependentTrap`（`L465453`）：`0x5F8 _defaultSkin`、`0x600 _skins`<br>`SandboxResTrap`（`L466042`）：`0x5F8 _dropEffect`、`0x600 m_maxStockCount`、`0x604 m_curStockCount`、`0x608 m_reward`<br>`SandboxV3ResTrap`（`L466123`）：`0x5F8 _propLikeTrap` | 按地图换肤配置与两代生息演算资源采集点存量/固定受击开关 |
| `Torappu.Battle.Enemy`（阵营与护送字段，`L462099`） | `0x2F4 _sideTypeIndex`、`0x362 _canNotExit`、`0x368 _specificBlockMask`、`0x4F8 m_createdTime`、`0x500 m_routeEndPosition`、`0x508 m_routeSpawnPosition`、`0x55C lifePointReduce`、`0x570 options` | 可行动非干员单位的初始阵营索引、禁进蓝门、特化阻挡掩码与进点扣血/结算选项 |
| 宿主绑定与叠放辅助结构 | `BattleCharacterData`（`L470495`）：`0x90 isToken`、`0x98 tokenOrHostKey`、`0xA0 tokenOrHostUniqueId`、`0xA4 tokenInitialCnt`<br>`Deck.TokenCard`（`L395054`）：`0x1EC m_hostIsAlive`<br>`BuildCondition.OverlapOptions`（`L470689`）：`0x10 _verifySourceId`、`0x20 _verifySourceProfession`、`0x24 _verifySourceProfessions`、`0x28 _isAllConditionOR`、`0x31 _excludeSourceId`、`0x40 _verifySourceTargetTokenRelationship`、`0x60 m_isOverlapTakeEffect`<br>`Tile`（`L425978`）：`0x78 m_originOptions`、`0x90`–`0xA0 m_cachedOptions`、`0xAC m_tokenOverlapHeight`、`0xE0 m_enableOverlap`、`0xE1 m_onlyManuallyOverlap`、`0xF8 m_buildSlots` | 宿主-召唤物双向引用、手牌宿主存活锁、叠放条件掩码及地块选项/叠放槽位 |

### 4.2 参考源码索引

以下方法签名与 RVA 对应客户端 `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
| --- | --- | --- |
| §1.1 | `Token::OnBorn` (`0xB2C4B0`)<br>`Token::get_allowWithdrawGainCost` (`0xB318D0`)<br>`Token::get_initSideType` (`0xB31D90`)<br>`Token::SwitchCategory` (`0xB2C520`)<br>`Character::get_occupiedRemainingCharacterCnt` (`0xACC7A0`) | 召唤物出生初始化 `m_category`、默认撤退零返费、初始阵营读取、类别切换与部署位占用判定 |
| §1.2 | `Character::FetchHost` (`0xAB9D40`)<br>`Character::FetchTokenOrHost` (`0xAB9F30`)<br>`Character::get_tokenOrHostUid` (`0xACD760`)<br>`Deck.TokenCard::OnHostRecycled` (`0x72BBB0`)<br>`Deck.TokenCard::OnHostSpawned` (`0x72BC10`)<br>`Nodes.KillTokens::Execute` (`0x12016E0`)<br>`Nodes.WithdrawTokens::Execute` (`0x1206F90`)<br>`Nodes.IsSummonerAlive::Execute` (`0x1201330`) | 宿主实例双向查找、宿主退场锁闭 `m_hostIsAlive`、能力节点按过滤条件批量击杀或撤回在场召唤物及宿主存活校验 |
| §1.3 / §3.3 | `TargetOptions::VerifyTarget` (`0xA97AF0`)<br>`TargetOptions::_VerifyAdvanced` (`0xA97F70`) | 阵营、实体类别、单位类型、`HEAL_FREE`、`ALLY_TARGET_FREE` 及友方 `Enemy` 严格 `professionMask == 0` 的全流程选敌门控 |
| §1.4 / §4.1 | `Tile::VerifyOverlap` (`0x91D960`)<br>`BuildCondition.OverlapOptions::VerifyOverlap` (`0xB64A00`)<br>`Token::OnEntityOverlapLikeOperationSucceed` (`0xB30BC0`)<br>`Deck::_DealWithOverlapLike` (`0x70F940`)<br>`BuffTile::CheckTargetInBlackList` (`0x901110`) | 真叠放四段管线：地块开关、OR/AND 累加器与黑名单匹配、向既有目标注入 Buff 与朝向、卡组抽牌及单次 Buff 清理；`BuffTile` 消费 `Token._tokenCanBeOverlapDontAddTileBuff` 拦截地块 Buff 挂载 |
| §1.5 | `PropLikeStaticBlockToken::_SearchBlockee` (`0xB2A910`)<br>`PropLikeStaticBlockToken::_CheckBlockable` (`0xB2A730`)<br>`PropLikeStaticBlockToken::get_blockCnt` (`0xB2AEF0`)<br>`PropLikeStaticBlockToken::DoApplyModifier` (`0xB29FE0`) | 静态阻挡召唤物独立寻阻与满血重置、仅放行 `EP` 或已阻挡敌方固定 `-1` 伤害的排他受击过滤 |
| §2.1 | `Trap::OnInit` (`0xB34420`)<br>`Trap::get_initSideType` (`0xB35D40`)<br>`Trap::IsInHitRange` (`0xB34220`)<br>`Trap::OnDirectionChanged` (`0xB343B0`)<br>`Trap::_ResetHitRangeGrids` (`0xB34F40`)<br>`Trap::OnReset` (`0xB348A0`)<br>`MapDependentTrap::OnAwake` (`0xB26FC0`)<br>`PropLikeTrap::DoApplyModifier` (`0xB2AF80`)<br>`RallyPoint::SwitchCategory` (`0xB2C300`)<br>`RallyPoint::Withdraw` (`0xB2C640`)<br>`SandboxResTrap::SetHpInternal` (`0xB2D300`)<br>`SandboxV3ResTrap::SetHpInternal` (`0xB2DAB0`)<br>`SandboxV3ResTrap::DoApplyModifier` (`0xB2D8D0`) | 装置初始化、方向受击范围双重门控与转向重算、对象池复位边界（未退订 `m_syncSpList` 且未清 `m_hitRangeGrids`）、按地图换肤、道具固定 `-1` 扣血（允许治疗）、集结点切换类别/假死撤退分流及两代生息演算资源采集结算 |
| §2.2 | `Token::OnSwitchMode` (`0xB30FE0`)<br>`Tile::RefreshTileOptionsViaToken` (`0x91B940`)<br>`Tile::RefreshOptionsOnly` (`0x91B820`)<br>`Tile::TryUpdateOptions` (`0x91D650`)<br>`Tile::RewriteOptions` (`0x91CA70`)<br>`Tile::OnCharacterFinished` (`0x919970`)<br>`Tile::OnTokenFinished` (`0x91A940`)<br>`Tile::RestoreOptionsOnlyViaToken` (`0x91C7C0`) | 形态切换刷新地块选项、路障改写地块与防全堵路广播 `ON_BLOCK_ANY_ROUTES (23)`、24 字节直接覆写 `m_cachedOptions`、退场经 `RestoreOptionsOnlyViaToken` 按原始快照回滚并广播 `ON_TRAP_POST_FINISH (59)`（含 `keepCurrentPassableMask` 脱同步缺陷） |
| §2.3 | `UICharacterMenuPanel::OnSkillButtonClicked` (`0x1332970`)<br>`BattleController::PlayerOp_TrigSkill` (`0x664E80`)<br>`BattleController::_OpTrigSkillInternal` (`0x673640`)<br>`Character::OpTrigSkill` (`0xABFD50`) | 点击装置主动技的 UI 与控制器转发链路，以及 `"skill_retrigger"` 与常规释放的双分支分派 |
| §2.4 | `Trap::SwitchSide` (`0xB34C90`)<br>`Trap::SetSpInternal` (`0xB34A40`)<br>`Nodes.SwitchSide::Execute` (`0x127EFF0`) | 装置物理阵营切换、`_syncSpViaTiles` 经 `m_syncSpList` 跨地块同步 SP 及运行时阵营切换节点 |
| §2.5 | `TrapCompositeManager::_CompositeTraps` (`0x8DE120`)<br>`TransformableTileTrapManager::_DealNeighbors` (`0x8DC2E0`)<br>`TransformableTileTrapManager::_SwitchMeshChangeableAnimator` (`0x8DCBD0`) | 读黑板 `"char_id"` 按旋转最小偏移锚点免费生成复合大装置并移除原料、邻接装置部件自适应显隐 |
| §3.2 / §3.3 | `Enemy::Init` (`0xAE83B0`)<br>`Enemy::get_sideTypeIndex` (`0xAFA5A0`)<br>`EnemyLikeNeutral::get_isEnemyLikeNeutral` (`0xB0A660`)<br>`TeamSideEnemy::get_sideTypeIndex` (`0xB304D0`)<br>`ArkDexEnemy::get_sideTypeIndex` (`0xAB3DC0`)<br>`BlockManager::_CheckBlockMask` (`0xB1BD20`)<br>`Character::get_blockSideMask` (`0xACA430`)<br>`Enemy::get_blockSideMask` (`0xAF6050`)<br>`Enemy::ReachExit` (`0xAED740`)<br>`Enemy::FinishWithReachExit` (`0xAE7800`)<br>`DefaultGameMode::OnEnemyFinished` (`0xCE7980`)<br>`DefaultGameMode::OnEnemyReachExit` (`0xCE7A00`) | 索引到阵营位掩码映射、中立与阵营对抗子类、阻挡阵营位包含校验、护送单位进蓝门直接扣 `lifePointReduce` 与阵亡交由自身能力处理 |
