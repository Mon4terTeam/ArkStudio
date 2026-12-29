# 攻击范围与盲区视野

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [索敌、可选性与目标选择](./target-selection.md) · [弹道系统](./projectiles.md) · [地图地块、寻路与多层地图](../map/map-and-pathfinding.md) · [视野与迷雾](../special/vision-and-fog.md)

本文说明《明日方舟》核心战斗中攻击范围组件体系（`Range` 25 类）、空间检索底层、朝向旋转与包围盒构建、前向延伸，以及盲区视野 3 射线遮挡与巨型 Boss 多占格命中判定。

![攻击范围构建、空间检索与盲区视野](../diagrams/targeting-range-vision.svg)

---

## 1. 攻击范围体系与朝向旋转

### 1.1 `Range` 25 类子类目录与空间检索底层

`Torappu.Battle.Range` 是所有范围检测组件的核心基类，分为非物理范围分支（基类 + 8 子类）与 `PhysicsRange` 物理范围分支（`PhysicsRange` + 15 子类），合计 `25` 类：

| 分支 | 数量 | 子类清单与几何/检索特征 |
|---|---:|---|
| 非物理范围（网格/全图/定位） | 9 | `Range`（基类）、`AphrisRange`、`CrossTileRange` → `CrossTileRangeWithDist`（十字扩散格）、`EmptyRange`（空集）、`EntityLocateRange`（实体所在格）、`GlobalRange`（全图）、`GridPositionRange` → `DemetrGridPositionRange`（静态/偏移网格集合） |
| 盒体与组合 `PhysicsRange` | 6 | `PhysicsRange`（基类）、`AutoLoadBoxRange`（按 `rangeId` 加载盒碰撞体与包围盒）→ `Act38sideCustomBoxRange`、`AutoLoadBoxRangeWithExtraRange`、`ComposedRange`（支持 `_isOr` 交/并组合多个子范围，`0xA14920`）、`ConstBoxRange` |
| 圆、扇形、射线与特化 `PhysicsRange` | 10 | `CircleRange`（`0xA144C0`）→ `LiteCircleRange`（可选动态树 `_useTTree` 或纯数学检测避免 Box2D 开销，`0xA21C90`）、`ArcCircleRange`（多角度段 `_degreeRanges`，`0xA10470`）、`InfiniteLineRange`（`0xA21770`）、`HollowInfiniteLineRange`（中空无限射线）、`ContinuousRangeWithConditions`、`DminonS3Range`、`FoamSpreadRange`、`PireneAuraRange`、`Thorn2PolygonRange`（凸包多边形碰撞体） |

空间查询底层包含三条路径：

1. **`Box2dPhysicsUtil.FindTargets_DISPOSE`**：通过 Box2D `Collider2D` 重叠检测检索候选实体。
2. **`LitePhysicsUtil`**：基于 IEEE-754 单精度浮点（`float`）的向量、网格与圆/扇形几何检索工具（部分方法在比较或出参阶段转为 `FP`，非纯定点数运算），提供无 Box2D 矩形框、圆形、扇形夹角与最近可通行格检索（`FindTargetsInBox_DISPOSE`、`FindTargetsInCircle_DISPOSE`、`CheckOverlapInBox`、`CheckPositionInArc`、`CheckPositionInArcUnsigned`、`FindNearestPassableTile*` 等）。
3. **`DynamicTreePhysicsUtil.FindTargetsInCircleByDynamicTree_DISPOSE`**：通过动态树空间索引加速圆形检索。

全局范围缓存由 `BattleAttackRangeController` 维护，其内部记录所有干员的实时攻击范围地块字典 `m_attackRangeTiles` 与原始范围 `m_originAttackRangeTiles`，并在单位出生、重生、攻击范围变化时通知全部 `IRangeListener`。

### 1.2 `RangeData` 包围盒与 `GridPosition.RotateVector`

- **`Torappu.RangeData`**：定义基准朝向常量 `RANGE_STANDARD_DIRECTION = 0`（即 `SharedConsts.Direction.UP = 0`）。客户端 [range_table.json](../assets/client_data/range_table.json) 中全部 `75` 条攻击范围模板实际存储的 `"direction"` 均为 `1`（即 `RIGHT`）。
- **`RangeData.ConstructBoundingBoxes(IList<GridPosition> grids, SharedConsts.Direction direction)`**：初始化时将配置表中的 `grids` 从其自带 `direction` 经 `GridPosition.RotateVector(..., direction, UP=0)` 统一归化到基准朝向 `UP (0)`，再排序并调用 `_TryFindBoundingBox` 将离散格子坐标贪心合并为矩形包围盒列表 `List<ObscuredRect> boundingBoxes`，供物理碰撞体与范围渲染复用。
- **`GridPosition.RotateVector(GridPosition pos, Direction current, Direction target)` 精确旋转矩阵**：
  设顺时针 90° 旋转步数 `delta = ((int)target - (int)current + 4) % 4`，原始坐标 `pos = (row, col)`：

