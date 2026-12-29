# 黑夜

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [视野与迷雾](./vision-and-fog.md) · [月光](./moonlight.md) · [高危污染](./high-risk-pollution.md) · [地图地块、SPFA 寻路与移动](../map/map-and-pathfinding.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

「长夜临光」等昼夜主题关卡采用**黑夜**机制（底层核心类 `NightMapController`）：开局全图地块处于黑暗状态且无法常规部署干员，只有处于照明区域内的地块才会亮起并恢复可部署性；当干员视野扩展、「城市霓虹」或「骑士之徽」等多个照明源同时覆盖同一地块时，撤走其中一个光源不会导致该格提前变暗。

与 [视野与迷雾](./vision-and-fog.md) 中的 `ViewRangeFogManager` 不同，黑夜机制并不归属 `GlobalEnvSystem.EnvManager` 体系，而是由继承自 `MapController` 的 `NightMapController` 直接挂载在地图对象上管理。

![黑夜：地图掩码初置、照明引用计数与亮暗渲染](../diagrams/special-night-map.svg)

---

## 1. 地图挂载与全图置暗初始化（`Init`）

`Map` 在初始化阶段通过 `_InitControllerByTags()` → `_CreateController(MapTags)` 按地图标签动态实例化对应的 `MapController` 并登记在 `Map.m_mapControllers`（`ListDict<MapTags, MapController>`）中。当关卡带有 `MapTags.NIGHT (1)` 标签时，地图创建 `NightMapController` 并经 `Map.nightMapController` 对外暴露。

`NightMapController.Init(Map battleMap)` 的执行流程如下：

1. 调用 `base.Init(battleMap)` 绑定所属地图引用 `m_map`；
2. 遍历全图每一个 `Tile`，读取其 `Tile.Options` 结构体，将 `+0x0C` 处的 `advancedBuildMask` 字段统一覆写为 **`AdvancedBuildableMask.NIGHT (8)`**，并调用 `tile.TryUpdateOptions(newOptions, false, false, false)` 刷新地块选项；
3. 在内部引用计数字典 `m_buildableMarkTilesDict`（`ListDict<Tile, int>`）中，为全图每个地块写入初始基准计数 **`1`**。

`Init` 阶段自身不调用 `_UpdateBrightTiles`，全图初始视觉由地图暗态表现与后续照明更新共同呈现。

---

## 2. 照明引用计数与亮暗切换

当照明装置、干员视野扩展技能或关卡事件照亮或收回某格照明时，统一调用 `NightMapController.RewriteTileOptions(Tile tile, AdvancedBuildableMask mask)`。该方法基于每格的照明引用计数（**同向递增、异向递减、归零翻转**）控制亮暗切换：

1. **存在性校验**：若 `m_buildableMarkTilesDict` 不包含目标 `tile`，直接返回。
2. **计数方向判定**：读取该格当前计数 `cnt = m_buildableMarkTilesDict[tile]` 与当前掩码 `curMask = tile.advancedBuildableMask`：
   - 若 `(curMask & mask) > 0`（请求掩码与地块当前状态同向，例如已点亮格 `DEFAULT (1)` 再次收到 `DEFAULT (1)`）：计数值 `+1`；
   - 若 `(curMask & mask) <= 0`（请求掩码与当前状态相反，例如黑暗格 `NIGHT (8)` 收到点亮请求 `DEFAULT (1)`，或已点亮格 `DEFAULT (1)` 收到恢复黑暗请求 `NIGHT (8)`）：计数值 `-1`。
3. **翻转与视觉更新**：
   - 若 `newCnt >= 1`：仅将 `newCnt` 写回 `m_buildableMarkTilesDict[tile]` 后立即返回，不改动 `Tile.Options` 与地块亮暗视觉，从而支持多照明源叠加并在逐个撤离期间保持点亮；
   - 若 **`newCnt < 1`**（即减至 `0`）：将 `tile.options.advancedBuildMask` 覆写为目标 `mask`，调用 `tile.TryUpdateOptions(...)` 生效，将 `m_buildableMarkTilesDict[tile]` **重置为 `1`** 作为新状态的基准计数，并立即执行 `_UpdateBrightTiles(tile)`。

`_UpdateBrightTiles(Tile tile)` 仅检查 `tile.advancedBuildableMask` 与 `tile.graphic`：当掩码为 `AdvancedBuildableMask.DEFAULT (1)` 时调用 `tile.graphic.SetLitState(true)`；为 `AdvancedBuildableMask.NIGHT (8)` 时调用 `tile.graphic.SetLitState(false)`。具体的着色器关键字切换（`BRIGHT_TILE_KEYWORD`）与亮暗配色（`SpriteTileGraphic._brightColor`）由表现层 `TileGraphic` 及其子类完成。

在部署校验环节，`BuildCondition._CheckBuildable` 会比对目标地块的 `advancedBuildableMask` 与部署单位的 `BuildCondition.advancedBuildableMask` / `Character.m_additionalBuildableMask`；处于 `NIGHT (8)` 状态的黑暗格会拦截常规干员部署，除非调用路径显式启用 `ignoreAdvancedBuildableMask = true` 或单位具备匹配的高级可部署掩码（如可无视黑暗部署的「骑士之徽」等特定装置或机制道具）。

---

## 3. 底层控制器与外部玩法规则的解耦边界

`NightMapController` 仅承担“全图初置 `NIGHT (8)`、按引用计数在 `NIGHT (8)` 与 `DEFAULT (1)` 间翻转并同步 `SetLitState(bool)`”这一层地块基础设施。其内部**没有 `OnTick`、没有计时器，也不持有敌人列表或直接操作 `AbnormalFlag.INVISIBLE (9)` / `CAMOUFLAGE (17)`**。

「长夜临光」关卡中的具体玩法规则，全部通过外部技能动作节点与环境 Buff 组合构建：

- **干员视野扩展、城市霓虹与骑士之徽扩照**：部署停留后的视野扩展以及消耗费用启动「城市霓虹」等扩照行为，均由单位或装置技能的计时/充能状态机调用 `Nodes.RewriteTileOptionsInRange`（提供 `_nightMode` 开关与 `_advancedBuildableMask` 配置）按阶段对指定范围调用 `RewriteTileOptions` 实现；
- **黑暗格内敌人隐匿与照明反隐**：由地块挂载的 `BuffTile`、`EnvEnableBuffToTargetsOnTile` 或条件节点 `Nodes.CheckTileByAdvancedBuildableMask` 读取地块当前 `AdvancedBuildableMask`，进而为身处黑暗格的敌人施加或移除隐匿状态。

---

## 4. 系统摘要、核心字段偏移与参考源码索引

### 4.1 机制摘要

| 系统 | 驱动方式 | 格点机制 | 典型玩法 |
|---|---|---|---|
| **黑夜**（`NightMapController`） | `MapController` 被动调用（无 `OnTick`） | 开局全图 `NIGHT (8)` 基准计数 `1`；照明引用计数同向 `+1`/异向 `-1`，`< 1` 翻转 `1 ↔ 8` 并切换 `SetLitState` | 「长夜临光」黑夜视野、干员视野扩展、城市霓虹、骑士之徽与外部隐匿 Buff |

### 4.2 核心字段偏移（`2.8.01` `dump.cs`）

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `Map` | `+0xC8` | `ListDict<MapTags, MapController> m_mapControllers`（按地图标签挂载的控制器表） |
| `NightMapController` | `+0x10` / `+0x18` | `Map m_map`（继承自 `MapController`） / `ListDict<Tile, int> m_buildableMarkTilesDict` |
| `Tile` / `Tile.Options` | `+0x78` / `+0x90` / `+0x0C` | `Tile.m_originOptions` / `Tile.m_cachedOptions`；`Tile.Options.advancedBuildMask`（`+0x0C`） |

### 4.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1–§3 | `NightMapController::Init` (`0x77AAF0`) / `Reset` (`0x77AD10`) / `get_tag` (`0x77B400`)<br>`NightMapController::RewriteTileOptions` (`0x77AE00`)<br>`NightMapController::_UpdateBrightTiles` (`0x77B110`)<br>`Map::_InitControllerByTags` (`0x8F81F0`) / `_CreateController` (`0x8F7C40`) / `get_nightMapController` (`0x8FBF50`)<br>`TileGraphic::SetLitState(bool)` (`0x95F630`) / `BuildCondition::_CheckBuildable` (`0xB5C280`)<br>`Nodes.RewriteTileOptionsInRange::Execute` (`0x1204690`) / `Nodes.CheckTileByAdvancedBuildableMask::Execute` (`0x1226D50`) | 全图初始 `NIGHT (8)`、照明引用计数与亮暗切换（`1 ↔ 8`）、`SetLitState` 亮暗视觉及外部节点解耦 |
