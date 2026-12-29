# 病害与田地

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [溟痕](./creep-tile.md) · [高危污染](./high-risk-pollution.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [地图地块、SPFA 寻路与移动](../map/map-and-pathfinding.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

「怀黍离」（Act31Side）中的**病害与田地**机制（底层核心类为 `PollutedAreaManager`）负责管理水田地块的连通域划分、病害值同步推进、田埂与阻流阀隔断以及泵站冲刷净化。该机制依托 `GlobalEnvSystem.EnvManager` 与 `EnvEventExecutor` 事件广播体系运行：基类 `GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`），子类实例字段自 `0x30` 起排布；当田地病害值变化时，控制器通过 `GlobalEnvSystem.OnEnvChanged` 向 `EnvPolluteTileExecutor` 等执行器广播，由执行器落盘水面着色与地块状态表现（初始化顺序与总线机制见 [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md)）。

![病害与田地：水域连通域划分与病害值步进](../diagrams/special-polluted-area.svg)

---

## 1. 与其他地表扩散机制的架构区分

病害田地扩散、海嗣溟痕蔓延以及半闲置河道灌溉污染在视觉上均表现为沿地块扩展的状态，但在客户端底层分属三套互不交叉的独立体系：

| 机制体系 | 代表关卡 / 玩法 | 底层核心类 | 架构定位与本质差异 |
|---|---|---|---|
| **病害与田地（水域连通域）** | 「怀黍离」（Act31Side） | `PollutedAreaManager`（继承 `EnvManager`） | 全局环境管理器；以四向 BFS 划分连续水田连通域（`PolluteAreaData`），同一连通域共享目标病害值并按步长平滑推进，驱动水面着色与净水柱表现 |
| **溟痕蔓延** | 「愚人号」/「水月与深蓝之树」 | `CreepTile`（继承 `DynamicBuffTile -> BuffTile -> Tile`） | 地块级细胞自动机；每个溟痕格在自身 `OnTrigger` 中检验源格状态后向 `_creepRange` 内邻格传播，详参 [溟痕](./creep-tile.md) |
| **河道灌溉污染**（区分） | 半闲置河道玩法（`HalfIdle`） | `HalfIdleLhkawaManager`（继承 `EnvManager`） | 仅用于 `lhkawa` / `lhplt` 装置河道灌溉与污染事件（`Buff.Event.ON_HALF_IDLE_KAWA_POLLUTED = 89`），与上述两套机制互不交叉 |

---

## 2. 玩法表现与核心边界

- **四向连片共享病害值**：上下左右相邻的水田格会自动连成一片独立水域连通域。当连通域中任意一格受病害侵染或接受净化时，该连通域的目标病害值随之改变，域内所有水田格的当前病害值会按固定周期逐步向目标值收敛。
- **田埂与阻流阀隔断**：在连片水田中放置阻流阀或通过地形改造将某格转为田埂等非默认水田掩码后，该格立即退出水田连通判定，原本连通的一片水田会被拆分为多个互不干扰的独立区域；移除阻流阀或恢复地形后再次合并重算。
- **分级阈值与泵站冲刷净化**：单格病害值范围为 `[0, 100]`，以 `25` 为一档划分等级；支持通过泵站或特定技能节点对指定地块列表发起冲刷净化，也支持为单个地块叠加独立于连通域目标值的额外病害值偏移。

---

## 3. 客户端底层实现

### 3.1 水田连通资格判定（`CheckTileIsWaterField`）

- 初始化阶段（`_InitTileAndPolluteValue`）排除 `EXCLUDED_TILE_KEY` 所列不可污染地块并构建受管字典 `m_polluteTiles`（`ListDict<Tile, PolluteTileData>`）。
- 运行时 `CheckTileIsWaterField(Tile)` 严格校验三项条件：`tile != null`、`m_polluteTiles.ContainsKey(tile)`，以及 **`tile.advancedBuildableMask == AdvancedBuildableMask.DEFAULT (1)`**。
- 任何阻流阀、田埂或地形覆写节点（如 `Nodes.RewriteTileOptions` 将该格掩码改写为 `RIDGE_FIELD = 64` 等非 `1` 值）只要改变了 `advancedBuildableMask`，`CheckTileIsWaterField` 即返回 `false`，无需在连通算法内单独检查单位或装置标签即可将其从水田网络中剔除。

### 3.2 连通域回收与四向 BFS 重建（`_RebuildAreas`）

- `PollutedAreaManager` 订阅 `ON_UNIT_BORN`（`_OnUnitBorn`）、`ON_UNIT_FINISH`（`_OnUnitFinish`）与 `ON_GAME_OVER`（`_OnGameOverLog`），并在装置（如携带 `TAG_TRAP_DHTL = "trap_dhtl"` 的水闸/污染源）进退场或节点 `Nodes.Act31SideTriggerRebuildAreas` 触发时执行全局或局部重构（`RebuildCurAreaWithTile` / `_RebuildAreasWithRebuildTiles`）。
- `_RebuildAreas()` 的执行顺序如下：
  1. 清空复用容器 `m_visited` 与 `m_queue`；
  2. **倒序遍历** `m_areaDatas`，逐个移除旧 `PolluteAreaData`，将其包含地块的 `PolluteTileData.m_area` 置 `null`，调用 `PolluteAreaData.Reset()` 清空 `tiles` 与 `m_tgtPollute` 并回收至对象池 `m_areaDataReusePool`；
  3. 按 `row ∈ [0, height)`、`col ∈ [0, width)` 扫描全图，对尚未访问且满足 `CheckTileIsWaterField(tile)` 的格子启动四向 BFS（沿 `m_dirs` 偏移数组入队相邻格），每次 BFS 结束后以收集到的 `m_curTiles` 调用 `_CreatePolluteAreaData` 创建新的 `PolluteAreaData` 并登记入 `m_areaDatas`，再通过 `_UpdateAreaTgtPolluteValue` 聚合连通域共享的目标病害值 `m_tgtPollute`。

### 3.3 病害值步进、冲刷净化与表现联动

- 核心常量与实机初始化值：`MIN_POLLUTE_V = 0`、`MAX_POLLUTE_V = 100`、`POLLUTE_V_STEP = 25`、`POLLUTE_LATE_TIMES = 5`、`FLUSH_VELOCITY = 1`、`EXTRA_TGT_CHANGE_VELOCITY = 1`，`TIMER_INTERVAL = FP(0.2f)`，速度查找表 `m_pollutVelocity = [-10, 1, 2, 3, 4]`。
- **精确步进周期（实机 `HS-2` 纠偏：`7f` / `35f`，而非 `6f` / `30f`）**：因 `PeriodicTimer(0.2f)` 需经 `6` 帧倒数至 `0` 并在第 **`7` 帧**触发复位，实机存在严格的 `+1` 帧周期偏移：
  - `extraTgtPollute` 缓存释放（每跳 `-1` 写入 `m_tgtPollute`）：严格每 **`7` 逻辑帧（`0.2333s`）** 触发一次（如 `f = 8, 15, 22, 29, 36...`）；
  - 连通域冲刷 `_HandleFlushData` 与各格病害追赶 `_UpdateTilePolluteValueToTgt`（每 `POLLUTE_LATE_TIMES = 5` 次计时器触发一次）：严格每 **`35` 逻辑帧（`1.1667s`）** 触发一次（如 `f = 36, 71, 106, 141...`），且对齐帧内严格按「缓存释放 → 冲刷更新 `m_tgtPollute` → 各格追赶更新 `m_curPollute`」同帧顺序执行。
- **步长查找表 `_GetUpdatePollute(curP, tgtP)` 双向差异（实机已证）**：
  - **病害上升（`diff = tgtP - curP > 0`）**：严格按 `step = m_pollutVelocity[ceil(diff / 25)]` 推进——`diff ∈ [1,25] → +1`、`[26,50] → +2`、`[51,75] → +3`、`[76,100] → +4`；
  - **病害下降（`tgtP < curP`）**：公式实测为 **`Math.Min(curP + m_pollutVelocity[0] /* curP - 10 */, tgtP)`**（外层 `set_curPollute` 钳位 `>= 0`）——因此目标下降 `>= 10` 时会直接一步跳至 `tgtP`，而目标仅小幅下降 `1..9` 时反而会**向低处超调至 `curP - 10`**（例如 `(100, 99) → 90`、`(25, 24) → 15`）。
- **冲刷净化与节点读写**：`FlushArea(List<Tile> tiles, int tgtPv)` 与 `_HandleFlushData()` 负责写入 `PolluteTileData.curFlushV` 并向目标值 `tgtPv` 收敛；技能与关卡节点 `Nodes.Act31SideAddAreaPollute`、`Nodes.Act31SidePurifyAreaPollute`、`Nodes.Act31SideDeathPolluteTile` 通过 `AddAreaPolluteValue(Tile, int)` 与 `AddTileExtraTgtPollute(Tile, int)` 分别读写连通域目标值或单格额外目标偏移 `extraTgtPollute`（自然击杀 `秽` 即走 `AddTileExtraTgtPollute(+5)`）。
- **表现联动**：`OnTick` 更新各格 `m_curPollute` 后经 `GlobalEnvSystem.OnEnvChanged(Tile, int)` 驱动 `EnvPolluteTileExecutor` 与 `HighlightPolluteTile` 更新水面着色；场景柱体控制器 `PillarCtrl` 则在每帧取周边相邻格的最大病害值 `maxPV` 更新柱体材质 `EMISSION_COLOR`。

---

## 4. 系统摘要、核心字段偏移与参考源码索引

### 4.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **病害与田地**<br>`PollutedAreaManager` | `GlobalEnvSystem.EnvManager`；单位事件触发 BFS + `PeriodicTimer` 步进 | `m_polluteTiles` 成员且 `advancedBuildableMask == 1` 入四向 BFS；同连通域共享目标病害值 | 田埂/阻流阀改写掩码即拆分区域；下游由 `EnvPolluteTileExecutor` 与 `PillarCtrl` 渲染 |

### 4.2 核心类型字段偏移

基类共享偏移：`GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`）。

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `PollutedAreaManager` | `0x30` / `0x38` / `0x48` | `TIMER_INTERVAL (FP)`、`m_pollutVelocity (int[])`、`m_polluteTiles (ListDict<Tile, PolluteTileData>)`：周期步进配置与受管水田映射 |
| `PollutedAreaManager` | `0x50` / `0x58` / `0x60` | `m_areaDatas`、`m_rebuildTiles`、`m_areaDataReusePool`：连通域列表、局部重构队列与对象复用池 |
| `PollutedAreaManager` | `0x68` / `0x70` / `0x78` | `m_timer (PeriodicTimer)`、`m_pillarCtrl (PillarCtrl)`、`m_lateTimes (int)`：步进定时器、柱体表现控制器与延迟计数 |
| `PollutedAreaManager` | `0x80..0x98` | `m_visited`、`m_curTiles`、`m_queue`、`m_dirs (Vector2Int[])`：四向 BFS 复用容器与邻域方向数组 |
| `PolluteTileData` / `PolluteAreaData` | `0x10..0x20` / `0x10..0x18` | `PolluteTileData`：`m_area`、`m_curPollute`、`curFlushV`、`extraTgtPollute`；`PolluteAreaData`：`tiles`、`m_tgtPollute` |

### 4.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| 水田连通域重建 | `PollutedAreaManager::CheckTileIsWaterField` (`0x8C3B90`)<br>`PollutedAreaManager::_RebuildAreas` (`0x8C6C30`)<br>`PollutedAreaManager::RebuildCurAreaWithTile` (`0x8C4910`)<br>`PollutedAreaManager::_RebuildAreasWithRebuildTiles` (`0x8C6710`)<br>`PollutedAreaManager::_FindAreasRelatedToTile` (`0x8C4E20`)<br>`PollutedAreaManager::_UpdateAreaTgtPolluteValue` (`0x8C72C0`) | 水田字典与 `advancedBuildableMask == 1` 判定、回收旧 `PolluteAreaData` 与全图四向 BFS 重建连通域 |
| 步进、净化与着色 | `PollutedAreaManager::get_eventGroups` (`0x8C8320`)<br>`PollutedAreaManager::_OnUnitBorn` (`0x8C62C0`)<br>`PollutedAreaManager::_OnUnitFinish` (`0x8C6440`)<br>`PollutedAreaManager::FlushArea` (`0x8C3C90`)<br>`PollutedAreaManager::_HandleFlushData` (`0x8C5610`)<br>`PollutedAreaManager::AddAreaPolluteValue` (`0x8C3760`)<br>`PollutedAreaManager::AddTileExtraTgtPollute` (`0x8C3880`)<br>`PollutedAreaManager::OnTick` (`0x8C47C0`)<br>`PollutedAreaManager::_UpdateAreasPolluteValue` (`0x8C7600`)<br>`PollutedAreaManager::_UpdateTilePolluteValueToTgt` (`0x8C7A60`)<br>`PollutedAreaManager::_GetUpdatePollute` (`0x8C54C0`)<br>`EnvPolluteTileExecutor::OnEnvChanged` (`0x786DE0`) | 装置进退场监听、冲刷净化、ActionNode 病害值读写、周期步进与水面着色执行器 |
