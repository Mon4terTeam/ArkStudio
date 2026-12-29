# 视野与迷雾

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [黑夜](./night-map.md) · [月光](./moonlight.md) · [高危污染](./high-risk-pollution.md) · [攻击范围与盲区视野](../targeting/range-and-vision.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

在生息演算等带有战争迷雾的玩法以及主线 12 章《惊霆无声》中，战场地块的可见性状态由两套基于攻击范围二维计数差分的全局环境控制器承担：继承自 `GlobalEnvSystem.EnvManager` 的**视野迷雾管理器（`ViewRangeFogManager`）**与**主线 12 章视野管理器（`Mainline12SightManager`）**。二者均采用二维引用计数与差分广播维护地块状态，但在残余视野计时、持久探索位图与职业掩码筛选规则上各有差异。

![视野与迷雾：残余视野计时与主线 12 章视野差分](../diagrams/special-vision-and-fog.svg)

---

## 1. 视野迷雾与残余视野（`ViewRangeFogManager`）

在生息演算等带有战争迷雾的玩法中，地图地块存在**未探索迷雾**、**当前视野点亮**与**已探索迷雾**等状态。干员在场时会以自身动态攻击范围为基准揭露周边地块；退场后相关区域仍可维持短暂的**残余视野**；在支持跨局探索记录的模式中，曾经揭露过的地块还会写入持久探索位图，在后续进入同张地图时保留已探索状态。

客户端中这套机制由继承自 `GlobalEnvSystem.EnvManager` 的 `ViewRangeFogManager` 负责维护，并通过环境事件将地块状态跃迁派发给同系统下的 `EnvEventExecutor` 与玩法模式接口。

### 1.1 初始化、黑板参数与持久探索位图

进入战斗时，`ViewRangeFogManager.Init(GlobalEnvSystem)` 依次完成矩阵分配、黑板参数解析、探索位图恢复与在场单位预扫描：

1. **二维状态矩阵与辅件初始化**：按当前地图尺寸分配 `m_cacheTileStatus` 与 `m_tileStatus` 两张整型二维数组（`new int[map.height, map.width]`，初值全为 `0`），同时创建命名开图容器 `m_rangeTileViewHolder` 并向 `m_remainingTileTicker` 绑定所属控制器引用。
2. **黑板覆写参数读取**：从环境黑板依次读取四个键值，用于在关卡或玩法配置层面微调视野规则：

| 黑板键 | 对应字段 | 默认值与规则说明 |
|---|---|---|
| `"extra_view_range"` | `m_extraViewRange` | 默认空字符串；非空时为标准干员追加额外视野范围 ID |
| `"finish_view_time"` | `m_remainOnFinishTime` | 默认取配置字段 `_remainOnFinishTime`；覆写单位退场后的残余视野持续时间 |
| `"force_view_range"` | `m_forceViewRange` | 默认空字符串；非空时对标准干员执行最高优先级的全量视野覆写 |
| `"init_tile_status"` | `m_initTileStatus` | 默认取 `_toNotViewed`；指定开局未被持久位图命中的地块初始状态键 |

3. **持久探索位图（`m_exploreBytes`）与全图初始广播**：
   - 初始化时检查当前 `BattleController.instance.gameMode` 是否实现 `IViewRangeFogCtrl` 接口（如 `SandboxGameMode`）；若实现，则调用 `InitExploreBitArray(out m_exploreBytes)` 取回该地图的历史探索位图字节数组。
   - 随后按行主序遍历全图坐标 `(row, col)`，计算线性位索引 `idx = row * width + col` 并通过 `DivRem(idx, 8, out bitOffset)` 定位字节与比特位：
     - 若 `m_exploreBytes != null` 且 `((m_exploreBytes[idx / 8] >> (bitOffset & 0x1F)) & 1) != 0`，则将该格初始状态键覆写为 **`_toHasViewed`**（曾经探索过）；
     - 否则沿用 **`m_initTileStatus`**（默认 **`_toNotViewed`**）。
   - 对每一格立即调用 `system.OnEnvChanged(tile, initStatus, null)` 完成开局状态分发；局内探索进度后续由 `_MarkInView` 与 `GetExploredMap` 维护与导出。
4. **边界特效与开局单位处理**：预填充 `m_fogEdgeEffect` 字典（对全图每格与其四向邻格 `GridPosition.FOUR_WAYS` 构造 `EdgeEffectKey` 占位），最后执行 `_PostprocessUnits()` 遍历 `unitManager` 中已在场的全部 `Character`，逐个触发 `OnTrigger` 建立开局视野。

### 1.2 视野格计算与职业掩码分流（`_GetInViewTile`）

单位出生、切换形态或属性刷新时，控制器调用 `_GetInViewTile(Character, ref List<Tile>)` 计算该单位当前贡献的可见地块集合。聚合过程严格遵循“动态范围 → 额外展示范围 → 职业掩码分流”三步顺序：

1. **读取当前动态模式范围**：调用 `character.GetRangeOfMode(character.currentModeIndex)` 并经 `Map.TryGetTiles` 转为地块列表。由于取用的是当前形态索引 `currentModeIndex` 对应的动态范围而非静态基础范围，当干员切换形态或开启使攻击范围变化（乃至切换为空范围模式）的技能时，其视野贡献范围会同步随动。
2. **追加额外展示范围**：若 `character.hasExtraRangeToShow == true`，遍历 `character.extraRangesToShow` 将所有附加范围对应的地块并入结果列表。
3. **按职业掩码 `639` 分流处理**：调用 `BattleUtil.CheckProfessionMask(639, character.data.profession, false)` 区分标准干员与非干员单位。掩码 `639` 对应 `ProfessionCategories.CHARACTER`（涵盖先锋、近卫、重装、狙击、术师、医疗、辅助、特种八大职业），明确排除了召唤物（`TOKEN = 128`）与装置（`TRAP = 256`）：

| 单位分类 | `m_forceViewRange` / `m_extraViewRange` | 自身脚下格 `rootTile` 处理规则 |
|---|---|---|
| **标准干员（命中 `639`）且 `m_forceViewRange` 非空** | **清空前两步全部地块**，仅以 `FindTilesInBox_DISPOSE(m_forceViewRange, ...)` 的非空地块全量覆写 | 不再额外追加 `rootTile`，直接返回覆写结果 |
| **标准干员（命中 `639`）且 `m_forceViewRange` 为空** | 若 `m_extraViewRange` 非空，经 `FindTilesInBox_DISPOSE` 追加对应非空地块 | 统一追加 `character.rootTile` 并执行原地去重（`RemoveDuplicationsInplace`） |
| **非干员单位（`TOKEN` / `TRAP` / `NONE`）** | 跳过两项黑板范围覆写与追加 | 仅当 `_rootProfessions` 白名单包含该职业时追加 `rootTile`，否则仅对前两步结果去重返回 |

由此形成一项明确规则边界：在未启用 `m_forceViewRange` 强制覆写的常规迷雾关卡中，即便标准干员因特定技能将当前动态模式范围切换为空，其仍会保留自身脚下格 `rootTile` 的视野；而召唤物与装置是否自动点亮脚下格，则取决于是否被列入 `_rootProfessions`。

### 1.3 二维计数差分与撤退残余视野（`RemainingTileTicker`）

控制器为全图每个地块维护整型视野引用计数（写入 `m_tileStatus`，每个干员上次占用的地块列表缓存在 `m_tileInUnitAttackRangeBefore`）。视野变动汇总完成后，统一调用 `_UpdateTileByDiff()` 进行全图差分广播：

```text
m_tileStatus[r, c] != m_cacheTileStatus[r, c] ?
  ├─ 否 ──▶ 跳过
  └─ 是 ──▶ m_tileStatus[r, c] > 0 ?
              ├─ 是 ──▶ 广播 system.OnEnvChanged(tile, _toLight, null)
              └─ 否 ──▶ 广播 system.OnEnvChanged(tile, _toHidden, null)
            同步 m_cacheTileStatus[r, c] = m_tileStatus[r, c]
```

此处有两个需要留意的实现细节：

- **四态事件分工**：`_UpdateTileByDiff()` 仅负责在运行期广播 `_toLight`（进入当前视野）与 `_toHidden`（离开当前视野），不广播 `_toHasViewed` 或 `_toNotViewed`（这两者仅在 `Init` 阶段派发），也不在差分函数内直接改写 `m_exploreBytes` 或 `m_fogEdgeEffect`。
- **整型差分触发频率**：差分判定直接比较计数是否相等（`!=`），而非仅在 `0` 与正数之间切换时触发。因此当多个视野源重叠导致单格计数发生 `1 → 2` 或 `2 → 1` 变动时，仍会广播一次 `_toLight` 事件。

**撤退与退场残余视野**由嵌套类 `RemainingTileTicker` 承载。单位退场进入 `_OnUnitFinish` 时，经 `_RefreshRemainOnFinishTick` 结合 `_remainOnFinishRange` 与 `m_remainOnFinishTime` 向 `m_remainingTileTicker.AddTickTime(tile, time)` 登记限时视野；此外技能动作节点 `Nodes.MarkFogTickTime`、弹道组件 `EnvTileMarkInRangeBehaviour`、生息演算节点 `Nodes.SandboxV3ClearFogOnTile` 以及公开接口 `AddTickTile` 均可向该计时器写入限时开图。

每个逻辑帧中，`ViewRangeFogManager.OnTick(FP)` 驱动 `RemainingTileTicker.OnTick(FP deltaTime)` 顺序遍历 `m_tickTiles`（`ListDict<Tile, FP>`）：

1. 将当前格剩余时间精确扣减本帧步长：`newTime = oldTime - deltaTime`，并写回字典；
2. 仅在严格满足 **`newTime < FP.Zero`**（而非 `<= 0`）时判定到期：调用 `manager._MarkInView(false, tile)` 扣减该格在 `m_tileStatus` 中的视野计数，将该格从 `m_tickTiles` 中移除，并置位脏标记 `dirty = true`；
3. 遍历结束后若 `dirty == true`，统一调用一次 `manager._UpdateTileByDiff()` 批量广播退出视野事件。

### 1.4 与盲区射线、可部署性及迷雾 UI 隐藏的正交分工

视野迷雾控制器本身只维护“地块是否被视野点亮”的状态矩阵，战局中与迷雾相关的几类表现与战斗规则则由独立组件正交协作完成：

- **盲区视野射线（`EnvRegisterViewHitRange`）**：高台或障碍物造成的攻击盲区并不属于 `ViewRangeFogManager` 的地块计数体系。`EnvRegisterViewHitRange` 作为独立的 `EnvEventExecutor` 监听 `_statusView` / `_statusNotView` 事件，为目标单位挂接或卸载 `ViewHitRangeProvider`，由 `HitRangeManager` 在索敌与命中阶段通过 3 射线穿格采样检查 `view2block`（详见 [攻击范围与盲区视野](../targeting/range-and-vision.md)）。因此，地块的点亮计数与单位的盲区命中遮挡在底层彼此独立。
- **迷雾内单位隐藏与 HUD 显隐（`fogHideUIFlag`）**：
  - 动作节点 `Nodes.HideEntityInFogAndManageBuff` 根据迷雾状态为干员、敌人、装置与 NPC 挂载或卸载 `_buff` / `_buffToTrap` / `_buffToNPC`（如隐匿或不可选中效果）并切换显隐；
  - `Enemy` 持有 `m_fogHideUIFlag`（`+0x38D`），与 `m_blinkHideUIFlag`（`+0x38C`）、`m_forceHideUIFlag`（`+0x38E`）共同汇入 `Enemy.uiHideFlag`；`Trap` 同样持有独立属性 `fogHideUIFlag`（`+0x5F0`）；
  - 玩法模式层（`SandboxGameMode`、`SandboxV3GameMode`、`SandboxV3BuildGameMode`）重写 `CheckRenderInvisible(Entity, BattleRenderInvisibleMask)`，按 `SPINE (1)`、`SHADOW_CONTROLLER (16)`、`UNIT_HUD (32)` 等位掩码在渲染管线侧隐藏迷雾中的实体模型与血条。
- **可部署性与临时开图**：`SandboxV3GameMode.CheckBuildable` 与 `SandboxV3BattleManager.CheckBuildable` 将迷雾探索状态接入部署校验；`EnvTileInfoMaker` 可响应环境事件向地块写入 `TileInfoMask.FIRST_REVEALED (4)` 与 `KEEP_REVEALED (8)` 标记；生息演算 V3 另通过 `SandboxV3BattleManager.m_fogManager` 及 `SandboxV3TemporaryNoFogArea` / `NoFogReleaseHandle` 管理临时无迷雾区域。

---

## 2. 主线 12 章《惊霆无声》视野系统（`Mainline12SightManager`）

主线 12 章《惊霆无声》中，我方单位需要持续观测战场格点以配合身份鉴定与隐匿解除等关卡机制。`Mainline12SightManager` 在数据结构与差分算法上与 `ViewRangeFogManager` 高度同构，同样维护 `m_tileInUnitAttackRangeBefore`、`m_newInViewTile`、`m_cacheTileStatus` 与 `m_tileStatus`，但做了大幅轻量化裁剪，形成四点明确差异：

1. **全图统一未观测开局**：`Init(GlobalEnvSystem)` 分配全 `0` 二维矩阵后，直接遍历全图对每格广播 `_notViewed`，不存在持久探索位图 `m_exploreBytes` 或黑板初始状态覆写。
2. **纯事件驱动、无帧循环**：`Mainline12SightManager` **未重写 `OnTick`**，也没有 `_OnUnitRefresh`，不存在退场残余视野、边界特效或矩形开图容器；视野更新完全由 `eventGroups` 订阅的战斗事件触发 `_OnUnitBorn`、`_OnUnitFinish` 与 `OnTrigger`。
3. **不过滤职业掩码、仅采动态范围**：`OnTrigger(object param)` 仅将 `param` 强转为 `Character`（非空即放行），**不检查 `ProfessionCategories.CHARACTER (639)` 掩码或 `_rootProfessions`**，因此继承自 `Character` 的召唤物（`Token`）与我方装置（`Trap`）均直接参与视野贡献。视野格仅取 `char.GetRangeOfMode(char.currentModeIndex)` 经 `Map.TryGetTiles` 收集并去重，**不额外补入 `rootTile`**，也不支持 `extraRangesToShow`、`m_extraViewRange` 或 `m_forceViewRange`。
4. **全量替换与同构差分广播**：尽管类内保留了 `m_unitModeIndexCache`（首次登记时写入 `-1`），`OnTrigger` 并未用其跳过重算，而是每次触发直接对旧缓存格逐一 `_MarkInView(false, tile)`、覆写新格列表并逐一 `_MarkInView(true, tile)`，随后调用 `_UpdateTileByDiff()`。差分逻辑与 `ViewRangeFogManager` 一致：凡 `m_tileStatus[r, c] != m_cacheTileStatus[r, c]`，按新值 `> 0` 广播 `_inSight`，按 `<= 0` 广播 `_outOfSight` 并同步缓存矩阵（正整数计数间变动同样会广播 `_inSight`）。

**外部机制分工**：主线 12 章的身份鉴定计时累计、阶段切换与市民伪装/现身并不硬编码在 `Mainline12SightManager` 内。该控制器仅输出格点级的 `_inSight` / `_outOfSight` / `_notViewed` 状态信号，由同系统的 `EnvEventExecutor` 与独立技能组件 `WdslmsStandAbility`（配合 `Nodes.CheckHasStands`、`Nodes.IsHostML12`、`Nodes.ModifyBlackboardMainline12`、`Nodes.RegisterAsStand`、`Nodes.RunActionsToWdslmAbilityTarget`）消费视野事件完成结算。

---

## 3. 核心对比、字段偏移与参考源码索引

### 3.1 两套视野系统对比

| 系统 | 驱动方式 | 格点机制 | 典型玩法 |
|---|---|---|---|
| **视野迷雾**（`ViewRangeFogManager`） | `EnvManager` 事件驱动 + `OnTick` 推进残余视野计时 | 动态模式范围 + 掩码 `639` 分流 + 二维计数差分（`_toLight`/`_toHidden`）+ 持久探索位图 `m_exploreBytes` | 生息演算迷雾探索、残余视野与盲区/隐匿协同 |
| **主线 12 章视野**（`Mainline12SightManager`） | `EnvManager` 纯事件驱动（无 `OnTick`） | 仅采 `GetRangeOfMode` 且含召唤物与装置；二维计数差分广播 `_inSight`/`_outOfSight`/`_notViewed` | 主线 12 章《惊霆无声》全图视野观测与外部身份鉴定联动 |

### 3.2 核心字段偏移（`2.8.01` `dump.cs`）

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `ViewRangeFogManager` | `+0x28` | `object _metadata`（继承自 `EnvManager`，模式传入元数据） |
| `ViewRangeFogManager` | `+0x30`..`+0x48` | `string _toLight` / `_toHidden` / `_toHasViewed` / `_toNotViewed`（四态环境事件键） |
| `ViewRangeFogManager` | `+0x60` / `+0x68` | `ProfessionCategory[] _rootProfessions` / `_validEnemyProfessions` |
| `ViewRangeFogManager` | `+0x70` / `+0x78` | `string _remainOnFinishRange` / `float _remainOnFinishTime`（退场默认残余视野配置） |
| `ViewRangeFogManager` | `+0x80` / `+0x88` | `ListDict<Character, int> m_unitModeIndexCache` / `ListDict<Character, List<Tile>> m_tileInUnitAttackRangeBefore` |
| `ViewRangeFogManager` | `+0x90` / `+0x98` / `+0xA0` | `FogEdgeEffectHolder m_fogEdgeEffect` / `RemainingTileTicker m_remainingTileTicker` / `RangeTileViewHolder m_rangeTileViewHolder` |
| `ViewRangeFogManager` | `+0xA8` / `+0xB0` / `+0xB8` | `List<Tile> m_newInViewTile` / `int[,] m_cacheTileStatus` / `int[,] m_tileStatus` |
| `ViewRangeFogManager` | `+0xC0` | `byte[] m_exploreBytes`（行主序地图已探索持久化位图） |
| `ViewRangeFogManager` | `+0xC8`..`+0xE0` | `m_extraViewRange` / `m_remainOnFinishTime` / `m_forceViewRange` / `m_initTileStatus`（黑板覆写项） |
| `ViewRangeFogManager.RemainingTileTicker` | `+0x10` / `+0x18` | `ViewRangeFogManager manager` / `ListDict<Tile, FP> m_tickTiles` |
| `ViewRangeFogManager.EdgeEffectKey` | `+0x10` / `+0x18` / `+0x20` | `GridPosition fromGrid` / `GridPosition toGrid` / `SharedConsts.Direction direction` |
| `Enemy` / `Trap` | `+0x38D` / `+0x5F0` | `bool Enemy.m_fogHideUIFlag` / `bool Trap.<fogHideUIFlag>k__BackingField`（迷雾 UI 隐藏标志） |
| `SandboxV3BattleManager` | `+0xF0` | `ViewRangeFogManager m_fogManager`（生息演算 V3 迷雾管理器引用） |
| `Mainline12SightManager` | `+0x30`..`+0x40` | `string _inSight` / `_outOfSight` / `_notViewed`（12 章视野三态广播键） |
| `Mainline12SightManager` | `+0x48`..`+0x58` | `m_unitModeIndexCache` / `m_tileInUnitAttackRangeBefore` / `m_newInViewTile` |
| `Mainline12SightManager` | `+0x60` / `+0x68` | `int[,] m_cacheTileStatus` / `int[,] m_tileStatus` |

### 3.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `ViewRangeFogManager::Init` (`0x8E1660`)<br>`ViewRangeFogManager::_PostprocessUnits` (`0x8E3F00`)<br>`ViewRangeFogManager::GetExploredMap` (`0x8E13D0`) | 矩阵分配、四项黑板参数解析、`m_exploreBytes` 位图按行主序恢复与开局广播 |
| §1.2 | `ViewRangeFogManager::_GetInViewTile` (`0x8E2D60`)<br>`ViewRangeFogManager::_ValidCharacter` (`0x8E4690`) | `GetRangeOfMode` 动态范围 + `extraRangesToShow`、职业掩码 `639` 分流与 `m_forceViewRange` 覆写 |
| §1.3 | `ViewRangeFogManager::_UpdateTileByDiff` (`0x8E43E0`)<br>`ViewRangeFogManager::OnTick` (`0x8E2540`)<br>`ViewRangeFogManager::_OnUnitBorn` (`0x8E3530`) / `_OnUnitFinish` (`0x8E3940`) / `_OnUnitRefresh` (`0x8E3E00`)<br>`ViewRangeFogManager::_MarkInView` (`0x8E3350`) / `_RefreshRemainOnFinishTick` (`0x8E4080`)<br>`ViewRangeFogManager.RemainingTileTicker::OnTick` (`0x8D0950`) / `AddTickTime` (`0x8D07B0`) | 二维整型计数差分广播（`_toLight`/`_toHidden`）、退场残余视野写入与 `< FP.Zero` 严格到期清格 |
| §1.4 | `Nodes.HideEntityInFogAndManageBuff::Execute` (`0x11CB590`)<br>`Nodes.MarkFogTickTime::Execute` (`0x1274740`) / `Nodes.MarkFogView::Execute` (`0x1275160`)<br>`Nodes.SandboxV3ClearFogOnTile::Execute` (`0x11E2430`) / `EnvTileMarkInRangeBehaviour` (`0xE04670`)<br>`Enemy::get_fogHideUIFlag` (`0xAF7610`) / `set_fogHideUIFlag` (`0xAFBA00`)<br>`Trap::get_fogHideUIFlag` (`0xB35690`) / `set_fogHideUIFlag` (`0xB36060`)<br>`SandboxV3GameMode::CheckBuildable` (`0xD2DCC0`) / `CheckRenderInvisible` (`0xD2E100`) | 迷雾内 Buff 增删、实体与 HUD 隐藏标记、限时开图节点及生息演算部署校验 |
| §2 | `Mainline12SightManager::Init` (`0x8A43F0`)<br>`Mainline12SightManager::OnTrigger` (`0x8A4630`)<br>`Mainline12SightManager::_UpdateTileByDiff` (`0x8A51F0`)<br>`Mainline12SightManager::get_eventGroups` (`0x8A55E0`) / `_OnUnitBorn` (`0x8A4C60`) / `_OnUnitFinish` (`0x8A4E60`) / `_MarkInView` (`0x8A4B70`) | 开局全图 `_notViewed`、含 `Token`/`Trap` 的纯事件驱动视野采集与三态差分广播 |
