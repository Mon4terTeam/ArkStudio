# 月光

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [Fever 机制](./fever-system.md) · [黑夜](./night-map.md) · [视野与迷雾](./vision-and-fog.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

在 Ave Mujica 联动活动「无忧梦呓」（`Act45Side`，如 `SS-TR-1 吊桥外的月光`）中，战场受**月光**（底层核心类 `Act45SideManager`）的周期旋转照射划分为受光区与阴影区：处于月光下的单位可触发隐匿失效或攻速、移速变化等关卡效果，而高台与「月影之茧」（装置标签 `FILTER_TAG_TRAP = "MJCSDW"`）等遮光物体则会在背光侧投下直线阴影。底层 `Act45SideManager`（继承自 `GlobalEnvSystem.EnvManager`）将其建模为一套沿地图四向定时或受控切换的一维阻光扫描系统。

![月光：四向轮转照射、月影之茧阻光与阴影截断](../diagrams/special-moonlight.svg)

---

## 1. 方向轮转、子网格表现与局部刷新

`Act45SideManager` 用 `m_lightSourceDirection`（`SharedConsts.Direction`：`UP = 0`、`RIGHT = 1`、`DOWN = 2`、`LEFT = 3`）表示当前全局月光照射方向，支持两类换向触发源：

- **定时周期轮转与预警**：`OnTick(FP deltaTime)` 持续推进定点数计时器 `m_timer`（单周期总时长 `m_lightDuration`）。当临近换向（剩余时间进入 `CHANGE_DIRECTION_AUDIO_TIME = 10f` 阈值）时，置位 `isWarning` 并触发预警键 `CHANGE_DIRECTION_WARING_KEY = "act45side_light_warning"`；周期届满后依据顺逆时针标志 `m_isCW` 切换至下一方向。
- **外部主动换向与刷新**：关卡机关或技能脚本可通过 `OnTrigger` 或节点 `Nodes.Act45SideUpdateTiles` 向控制器发送指令，主动切换 `m_lightSourceDirection` 或强制重算全图受光状态。

执行 `_ChangeLightDirection(SharedConsts.Direction direction, bool force = false)` 时，按以下三步完成切换：

1. **守卫判断**：仅当 `direction != m_lightSourceDirection || force` 时才执行重算，避免无意义的重复扫描。
2. **子网格表现切换**：若子地图表现控制器 `m_subGraphicHolder` 非空，先按静态映射表 `s_directionKeysForMesh[direction]` 启用新方向对应的月光网格层（`EnableSubGraphic`）；若方向确实发生改变，再关闭旧方向对应的网格层（`DisableSubGraphic`）。
3. **重置与四向一维扫描分发**：更新 `m_lightSourceDirection = direction` 并调用 `_ResetTileDic()` 重置格点表，随后按方向将整图拆分为相互独立的一维扫描线：
   - `UP (0)`：遍历 `col = 0 .. width - 1`，逐列调用 `_UpdateLightTilesUp(col)`；
   - `RIGHT (1)`：遍历 `row = 0 .. height - 1`，逐行调用 `_UpdateLightTilesRight(row)`；
   - `DOWN (2)`：遍历 `col = 0 .. width - 1`，逐列调用 `_UpdateLightTilesDown(col)`；
   - `LEFT (3)`：遍历 `row = 0 .. height - 1`，逐行调用 `_UpdateLightTilesLeft(row)`。

此外，控制器通过 `eventGroups` 监听单位出生与退场（`_OnUnitBornOrFinish`）。当场上带有阻光特性的装置（「月影之茧」等）新增或销毁时，调用 `_UpdateUnitTile(GridPosition pos)` 仅针对受影响的单行或单列执行局部重算，无需重扫全图。

---

## 2. 一维阻光扫描与截断边界（`_UpdateLightTilesLeft` / `CheckTileInLight`）

四个方向的一维扫描遵循同一套两趟扫描模型。以月光来自左侧的 `_UpdateLightTilesLeft(int row)` 为例：

1. **字典守卫与默认全亮**：检查 `m_lightPos`（`Dictionary<int, int>`）是否包含当前行号 `row`，不存在则直接返回；否则先初始化截止位置 `m_lightPos[row] = map.width`（表示无阻光物时整行全部处于月光下）。
2. **第一趟（定位首个阻光格）**：沿月光传播方向自左向右遍历 `col = 0 .. map.width - 1`，对每格调用 `_CheckTileValid(tile)` 判定该格是否存在阻挡月光的地形或装置（高台地形或携带过滤标签 `FILTER_TAG_TRAP = "MJCSDW"` 的「月影之茧」等遮光装置）。一旦命中首个返回 `true` 的阻光格，立即写入 **`m_lightPos[row] = col`** 并执行 **`break`** 终止搜索。
3. **第二趟（受光状态回写）**：再次遍历 `col = 0 .. map.width - 1`，以 **`bool isLight = (col <= m_lightPos[row])`** 计算该格受光布尔值，调用 `_UpdateTile(tile, isLight)` 更新全图状态字典 `m_tiles`（`ListDict<GridPosition, bool>`）并派发环境事件。

```text
左侧月光照射 ──▶ [col=0 亮] [col=1 亮] [col=2 阻光格(高台/MJCSDW) 亮] | [col=3 暗] [col=4 暗]
                                          ▲ m_lightPos[row] = 2
                                          判定：col <= m_lightPos[row] ──▶ 阻光格自身为 true，背光侧为 false
```

这一判定式明确了两项边界规则：

- **阻光格自身仍处于月光照射中**：由于回写条件为 **`<=`**（小于等于）而非 `<`，触发截断的首个阻光格本身（`col == m_lightPos[row]`）计算结果为 `isLight = true`，**只有位于其严格背光侧（`col > m_lightPos[row]`）的地块才进入阴影（`isLight = false`）**。
- **越界查询统一兜底为阴影**：外部通过 `CheckTileInLight(GridPosition pos)` 查询受光状态时，若 `m_tiles` 包含该坐标则返回对应布尔值；若坐标越界或未被记录，统一兜底返回 **`false`**（按阴影/非月光区处理）。

---

## 3. 玩法外围联动与干员遮挡交互

`Act45SideManager` 本身不硬编码隐匿失效或攻速/移速增益数值，而是输出格点受光状态与光源进度供外部节点、能力与特效组件消费：

- **受光判定与环境 Buff**：`Nodes.Act45sideCheckUnitOnLight` 读取单位 `rootTile` 并调用 `CheckTileInLight` 判断是否处于月光下，由对应关卡环境 Buff 结算隐匿失效或攻速、移速增益；
- **光束连线与干员遮挡**：`Nodes.Act45SideBlockBuffFinish` 配合 `Act45SideLineAbility` 与 `Act45SideCheckBlockerBehaviour` 处理连线被干员阻挡后的 Buff 移除；
- **方向光表现同步**：场景表现组件 `Act45SideSceneEffectBehaviour` 与 `SwitchableDirectionEffectAct45Side` 轮询 `lightSourceDirection`、`lightProgeress` 与 `isCw` 属性同步月光旋转视觉特效。

---

## 4. 系统摘要、核心字段偏移与参考源码索引

### 4.1 机制摘要

| 系统 | 驱动方式 | 格点机制 | 典型玩法 |
|---|---|---|---|
| **月光**（`Act45SideManager`） | `EnvManager` 定时轮转（`m_timer`）+ 单位生灭局部刷新 + 外部换向 | 四向 1D 两趟扫描；高台或 `"MJCSDW"` 装置截断，阻光格自身 `col <= m_lightPos` 受光，背光侧阴影，越界兜底 `false` | 「无忧梦呓」月光旋转照射、月影之茧阴影区判定与干员阻光连线交互 |

### 4.2 核心字段偏移（`2.8.01` `dump.cs`）

| 类 / 结构体 | 偏移 | 类型、字段名与语义 |
|---|---:|---|
| `Act45SideManager` | `+0x28` | `object _metadata`（继承自 `EnvManager`） |
| `Act45SideManager` | `+0x30` / `+0x38` / `+0x39` / `+0x3C` | `FP m_lightDuration` / `bool isWarning` / `bool m_isCW` / `SharedConsts.Direction m_lightSourceDirection` |
| `Act45SideManager` | `+0x40` / `+0x48` | `PeriodicTimer m_timer` / `Dictionary<int, int> m_lightPos`（各行/列月光截止索引） |
| `Act45SideManager` | `+0x50` / `+0x58` | `ListDict<GridPosition, bool> m_tiles` / `MapSubGraphicHolder m_subGraphicHolder` |

### 4.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1–§3 | `Act45SideManager::_ChangeLightDirection` (`0x80FD90`)<br>`Act45SideManager::_UpdateLightTilesLeft` (`0x8109B0`) / `Right` (`0x810C10`) / `Down` (`0x810750`) / `Up` (`0x810E10`)<br>`Act45SideManager::CheckTileInLight` (`0x80F430`)<br>`Act45SideManager::Init` (`0x80F510`) / `OnTick` (`0x80FB00`) / `OnTrigger` (`0x80FCC0`)<br>`Act45SideManager::_UpdateUnitTile` (`0x8111A0`) / `_OnUnitBornOrFinish` (`0x8102B0`) / `_CheckTileValid` (`0x8100A0`) / `_ResetTileDic` (`0x810590`) / `_UpdateTile` (`0x811010`)<br>`Nodes.Act45sideCheckUnitOnLight::Execute` (`0x10B4940`) / `Nodes.Act45SideUpdateTiles::Execute` (`0x10B45E0`) / `Nodes.Act45SideBlockBuffFinish::Execute` (`0x10B4310`) | 子网格切向、周期轮转预警、四向 1D 扫描、`col <= m_lightPos[row]` 阻光格自身受光边界与越界兜底 `false` |
