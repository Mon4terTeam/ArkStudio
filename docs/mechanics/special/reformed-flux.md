# 重整束流

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [月光](./moonlight.md) · [黑夜](./night-map.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [攻击范围与盲区视野](../targeting/range-and-vision.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

「尘影余音」中的**重整束流**（底层核心类 `MagicCircuitController`）涵盖重整束流传导、废能干扰、低音号、L-7「回音壁」与谐振器等一系列束流交互机制。该机制不经过 `GlobalEnvSystem` 统筹，而是采用 `MapController` / `Tile` 地图直驱体系：`MagicCircuitController` 继承 `MapController`（持有 `m_map` 于 `0x10`）挂载于 `Map.magicCircuitController`，通过 `ITileListener`、异步校验协程与 `Buff.Event` 直驱光束路径计算及技力增益结算。

![重整束流：路径推演、回音壁反射与 Buff 驱动](../diagrams/special-magic-circuit.svg)

---

## 1. 玩法表现与核心架构

当地图标记 `Map.isMagicCircuitMap` 为真时，地图通过 `Map.magicCircuitController` 暴露重整束流控制器，由四个内部协同类构成完整链路：

- **`MagicCircuitTile`**（实现 `ITileListener`）：单格包装器，持有 `isEnabled`、`tile` 与阻断源集合 `m_obstacleTarget`；集合非空时 `isObstacle` 返回 `true`。
- **`MagicCircuitTiles2D`**：与地图等大的二维 `MagicCircuitTile` 数组，提供坐标合法性与边界检查（`CheckValid` / `IsEdge`）。
- **`MagicCircuitRoute`**：单条激活束流实例，维护发射源格 `m_rootTile`、初始方向 `m_rootDir`、沿途格子及出口方向序列 `m_leafTiles`（`List<KeyValuePair<Tile, Direction>>`）、加速索引 `m_leafTilesDict` 与束流内登记干员列表 `m_locatedCharacters`。
- **`MagicCircuitRouteEffect`**：持有 `LineRenderer[]` 绘制折线激光（默认特效键 `"trap_028_Leithanien_line_01"`），使用 `EFFECT_EDGE_ON_TILE = 0.3`、`EFFECT_TAILEDGE_ON_TILE_BLOCK = 0.5`、`EFFECT_TAILEDGE_ON_TILE_NOBLOCK = 80`、`EFFECT_HEIGHT_ON_HIGHLAND = 0.05` 控制折点与撞击截断长度。

---

## 2. 光束生成、防相交防成环与障碍截断

重整束流由节点 `Nodes.RegisterMagicCircuitRoute` 调用 `RegisterMagicCircuitRoute(Entity)` 创建，并在单位出生（`_OnUnitBorn`）、离场（`_OnUnitFinish`）或干员状态变更（`_OnCharacterChanged`）时经 `RefreshAllRoutes` / `RecheckAllRoutes` 整体重算。

单条束流的路径推演在 `MagicCircuitRoute._GenerateLeafTiles(Tile, Direction)` 中完成：

1. **同一条件同时阻止相交与成环**：主循环条件为 **`while (!m_controller.IsMagicCircuitTile(curTile))`**。只要前进到的下一格已被任意一条激活束流（包括当前正在构建的束流自身已走过的格子）占据，循环立即终止——由此同时杜绝了两条束流交叉以及单条束流自我绕环造成死循环。
2. **转向拦截与越界提前跳出**：若当前格存在存活且受束流影响的单位（`IsMagicCiruitAffect(character)`），调用 `GetMagicCiruitNextDir(character, ref curDir)` 计算出口方向；若返回 `false`（例如光束射向 L-7「回音壁」背面）或调用 `_GetNextTileNoCheck(curTile, curDir)` 返回 `null`（到达地图边界），**在调用 `_AddLeafTile` 之前直接 `break`**。
3. **障碍格计入末梢格后截断**：正常通过转向与边界校验后，先调用 `_AddLeafTile(curTile, curDir)` 将当前格录入束流并触发 `OnTileEnterRoute`，再检查 `magicTiles[curTile.gridPosition].isObstacle`（由 `Nodes.SetMagicCircuitLikeObstacleInRange` → `SetMagicTileObstacle` 写入）。若为障碍格则立刻 `break`——因此障碍格本身会作为束流的最后一个末梢格保留在 `m_leafTiles` 中，以便渲染器以 `EFFECT_TAILEDGE_ON_TILE_BLOCK = 0.5` 绘制撞击截断效果，而不再继续向前延伸。

---

## 3. 转向折射与 L-7「回音壁」双面反射规则

`MagicCircuitController.GetMagicCiruitNextDir(Character, ref Direction curDir)` 根据单位职业掩码与登记表决定束流出口方向：

| 单位类型 | 校验条件 | 转向结果 | 说明与边界 |
|---|---|---|---|
| **常规 8 职业干员** | `BattleUtil.CheckProfessionMask(639, profession, 0)` 为真（`ProfessionCategories.CHARACTER = 639`，不含 `TOKEN(128)` 与 `TRAP(256)`） | 无条件设 `*curDir = character.direction` 并返回 `true` | 即便干员 180° 背对来向，出口方向仍设为干员朝向；下一步退回上一格时因 `IsMagicCircuitTile == true` 自动终止 |
| **未登记的装置 / 召唤物** | 不在 `CHARACTER` 掩码内且未登记于 `m_magicCircuitSpAffectCharacters` | 保持 `*curDir` 不变并返回 `true` | 光束直接穿透，不发生转向 |
| **普通传导装置**（如谐振器/低音号类定向装置） | 已登记于 `m_magicCircuitSpAffectCharacters` 且 `isTwoEntriesOnly == false` | 设 `*curDir = character.direction` 并返回 `true` | 按装置自身朝向单向折射引导 |
| **双入口反射装置**（如 L-7「回音壁」） | 已登记于 `m_magicCircuitSpAffectCharacters` 且 `isTwoEntriesOnly == true` | 计算四向单位向量和，命中则反射并返回 `true`，否则返回 `false` 截断 | 仅正面与顺时针 90° 侧两个入口可互通反射，从另外两面（背面）入射立即截断 |

**L-7「回音壁」向量反射公式**：
当 `isTwoEntriesOnly == true` 时，函数读取静态四向单位向量表 `GridPosition.GRID_FOUR_WAYS`，计算：

$$\vec{v} = \text{GRID\_FOUR\_WAYS}[\text{inDir}] + \text{GRID\_FOUR\_WAYS}[\text{charDir}] + \text{GRID\_FOUR\_WAYS}[(\text{charDir} + 1) \bmod 4]$$

若结果向量 $\vec{v}$ 仍恰好等于 `GRID_FOUR_WAYS` 中的某一个四向单位向量，则将 `*curDir` 设为 `IndexOf(v)` 并返回 `true`；否则返回 `false` 截断光束。以朝上 `charDir = UP (0)` 为例，两个有效开口方向为 `UP (0)` 与 `RIGHT (1)`：光束自右向左（`inDir = LEFT`）射入时反射为 `UP`，自上向下（`inDir = DOWN`）射入时反射为 `RIGHT`；若从左侧或下方射向背面，向量和落出四向单位向量集合，立即截断。

---

## 4. 路由登记、SP 回复 Buff 事件与战斗组件联动

- **`RegisterSpAffectCharacters(Character, bool isTwoEntriesOnly)` 仅做路由登记**：由节点 `Nodes.RegisterMagicCircuitSpAffect` 调用，其逻辑仅为在 `!IsMagicCiruitAffect(character)` 且未登记时将 `(character, isTwoEntriesOnly)` 写入 `m_magicCircuitSpAffectCharacters`（`0x68`），并向当前全部活跃 `m_routes` 调用 `route.RegisterCharacter(character)`。该函数与 `MagicCircuitController` 本身**不计算任何 SP 回复倍率数值**，`isTwoEntriesOnly` 实质是上述双入口反射装置的转向规则标志。
- **SP 回复增益与 Buff 事件驱动**：控制器维护 `m_magicCircuitCharacterStatus` 与 `m_magicCircuitEnemyStatus` 两张引用计数表（记录单位当前处于几条束流中），并通过 `_CkeckTileInRoute`、`_CkeckCharacterInRoute` 与 `_CkeckEnemyInRoute` 异步校验协程在单位进出束流时向 `BuffContainer` 派发 **`Buff.Event.ON_ENTER_MAGICCIRCUIT (48)`** 与 **`Buff.Event.ON_LEAVE_MAGICCIRCUIT (49)`**，由关卡挂载于单位上的具体环境 Buff（如「重整束流」增益与「废能干扰」减益）完成技力回复速度结算。
- **目标选择器与投射物联动**：
  - `NextTargetsInSameMagicCircuitSelector` 调用 `GetCharactersInSameRoute` 实现沿同一条束流向前或向后（`_isBackward`）跳跃选取至多 `_maxTargetNum` 个目标；
  - `StopInMagicCircuitBehavior` 通过 `IsMagicCircuitTile` 检测投射物是否进入束流格并触发驻留与特效行为。

---

## 5. 系统摘要、核心字段偏移与参考源码索引

### 5.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **重整束流**<br>`MagicCircuitController` | `MapController` + `ITileListener`；事件触发全路由重算 + 异步校验协程 | `!IsMagicCircuitTile` 防相交防成环；常规 8 职业干员按朝向折射；回音壁按四向向量和双面反射 | 障碍格计入末梢格后截断；SP 回复由 `ON_ENTER_MAGICCIRCUIT (48)` / `ON_LEAVE_MAGICCIRCUIT (49)` 驱动 Buff 结算 |

### 5.2 核心类型字段偏移

基类共享偏移：`MapController` 持有 `m_map`（`0x10`）。

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `MagicCircuitController` | `0x18` / `0x20` / `0x28` | `m_magicCircuitCharacterStatus`、`m_magicCircuitEnemyStatus`、`m_routes`：干员/敌人束流引用计数与活跃束流列表 |
| `MagicCircuitController` | `0x30` / `0x38..0x58` / `0x68` | `m_Tiles (MagicCircuitTiles2D)`、三组进出束流校验协程句柄、`m_magicCircuitSpAffectCharacters (Dictionary<Character, bool>)` |
| `MagicCircuitRoute` / `Tile` | `0x10..0x50` / `0x10..0x28` | `Route`：`m_rootTile`、`m_rootDir`、`m_leafTiles`、`m_locatedCharacters`、`m_leafTilesDict`、`m_routeEffect`；`Tile`：`isEnabled`、`m_obstacleTarget` |

### 5.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| 路径生成与转向反射 | `MagicCircuitRoute::_GenerateLeafTiles` (`0x7781B0`)<br>`MagicCircuitController::GetMagicCiruitNextDir` (`0x772430`)<br>`MagicCircuitController::RegisterSpAffectCharacters` (`0x774730`)<br>`MagicCircuitRoute::_GetNextTile` (`0x778730`)<br>`MagicCircuitController::_CanCharacterChangeRouteDir` (`0x775440`)<br>`MagicCircuitController::RegisterMagicCircuitRoute` (`0x7743D0`)<br>`MagicCircuitController::UnregisterMagicCircuitRoute` (`0x775090`) | `!IsMagicCircuitTile` 防环防相交、障碍格末梢截断、`CHARACTER(639)` 常规干员转向、回音壁向量反射与路由登记 |
| 地图挂载与路由管理 | `Map::get_isMagicCircuitMap` (`0x8FBBE0`)<br>`Map::get_magicCircuitController` (`0x8FBDA0`)<br>`MagicCircuitController::SetMagicTileObstacle` (`0x774C80`)<br>`MagicCircuitTile::get_isObstacle` (`0x779F50`)<br>`MagicCircuitController::IsMagicCircuitTile` (`0x7728F0`)<br>`MagicCircuitController::IsMagicCiruitAffect` (`0x772A20`)<br>`MagicCircuitController::IsMagicCiruitSpAffect` (`0x772AE0`)<br>`MagicCircuitController::OnTileEnterRoute` (`0x773660`)<br>`MagicCircuitController::RefreshAllRoutes` (`0x7740E0`)<br>`MagicCircuitController::RecheckAllRoutes` (`0x773CC0`)<br>`MagicCircuitController::GetCharactersInSameRoute` (`0x772220`) | 束流地图挂载、障碍标记、全路由刷新与同束流目标查询 |
