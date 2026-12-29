# 高危污染

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [病害与田地](./polluted-area.md) · [视野与迷雾](./vision-and-fog.md) · [黑夜](./night-map.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

主线 16 章《反常光谱》引入了**高危污染**机制（底层核心类 `Mainline16Manager`，继承自 `GlobalEnvSystem.EnvManager`）：地图中由严重污染设施等来源划定的地块进入高危污染状态后，会禁止常规部署并对格内单位施加区域效果（如敌方隐匿与减益）；矿工游击队或特定技能可在一定范围内临时清除高危污染，并在清除倒计时耗尽后自动恢复污染状态。

![高危污染：四表管控、临时清除倒计时与自动恢复](../diagrams/special-high-risk-pollution.svg)

---

## 1. 四张二维状态网格与初始化

`Mainline16Manager` 在 `Init` → `_InitParams` 中按地图尺寸 `m_mapHeight × m_mapWidth` 分配四张二维网格表，分别记录高危污染管控范围、剩余临时清除时间、当前激活污染态与已部署占位：

| 字段名（偏移） | 数据结构 | 职责与访问入口 |
|---|---|---|
| `m_isShadowTile`（`+0x50`） | `List<List<int>>` | 标记地块是否纳入高危污染体系管控，是临时清除与每帧更新的前置门控（`_isShadowTile`） |
| `m_shadowTileRemainingTime`（`+0x58`） | `List<List<float>>` | 记录受控污染格当前的临时清除剩余时间（单位：秒） |
| `m_isShadowTileInShadowState`（`+0x60`） | `List<List<bool>>` | 记录地块当前是否处于激活高危污染状态，供 `CheckTileInShadowState` 与技能条件查询 |
| `m_shadowTileDeployed`（`+0x68`） | `List<List<bool>>` | 配合 `_OnUnitBorn` / `_OnUnitFinish` 与 `_CheckProperCharacter` 记录受控污染格上是否已有干员部署 |

---

## 2. 污染设置、临时清除倒计时与逐帧恢复

围绕上述四张网格，高危污染与临时清除状态机通过三条核心路径运转：

1. **设置高危污染地块**：外部节点 `Nodes.Main16ChangeTileShadowViaRange` 可调用 `ChangeTileShadowStateViaRangeId(rangeId, centerPos, direction, toShadow)`（经 `LitePhysicsUtil.FindTilesInBox_DISPOSE` 枚举范围格）或矩形接口 `ChangeTileShadowStateViaArea`，逐格调用 `_ChangeOneTileToShadowState(tile, toShadow)` 切换高危污染管控与激活状态。
2. **刷新临时清除倒计时**：当矿工游击队或净化效果调用 `ChangeShadowTileEscapeTimeViaRangeId(rangeId, centerPos, direction, time)` 时，先以 `FindTilesInBox_DISPOSE` 获取范围格，并对每格执行前置门控检查 **`if (_isShadowTile(tile))`**；仅当该格属于高危污染管控地块时，才调用 `_UpdateOneTileEscapeTime(tile, time)` 写入或刷新临时清除剩余时间（底层配有精度阈值常量 `FLOAT_EPSILON = 0.001f`）。
3. **逐帧衰减与自动恢复（`OnTick(FP deltaTime)`）**：
   - 调用 `base.OnTick(deltaTime)` 后，双重循环遍历全图 `(row, col)`；
   - 对所有满足 `_isShadowTile(tile)` 的地块，读取 `m_shadowTileRemainingTime[row][col]`，按 **`MathUtil.Max(remainingTime - (float)deltaTime, 0f)`** 扣减并钳位下限为 `0f` 写回；
   - 紧接着对每个受控污染格调用 `_UpdateTileState(tile)`，由其统一校验并同步单格状态——在状态变更或倒计时归零恢复高危污染时，广播 `_tileInside` / `_tileOutside`（驱动同系统执行器向格内单位增删隐匿或环境 Buff）、调用 `_ChangeBuildableState(tile, notBuildable)` 开关地块可部署性，并将变更坐标记入脏集合 `m_tileBoarderEffectDirtySet` 以刷新 `_tileBorderEffects` 边界拼合特效；
   - 若黑板开关 `m_recordTimer`（键 `"is_record_time"`）开启，则在遍历结束时额外执行 `_CheckGameFinish()`。

---

## 3. 技能与关卡条件交互

- **在场部署状态追踪与临时清除到期保护（实机 `16-3` 已证）**：控制器通过 `_OnUnitBorn`、`_OnUnitFinish` 与 `_CheckProperCharacter` 动态维护 `m_shadowTileDeployed`。实测 `_ChangeBuildableState` 切换的是 `Tile.advancedBuildableMask`（`RED_FOG = 256` ↔ `DEFAULT = 1`，不改写 `buildableType`）：
  - **未部署格**：当 `m_shadowTileRemainingTime <= FLOAT_EPSILON (0.001f)` 时（早于归零钳位 1 帧），`_UpdateTileState` 立即将其翻回高危污染态（`in_s = true`，`advancedBuildableMask = RED_FOG (256)`）；
  - **已部署格（`m_shadowTileDeployed == true`）**：即使临时清除倒计时归零，格上已部署干员**既不会被强制撤退、也不会受到额外伤害或减益**；而且 **`m_shadowTileDeployed == true` 作为或门保护，会使该格本身持续保持非污染可部署态（`in_s = false`、`CheckTileInShadowState == false`、`advancedBuildableMask = DEFAULT (1)`）**；直至干员离场当帧 `_OnUnitFinish` 清除部署标记，`_UpdateTileState` 才于同帧立即将该格翻回 `RED_FOG (256)` 高危污染态并禁止后续再部署。
- **目标状态查询节点**：在技能与关卡条件侧，动作节点 `Nodes.Main16CheckTargetInShadowStateTile` 直接调用 `Mainline16Manager.CheckTileInShadowState(Tile)` 查询目标所在格的 `m_isShadowTileInShadowState` 状态，用于判定单位是否正处于高危污染区内。

---

## 4. 系统摘要、核心字段偏移与参考源码索引

### 4.1 机制摘要

| 系统 | 驱动方式 | 格点机制 | 典型玩法 |
|---|---|---|---|
| **高危污染**（`Mainline16Manager`） | `EnvManager` 范围触发 + `OnTick` 每帧递减倒计时 | 四张二维网格维护管控态、临时清除剩余时间（下限 `0f`）、激活态与已部署位；驱动 `_ChangeBuildableState` 与边界特效 | 主线 16 章《反常光谱》严重污染设施、高危污染、禁部署与矿工游击队临时清除 |

### 4.2 核心字段偏移（`2.8.01` `dump.cs`）

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `Mainline16Manager` | `+0x28` | `object _metadata`（继承自 `EnvManager`） |
| `Mainline16Manager` | `+0x30`..`+0x48` | `string _tileInside` / `_tileOutside` / `_mapEffectKey` / `List<string> _tileBorderEffects` |
| `Mainline16Manager` | `+0x50` / `+0x58` | `List<List<int>> m_isShadowTile` / `List<List<float>> m_shadowTileRemainingTime` |
| `Mainline16Manager` | `+0x60` / `+0x68` | `List<List<bool>> m_isShadowTileInShadowState` / `List<List<bool>> m_shadowTileDeployed` |
| `Mainline16Manager` | `+0x70` / `+0x78` / `+0x7C` / `+0x80` | `m_tileBoarderEffectDirtySet` / `m_mapHeight` / `m_mapWidth` / `bool m_recordTimer` |

### 4.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1–§3 | `Mainline16Manager::ChangeTileShadowStateViaRangeId` (`0x8B46E0`) / `ChangeTileShadowStateViaArea` (`0x8B4530`)<br>`Mainline16Manager::ChangeShadowTileEscapeTimeViaRangeId` (`0x8B42B0`)<br>`Mainline16Manager::OnTick` (`0x8B4B40`) / `Init` (`0x8B49E0`)<br>`Mainline16Manager::CheckTileInShadowState` (`0x8B4950`) / `_isShadowTile` (`0x8B6CE0`)<br>`Mainline16Manager::_ChangeOneTileToShadowState` (`0x8B4FA0`) / `_UpdateOneTileEscapeTime` (`0x8B6520`)<br>`Mainline16Manager::_UpdateTileState` (`0x8B6700`) / `_ChangeBuildableState` (`0x8B4DF0`)<br>`Mainline16Manager::_OnUnitBorn` (`0x8B5840`) / `_OnUnitFinish` (`0x8B5A90`) / `_RefreshTileBoarderEffect` (`0x8B5CE0`) / `_CheckGameFinish` (`0x8B51D0`)<br>`Nodes.Main16ChangeTileShadowViaRange::Execute` (`0x11BF190`) / `Nodes.Main16CheckTargetInShadowStateTile::Execute` (`0x11BF650`) | 四张二维网格维护、`_isShadowTile` 门控、每帧 `(float)deltaTime` 衰减钳位 `0f` 与恢复污染/可部署性切换 |