| `delta` | 顺时针旋转角度 | 变换后 `(row', col')` |
|---:|---|---|
| `0` | `0°` | `(row, col)` |
| `1` | `90°` | `(-col, row)` |
| `2` | `180°` | `(-row, -col)` |
| `3` | `270°` | `(col, -row)` |

### 1.3 前向延伸与原生模板抽样

- **单向前向延伸（`PhysicsRange.UpdateExtend`）**：
  1. 将属性 `abilityRangeForwardExtend`（`FP extend`）经 `MathUtil.RoundToInt(extend)`（银行家舍入取整为整数格）转为 `roundExt`；
  2. 对每个 `BoxCollider2D`，仅沿本地正前方轴（Y 轴）扩展高度 `newH = Max(0f, origH + roundExt)`，并将中心点向正前方平移 `offsetY = origOffsetY + (newH - origH) * 0.5f`。背侧边界保持不变。
- **`range_table.json` 原生坐标抽样**（全表 `75` 条数据均标明 `"direction": 1` 即 `RIGHT`）：
  ```json
  {
    "0-1": { "id": "0-1", "direction": 1, "grids": [{"row": 0, "col": 0}] },
    "1-1": { "id": "1-1", "direction": 1, "grids": [{"row": 0, "col": 0}, {"row": 0, "col": 1}] },
    "1-3": { "id": "1-3", "direction": 1, "grids": [{"row": 1, "col": 1}, {"row": 0, "col": 0}, {"row": 0, "col": 1}, {"row": -1, "col": 1}] },
    "3-1": { "id": "3-1", "direction": 1, "grids": [{"row": 1, "col": 0}, {"row": 1, "col": 1}, {"row": 1, "col": 2}, {"row": 0, "col": 0}, {"row": 0, "col": 1}, {"row": 0, "col": 2}, {"row": 0, "col": 3}, {"row": -1, "col": 0}, {"row": -1, "col": 1}, {"row": -1, "col": 2}] },
    "x-5": { "id": "x-5", "direction": 1, "grids": [{"row": 1, "col": 0}, {"row": 0, "col": -1}, {"row": 0, "col": 0}, {"row": 0, "col": 1}, {"row": -1, "col": 0}] }
  }
  ```

### 1.4 `LitePhysicsUtil` 几何口径、圆形检索与最近可通行格

- **IEEE-754 浮点几何与扇形夹角判定**：
  - `LitePhysicsUtil` 内部几何运算运行在 IEEE-754 `float` 上（例如 `Rotate` `0xA25370` 先调用 `FP.AsFloat()` 再经 `Quaternion.AngleAxis` 旋转；`_IsMapPosIntersectCircle` `0xA25750` 使用原生 `float >=` 比较；`FindTilesInCircleByMapPos_DISPOSE` `0xA24C60` 使用 `float` 距离与 `MathUtil.LE`）；
  - `CheckPositionInArc(Vector2 targetPos, Vector2 center, Vector2 right, Vector2 degreeRange)`（`0xA23310`）与 `CheckPositionInArcUnsigned(Vector2 targetPos, Vector2 center, Vector2 forward, FP maxDegree)`（`0xA23230`）**均不包含半径参数，仅判定夹角是否落入角度区间**（后者先以 `float` 计算 `MathUtil.OldVertionVector2DotAngle` 再转为 `FP` 与 `maxDegree` 比较）；半径判定由调用方另行处理。
- **三类圆形地块检索接口的几何与校验差异**：
  - **`FindTilesInCircle_DISPOSE`（`0xA24E50`，由 `Act35SideSummonGemsInRange` 调用）**：先按 `centerPos` 与 `rangeRadius` 取整算出外接轴对齐矩形顶点 `[minPos.row..maxPos.row] × [minPos.col..maxPos.col]`，随后双层遍历该 AABB 方形格集并执行 `Map.TryGetTile` 与可选 `validator`；函数体内不含圆心半径距离校验，实际返回外接方形格集。
  - **`FindOverlappedTilesInCircle_DISPOSE`（`0xA23B10`，由 `Headb2` 高台 AOE 调用）**：将圆心偏移 `center = mapPos + (0.5f, 0.5f)` 后计算扫描边界，逐格调用 `_IsMapPosIntersectCircle`（`0xA25750`）以原生 `float >=` 检测圆与单位正方形 `[x, x+1] × [y, y+1]` 是否相交；函数体未读取或调用入参 `Func<Tile, bool> validator`。
  - **`FindTilesInCircleByMapPos_DISPOSE`（`0xA24C60`）**：全图列优先扫描，按格中心 `mapPosition` 欧氏距离经 `MathUtil.LE(dist, rangeRadius)` 过滤并调用可选 `validator`。
- **最近可通行格检索（`FindNearestPassableTileInRange` `0xA23480` 与 `FindNearestPassableTile` `0xA23880`）**：
  - 两者均以 `worldPosition` 浮点平方距离转为 `FP` 作为距离度量，要求 `(tile.passableMask & passableMask) == passableMask`（全位匹配），并以严格小于 `FP.op_LessThan` 更新最优格；
  - **障碍格软惩罚回退**：当 `trySummonOutsideWhenInObstacle == true` 且 `tile.isObstacleLike == true` 时，不剔除该格，而是将距离加上常量 `Consts.MAP_MAX_SQRMAGNITUDE`。由此保证存在任意非障碍可通行格时优先选非障碍格，仅当候选集合中全部可通行格均为类障碍格时回退选中最近的类障碍可通行格；
  - **范围与平局决胜顺序**：`FindNearestPassableTileInRange`（`0xA23480`）以 `centerPos` 所在地块的 `worldPosition` 为中心，内部调用 `FindTilesInBox_DISPOSE(rangeId, centerPos, Direction.UP (0), null)`（朝向硬编码为 `Direction.UP (0)`），等距时优先返回 `RangeData.grids` 列表中更靠前的地块；`FindNearestPassableTile`（`0xA23880`）按外层 `row = 0..map.height - 1`、内层 `col = 0..map.width - 1` 全图扫描，等距时固定优先 `row` 更小、同 `row` 下 `col` 更小的地块。

---

## 2. 盲区视野与多占格判定

### 2.1 盲区视野遮挡 3 射线算法与固定范围校验

在存在视野迷雾或障碍遮挡机制的关卡中，`EnvRegisterViewHitRange.ViewHitRangeProvider` 注册进目标实体的 `HitRangeManager`（详见 [索敌、可选性与目标选择](./target-selection.md)），并经由 `_CheckHitRangeWithView2Block` 调用 `_IsGridBlockedByView2Block(TSVector2 center, FP radius, TSVector2 gridCenter)` 执行判定：

1. 由光源圆心 `center` 与半径 `radius` 求出面向目标格子中心 `gridCenter` 的左右两条切线切点；
2. 沿 **左切点 → 目标**、**右切点 → 目标** 与 **圆心 → 目标** 共 3 条线段分别调用 `_GetGridsOnLine` 采样沿途经过的网格；
3. 只要任一非光源格上存在带有 `view2block` 阻挡视野标签的实体，即判定目标处于视野盲区被遮挡，返回不可命中。

此外，`Unit.RangeIdHitRangeProvider.IsTargetIn` 用于按指定攻击范围 ID 直接校验目标是否落入规定范围集合。

### 2.2 巨型 Boss 多占格命中判定

对于多格占地的大型敌方单位（持有 `enemy.rootSubTiles`），`LitePhysicsUtil.CheckContainsPosition` 先校验主坐标 `gridPosition`；若主格未命中且目标为多占格敌人，则遍历 `enemy.rootSubTiles`，只要任一子格落入采样范围内即判定目标在范围内。

---

## 3. 枚举定义与参考源码索引

### 3.1 核心枚举定义

- **`SharedConsts.Direction`（`L1519414`）**：`UP = 0, RIGHT = 1, DOWN = 2, LEFT = 3, E_NUM = 4, INVALID = 4`

### 3.2 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1 | `Box2dPhysicsUtil::FindTargets_DISPOSE` (`0xA12960`)<br>`LitePhysicsUtil::FindTargetsInBox_DISPOSE` (`0xA24030`)<br>`LitePhysicsUtil::FindTargetsInCircle_DISPOSE` (`0xA24650`)<br>`LitePhysicsUtil::CheckOverlapInBox` (`0xA22A00`)<br>`LitePhysicsUtil::CheckPositionInArc` (`0xA23310`)<br>`DynamicTreePhysicsUtil::FindTargetsInCircleByDynamicTree_DISPOSE` (`0xA1C360`)<br>`GridPositionRange::DoFindTargets_DISPOSE` (`0xA204F0`)<br>`GridPositionRange::FindTiles` (`0xA20A10`)<br>`GridPositionRange::CheckTargetIn` (`0xA20250`)<br>`ComposedRange::DoFindTargets_DISPOSE` (`0xA14920`)<br>`CircleRange::DoFindTargets_DISPOSE` (`0xA144C0`)<br>`LiteCircleRange::DoFindTargets_DISPOSE` (`0xA21C90`)<br>`ArcCircleRange::DoFindTargets_DISPOSE` (`0xA10470`)<br>`InfiniteLineRange::DoFindTargets_DISPOSE` (`0xA21770`) | Box2D 碰撞盒重叠检测<br>无 Box2D 矩形框检测<br>无 Box2D 圆形检测<br>盒碰撞相交检测<br>扇形夹角范围判定（仅判夹角，不含半径参数）<br>动态树空间索引圆形检索<br>网格范围目标检索<br>网格范围地块检索<br>网格范围单点校验<br>支持 `_isOr` 交/并组合子范围<br>圆形范围检索<br>轻量圆形范围（可选动态树 `_useTTree`）<br>多角度段扇形范围（`_degreeRanges`）<br>无限射线范围检索 |
| §1.2 | `GridPosition::RotateVector` (`0x214E640`)<br>`RangeData::ConstructBoundingBoxes` (`0x24734E0`)<br>`RangeData::_TryFindBoundingBox` (`0x2473CD0`) | 90° 步进坐标旋转矩阵<br>归化至 `UP(0)` 并构建包围盒<br>离散格贪心合并为矩形 |
| §1.3 | `PhysicsRange::UpdateExtend` (`0xA3B920`)<br>`PhysicsRange::DoFindTargets_DISPOSE` (`0xA3AB50`)<br>`PhysicsRange::CheckTargetIn` (`0xA3A7D0`) | 银行家舍入取整并单向前向延伸碰撞盒<br>物理盒范围目标检索<br>物理盒单目标判定 |
| §1.4 | `LitePhysicsUtil::CheckPositionInArcUnsigned` (`0xA23230`)<br>`LitePhysicsUtil::Rotate` (`0xA25370`)<br>`LitePhysicsUtil::FindTilesInCircle_DISPOSE` (`0xA24E50`)<br>`LitePhysicsUtil::FindOverlappedTilesInCircle_DISPOSE` (`0xA23B10`)<br>`LitePhysicsUtil::_IsMapPosIntersectCircle` (`0xA25750`)<br>`LitePhysicsUtil::FindTilesInCircleByMapPos_DISPOSE` (`0xA24C60`)<br>`LitePhysicsUtil::FindTilesInBox_DISPOSE` (`0xA249D0`)<br>`LitePhysicsUtil::FindNearestPassableTileInRange` (`0xA23480`)<br>`LitePhysicsUtil::FindNearestPassableTile` (`0xA23880`) | 无符号扇形夹角判定（`float` 夹角转 `FP` 比对，不含半径参数）<br>`FP` 角度转 `float` 后经 `Quaternion.AngleAxis` 旋转<br>AABB 方形格集遍历（无半径距离校验，由 `Act35SideSummonGemsInRange` 调用）<br>圆心偏移 `+0.5f` 的圆-格相交检索（未调用入参 `validator`，由 `Headb2` 高台 AOE 调用）<br>原生 `float >=` 圆与单位正方形相交检测<br>按格中心 `mapPosition` 浮点欧氏距离过滤并调用 `validator`<br>按 `RangeData` 模板旋转偏移检索地块<br>范围最近可通行格（硬编码 `Direction.UP(0)`、`isObstacleLike` 加 `MAP_MAX_SQRMAGNITUDE` 软惩罚）<br>全图最近可通行格（外 `row` 内 `col` 扫描，同享障碍软惩罚） |
| §2.1–2.2 | `ViewHitRangeProvider::IsInHitRange` (`0x798C30`)<br>`ViewHitRangeProvider::IsTargetIn` (`0x798CF0`)<br>`ViewHitRangeProvider::_CheckHitRangeWithView2Block` (`0x798E20`)<br>`ViewHitRangeProvider::_IsGridBlockedByView2Block` (`0x799480`)<br>`ViewHitRangeProvider::_GetGridsOnLine` (`0x799190`)<br>`Unit.RangeIdHitRangeProvider::IsTargetIn` (`0xB3C810`)<br>`LitePhysicsUtil::CheckContainsPosition` (`0xA22830`) | 视野提供者范围判定入口<br>目标是否在视野内入口<br>视野遮挡主调度<br>左切点/右切点/圆心 3 射线遮挡检测<br>线段穿格采样<br>固定范围 ID 命中限制<br>主格未命中时遍历多占格 `rootSubTiles` |
