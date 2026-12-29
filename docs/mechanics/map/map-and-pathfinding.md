# 地图地块、SPFA 寻路与多层地图

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [阻挡机制与重平衡](./blocking.md) · [推拉位移、失衡物理与落穴](./shift-physics.md) · [可选性与索敌仇恨](../targeting/target-selection.md) · [实体状态机与技能](../unit/entity-and-states.md) · [波次调度、敌人组与胜负](../stage/waves-and-enemies.md)

地图与移动子系统涵盖地图网格坐标系、双层运动模式、地块属性与特种地块组件、动态路障与禁止封路校验、部署条件管线、`SPFA` 多源流场与防穿角视线平滑、`BasicCursor` / `DirectionCursor` 检查点状态机、`MoveController` 转向力/避障分离力/传送带位移规则，以及大地图复合网格、显式多层地图（`MapLayer`）隔离与跨区切镜相机插件。

![地图拓扑、SPFA 寻路、移动、阻挡与失衡推拉管线](../diagrams/core-08-map-move-block.svg)

---

## 1. 地图网格、双层运动模式与地块体系

### 1.1 `GridPosition`、`MapData` 与多层地图

- **网格坐标系（`Torappu.GridPosition`）**：结构体包含 `(int row, int col)` 两个整型字段（`+0x0` `row`、`+0x4` `col`），提供静态方向向量 `GRID_ZERO`、`GRID_LEFT`、`GRID_RIGHT`、`GRID_UP`、`GRID_DOWN`、`GRID_UP_LEFT`、`GRID_UP_RIGHT`、`GRID_DOWN_LEFT`、`GRID_DOWN_RIGHT`、`GRID_FOUR_WAYS`、`GRID_EIGHT_WAYS`，以及编解码与坐标转换方法 `Encode`、`Decode`、`FromVectorPosition`、`IsAdjacent`、`IsAdjacent8Dirs`、`RotateVector`、`get_asLocalPosition`（映射至地图本地平面 `Vector2`）。
- **地块几何常量**：`Consts.TILE_HALF_SIZE = 0.5f`（地块半宽）、`Consts.TILE_CENTER_HALF_SIZE = 0.25f`（中心半区半径）、`TILE_COLLIDE_DISTANCE = 0.005f`、`TILE_COLLIDE_DISTANCE_WIDE = 0.01f`。
- **静态地图数据（`Torappu.MapData`）**：
  - `short[,] map`（`+0x10`）：二维地块索引表，指向模板数组 `TileData[] tiles`（`+0x18`）；
  - `MapData.Edge[] blockEdges`（`+0x20`）：单向或双向阻塞边数组，每项包含 `GridPosition pos`（`+0x10`）、`SharedConsts.Direction direction`（`+0x18`）与 `MotionMask blockMask`（`+0x1C`）；
  - `string[] tags`（`+0x28`）、`MapEffectData[] effects`（`+0x30`）、`string[] layerRects`（`+0x38`）。
- **地块模板数据（`Torappu.TileData`）**：包含 `string tileKey`（`+0x10`）、`TileData.HeightType heightType`（`+0x18`）、`BuildableType buildableType`（`+0x1C`）、`MotionMask passableMask`（`+0x20`）、`PlayerSideMask playerSideMask`（`+0x24`）、`AdvancedBuildableMask advancedBuildableMask`（`+0x28`）、`List<Blackboard.DataPair> blackboard`（`+0x30`）与 `MapEffectData[] effects`（`+0x38`）。
- **高程、多层地图与边界碰撞**：
  - 高台类型由 `TileData.HeightType` 区分 `LOWLAND = 0`（地面低台）与 `HIGHLAND = 1`（高台），默认高台视觉高度为 `Defaults.HIGHLAND_HEIGHT = 0.4f`，地图分层间距为 `Defaults.LAYER_HEIGHT = 9f`；
  - 多层地图使用 `MapLayer`（`NONE = -1`、`DEFAULT = 0`、`LAYER_A = 1`、`LAYER_B = 2`、`LAYER_C = 3`、`LAYER_D = 4`、`E_NUM = 5`）与位掩码 `MapLayerMask`（`byte`：`ALL = 0`、`LAYER_A = 2`、`LAYER_B = 4`、`LAYER_C = 8`、`LAYER_D = 16`、`NONE = 255`）；
  - `Torappu.Battle.Map` 维护二维地块表 `Map.Tiles2D _tiles`（`+0x30`）、阻塞边 `_blockedEdges`（`+0x38`）、按 `MotionMode` 分层缓存的通行布尔表 `bool[,][] m_passableMaps`（`+0x68`）、起终点格列表 `m_startTiles`（`+0x118`）与 `m_endTiles`（`+0x110`）、场景标签控制器 `m_mapControllers`（`MapTags`：`DEFAULT = 0`、`NIGHT = 1`、`MAGICCIRCUIT = 2`），以及外延 `EXTEND_LENGTH = 2` 的地图边界碰撞盒 `DeathArea _deathArea`（`+0x40`），用于限制推拉位移脱出地图边界；
  - **网格坐标转世界坐标（`Map.TryGetWorldPositionByGridPosition`，`0x8F6AC0`）**：校验 `CheckGridValid(gridPos)` 后虽读取了 `tile.get_mapPositionV3()`，但在传给 `anchorTransform.TransformPoint` 前显式将 `Z` 分量强制置为 `0`，丢弃高台基础高度（`0.4f`）及动态升降高度增量，返回值与地面投影面 `MapToWorldPosition(Vector2)` 等价；
  - **`Map.GetTilesCenterWorldPosition`（`0x8F26D0`）整数截断与原点回退**：遍历 `tiles` 累加 `row`、`col` 均值得到浮点质心 `(avgRow, avgCol)` 后，直接强转截断为整数网格 `new GridPosition((int)avgRow, (int)avgCol)` 再走 `TryGetWorldPositionByGridPosition`（`Z` 强制为 `0`）；若截断后的格不在地图内则打错日志并返回 `Vector3.zero`。由此导致 `2×2` 区域（均值 `(0.5, 0.5)`）偏向左下格 `(0, 0)`、高台格丢失 `Z` 高度，且凹形或跨越非法区的格集合可能直接返回世界原点 `(0, 0, 0)`。

### 1.2 双层运动模式：`changeableMotionMode` 与 `pathMotionMode`

`Entity` 与 `Enemy` 将物理受阻交互模式与寻路流场选择模式拆分为两个独立字段：

| 字段与偏移 | 归属与接口 | 作用范围与变更方式 |
|---|---|---|
| `m_changeableMotionMode`（`Entity +0x94`） | `Entity` / `Enemy` | 控制地块通行性、地形避障力、近战/对空阻挡判定（`Enemy._CheckMotionModeBlockable`）、坑洞落穴（`HoleTile` / `DynamicBuffWoodrdTile`）以及失衡撞墙校验（`UnbalanceState._CheckCollideWithHighLand`）。由 `LevelData.EnemyData.motion` 初始化，可通过 `ChangeMotionMode`、`ResetMotionMode`、技能节点 `Nodes.ChangeMotionMode` 或浮空等异常状态动态切换（区别于原始值 `rawChangeableMotionMode`） |
| `pathMotionMode`（`Entity +0x15C`） | `Entity` / `IMovable` | 决定实体在寻路与移动时读取 `SPFA.m_cacheMap[(int)motionMode]` 及 `Map.m_passableMaps[(int)motionMode]` 的对应流场层，并参与跨格通行校验。可通过 `Enemy.ChangePathMotionMode` 或行为节点 `Nodes.ChangeEnemyRouteMotionMode` 独立修改 |

`Enemy.ChangeMotionMode(MotionMode mode)`（`0xAE5490`）在执行时遵循固定顺序：

1. 调用基类 `Entity.ChangeMotionMode(this, mode)` 更新实体运动模式，并触发所在格的模式变更回调（例如飞行单位切为地面时由 `HoleTile.OnEnemyMotionModeChanged` 触发落穴检查）；
2. 紧接调用 `Enemy.ReleaseBlock(this)` 解除当前阻挡关系，使地面单位升空或切换模式后立即脱离原有阻挡队列。

### 1.3 `Tile.Options`、掩码体系与寻路代价

每个 `Torappu.Battle.Tile` 维护两份 `Tile.Options`（大小 `0x18` 字节）：静态初始配置备份 `m_originOptions`（`+0x78`）与当前生效的运行时缓存 `m_cachedOptions`（`+0x90`）。

- **可部署掩码（`BuildableType`）**：`NONE = 0`、`MELEE = 1`（近战位）、`RANGED = 2`（远程位）、`ALL = 3`。
- **扩展部署掩码（`AdvancedBuildableMask`，`[Flags]`）**：包含 `NONE = 0`、`DEFAULT = 1`、`DEEP_SEA = 2`、`TIDE_SEA = 4`、`NIGHT = 8`、`HIDE = 16`、`WOODRD_HOLE = 32`、`RIDGE_FIELD = 64`、`ENEMY_FTPRG = 128`、`RED_FOG = 256`、`ACT47SIDE_DURING_BALLOON_FLOAT = 512`、`ACT47SIDE_BANNED = 1024`，全量掩码为 `AdvancedBuildableMasks.ALL = 2047`。运行时由 **`Tile.OverwriteAdvancedBuildableMask(mask, isAdd, checkDefault)`**（`0x91ABB0`）按位叠改：`isAdd == true` 执行 `m_cachedOptions.advancedBuildMask |= mask`，`isAdd == false` 执行 `&= ~mask`；当 `checkDefault == true` 时，若新掩码归零（`NONE (0)`）则自动补回 `DEFAULT (1)`，若新掩码既非 `0` 也非 `1`（存在任一特殊地形掩码）则自动剥离 `DEFAULT (1)`（`&= ~1`），最后调用 `_OnSharedEffectVisibilityChanged` 同步显隐特效。因此多重特殊掩码叠加时，仅当最后一层特殊掩码被撤销归零后才会恢复 `DEFAULT (1)`。
- **地块类别与信息掩码**：
  - `TileTypesMask`（`[Flags]`）：`NONE = 0`、`DEFAULT = 1`、`HOLE = 2`、`END = 4`、`START = 8`、`FAKE_HIGHLAND = 16`、`RESPAWN_ABNORMAL = 32`；
  - `TileInfoMask`（`[Flags]`）：`DEFAULT = 1`、`PROJECTILE_TRAP_VALID = 2`、`FIRST_REVEALED = 4`、`KEEP_REVEALED = 8`。
- **通行掩码（`MotionMask`）与单向边烘焙**：`NONE = 0`、`WALK_ONLY = 1`、`FLY_ONLY = 2`、`ALL = 3`。单格通行由 `Tile.IsPassable(MotionMode)` 校验；跨格入边通行由 `Tile.IsPassableGoTo(MotionMode, SharedConsts.Direction)` 读取长度为 `2` 的位掩码数组 `Tile.m_gotoDirectionalPassableMask`（`+0x118`），该数组在地图初始化与通行图更新时由 `Map.GetGotoDirectionalPassableMask` 结合 `MapData.Edge` 阻挡边与邻格可通行性烘焙生成。
- **寻路代价与高代价地形**：
  - `Tile.moveCost` 与 `Tile.GetMoveCost(PathCostProfile)` 返回地面单位通过该格的寻路权重；
  - `Tile.pathCostCategory`（`TilePathCostCategory`：`None = 0`、`Trench = 1`）配合 `PathCostProfile`（`None = 0`、`IgnoreTrench = 1`）区分战壕绕行与穿行分支；敌方运行时通过 **`Enemy.AddPathCostProfile`** 与 **`Enemy.RemovePathCostProfile`** 管理寻路代价配置：传入 `None (0)` 为空操作，有效项经 `Dictionary<PathCostProfile, int> m_pathCostProfileRefCounts` 维护引用计数，添加时递增计数并执行 `m_pathCostProfile |= profile`，移除时递减计数且仅在计数从 `1` 降为 `0` 时执行 `m_pathCostProfile &= ~profile`（多源叠加 `IgnoreTrench` 须全部注销后才恢复规避战壕；由于字典以整个枚举值为键而移除按位清零，若存在多比特位并混用组合掩码可能误清其他活跃位，当前版本仅定义单有效位 `IgnoreTrench = 1`）；
  - `isObstacleLike` / `IsObstacleLike(PathCostProfile)` 与 `isHoleLike` 标记类障碍格与坑洞格；`BattleConsts` 定义两档高寻路代价：`TILE_OBSTACLE_LIKE_MOVE_COST = 1000`（一般类障碍物，配合 `Tile.Options.overrideObstacleLikeMoveCost` 覆写）与 `TILE_DANGEROUS_OBSTACLE_LIKE_MOVE_COST = 1000000`（坑洞等极高代价危险格）；另有 `LhshipRouteManager.CHARACTER_TILE_ADJUSTABLE_MOVECOST = 1000`。

### 1.4 特种地块组件与 `Tile.Behaviour` 体系

客户端 [stage_table.json](../assets/client_data/stage_table.json) 共定义 `96` 种 `tileKey`，[battle_misc_table.json](../assets/client_data/battle_misc_table.json) 中的 `tileTypeDict` 按用途归类为 `END`（`tile_end` / `tile_end_cooperate` / `tile_allygoal`）、`START`（`tile_start` / `tile_start_cooperate` / `tile_enemygoal`）、`HOLE`（`tile_hole`）、`FAKE_HIGHLAND`（`tile_passable_wall` / `tile_passable_wall_forbidden`）与 `RESPAWN_ABNORMAL`（`tile_sleep_wall` / `tile_sleep_road` / `tile_merope` / `tile_rarope`）。

运行时通过继承 `Tile` 的专用子类或挂载在 `Tile.m_behaviours` / `Tile.m_listeners` 的组件实现地形交互：

| 地块机制类型 | 代表 `tileKey` | 底层实现类 / 组件 | 关键静态行为与常量 |
|---|---|---|---|
| **坑洞（地穴）** | `tile_hole` | `HoleTile : Tile` | `isHoleLike = true`、`isObstacleLike = true`；经 `OnEnemyEnter` 与 `OnEnemyMotionModeChanged` **直接调用** `Enemy.FallDown(this, MotionMode.WALK)`（不经 `CheckReadyToFallDown`，实机已验证） |
| **热泵 / 隐焰 / 活性源石 / 毒雾 / 符文等** | `tile_volcano`、`tile_steam`、`tile_infection`、`tile_healing`、`tile_defup`、`tile_corrosion`、`tile_smog` | `BuffTile`、`UpdateableBuffTile`、`CastTile`、`UniformRandomTrigger` | `BuffTile` 在进出格时挂载与移除 Buff；`UpdateableBuffTile` 周期 `TRIGGER_TICK = 10`；`CastTile.OnTrigger` 对格内与 `_extraTargetRange` 目标执行 `ActionArray`；`UniformRandomTrigger` 读黑板 `cd_min` / `cd_max` 周期调用 `TrigTile()` |
| **冰面 / 转角冰面** | `tile_icestr`、`tile_icetur_lb/lt/rb/rt` | `IceTile : BuffTile`、`IceCornerTile : BuffTile` | 均定义 `FRICTION_FACTOR = 0.5f`；`IceCornerTile` 额外定义 `TILE_WIDTH = 1`、`DAMPING_MAX_RADIUS = 1f`、`DAMPING_MIN_RADIUS = 0.4f`、`REFLECT_FACTOR = 1`、`CENTRIPETAL_FORCE_MAX_RADIUS = 0.8f`，经 `_NormalDirectionDamping`、`_AddCentripetalForce` 与 `_DoOrbitInternal` 施加轨道向心与法向阻尼力 |
| **流沙 / 临时步道（木板）** | `tile_quicksand`、`tile_woodrd` | `DynamicBuffQuickSandTile`、`DynamicBuffWoodrdTile` | `DynamicBuffWoodrdTile` 通过 `SwitchMode` 在完好与破损坑洞（`get_isHoleLike`）间切换并执行 `CheckEnemiesFallDown`：遍历 `Tile.m_enemies (+0x100)`，对持有 `"lpeopl_fly_a[mark]"` Buff（`SPECIAL_UNIT_MARK_BUFF_KEY`）的敌人以 `MotionMode.FLY` 调用 `FallDown`，其余敌人以 `MotionMode.WALK` 调用 `FallDown` |
| **传送带（方向地块 / 技能附着）** | —（关卡或技能动态挂载） | `DirectionTile`、`IConveyorTileVelocitySource`、`ConveyorEnemyTileListener` | `DirectionTile` 默认方向 `DEFAULT_DIRECTION = "left"`；`ConveyorEnemyTileListener` 挂载于 `Tile.m_listeners`，由 `Tile.TryGetConveyorVelocityForEntity` 汇总速度矢量供 `MoveController._ConveyorMove` 消费 |
| **重力机关 / 战壕 / 芦苇 / 切换格 / 字格** | `tile_grvtybtn`、`tile_trench`、`tile_reed` / `tile_reedf` / `tile_reedw` | `GravityButtonTile`、`DynamicBuffTile`、`ReedTile`、`ToggleTile`、`WordTile`、`ReplaceTile`、`CreepTile` | `GravityButtonTile` 经 `_IsButtonPressed`、`_CheckCharacterBlockCount`（`_activateBlockCnt`）与 `_CheckEnemiesMass`（`_activateMass`）触发；战壕提供 `TilePathCostCategory.Trench (1)` 与 `IgnoreTrench` 寻路分支；`ToggleTile.OnTrigger` 覆写 `_toggleOptions`；`WordTile` 重写 `moveCost` |
| **动态升降高台与边界墙** | —（由行为组件控制） | `Tile.TileDynamicPositionController`、`UpdateTileHeight`、`DeathArea` | 动态高度变化超过 `HEIGHT_CHANGED_TO_FLY_BLOCK_MOTION_MODE = 0.1` 时切换阻挡 `charMotionMode` 为 `FLY`；`UpdateTileHeight` 按 `_heightOffset` 调整高度；`DeathArea` 外延 `EXTEND_LENGTH = 2` 构成地图外围碰撞边界 |

`BuffTile` 与 `DynamicBuffTile` 的 Buff 挂载与模式切换遵循以下实现细节：

- **`BuffTile.OnCharacterEnter`（`0x9018A0`）单表 `m_charBuffUids` 叠放清旧**：`BuffTile` 敌方侧维护按实体隔离的字典 `m_enemyBuffUids (+0x1D0)`，而干员侧仅维护单个共享列表 `m_charBuffUids (+0x1C8)`。新单位叠放至已有干员 `oldChar` 的地块时，`OnCharacterEnter` 先于 `_targetOptions.VerifyTarget(newChar)` 与 `CheckTargetInBlackList(newChar)`（`0x901110`，该处校验 `Token._tokenCanBeOverlapDontAddTileBuff`）无条件调用 `ClearBuffs(oldChar, m_charBuffUids)`，直接清除旧单位身上的地块 Buff 并清空共享列表；对应 `OnCharacterLeave`（`0x901990`）在单位退场时直接执行 `ClearBuffs(character, m_charBuffUids)`，不回补底层剩余单位的地块 Buff，且若底层旧单位先退场会清空共享列表导致顶层单位后续离场时 UID 记录丢失。
- **`BuffTile.ApplyBuffs`（`0x900F40`）读取私有 `_clearBuffsWhenLeft`**：地块 Buff 均以目标自身作为来源（`source = target`）并透传地块黑板。是否将生成的 Buff UID 记入追踪列表由私有字段 `_clearBuffsWhenLeft (+0x1C0)` 直接决定，而非读取虚属性 `traceBuffUids`（区别于 `Init`、`ClearBuffs` 与 `EnsureEnemyBuffList` 均读取虚属性 `traceBuffUids`）；因此对覆写 `traceBuffUids => true` 的子类，若配置 `_clearBuffsWhenLeft = false`，基类静态 `_buffs` 仍不入追踪列表、离格不移除。
- **`DynamicBuffTile.SwitchMode`（`0x906880`）跳过目标与存活校验**：切换 `_modeIndex` 时，对格上顶层单槽位 `GetCharacter()` 及（当 `_applyToEnemyWhenSwitchMode` 为真时）全部 `m_enemies` 直接调用 `_ApplyDynamicBuffs`，跳过 `_targetOptions.VerifyTarget` 与 `enemy.alive` 校验，并无条件调用 `_UpdateEffects()` 重建特效。`DynamicBuffTile` 在源码中标记为 `[Obsolete("Use DynamicBuffTileFixed instead")]`，但 `DynamicBuffWoodrdTile` 与 `CreepTile` 仍继承该类。

---

## 2. 动态路障、禁止封路校验与部署条件

### 2.1 `Token` / `Trap` 覆写地块与 `Tile.TryUpdateOptions` 回滚流程

障碍物、箱子与战术装置（派生自 `Torappu.Battle.Token` / `Trap`，静态阻挡体包含 `PropLikeStaticBlockToken`）持有 `_rewriteTileOptions`（`+0x580`）、`_ignoreBlockAnyRoutes`（`+0x583`）、`tileOptions`、`keepCurrentPassableMask`、`keepCurrentBuildableType`、`rewriteTileAdvancedBuildMask`、`rewriteTileHeightType` 与 `rewriteTileHeight` 等属性。

部署或刷新装置状态时，地块覆写链路按以下顺序执行：

1. **`Tile.RefreshTileOptionsViaToken(Token token)`（`0x91B940`）**：
   - 若 `!token.rewriteTileOptions`，跳过覆写并返回 `true`；
   - 读取 `opt = token.tileOptions`：若 `!token.rewriteTileAdvancedBuildMask`，将 `opt.advancedBuildMask` 保留为地块当前 `m_cachedOptions.advancedBuildMask`（`+0x9C`）；
   - 若 `token.rewriteTileHeightType` 为真，直接将 `opt.heightType` 写入 `m_cachedOptions.heightType`（`+0xA0`）；若同时 `token.rewriteTileHeight` 为真，再将 `token.get_rewriteHeight()` 写入 `m_tokenOverlapHeight`（`+0xAC`）；
   - 调用 `Tile.TryUpdateOptions(opt, token.keepCurrentPassableMask, token.ignoreBlockAnyRoutes, token.keepCurrentBuildableType)`；
   - 若 `TryUpdateOptions` 返回 `false`，调用 `BattleController.instance.eventPool.Emit(BattleEvent.ON_BLOCK_ANY_ROUTES /* 23 */, token)` 广播封路事件（由 `UIController._OnBlockAnyRoutes` 触发 `ALERT_BLOCK_ANY_ROUTES` 提示）并返回 `false` 拒绝部署。
2. **`Tile.TryUpdateOptions`（`0x91D650`）**：
   - 若 `keepCurrentPassableMask` 为真，将 `newOptions.passableMask` 保留为当前 `m_cachedOptions.passableMask`（`+0x94`）；若 `keepCurrentBuildableType` 为真，将 `newOptions.buildableType` 保留为当前 `m_cachedOptions.buildableType`（`+0x90`）；
   - 调用 `dirtyMask = Tile.RewriteOptions(this, newOptions)`（`0x91CA70`）应用新选项并返回通行性发生变化的 `MotionMask`；
   - **批量模式与封路校验**：
     - 当 `Map.instance.isBatchingTileUpdate`（`Map.m_batchingTileUpdate`，`+0x121`）为 `true` 时，即使 `ignoreBlockAnyRoutes == false` 也跳过可达性校验并返回 `true`，由 `Map.BeginBatchTileUpdate` / `AccumulateDirtyRoutes`（累加至 `Map.m_batchDirtyMask`，`+0x124`）/ `EndBatchTileUpdate` 在批量结束时统一触发重算；
     - 仅当同时满足 `!Map.instance.isBatchingTileUpdate && !ignoreBlockAnyRoutes && dirtyMask != 0` 时，固定以 **`avoidObstacleLike = true`** 调用 `Map.instance.CheckAllRoutesReachable(true)`。SPFA 建图时并未将类障碍物格设为不可通行，而是在 `SPFA._CheckCachedMapReachable`（`0x9136D0`）中基于常规缓存流场校验 **`(node.distance - m_map[targetPos].GetMoveCost(costProfile)) < 1000`**（`TILE_OBSTACLE_LIKE_MOVE_COST`）：该式先扣除查询起格自身代价（起点格为类障碍或坑洞本身不导致失败），再以 `1000` 为剩余路径总代价上限——若类障碍格经 `overrideObstacleLikeMoveCost` 覆写后使扣除起格的剩余总代价 `< 1000` 仍判可达，反之即便全程无障碍、由超长或高代价格（如战壕、字格）累计使扣除起格后的剩余总代价 `>= 1000` 也会判为封路不可达；
   - **校验失败回滚**：
     - 记录当前 `isHidden`，直接将地块初始备份 **`m_originOptions`（`+0x78`）** 的 `24` 字节整体拷回 **`m_cachedOptions`（`+0x90`）**（回滚目标为地块初始配置，而非本次调用前的 `m_cachedOptions` 快照，且不回滚此前写入的 `m_tokenOverlapHeight`）；
     - 调用 `Tile._OnSharedEffectVisibilityChanged(this, isHidden)`；
     - 遍历 `MotionMode.WALK (0)` 与 `MotionMode.FLY (1)`，对 `dirtyMask` 中置位的模式调用 `Map.instance.UpdateRoutes((MotionMode)i)` 重建流场，再调用 `Map.instance.UpdatePassableMap(this)` 还原通行图，最终返回 `false`。
3. **直接覆写缓存（`Tile.RefreshOptionsOnly`，`0x91B820`）**：
   - 记录当前 `isHidden` 后直接以传入的 `Tile.Options` 24 字节全量覆写 `m_cachedOptions`，**不经过 `RewriteOptions`，也不刷新 `Map.m_passableMaps` 与路线**；仅当参数 `token != null`（且 `token.rewriteTileOptions == true`）时再调用 `RefreshTileOptionsViaToken(token)` 同步，末尾调用 `_OnSharedEffectVisibilityChanged(isHidden)`。
4. **撤退还原与脚本改写**：
   - 装置移除或销毁时，`Tile.OnCharacterFinished`（`0x919970`）内联的 `OnTokenFinished` 实际调用的是 **`Tile.RestoreOptionsOnlyViaToken(token)`**（`0x91C7C0`），而非 `Tile.RestoreOptions`（`0x91C930`）。当 `token.rewriteTileOptions == true` 时，该方法先暂存 `isHidden` 以及当前 `m_cachedOptions` 中的 `advancedBuildMask`、`passableMask`、`buildableType`，再调用 `RewriteOptions(m_originOptions)` 将地块刷回初始快照并更新通行图与路线，随后按 `!rewriteTileAdvancedBuildMask`、`keepCurrentPassableMask`、`keepCurrentBuildableType` 回写对应字段，并在 `rewriteTileHeightType` 为真时将 `heightType` 还原为 `m_originOptions.heightType` 且清零 `m_tokenOverlapHeight`。若同格存在多个叠放 `Token`，任一开启 `rewriteTileOptions` 的装置退场均会直接回滚至 `m_originOptions`，不会重新应用槽内剩余装置的地块选项。
   - 关卡脚本或能力动作节点亦可通过 `Nodes.RewriteTileOptions`（支持 `_killLocatedIfNotBuildable` 强制清除不合法已部署干员）、`Nodes.RewriteTileOptionsInRange`、`Nodes.RewriteTileOptionsInSpecifiedArea`、`Nodes.SetRuntimeMapTag`、`Nodes.OverwriteEnemyRoute`、`LevelScriptNodes.ReWriteTileBuildableType` 与 `Tile.OverwriteObstacleLikeMoveCost` 直接改写地块选项或动态路线。

> **`Tile.RestoreOptionsOnlyViaToken`（`0x91C7C0`）通行掩码与流场更新顺序**：该方法先调用 `RewriteOptions(m_originOptions)` 刷新全局 `Map.m_passableMaps` 与 SPFA 流场，随后才在 `token.keepCurrentPassableMask == true`（如障碍物 `trap_001_crate`）时将 `m_cachedOptions.passableMask` 写回旧值，且**不再调用 `Map.UpdatePassableMap` 或 `Map.UpdateRoutes`**。若地块在放置装置前曾被其他机制改写过 `passableMask`（与 `m_originOptions.passableMask` 不同），装置退场后会导致地块自身的 `m_cachedOptions.passableMask` 与全局通行图/SPFA 流场脱同步；此外，`rewriteTileHeightType` 还原高度类型时未调用 `_InitCollider()` 重建 `BoxCollider2D`。

- **`Tile.LocateCharacter`（`0x9196E0`）隐藏地块落位跳过覆写而退场照常回滚**：`Tile.LocateCharacter` 仅在 `!this.isHidden && character is Token token` 时调用 `RefreshTileOptionsViaToken(token)`；当 `tile.isHidden == true` 时直接跳过 `RefreshTileOptionsViaToken`（不执行地块覆写与封路校验）并继续完成落位（`BeforeCharacterLocateOnTile` → `character.OnLocateOnTile`），而装置退场时 `Tile.OnCharacterFinished`（`0x919970`）并不检查 `isHidden`，仍照常按 `m_originOptions` 执行 `RestoreOptionsOnlyViaToken` 回滚。

### 2.2 `Map.CheckAllRoutesReachable` 边界与 `Map.UpdateRoutes` 刷新范围

`Map` 共维护 `5` 类路线容器，但封路校验与流场重建覆盖的容器集合不同：

| 路线容器（`Map` 字段偏移） | 含义 | `CheckAllRoutesReachable` | `UpdateRoutes` |
|---|---|---|---|
| `m_routes`（`+0x70`） | 关卡配置主路线数组 | 参与校验 | 参与重建 |
| `m_extraRoutes`（`+0x78`） | 关卡配置额外路线数组 | 参与校验 | 参与重建 |
| `m_runtimeRoutes`（`+0x80`） | 运行时动态路线字典（`ListDict<uint, Route>`） | 参与校验 | 参与重建 |
| `m_runtimeTraceRoutes`（`+0x88`） | 追踪目标动态路线字典（`ListDict<GridPosition, Route>`） | 不遍历 | 参与重建 |
| `m_runtimeExtraRoutes`（`+0x90`） | 运行时额外路线字典（`ListDict<GridPosition, Route>`） | 不遍历 | 参与重建 |

- **`Map.CheckAllRoutesReachable(bool avoidObstacleLike)`（`0x8EED40`）**：
  - 仅依次遍历 `m_routes`、`m_extraRoutes` 与 `m_runtimeRoutes` 中的每条非空 `Route`，调用 `route.CheckReachable(avoidObstacleLike, BattleOptions.REACHABLE_CHECK_IGNORE_START_TILE)`；其中第二参数固定取自全局开关 `BattleOptions.REACHABLE_CHECK_IGNORE_START_TILE`（决定是否忽略起格本身的可通行性）；任一返回 `false` 即立即返回 `false`；
  - 该函数不遍历 `m_runtimeTraceRoutes` 与 `m_runtimeExtraRoutes`，也不直接扫描在场敌人的实时坐标（仅已生成并登记于 `m_runtimeRoutes` 的路线纳入校验）。
- **`Map.UpdateRoutes(MotionMode motionMode)`（`0x8F7460`）**：
  - 若阻塞标志 `m_blockingRouteUpdate`（`+0x122`）为 `true` 则直接跳过返回；
  - 清空 `m_pathFinding` 中对应 `motionMode` 的缓存（`SPFA.ClearCache(motionMode)` 或 `IPathFinding.ClearCache(motionMode)`）；
  - 依次遍历全部 `5` 类路线容器，对每条 `route != null && route.motionMode == motionMode` 的路线调用 `route.ReconstructNextMap()` 重建流场；
  - 函数自身不遍历在场敌人，也不直接调用 `BasicCursor.OnRouteChanged`。
- **`Map.GenerateRuntimeTraceRoute`（`0x8F05D0`）缓存键硬编码偏移与静默忽略新检查点**：在 `m_runtimeTraceRoutes`（`+0x88`）中维护追踪路线时，`motionMode == MotionMode.FLY (1)` 硬编码以 `key = tracePosition + new GridPosition(1000, 1000)` 作为缓存键与地面模式区分；当缓存键命中时直接返回旧 `Route`，**静默忽略本次新传入的 `checkpointData`**（不同于 `GenerateRuntimeRoute(uint, RouteData)` 与 `GenerateRuntimeExtraRoute` 在键命中时调用 `Route.ReconstructRoute` 原地重建）。新建路线时默认 `startPosition = GridPosition.ZERO`、`endPosition = tracePosition`、`visitEveryCheckPoint = false`、`allowDiagonalMove = false`。

### 2.3 `BuildCondition._CheckBuildable` 完整部署校验链

干员、召唤物与装置的可部署判定由 `Tile.CheckBuildable`、`BuildCondition.CheckBuildable`、上层手牌与模式接口（`Deck.Card.CheckBuildable`、`Character.CheckBuildable`、`DefaultGameMode.CheckBuildable`、`UIDragAndPutDownState._CheckBuildable`）及落地入口（`BattleController.PlayerOp_Spawn` → `_SpawnInternal` → `CreateToken`）协同执行，核心逻辑收敛于 `BuildCondition._CheckBuildable`（`0xB5C280`），按以下顺序短路校验：

1. **战斗控制器存活**：`BattleController.instanceOrNull != null`；
2. **地块额外限制与手操禁止**：`tile.CheckExtraBuildable(sourceData)` 为真，且不满足 `tile.blockManuallySpawn && spawnManually`；
3. **`BuildableType`（高台/地面）判定**：
   - 计算 `ignore = _CheckIgnoreBuildableType(tile, sourceData, checkParams) && (tile.buildableType != BuildableType.NONE)`；其中 **`_CheckIgnoreBuildableType`（`0xB5CD80`）** 检查 `sourceData.shared.blackboard` 布尔键 `"ignore_build_type_by_project"`（`IGNORE_BUILD_TYPE_BY_PROJECTILE`，未对 `sourceData` / `shared` / `blackboard` 判空），为真时倒序扫描 `sourceData.shared.managedProjectiles`，对有效、未销毁且弹道黑板 `"ignore_build_type_target"` 为真的受管弹道读取 `"ignore_build_type_target_range"` 与 `"ignore_build_type_target_dir"`，调用 `LitePhysicsUtil.CheckOverlapInBox(rangeId, tile.gridPosition, proj.gridPosition, dir)`（命中置 `flag = true` 且继续扫完列表），最终返回 `checkParams.ignoreBuildableType || flag`，实现受控弹道划区跨高低台部署；
   - 若 `sourceData?.shared?.blackboard` 中存在布尔键 **`"allow_build_type_include_none_by_ability"`**，则将其值按位或入 `ignore`（允许无视含 `NONE` 在内的地块部署类型限制）；
   - 再按位或入 `CheckIgnoreBuildableTypeByTileType(tile)`（特定 `TileTypesMask` 豁免）；
   - 若 `!ignore`：取 `reqType = (spawnManually && checkManuallyBuildableType) ? manuallyBuildableType : buildableType`，要求 `(reqType & tile.buildableType) != 0` 或同时满足 `gameMode.AllowNoneBuildableType(sourceData)` 与 `tile.buildableType == BuildableType.NONE`；
4. **`AdvancedBuildableMask` 判定**（当 `!ignoreAdvancedBuildableMask`）：要求 `(tile.advancedBuildableMask & this.advancedBuildableMask) == tile.advancedBuildableMask`；
5. **阵营掩码**：`PlayerSideCategories.CheckBelongToMask(operationSide, tile.playerSideMask)`；
6. **模式扩展或槽位叠放**：若 `gameMode.hasExtraBuildCondition` 为真，转交 `gameMode.CheckBuildable(...)`；否则调用 **`BuildCondition.CanBuildOrOverlap(tile, sourceData, spawnManually)`（`0xB5B070`）**：先取 `existing = tile.GetCharacter()`，空地（`existing == null`）直接返回 `!this.excludeNoTargetTile`（`+0x40`，开启后禁止部署于空地）；当格上已有单位（`existing != null`）且 **`this.isTryingOverlapCharacater`（`+0x04`）为 `true` 时直接短路返回 `true`，同时绕过 `OverlapOptions.VerifyOverlap` 与 `Tile.VerifyOverlap` 双重校验**；其余占格情形则读取格上既有单位的 `existing.buildCondition.overlapOptions`，依次经 `VerifyOverlap(existing, sourceData)` 与 `tile.VerifyOverlap(spawnManually)` 检查 `Tile.m_buildSlots`（`SortedDoubleBufferedBuildSlots`）的叠放规则（`enableOverlap` / `onlyManuallyOverlap`）；
7. **地面敌人占格排除**：当 `_excludeOccupiedByWalkEnemy`（`+0x5C`）为真且 `tile.HasWalkEnemy()`（`0x9188D0`）为真时（`HasWalkEnemy` 遍历 `m_enemies`，仅判定是否存在未销毁敌人满足 `enemy.changeableMotionMode == MotionMode.WALK (0)`；判定依据为 `changeableMotionMode` 而非 `pathMotionMode`，故浮空或近地悬浮状态下的敌人不阻挡地面部署，且不检查 `alive` / `isHidden` / `isDisappear`）：
   - 若 `!allowWalkEnemyInHostRange`（`+0x5D`），直接返回 `false`；
   - 若 `allowWalkEnemyInHostRange == true`，通过 `sourceData.tokenOrHostUniqueId`（`+0xA0`）查找宿主干员 `host = unitManager.GetFirstCharacterByUid(hostUid)`，要求 `host != null && host.hasRangeToShow && host.rangeToShow.CheckTargetIn(tile)`（目标格位于宿主攻击/显示范围内时允许在地面敌人脚下部署）；
8. **单键 `tileKey` 精确白名单（`CheckTileKeyBuildableCondition`，`0xB5BDF0`）**：`BuildCondition.tileKey`（`+0x18`）仅为单个 `string` 字段；当 `string.IsNullOrEmpty(this.tileKey)` 为真时返回 `true`，否则严格以 `string.Equals(tile.tileKey, this.tileKey)` 比对，不存在黑名单或多键列表逻辑；
9. **静态额外条件数组**：依次执行 `extraBuildConditionArray` 中每个 `ExtraBuildConditionNode.CheckBuildable`（如 `FilterByTileBlackboard`、`FilterByTileOption`、`FilterByTileEnemy`、`MlyssWtrmanCondition`）；
10. **动态条件掩码与手牌 Buff 条件**：若 `dynamicBuildConditionMask`（`+0x58`）为 `0` 则返回 `true`；否则依次检查 `bitIdx = 0..1`（对应掩码 `1` 与 `2`），**命中首个置位位 `mask = 1 << bitIdx` 后即 `break` 出循环**（若低两位均未置位直接返回 `true`），从 `ExtraBuildConditionUtil` 静态字典按该 `mask` 取出 `List<ExtraBuildConditionNode>` 逐个校验，最后在 `BattleController.GetDeck(operationSide).FindCard(sourceData.uniqueId)` 中查找对应手牌，若存在则返回 `card.CheckExtraBuildableCondiFromCardBuff(tile, mask)`。

此外，在无朝向入口 `BuildCondition.CheckBuildable` 开启 `checkHost == true` 时，还会先根据 `sourceData.tokenOrHostUniqueId`（`+0xA0`）查找宿主干员并调用 **`BuildCondition.CheckHostRangeRelatedBuildCondition(Tile tile, Character host)`（`0xB5BA30`）** 执行宿主范围前置校验：`tile == null` 直接返回 `false`，否则按顺序逻辑与校验 3 项约束（任一启用均要求 `host != null`）：
1. **`limitByHostAbilityRange`（`+0x07`）**：要求 `host.TryFindFirstCommonAbility(this.abilityName, out ability)` 成功且 `ability != null`，再校验 `ability.rangeToShow.CheckTargetIn(tile)`；
2. **`limitByHostAttackRange`（`+0x06`）**：校验 `host.hasRangeToShow && host.rangeToShow.CheckTargetIn(tile)`；
3. **`canNotBuildInHostAttackRange`（`+0x08`）**：要求 `host != null && host.hasRangeToShow == true` 且 `!host.rangeToShow.CheckTargetIn(tile)`；当宿主无显示攻击范围（`!host.hasRangeToShow`）时，该分支直接返回 `false` 拒绝全图部署而非放行。

通过部署条件校验后，单位落地、槽位注册、离场清理与格内实体查询遵循以下地块生命周期链路：

- **叠放前置回调与二次复验（`Tile.OnEntityWillBuild`，`0x91A560`）**：通过 `GetCharacter()` 取出格上现有干员，空地直接返回 `true`；若格上已有单位，先调用 `existing.OnEntityWillOverlap(entity, direction, false)`（允许既有单位响应叠放或动态改写 `enableOverlap`），再紧接调用 `VerifyOverlap(spawnManually)`（`(!m_onlyManuallyOverlap || spawnManually) && m_enableOverlap`）做二次复验。
- **干员入槽注册顺序（`Tile.RegisterCharacter`，`0x91BB60`）**：先读取当前顶层槽位 `oldChar = this.buildSlot.Lock()`，调用虚方法 `OnCharacterEnter(newChar, oldChar)`（此时 `newChar` 尚未加入 `m_buildSlots`）；再遍历 `m_buildSlots` 中所有有效且 `entity.unfinished == true` 的已有单位逐个回调 `buffContainer.OnOwnerOverlapped(newChar)`；最后调用 `m_buildSlots.ClearInvalidElementsIfNotLoop()` 清理失效槽位并执行 `m_buildSlots.Add(newChar)` 按 `SortedDoubleBufferedBuildSlots` 优先级排序入槽（与 `Tile.AddEnemy` `0x915C20` 先加入 `m_enemies` 再回调 `OnEnemyEnter` 的顺序相反）。
- **退场 4 步清理与固定传 `null` 通知（`Tile.OnCharacterFinished` `0x919970` 与 `Tile.OnCharacterLeave` `0x919DA0`）**：当 `m_buildSlots.Contains(character)` 为真时，`OnCharacterFinished` 严格按 4 步执行：① 若 `character is Token token`，内联执行 `OnTokenFinished` 调用 `RestoreOptionsOnlyViaToken(token)`；② 若 `character is Trap trap`，广播 `BattleEvent.ON_TRAP_POST_FINISH (59)`；③ 调用虚方法 `OnCharacterLeave(character)`（此时 `character` 尚未从 `m_buildSlots` 移除）；④ 执行 `m_buildSlots.Remove(character)`（末尾在分支外无条件调用 `m_buildSlots.ClearInvalidElementsIfNotLoop()`）。其中 `OnCharacterLeave` 清理该干员在 `m_extraTileGraphic` 中的附加图形并调用 `RefreshExtraTileGraphic(false)` 与 `OnEntityLeave(character)` 后，正序遍历 `m_listeners` 并**固定向监听器传入 `null`**（`ITileListener.OnLocatedCharacterUpdate(null)`），即便 `m_buildSlots` 中仍有其他叠放单位存活亦不传剩余顶层干员。
- **`Tile.GetEntities_DISPOSE`（`0x917CC0`）仅取顶层槽位遗漏叠放友方**：遍历 `m_enemies` 收集格内全部有效敌人后，友方侧仅调用一次 `this.get_buildSlot()` 读取 `m_buildSlots` 排序后的顶层单位加入返回列表，未遍历其余叠放槽位。当地块上存在多单位叠放（`m_buildSlots.Count >= 2`）时，依赖该接口的检索与结算会遗漏非顶层槽位的其余友方单位。

---

## 3. SPFA 多源流场、视线拉直与多检查点拼接

### 3.1 `PathRequest`、反向 SPFA 松弛与单向边校验

- **寻路请求键（`Torappu.Battle.PathRequest`）**：`SPFA` 使用静态队列 `s_openList` 与按 `MotionMode` 分槽的流场缓存字典 `Dictionary<PathRequest, Route.Node[,]>[] m_cacheMap`（`+0x18`），请求键包含四个维度：
  ```csharp
  public struct PathRequest : IEquatable<PathRequest> {
      public GridPosition targetPos;      // +0x00 目标格坐标（终点或 CheckPoint）
      public MotionMode motionMode;       // +0x08 WALK(0) / FLY(1)
      public bool allowDiagonalMove;      // +0x0C 是否允许斜角移动（Bresenham vs 直线段平滑）
      public PathCostProfile costProfile; // +0x10 None(0) / IgnoreTrench(1)
  }
  ```
- **缓存查询与构图入口（`SPFA.GenerateNextMap`，`0x913010`）**：先检索 `m_cacheMap[(int)request.motionMode]`，命中则通过 `_LoadedCacheMap`（`0x914080`）复制结果；未命中则依次调用 `_GenerateNextMapImpl` 与 `_PostprocessAndMakeNextMapSmoothly` 生成并缓存流场。
- **反向 4 邻域 SPFA 松弛（`SPFA._GenerateNextMapImpl`，`0x913A40`）**：
  1. 双层遍历全图 `row = 0..height-1`、`col = 0..width-1`，对每个格子的 `Route.Node` 调用 `Reset(pos, tile)`；
  2. 清空 `s_openList`，取 `targetTile = m_map[request.targetPos]` 并校验 `targetTile.IsPassable(request.motionMode)`；若目标格本身不可通行，跳过入队直接返回（全图保持未连通状态）；若可通行，置 `distance = 0`、`isInOpenList = true` 并入队 `targetPos`；
  3. 队列非空时出队 `curPos` 并置 `isInOpenList = false`，遍历 4 邻域 `i = 0..3`：
     - 计算 `neighborPos = curPos + GridPosition.GRID_FOUR_WAYS[i]`，校验 `m_map.CheckGridValid(neighborPos)`；
     - 取反向方向枚举 `reverseDir = SharedConsts.REVERSE_FOUR_WAYS[i]`，调用虚方法 `SPFA.CheckPassableGoto(neighborTile, request, reverseDir)`，验证从 `neighborPos` 沿 `reverseDir` 移入 `curPos` 是否允许；
     - **移动代价公式**：
       $$\text{MoveCost} = \begin{cases} 1, & \text{request.motionMode} == \text{MotionMode.FLY} \\ \text{neighborTile.GetMoveCost(request.costProfile)}, & \text{request.motionMode} == \text{MotionMode.WALK} \end{cases}$$
       飞行单位不调用 `Tile.GetMoveCost`，所有可飞行邻格代价恒为 `1`，无视地面障碍、战壕与危险格代价；
     - 若 `!neighborNode.isValid` 或 `curNode.distance + MoveCost < neighborNode.distance`，则更新 `neighborNode.next = curPos`、`neighborNode.distance = curNode.distance + MoveCost`、`neighborNode.hasNext = true`，若 `!neighborNode.isInOpenList` 则置 `true` 并入队 `neighborPos`。
- **单向边校验与派生类**：基类 `SPFA.CheckPassableGoto`（`0x90C0F0`）直接调用 `tile.IsPassableGoTo(pathRequest.motionMode, direction)` 读取烘焙后的有向阻挡边位掩码；特殊模式通过重写该虚方法介入单步边判定，包括 `LhshipSPFA.CheckPassableGoto`（`0x90BFD0`）与 `SandboxV3RanchSPFA.CheckPassableGoto`（`0x915380`）。

### 3.2 视线拉直、`_RaycastBresenhamLine` 与 2×2 防穿角

在反向最短路树生成后，`SPFA._PostprocessAndMakeNextMapSmoothly`（`0x914210`）对全图节点执行路径拉直：

1. 对每个节点先写入 `node.distToFinal = node.distance`；
2. 若 `node.isValid && node.hasNext`，从 `cur = node.next` 出发沿 `next` 链贪心前探 `target = nextMap[cur].next`：
   - 当 `request.allowDiagonalMove == true` 时，调用 `_RaycastBresenhamLine(node.pos, target, request.motionMode, request.costProfile, nextMap)`；
   - 当 `request.allowDiagonalMove == false` 时，调用 `_RaycastSegmentLine(node.pos, target, request.motionMode, nextMap)`（不传入 `costProfile`，仅合并共线正交段）；
3. 只要射线校验通过便推进 `cur = target`，循环结束后将最远直连目标格**直接写回 `node.next`（`GridPosition`）**。实际平滑转向点 `Route.Node.nextTurn`（`Vector2`）并不在该阶段写入，而是在之后的 `Route._GenerateNextTurn`（`0x9116D0`）中基于拉直后的 `next` 链预计算。

**`_RaycastBresenhamLine`（`0x9144E0`）与 `_CheckRectangeAllClear`（`0x9138C0`）防穿角规则**：

1. **主轴与方向归一**：比较 `|a.row - b.row|` 与 `|a.col - b.col|` 确定 `steep`（增量较大的轴为主步进轴），并交换端点使主轴起点 `<=` 终点，计算主轴差 `dPrimary`、次轴绝对差 `absDSec`、次轴步进 `stepSec ∈ {+1, -1}` 与初始误差 `err = -dPrimary`；
2. **窄幅矩形清空预检（仅 `absDSec <= 1`）**：仅当次轴总偏移 `absDSec <= 1` 时，调用 `_CheckRectangeAllClear` 对起终点闭区间包围矩形 `[rowMin..rowMax] × [colMin..colMax]` 逐格检查 `CheckObstacleLikeOrInvalid(motion, profile)`，任一格命中即返回 `false`；当 `absDSec > 1` 时跳过整块矩形预检，直接进入 Bresenham 步进循环；
3. **逐格推进与 2×2 两侧角格及四边校验**：
   - 主循环每格先检查当前格 `CheckObstacleLikeOrInvalid == false` 与主轴正向出边 `IsPassableGoTo(motion, steep ? UP(0) : RIGHT(1)) == true`；
   - 更新误差 `err += 2 * absDSec`。当 `v24 < v49 && err >= 0` 触发斜向步进（主轴推进 `v24 → v24 + 1` 且次轴同步推进 `v25 → v25 + stepSec`）时，强制同时校验该 `2×2` 网格单元的：
     - **两个正交侧角格**：`(v24, v25 + stepSec)` 与 `(v24 + 1, v25)` 的 `CheckObstacleLikeOrInvalid(motion, profile)` 必须均为 `false`；
     - **全部 4 条有向过渡边**：`(v24, v25) -> (v24 + 1, v25)`（步首已检）、`(v24, v25) -> (v24, v25 + stepSec)`、`(v24 + 1, v25) -> (v24 + 1, v25 + stepSec)` 与 `(v24, v25 + stepSec) -> (v24 + 1, v25 + stepSec)` 的 `IsPassableGoTo` 必须全部为 `true`，确保斜向拉直既不擦过障碍/坑洞拐角，也不穿透 `MapData.Edge` 单向或双向阻挡边；
   - 全部通过后令 `v25 += stepSec`、`err -= 2 * dPrimary`。

### 3.3 `Route._ReconstructNextMapInto` 多检查点逆向拼接与多蓝门

`Route` 除默认流场 `m_targetNextMap`（`+0x28`）与 `m_checkpointsNextMap`（`+0x30`）外，还维护按敌方 `PathCostProfile` 懒创建并缓存的 `Dictionary<PathCostProfile, Route.ProfiledNextMaps> m_profiledNextMaps`（`+0x38`）。`Route._ReconstructNextMapInto`（`0x912120`）按以下流程完成终点与多检查点流场的逆向拼接：

1. **生成终点流场**：对 `m_data.endPosition` 调用 `_GenerateNextMap` 生成 `targetNextMap`，随后调用 `_GenerateNextTurn(m_data.endPosition, targetNextMap, null)`；初始化下游流场引用 `nextFlow = targetNextMap` 与传送落点记录 `appearCp = null`；
2. **逆序遍历检查点（`i = checkpointsNextMap.Length - 1` 递减至 `0`）**：
   - **当 `checkpointsNextMap[i] != null`（移动类检查点）**：
     1. 调用 `_GenerateNextMap(m_data.checkpoints[i].position, checkpointsNextMap[i], costProfile)` 生成本段流场；
     2. 调用 `_GenerateNextTurn` 计算本段 `nextTurn`：若 `appearCp == null`，传入下游流场 `nextFlow` 以跨越检查点边界平滑预转向；若 `appearCp != null`（后接传送检查点），则传入 `null` 截断跨传送预转向；
     3. 确定下游接续坐标 `targetPosInNext`：若 `appearCp != null` 取 `appearCp.position`（传送落地格），否则取本检查点终点 `m_data.checkpoints[i].position`；
     4. 读取 `baseDist = (nextFlow != null) ? nextFlow[targetPosInNext].distToFinal : 0`，遍历全图所有有效节点累加全局剩余距离：
        $$\text{checkpointsNextMap}[i][r, c].\text{distToFinal} = \text{baseDist} + \text{checkpointsNextMap}[i][r, c].\text{distance}$$
     5. 更新 `nextFlow = checkpointsNextMap[i]` 并重置 `appearCp = null`。
   - **当 `checkpointsNextMap[i] == null`（非移动类检查点）**：检查 `m_data.checkpoints[i].type == CheckpointType.APPEAR_AT_POS (6)`；若是，则记录 `appearCp = m_data.checkpoints[i]`，供紧邻其前方的移动检查点衔接落点 `distToFinal` 与截断 `nextTurn`。

`Route` 对外提供的终点距离查询与单坐标可达性查询存在以下实现细节：
- **`Route.GetDistToFinal()`（`0x910280`）与 `Route.GetDistToFinal(GridPosition)`（`0x9101A0`）首检查点非移动类空引用边界**：`Route.ctor` 与 `ReconstructRoute` 仅为 `MOVE (0)`、`PATROL_MOVE (8)`、`MAP_OFFSET_MOVE (10)` 三类检查点分配 `m_checkpointsNextMap[i]` 流场矩阵，其余检查点类型的数组槽位为 `null`；但 `GetDistToFinal` 两个重载在经 `Map.instance.CheckGridValid` 校验后，仅判断 `m_checkpointsNextMap.Length != 0` 便直接读取 `m_checkpointsNextMap[0]` 并无判空索引 `[row, col].distToFinal`（均使用 `Map.instance` 单例与默认流场，不区分 `PathCostProfile`）。当路线首个检查点 `checkpoints[0]` 非 `{MOVE, PATROL_MOVE, MAP_OFFSET_MOVE}`（如 `WAIT_FOR_SECONDS`、`DISAPPEAR`、`APPEAR_AT_POS`、`ALERT`）时，`m_checkpointsNextMap[0] == null` 会抛出 `NullReferenceException`。
- **`Route.CheckReachable(Vector2)`（`0x90FA90`）与 `Route.CheckReachable(GridPosition)`（`0x90FBD0`）单段终场判定**：在校验 `m_map.CheckGridValid` 后仅读取默认终段流场 `m_targetNextMap[grid].isValid`（`node.distance >= 0 && node.tile != null`），既不检查检查点段流场 `m_checkpointsNextMap`，也不执行 `avoidObstacleLike` 的 `< 1000` 障碍代价过滤，且不区分 `PathCostProfile`（区别于 `Route.CheckReachable(bool, bool)` `0x90F870`）。因此下文依赖 `Route.CheckReachable(this.gridPosition)` 的 `Enemy.TryReassignRouteAndCacheOrigin` 不会拦截检查点不可达或需穿越高代价类障碍/坑洞的改道。

对于多蓝门地图或运行时改线场景，`Map.GetNearestEndPointTile` / `_GetNearestPointTile` 可基于 `Map.m_endTiles` 检索最近可用终点，并配合敌方动态改道与路线重构接口族处理临时路径切换：
- **最近起终点检索的副作用与残留引用（`Map._GetNearestPointTile`，`0x8F7E00`）**：`GetNearestEndPointTile` 与 `GetNearestStartPointTile` 共用该核心逻辑。函数先调用 `LegacySortUtil.LegacySort` 对传入的候选列表（直接为 `Map.m_endTiles` 或 `Map.m_startTiles`）执行**原地排序**，永久改变内部元素顺序；随后构造 `visitEveryCheckPoint = true`、`allowDiagonalMove = false` 的临时 `RouteData` 逐个生成路线并检测可达性，**命中首个可达候选即返回**（按几何排序取首个可达，而非全局 SPFA 最短路最小）；每次循环均将结果写入输出参数 `out route`，当全部候选均不可达返回 `null` 时未将 `out route` 清零，导致调用方残留最后一次失败候选格对应的无效 `Route` 引用。
- **带可达性回滚的缓存改道（`Enemy.TryReassignRouteAndCacheOrigin`）**：先将当前路线与游标索引缓存至 `m_cachedRoute` / `m_cachedCursorIndex`，执行 `ReassignRoute(route, 0)` 后立即检测 `Route.CheckReachable(this.gridPosition)`；若新路径不可达，则自动回滚至缓存的原路线与原进度并返回 `false`；
- **仅改终点且保留进度（`Enemy.ReassignRouteEndPointOnly`）**：首次调用时缓存原路线，浅拷贝全部检查点仅替换终点（`revertToDefault == true` 时切回 `m_routeEndPosition`），并调用 `DirectionCursor.AssignHostRouteProgress(oldCursorIndex)` 保留已有检查点进度，避免敌人倒退回起始检查点；
- **恢复缓存路线（`Enemy.RestoreCachedRoute`）**：仅当 `m_cachedRoute != null && m_cachedCursorIndex >= 0` 时恢复缓存路线与原进度，否则报错失败；
- **定点移动与长期停驻重构（`Enemy.ReconstructRouteWithTargetGridMove`）**：将路线重构为两段检查点并保留原路线终点 `endPosition`——CP0 为 `MOVE (0)` 至 `targetPosition`（仅当 `|offset|^2 >= 1e-10` 时写入 `reachOffset`），CP1 为于 `targetPosition` 执行 **`WAIT_FOR_SECONDS (1)` 且等待时长硬编码为 `999999.0f` 秒**（逻辑上的长期停驻，计时超过 999,999 秒后等待检查点到期，敌人将自动恢复移动走向原终点）。
- **最近可通达格 BFS 搜索（`MapUtil.SearchNearestAccessibleTile` `0xB7B0A0` 与 `_IsTilePassable` `0xB7C180`）**：复用静态容器 `s_bfsQueue`、`s_bfsVisited`、`s_bfsResult`（非可重入），从 `enemy.rootTile` 起沿 `GRID_FOUR_WAYS` 展开 4 邻域搜索（起点格不经 `conditionChecker` 检验，仅在无匹配时作兜底返回值）：
  - **非按层终止**：外层循环每次仅出队单个地块展开其 4 邻域，只要本次出队节点的邻域内出现任意 1 个满足 `_IsTilePassable && (conditionChecker == null || conditionChecker(tile))` 的候选格便立即跳出循环，不再继续展开同层队列中的其余节点；
  - **不检有向阻挡边**：邻域扩展仅检地图边界、未访问标记与 `_IsTilePassable`，不调用 `Tile.IsPassableGoTo`，可穿透 `MapData.Edge` 单/双向阻挡边；
  - **通行判定口径（`_IsTilePassable` `0xB7C180`）**：`tile == enemy.rootTile` 直接返回 `true`；任何 `tile.GetCharacter() != null`（格上存在已部署干员、召唤物或装置）的地块一律判不可通并返回 `false`（即便敌人为飞行或不可阻挡单位）；其余情况调用单参 `enemy.cursor.route.CheckReachable(tile.gridPosition)`（`0x90FBD0`，仅查默认终段流场 `m_targetNextMap[grid].isValid`，忽略 `avoidObstacleLike` 与 `PathCostProfile`，坑洞等高代价格在终段流场有效时会被判为可通）；
  - **终点直线距离决胜**：从 `s_bfsResult` 候选格中取到路线最终终点 `enemy.cursor.route.m_data.endPosition` 直线平方距离 `(tile.gridPosition - endPos).sqrMagnitude` 最小者返回（非 SPFA 最短路距离，亦非当前检查点坐标）。

---

## 4. 检查点游标、`MoveState` 状态机与游标推进

### 4.1 `CheckpointType` 全表与 `PatrolMoveCheckpoint.NextCursor`

路线检查点枚举 `Torappu.CheckpointType` 定义 `0..11` 共 `12` 个枚举值（含 `11` 种有效类型与哨兵值 `INVALID`），由 `BasicCursor` 及其子类 `DirectionCursor` 驱动：

| 枚举值 | 名称 | 对应运行时类 | 行为与关键常量 / 方法 |
|---|---|---|---|
| `0` | `MOVE` | `BasicCursor.MoveCheckpoint` | 沿 `m_nextmap` 寻路移动到 `data.position + reachOffset`，含 `CheckReached`、`GetNextDirection`、`GetNextTurn`、`WalkAlongPath` |
| `1` | `WAIT_FOR_SECONDS` | `BasicCursor.WaitForSecondsCheckpoint` | 原地停驻 `data.time` 秒（`+0x20 FP m_time`），支持 `Skip` 与 `TrySkipIfCurrentCheckpointIsWaitForSeconds` |
| `2` | `WAIT_FOR_PLAY_TIME` | `BasicCursor.WaitForPlayTimeCheckpoint` | 原地等待关卡累计游玩时间达到 `data.time` |
| `3` | `WAIT_CURRENT_FRAGMENT_TIME` | `BasicCursor.WaitCurrentFragmentTimeCheckpoint` | 原地等待当前波次片段（Fragment）时间达到阈值 |
| `4` | `WAIT_CURRENT_WAVE_TIME` | `BasicCursor.WaitCurrentWaveTimeCheckpoint` | 原地等待当前波次（Wave）时间达到阈值 |
| `5` | `DISAPPEAR` | `BasicCursor.DisappearCheckpoint` | 触发实体隐身/退场状态（如钻地或进入传送门），默认过渡时长 `0.3s` |
| `6` | `APPEAR_AT_POS` | `BasicCursor.AppearAtPosCheckpoint` | 在目标格 `targetGrid` 现身并强制刷新坐标（`needUpdateLocationAfterReached = true`），默认过渡时长 `0.3s` |
| `7` | `ALERT` | `BasicCursor.AlertCheckpoint` | 触发入场或路径预警提示（如 `DefaultEffects.ENEMY_ALERT`） |
| `8` | `PATROL_MOVE` | `BasicCursor.PatrolMoveCheckpoint` | 继承 `MoveCheckpoint`，在巡逻块内往复移动，内置 `LOOP_MAX = 50` 死循环保护 |
| `9` | `WAIT_BOSSRUSH_WAVE` | `BasicCursor.WaitBossrushWaveCheckPoint` | 等待引航试炼（BossRush）进入指定波次（`+0x20 m_bossrushWave`） |
| `10` | `MAP_OFFSET_MOVE` | `BasicCursor.MapOffsetMoveCheckpoint` | 继承 `PatrolMoveCheckpoint`，叠加地图动态偏移移动 |
| `11` | `INVALID` | — | 无效哨兵值 |

运行期还支持 `BasicCursor.SkipNextCheckPoint` 跳过下一检查点，以及行为节点 `Nodes.InsertCheckPointInRuntimeRoute` 动态插入检查点。

**`BasicCursor.PatrolMoveCheckpoint.NextCursor`（`0x8FD370`）巡逻回绕与死循环保护**：

1. **死循环冻结与计数**：若 `m_inDeadLoop`（`+0x3C`）已为 `true`，直接返回当前游标 `cur_cursor`；若 `m_loopCursor`（`+0x38`）`> 50`（`LOOP_MAX = 50`，因从 `0` 起先判后加，故在第 `52` 次调用时触发），输出错误日志并置 `m_inDeadLoop = true` 返回 `cur_cursor`；否则执行 `++m_loopCursor`；
2. **向前推进判定**：若 `cur_cursor + 1 < route.checkpointCnt`，检查下一检查点类型 `nextType`：只要满足 `(uint)(nextType - 1) <= 9`（即 `nextType` 属于 `[1..10]`，除 `MOVE (0)` 与 `INVALID (11)` 之外的所有类型），直接前进至 `cur_cursor + 1`；
3. **向后回绕巡逻**：仅当 `cur_cursor + 1` 越界或为 `MOVE (0)` / `INVALID (11)` 时，从 `k = cur_cursor - 1` 倒序回扫至 `0`，遇到第一个 `MOVE (0)` 或 `INVALID (11)` 即停止，定位到其后的巡逻块起点 `v7`；若 `v7 == cur_cursor`（前方无法构成回环），返回 `cur_cursor + 1` 离开巡逻块，否则回绕至 `v7`。

### 4.2 `DirectionCursor` 推进、方向选取与前瞻预测

路径到达、掠过与朝向切换阈值常量定义于 `BattleConsts`：
- `ROUTE_REACH_DISTANCE = 0.05f`（精确抵达检查点判定半径）；
- `ROUTE_GOPASS_DISTANCE = 0.25f`（经过/掠过路径节点判定半径；`MarblesCursor` 使用 `SPECIAL_ROUTE_GOPASS_DISTANCE = 0.65f`）；
- `ROUTE_MIN_CHANGE_FACE_DISTANCE_SQR = 0.0625f`（最小切换朝向平方距离阈值，即 $0.25^2$）。

- **`DirectionCursor.OnTick(FP deltaTime, bool checkReached = true)`（`0x8E91F0`）**：当 `m_cursor < m_route.checkpointCnt` 时，先调用当前检查点 `cp.OnTick(deltaTime)`（推进等待计时等）；若 `checkReached == true`，取当前定位器坐标 `locPos = GetLocatorPosition()` 并判断 `cp.CheckReached(locPos)`（其中 `MOVE` 类检查点按 `ROUTE_REACH_DISTANCE = 0.05f` 判定），抵达后调用 `_MoveNext()` 推进游标。
- **`DirectionCursor.GetNextDirection()`（`0x8E8390`）**：
  1. 取 `locPos` 与 `curGrid = GridPosition.FromVectorPosition(locPos)`；若 `!m_route.map.CheckGridValid(curGrid)`，直接返回 `Map.instance.GetDirectionToGoBackFromInvalidPos(curGrid)`；
  2. **逐格 / 逐节点中心访问校准（三选一互斥分支，以 `ROUTE_GOPASS_DISTANCE = 0.25f` 为经过半径）**：
     - `visitEveryTileCenter`（`+0x41`）：若 `!m_visitedMap[curGrid]`，未进入 `curGrid.asLocalPosition` 经过半径时返回指向该格中心的单位向量，进入后置 `m_visitedMap[curGrid] = true` 再继续后续寻路；
     - `visitEveryNodeCenter`（`+0x42`）：维护 `m_nextGrid`（`+0x78`），当 `curGrid != m_nextGrid` 时更新为 `_GetNextGrid(curGrid)`；若 `!m_visitedMap[m_nextGrid]` 且未进入其中心半径，返回指向 `m_nextGrid` 中心的单位向量，进入后标记已访问并推进 `m_nextGrid = _GetNextGrid(m_nextGrid)`；
     - `visitEveryNodeStably`（`+0x60`）：当 `curGrid != m_nextGrid` 时更新 `m_nextGrid = _GetNextGrid(curGrid)`；若 `CheckPassable(m_route.motionMode, m_nextGrid)` 为真，未进入中心半径前朝向 `m_nextGrid` 中心，进入后再推进至 `_GetNextGrid(m_nextGrid)`；
  3. **终段或检查点方向循环**：
     - 若 `m_cursor >= m_route.checkpointCnt`：查询 `m_route.GetTargetNextMap(pathCostProfile)[curGrid]`，无效节点返回零向量，有效节点返回 `normalize(node.GetSafeNextPosition() - locPos)`；
     - 若 `m_cursor < m_route.checkpointCnt`：调用 `cp.GetNextDirection(locPos)`；若 `!cp.CheckReached(locPos)` 直接返回该方向；若已抵达，当 `cp.needUpdateLocationAfterReached`（如 `AppearAtPosCheckpoint`）为真时刷新 `locPos`，随后 `_MoveNext()` 进入下一轮循环。
- **`DirectionCursor.PredictFuturePosition(float predictDist, bool updateCursor = false, bool skipDisappearCheckpoint = false)`（`0x8E9610`）**：
  - 从 `curPos = GetLocatorPosition()` 与 `idx = m_cursor` 开始前瞻；若 `idx >= checkpointCnt`，必要时同步 `m_cursor` 并调用 `m_route.GetPredictFuturePositionWithoutCheckpoints(curPos, predictDist)` 计算终段预测落点（受下方客户端 Bug 影响，该调用仅沿初始流向直线外推，不沿终段流场拐点弯折）；
    - <span class="client-bug-badge">客户端 Bug</span> **`Route.GetPredictFuturePositionWithoutCheckpoints`（`0x9105C0`）误将总剩余距离当作单段长度导致拐点循环恒早退**：函数先通过 `_GetEstimatedDistToFinalWithoutCheckpoints` 得到 `estDist = curNode.distance + Dot(gridCenter - pos, safeNextDir)`，满足 `predictDist >= estDist` 时直接返回 `endPosition`；在有效流场分支内令 `remainDist = max(0f, predictDist - Dot(gridCenter - pos, safeNextDir))`，随后在 `curNode.hasNext` 循环首句误将 `curNode.distance`（SPFA 至终点的全剩余总代价，而非至 `curNode.next` 的单段距离）用作单段长度执行 `if (remainDist <= (float)curNode.distance) break; remainDist -= (float)curNode.distance;`。因进入该分支必满足 `predictDist < estDist`（即 `predictDist - Dot(...) < curNode.distance` 且 `curNode.distance >= 0`），条件在首轮即恒成立并直接 `break`，后续沿 `curNode.next` 拐点推进的循环体成为死代码，最终仅沿当前格 `curNode.GetSafeNextDirection()` 直线外推 `curNode.pos.asLocalPosition + safeNextDir * remainDist`（且固定读取默认 `m_targetNextMap`、忽略 `PathCostProfile`；遇拐角时落点可能穿墙，进而使依赖该落点的 `Enemy.Blink` 因落点不可通行而失败）。
  - 遇到 `PosRelatedCheckpoint` 时计算 `dist = |cp.targetPos - curPos|`：若 `dist < predictDist`，扣减 `predictDist -= dist`，在 `!skipDisappearCheckpoint && _CheckNextCpShouldNotSkip(idx)` 成立时直接返回 `cp.targetPos`，否则推进 `curPos = cp.targetPos` 并经 `_PeekNextCursor` 继续前探；若 `dist >= predictDist`，必要时同步 `m_cursor = idx` 并按剩余距离 `Vector2.Lerp` 返回落点。其中 `_CheckNextCpShouldNotSkip(int cur_cursor)`（`0x8EA8F0`）调用虚方法 `nextIdx = m_checkpoints[cur_cursor].NextCursor(cur_cursor)` 并仅判断 `nextIdx < checkpointCnt && m_checkpoints[nextIdx] is BasicCursor.DisappearCheckpoint`——仅检测紧邻下一索引是否为消失检查点，完全不拦截任何 `Wait*` 等待检查点（与 `PredictFuturePositionAlongPath` 内部会跳过中间非移动点继续向后扫描的 `_ShouldStopBeforeCheckpointTarget` `0x8EB360` 不同），且直接调用虚方法 `NextCursor` 在当前检查点为 `PatrolMoveCheckpoint` 时会递增 `m_loopCursor`。`DirectionCursor` 同时向仇恨索敌提供 `distToExit` / `distToExitPrecise`（详见 [可选性与索敌仇恨](../targeting/target-selection.md)）。

### 4.3 `Enemy.States.MoveState.OnTick` 与 `Enemy._MoveByCursor`

**`Enemy.States.MoveState.OnTick`（`0xB120E0`）10 级短路抢占顺序**：

1. `isDialogTarget` → 切入 `DIALOG (15)`；
2. `isActuallyLevitate` → 切入 `LEVITATE (14)`；
3. `isStunned` → 切入 `STUN (4)`；
4. `isFrozen` → 切入 `FROZEN (13)`；
5. `isPalsying` → 切入 `PALSY (16)`；
6. `enemy.blocker != null` 或 `enemy.TryGetCombatTargetBlockee(out _)` → 切入 `COMBAT (3)`（先判 `blocker != null`，再判 `TryGetCombatTargetBlockee`，详见 [阻挡机制与重平衡](./blocking.md)）；
7. `enemy._SearchAttackTarget() == true` → 切入 `ATTACK (2)`；
8. `isFeared` → `FearController.UpdateFearCursor(false)` + `_MoveInFearArea`，并写入 `isHanging`（恐惧优先于诱导）；
9. `isAttracted` → `AttractController.UpdateAttractCursor(false)` + `_MoveInAttractArea`，并写入 `isHanging`；
10. 默认 → 虚调用 `enemy._MoveByRoute`，并写入 `isHanging`。

`FearController` 与 `AttractController` 均以 LIFO 栈维护生效中的同类 Buff，栈顶失效时回退下层，二者在目标格偏移、路线可达性校验与探测副作用上存在显著差异：

- **`Enemy.FearController._TryGetFearRouteReachable`（`0xB0C6E0`）**：检查点附带 `Map.random.RandomVector2(0.25, 0.25)` 随机偏移。每次从栈顶 Buff 对应的候选格列表 `m_fearBuffDict[currentBuff]` 中经 `BattleController.randomImp.Range` 随机抽取候选格并重建临时 `m_fearRoute`，要求同时满足 `m_fearRoute.CheckReachable(avoidObstacleLike: true, ignoreStartTile: BattleOptions.REACHABLE_CHECK_IGNORE_START_TILE)` 与 **`m_fearRoute.GetDistToFinal() <= 5.0f`（SPFA 路径距离上限 `MAX_FEAR_MOVE_DISTANCE = 5`）**；若该格不可达或 SPFA 距离超过 `5.0f`，则直接执行 **`tiles.RemoveAt(idx)` 从当前 Buff 候选列表中永久剔除**（即便敌人后续靠近该格或障碍被移除，该 Buff 剩余持续时间内也不再抽选该格；命中可达格时不删除，后续重抽仍可命中）。
- **`Enemy.AttractController._TryGetAttractRouteReachable`（`0xB02050`）与 `TryGetAttractRouteReachable`（`0xB01980`）**：诱导路线不施加 `reachOffset` 随机偏移，严格朝目标格中心移动。内部 `_TryGetAttractRouteReachable` **不设 SPFA 路径距离上限**（全图可达均可牵引），且硬编码 **`CheckReachable(avoidObstacleLike: true, ignoreStartTile: true)`**（忽略全局开关 `BattleOptions.REACHABLE_CHECK_IGNORE_START_TILE`，仍拒绝穿越类障碍/坑洞）。外部公有探测接口 `TryGetAttractRouteReachable(Tile tile)`（`0xB01980`）在校验 `Map.CheckGridValid` 后直接调用 `_UpdateAttractRoute(routeData)`，当敌人已存在活跃 `m_attractRoute` 时会原地调用 `ReconstructRoute` 覆写其内部流场，即便探测返回 `false` 也不会还原原路线。

**`Enemy._MoveByCursor(DirectionCursor cursor, float deltaTime, out bool isHanging)`（`0xAF33D0`）步进与反射规则**：

1. 若 `entity.isActuallyGroundBound`（束缚于地面），置 `isHanging = true` 并返回 `Vector2.zero`；
2. **越界直线回场**：若 `!Map.instance.CheckGridValid(curGrid)`，调用 `backDir = Map.instance.GetDirectionToGoBackFromInvalidPos(curGrid)`（`0x8F0C80`，分别判断 `row < 0 / >= height`、`col < 0 / >= width` 并累加对应四向单位向量后归一化；两轴同时越界时输出 45° 单位方向），以 `mapPosition + backDir * moveSpeed * deltaTime` 设置位置，`isHanging = MathUtil.IsZero(backDir)`，并将朝向判定位移度量置为 `Vector2.one`（模长平方 `2.0 > 0.0625`）以触发朝向对齐；
3. **正常步进与跨格不可通行 $2\times$ 镜像反射**：
   - 先调用 `cursor.PredictReached(stepDistance, out dir, out nextPos)`；若已可抵达，直接移至 `nextPos` 并经 `DeterministicUtil.ProcessVectorByDeterministic` 处理位移，`isHanging = MathUtil.IsZero(dir) || MathUtil.IsZero(disp)`；
   - 若未抵达，取 `dir = cursor.GetNextDirection()`，经 `delta = m_moveController.CalculateMoveDelta(dir, deltaTime, out isHanging)` 计算单帧位移，并预测落点格 `destGrid = GridPosition.FromVectorPosition(mapPosition + delta)`；
   - 当 `destGrid != curGrid` 且 `!Map.instance.CheckPassable(this.pathMotionMode, destGrid)` 时，计算单位法向量 $\vec{n} = \text{Normalize}(\text{destGrid.asLocalPosition} - \text{mapPosition})$（长度 $\le 10^{-5}$ 时取零向量），对位移向量执行 $2\times$ 镜像反射：
     $$\vec{\Delta}' = \vec{\Delta} - 2(\vec{\Delta} \cdot \vec{n})\vec{n}$$
     再以 `mapPosition + delta'` 设置坐标；
4. **朝向更新与地块事件**：
   - 当 `!m_disableSwitchFaceByMove`（`+0x4F0`）、`!MathUtil.IsZero(dir)` 且 $|\text{disp}|^2 > 0.0625$（`ROUTE_MIN_CHANGE_FACE_DISTANCE_SQR`）时，调用 `FaceTo(_CalculateFaceDirection(dir), false, false)` 并记录 `m_lastMoveDirVec = dir`（`+0x2E0`）。`_CalculateFaceDirection` 在竖直移动且非确定性模式下经 `CameraController.WorldToViewportDirectionV2` 做透视投影判定，若仍呈竖直方向则前瞻 `DirectionCursor.GetNextTurn`；
   - 坐标变更后通过 `Enemy.UpdateCurrentTile` / **`Enemy._UpdateCurrentTile`** 更新地块注册关系：当主地块改变或 `force == true` 时，从旧 `m_currentTile` 调用 `Tile.RemoveEnemy`、向新 `m_currentTile` 调用 `Tile.AddEnemy`，执行 `_UpdatePlayerSideAndMapLayer()`（若 `mapLayer` 变化则派发 `Entity.Event.ON_MAP_LAYER_CHANGED (31)`），回调 `OnRootTileChanged(newTile, oldTile)` 并同步 `newTile.additionalFriction` 至 `m_frictionFactorAdditional (+0x5C4)`；对配置了 `_locateRange != null` 的**多格占位敌人**，还会先从全部旧 `m_currentSubTiles` 逐一 `Tile.RemoveEnemy` 并清空列表，再按 `_locateRange` 查询当前覆盖格，对全部 `tile != m_currentTile` 的副地块逐一调用 `Tile.AddEnemy` 并写入 `m_currentSubTiles`，使多格单位同时触发各副地块上的触发器、机关与敌人计数；
   - `Enemy` 的位移停滞采样字段（`UPDATE_POS_TICK = 5`、`MAX_VALID_MOVE_DIST_SAMPLE = 4`、`m_totalMoveDist` `+0x370`、`m_totalMoveDistSampleAtTime` `+0x378`、`m_updatePosTickerElapsedTime` `+0x380`、`m_totalMoveDistInvalidSampleCount` `+0x388`）独立于 `_MoveByCursor` 之外维护；
   - **常规闪现 vs 无切态瞬移**：常规闪现 `Enemy.Blink` 经 `PredictFuturePosition` 与 `Map.CheckPassable` 校验落点并切入 `BlinkState (12)`，落点不可通行时闪现失败；而 **`Enemy.BlinkWithoutSwitchToBlinkState`** 直接修改坐标并刷新地块，**不切入 `BlinkState (12)`、不调用 `ReleaseBlock()`（不会自动挣脱阻挡），也不校验 `Map.CheckPassable`（可传送至不可通行格）**。

---

## 5. `MoveController` 转向力、避障分离力与传送带

### 5.1 核心常量、转向力与单帧积分

基类 `Torappu.Battle.MoveController` 的核心采样周期与限幅常量如下（子类 `SeparateMoveController` 的序列化字段默认值另见下述）：

```text
OBSTACLE_AVOID_TICK_PERIOD          = 3      (每 3 逻辑帧重采样一次地形避障力)
OBSTACLE_AVOID_FORCE_FACTOR         = 1.0f
MIN_OBSTACLE_AVOID_INFLUENCE_FACTOR = 0.5f
SEPARATION_TICK_PERIOD              = 3      (基类 MoveController 常量；每 3 逻辑帧重采样)
SEPARATION_FORCE_FACTOR             = 3.0f   (基类 MoveController 常量；SeparateMoveController 默认覆写为 1000.0f)
SEPARATION_RADIUS                   = 0.25f  (基类 MoveController 常量；SeparateMoveController 默认覆写为 0.5f)
MIN_SEPARATION_SUM_DELTA            = 0.05f
TILE_NEAR_THRESHOLD                 = 0.25f
Consts.MAX_STEERING_FACTOR          = 100.0f
Consts.MAX_STEERING_FORCE           = 100.0f
```

- **移速换算**：`AttributeType.MOVE_SPEED (6)` 的实际移动速度由 `Entity.get_moveSpeed` 乘以 `BattleOptions.MOVE_MULTIPLIER = 0.5f`（面板 `1.0` 对应 `0.5` 格/秒）。
- **单帧位移与转向力积分（`CalculateMoveDelta` `0x957180` & `_CalculateSteeringForce` `0x958210`）**：
  1. 若 `moveSpeed <= 0` 或 `!m_target.canMove`，直接置 `isHanging = true` 并返回 `Vector2.zero`；
  2. 将期望方向 `dir` 原地单位化，调用虚方法 `CalculateIsHanging(dir, ref avoidSepForce)` 汇总避障力与分离力（3 帧节流由 `CalculateIsHanging` 结合 `m_obstacleAvoidTicker` / `m_separationTicker` 控制，非采样帧复用 `m_lastObstacleAvoidForce` 与 `m_lastSeparationForce`）；若 `dir` 与 `avoidSepForce` 均为零则置 `isHanging = true`；
  3. **转向力公式（`_CalculateSteeringForce`）**：由关卡选项 `LevelData.Options.steeringEnabled` 决定转向系数：
     ```csharp
     float factor = steeringEnabled ? m_steeringFactor : 2.0f;
     Vector2 totalForce = Vector2.ClampMagnitude((dir * moveSpeed - m_lastVelocity) * factor + avoidSepForce, _maxSteeringForce);
     ```
  4. **速度与位移积分（`CalculateMoveDelta`）**：
     ```csharp
     m_lastVelocity = Vector2.ClampMagnitude(m_lastVelocity + totalForce * dt, moveSpeed);
     return m_lastVelocity * dt;
     ```

### 5.2 地形避障力与群体分离力

- **地形避障力（`MoveController._CalculateObstacleAvoidForce`，`0x957B30`）**：
  1. 计算 `curGrid = GridPosition.FromVectorPosition(mapPos)`，网格非法则返回 `Vector2.zero`；
  2. **当前格不可通行（`passableMap[curGrid] == false`）**：遍历 8 邻域（`GridPosition.GRID_EIGHT_WAYS`），在所有合法且 `passableMap[neighbor] == true` 的邻格中寻找格心到 `mapPos` 欧氏距离平方最小的格子，直接返回指向该格的偏移向量 `(Vector2)GRID_EIGHT_WAYS[bestIdx].asLocalPosition`（正交方向模长为 `1`，对角方向为 `(±1, ±1)`，不再归一化；若 8 邻域全不可通行则返回零向量）；
  3. **当前格可通行**：遍历 8 邻域偏移 `offset = (row, col)`，计算脚底探测坐标：
     $$\text{probe.x} = \text{footPos.x} + \text{offset.col} \cdot \text{\_halfBodyWidth}, \quad \text{probe.y} = \text{footPos.y}$$
     X 轴叠加 `col * _halfBodyWidth`，Y 轴乘数为 `0.0`（不叠加 `row` 方向偏移）。当 `neighborGrid = curGrid + offset` 合法且 `Map.CheckObstacleLikeOrUnpassable(motionMode, neighborGrid) == true` 时，按阈值 `TILE_NEAR_THRESHOLD = 0.25f` 计算侵入量：
     $$p_x = \max(0, (\text{probe.x} - \text{curCenter.x}) \cdot \text{col}), \quad p_y = \max(0, (\text{probe.y} - \text{curCenter.y}) \cdot \text{row})$$
     $$d_x = |\text{col}| \cdot (p_x - 0.25), \quad d_y = |\text{row}| \cdot (p_y - 0.25)$$
     - 若为斜向邻格且 $d_x > 0 \land d_y > 0$：令 $a = 0.5(d_x + d_y)$，累加 $\text{sum} \mathrel{+}= (-2a \cdot \text{col},\; -2a \cdot \text{row})$；
     - 若为正交邻格且 $d_x > 0 \lor d_y > 0$：累加 $\text{sum} \mathrel{+}= (-2 d_x \cdot \text{col},\; -2 d_y \cdot \text{row})$；
     - 最终返回 `sum.normalized`。
- **群体分离力（`SeparateMoveController..ctor` `0x9DACB0`、`CalculateIsHanging` `0x9DA080`、`_CalculateSeparationForce` `0x9DA220`）**：
  - **子类默认序列化参数**：`SeparateMoveController..ctor`（`0x9DACB0`）将实际参与计算的序列化字段默认初始化为 `_separationForceFactor = 1000.0f`（`+0x60`）、`_separationRadius = 0.5f`（`+0x64`）、`_minSeparationSumDelta = 0.05f`（`+0x68`）与 `_separationTickPeriod = 3`（`+0x6C`），与基类 `MoveController` 常量 `SEPARATION_FORCE_FACTOR = 3.0f` / `SEPARATION_RADIUS = 0.25f` 不同。
  1. **邻近敌人检索**：当 `RemoteConfig.instance.enableDynamicTree == true` 时，以 `(worldPosition.xy, _separationRadius)` 更新 `TCircle m_circle`（`+0x78`）并调用 `physicManager.QueryEnemy` 检索附近敌人；否则调用 `Map.GetAdjacentTilesEnemies(self.rootTile, ...)` 仅收集当前格与邻格敌人；
  2. **过滤条件**（须同时满足）：
     - $|dx| < \text{\_separationRadius} \land |dy| < \text{\_separationRadius}$（采用 $L_\infty$ 正方形方盒过滤，而非欧氏圆形距离）；
     - `other.isMovingBySelf == true`；
     - `other != self`；
     - 排除正在索敌追踪目标的敌人（`!(other is IUseEnemyTrace t && t.hasTargetInRange)`）；
  3. **斥力累加与速度比缩放合成**：令 $L_1$ 截断分母 $\text{denom} = \max(|dx| + |dy|,\; \text{\_minSeparationSumDelta})$，将 $(dx / \text{denom},\; dy / \text{denom})$ 累加至 `sumDelta`；若 $|\text{sumDelta}| > 10^{-5}$ 则单位化为 `unit`，取反并乘以系数输出基分离力 $\vec{F}_{\text{sep}} = -\text{unit} \cdot \text{\_separationForceFactor}$。随后在 `SeparateMoveController.CalculateIsHanging`（`0x9DA080`）中（周期节流由 `m_separationTicker.Tick()` 触发重算并重置为 `_separationTickPeriod`），按当前速度比缩放后叠加至 `resultForce`：
     $$\vec{F}_{\text{result}} \mathrel{+}= \vec{F}_{\text{sep}} \cdot \frac{\|\vec{v}_{\text{last}}\|_2}{\text{moveSpeed}}$$
     静止或低速起步阶段（`m_lastVelocity` 接近零）分离力贡献为零或按比例缩减，随实际速度逼近 `moveSpeed` 线性增至 `1.0×`。
- 特殊关卡机制另提供 `MarblesMoveController`、`Act6FunMoveController` 等移动控制器变体；多敌被同一干员阻挡时的散开站位由 `BlockBalancer.CalculateBlockOffset`（`0xB70EC0`）接管（详见 [阻挡机制与重平衡](./blocking.md)）。

### 5.3 传送带速度叠加、免疫条件与分步边界裁剪

传送带由挂载于 `Tile.m_listeners` 的 `ConveyorEnemyTileListener` 与 `MoveController.OnTick`（`0x957920`）独立驱动：

1. **多源矢量叠加（`ConveyorEnemyTileListener.AccumulateConveyorVelocityForEntity`，`0x109A970`）**：
   - `Tile.TryGetConveyorVelocityForEntity`（`0x91D460`）遍历当前格上的 `IConveyorTileVelocitySource`，调用 `AccumulateConveyorVelocityForEntity`；
   - 当 `tile` 属于 `m_appliedTiles`（`+0x48`）、`m_hasLockedVelocity`（`+0x38`）为真、`m_velocityPerSecond`（`+0x3C, +0x40`）非零且通过 `_targetValidator.Validate(entity)`（`+0x30`）时，将每秒速度矢量累加至 `sumPerSecond`（对应黑板键 `conveyor_velocity_x`、`conveyor_velocity_y`、`conveyor_speed`）。
2. **免疫条件（`MoveController._ConveyorMove`，`0x958F00`）**：
   - 仅当 `deltaTime > 0`、`m_target` 为有效 `Enemy` 且同时满足以下全部前置条件时施加传送带位移（任一不满足即免疫）：
     1. 未处于交战或被阻挡状态（`!enemy.isInCombat`，涵盖 `isBlocked` 情形）；
     2. 未处于浮空状态（`!enemy.isLevitate`）；
     3. 未处于失衡状态（`!enemy.isUnbalanced`）；
     4. 不具备传送免疫（`!enemy.attributes.GetAbnormalImmune(AbnormalFlag.TELEPORTED /* 44 */)`，即 `AttributesData.teleportImmune` 同步免疫传送带）。
3. **分步防穿墙裁剪（`MoveController._ClampConveyorDelta`，`0x958BF0`）**：
   - 读取 `enemy.rootTile.TryGetConveyorVelocityForEntity` 得到 `velPerSec`，计算原始帧位移 `rawDelta = velPerSec * deltaTime`；
   - 按 `steps = max(1, (int)ceil(|rawDelta|))` 均分为单步增量 `stepDelta = rawDelta / steps`；
   - 循环执行 `steps` 次：调用 `_ClampConveyorDeltaSingleStep(origin + accum, stepDelta)`（内部经 `_ClampConveyorDeltaByBodyEdge` 与 `_CanConveyorEnterGrid` 按身体边缘裁剪）并累加至 `accum`；
   - **首次截断早停**：一旦某步裁剪结果满足 `!MathUtil.IsZero(clampedStep - stepDelta)`（表明本步已被不可通行格边缘截短），**立即 `break`** 终止剩余步进，将非零 `accum` 叠加至 `enemy.mapPosition`。

---

## 6. 大地图、多层地图与跨区切镜

### 6.1 静态配置现状、复合大地图与切镜相机插件

静态地图结构 `MapData`（`L177882`）包含 `string[] layerRects`（`+0x38`）字段用于定义多层矩形区域。对 `2.8.01` 全量 `2,813` 份关卡数据（集成战略 `638`、主线 `401`、特殊模式 `746`、活动 `1,028`）扫描结果显示，**`MapData.layerRects` 在全部常规与活动关卡配置中均为空**。

超大地图与多战区切换主要通过**单一超大复合二维网格（`RowSize × ColumnSize`）+ `tile_telin` / `tile_telout` 传送地块 + `DISAPPEAR(5)` / `APPEAR_AT_POS(6)` 路线检查点 + `CameraPlugin` 切镜插件**实现：

| 关卡样本 | 网格尺寸（总格数） | 多战区 / 跨区与相机实现方式 |
|---|---|---|
| `level_act3autochess_m01`<br>（卫戍协议） | `36 × 55`（`1,980` 格） | 以 `tile_acempty`（748）、`tile_forbidden`（599）与 `tile_fence_bound`（90）切分备战区与多战区棋盘，由 4 对 `tile_telin`/`tile_telout` 连接 |
| `level_sandbox1_17`<br>（生息演算） | `40 × 39`（`1,560` 格） | 预置 94 个采集与交互装置；敌方通过 `RandomType=3 / RefreshType=3`（`PER_SETTLE_DAY`）按结算日刷新随机包，并配合 14 个 `Branches` 按事件刷怪 |
| `level_act55side_10`<br>（TL-10 活着的重量） | `8 × 50`（`400` 格） | 通过符文 `env_050_act55side_boss` 声明 `act55side_camera_move_plugin`、列分段参数 `fireball_col_ranges: "1-9\|36-48"` 及 `DISAPPEAR` → `APPEAR_AT_POS` 瞬移节点 |
| `level_rogue4_b-8`<br>（萨卡兹集成战略 Boss） | `9 × 36`（`324` 格） | 102 条路线中包含 10 组 `DISAPPEAR` + `APPEAR_AT_POS` 跨段传送，配合 `CameraPlugin="rogue_4_boss4"` 与 `Branches` 实现多段转场 |

**大视野相机插件与凸包约束**：

- `CameraController`（`L392123`）通过 `_TryCreatePlugin` / `_TryCreatePluginByActivity` / `_TryCreatePluginByLevelData` 根据关卡 `LevelData.cameraPlugin`（`+0xB8`）或模式挂载 `CameraController.Plugin`；
- **`DraggableCameraPlugin`**（`L392613`）支持屏幕拖拽（`SCREEN_MODE = 0`）与世界坐标拖拽（`WORLD_MODE = 1`），通过 `UpdateHull` 调用 `_GetMapCorners` 构造地图边界凸包 `ConvexHull m_mapHull`（`+0xB8`），并由 `GetPosInHull` 与 `ResetCameraWithinHull` 将相机平移严格限制在地图凸包内部；
- **`FreeFollowCameraPlugin`** 继承自 `DraggableCameraPlugin`，额外持有跟随目标 `ObjectPtr<Entity> m_target`（`+0xE0`），支持 `SetTarget`、`ZoomIn` 与 `ResetZoom` 动态镜头追踪。

### 6.2 显式多层地图（`MapLayer`）与跨层索敌隔离

在模式层显式启用多层地图支持时（`IGameMode.isMultiLayerMap`），引擎通过 `MapLayer` 枚举、`MapLayerMask` 位掩码（均见 §1.1，其中 `MapLayerMask` 亦用于 `RuneData.Selector.mapLayerMask`）与对应校验链路实现层级隔离：

- **模式支持边界**：覆写 `isMultiLayerMap` 的模式为 `AutoChessGameMode`（含 `ReqChangeBattleMapLayer` 切层请求）与 `MultiplayerGameMode`；仅覆写 `isLargeMap` 的模式包括 `BossRushGameMode`、`CooperateGameMode`、`SandboxGameMode`、`SandboxV3GameMode` 与 `SandboxV3BuildGameMode`。
- **层矩形解析与地块校验**：
  - `Map._InitMapLayers` 遍历 `MapData.layerRects`，逐项调用 `Misc.ParseRect` 存入 `m_mapLayerRects`（`+0xF8`），并取各矩形中心经 `Misc.FlipXY` 对调 XY 后写入 `m_mapLayerCenters[(MapLayer)i]`（`+0x100`）；`Map._InitTilesAndWidgets` 在初始化地块时为每个 `Tile` 写入 `_mapLayer`（`+0x58`）；
  - `Map.CheckTileValid(int row, int col, MapLayer mapLayer = 0)` 依次校验 `CheckGridValid(row, col)`、当传入 `mapLayer != 0`（非 `DEFAULT`）时强制要求 `tile.mapLayer == mapLayer`、排除禁用地块键，最后委托 `gameMode.CheckTileValid` 裁决。
- **单位实时切层与跨层索敌隔离**：
  - 寻路流场 `SPFA` 基于全图二维矩阵与阻挡边计算，跨层移动通过不可通行边界或 `DISAPPEAR` / `APPEAR_AT_POS` 传送完成；敌人每步落格后由 `Enemy._UpdatePlayerSideAndMapLayer` 读取 `m_currentTile`（`+0x398`），立即调用 `Entity.set_mapLayer(m_currentTile.mapLayer)` 同步层级归属（`Entity +0x170`），并经 `gameMode.GetPlayerSideOnMap` 刷新所属阵营 `playerSide`（`+0x20`）；
  - 索敌阶段，`TargetSelector.ValidateTarget` 第一步即判定 `if (!ignoreMapLayer && target.mapLayer != owner.mapLayer) return false;`，默认禁止跨 `MapLayer` 索敌（详见 [可选性与索敌仇恨](../targeting/target-selection.md)）；`TargetOptions` 亦记录来源层 `m_mapLayer`（`+0x44`），技能动作节点提供 `Nodes.ForEachTargetInRange._IsValidTarget`、`Nodes.FilterTargetWithPlayerSide` 与 `Nodes.CreateBuffToUnitInCurrentMapLayer` 执行节点级层隔离；
  - 战斗内切层由相机 `CameraController.CheckSameLayer` / `UpdateLayerCameraOrigins` 与单位 `mapLayer` 同步协同完成（代码库中的 `ClimbTowerLayerState._AnimSwitchLayer` 属于局外保全派驻界面楼层切换动画，与战斗内地块跨层无关）。
- **分层与多子场景独立调度器**：`SchedulerDriver` 除主调度器 `m_mainScheduler`（`+0x18`）外，还通过 `m_subSchedulers`（`+0x20`, `ListDict<int, SchedulerWrapper>`）管理多个子调度器（如生息演算 V3 中 `SandboxV3MultiSceneHolder` 加载的 `LevelData.SubLevelInfo` 子场景），并支持按 `MapLayer` 调用 `SchedulerDriver.GetSchedulerWrapper(MapLayer)` 检索独立波次调度器（详见 [波次调度、敌人组与胜负](../stage/waves-and-enemies.md)）。

---

## 7. 数据结构、枚举与参考源码索引

### 7.1 关键结构与字段偏移

- **`Torappu.Battle.Map`**：
  - `_tiles` (`+0x30`, `Map.Tiles2D`), `_blockedEdges` (`+0x38`), `_deathArea` (`+0x40`), `m_data` (`+0x58`), `m_passableMaps` (`+0x68`), `m_routes` (`+0x70`), `m_extraRoutes` (`+0x78`), `m_runtimeRoutes` (`+0x80`), `m_runtimeTraceRoutes` (`+0x88`), `m_runtimeExtraRoutes` (`+0x90`), `m_pathFinding` (`+0xB8`), `m_mapControllers` (`+0xC8`), `m_mapLayerRects` (`+0xF8`), `m_mapLayerCenters` (`+0x100`), `m_endTiles` (`+0x110`), `m_startTiles` (`+0x118`), `m_batchingTileUpdate` (`+0x121`), `m_blockingRouteUpdate` (`+0x122`), `m_batchDirtyMask` (`+0x124`)
- **`Torappu.Battle.Tile`**：
  - `_tileKey` (`+0x18`), `_height` (`+0x20`), `_locateHeightOffset` (`+0x24`), `_mapLayer` (`+0x58`), `m_blackboard` (`+0x68`), `m_data` (`+0x70`), `m_originOptions` (`+0x78`), `m_cachedOptions` (`+0x90`), `m_baseHeight` (`+0xA8`), `m_tokenOverlapHeight` (`+0xAC`), `m_dynamicPositionController` (`+0xB8`), `m_tileInfo` (`+0xD0`), `m_additionalFriction` (`+0xE4`), `m_tileTypes` (`+0xEC`), `m_buildSlots` (`+0xF8`), `m_enemies` (`+0x100`), `m_listeners` (`+0x108`), `m_extraBuildableCheckers` (`+0x110`), `m_gotoDirectionalPassableMask` (`+0x118`), `m_behaviours` (`+0x120`)
- **`Torappu.Battle.Tile.Options`（`L425659`）**：
  - `buildableType` (`+0x0`), `passableMask` (`+0x4`), `overrideObstacleLikeMoveCost` (`+0x8`), `advancedBuildMask` (`+0xC`), `heightType` (`+0x10`), `forceSetHeightType` (`+0x14`)
- **`Torappu.Battle.Route.Node`（`L424066`）**：
  - `pos` (`+0x0`), `tile` (`+0x8`), `nextTurn` (`+0x10`), `next` (`+0x18`), `hasNext` (`+0x20`), `distance` (`+0x24`), `distToFinal` (`+0x28`), `isInOpenList` (`+0x2C`)
- **`Torappu.Battle.Entity` / `Enemy`（运动模式、寻路与多层相关）**：
  - `Entity.playerSide` (`+0x20`), `Entity.m_changeableMotionMode` (`+0x94`), `Entity.<pathMotionMode>k__BackingField` (`+0x15C`), `Entity.mapLayer` (`+0x170`), `Enemy.m_currentTile` (`+0x398`), `Enemy.m_cachedRoute` (`+0x3B0`), `Enemy.m_cachedCursorIndex` (`+0x3B8`), `Enemy.m_frictionFactorAdditional` (`+0x5C4`)
- **`Torappu.Battle.DraggableCameraPlugin`（`L392613`）与 `FreeFollowCameraPlugin` / `TargetOptions`**：
  - `DraggableCameraPlugin.m_mapHull` (`+0xB8`, `ConvexHull`), `FreeFollowCameraPlugin.m_target` (`+0xE0`, `ObjectPtr<Entity>`), `TargetOptions.m_mapLayer` (`+0x44`)
- **`Torappu.Battle.MoveController`（`L428138`）**：
  - `_steeringFactor` (`+0x18`), `_maxSteeringForce` (`+0x1C`), `_halfBodyWidth` (`+0x20`), `m_steeringFactor` (`+0x24`), `m_target` (`+0x28`, `IMovable`), `m_footOffset` (`+0x30`), `m_lastVelocity` (`+0x38`), `m_lastObstacleAvoidForce` (`+0x40`), `m_lastSeparationForce` (`+0x48`), `m_obstacleAvoidTicker` (`+0x50`), `m_separationTicker` (`+0x58`)
- **`Torappu.Battle.SeparateMoveController`**：
  - `_separationForceFactor` (`+0x60`), `_separationRadius` (`+0x64`), `_minSeparationSumDelta` (`+0x68`), `_separationTickPeriod` (`+0x6C`), `m_relevantUnitsPtr` (`+0x70`), `m_circle` (`+0x78`, `TCircle`)
- **`Torappu.Battle.Enemy.States.Blackboard`（`L460329`）**：
  - `isHanging` (`+0x10`), `isStruggling` (`+0x11`), `m_unbalanceProtectDueTime` (`+0x18`, `FP`), `m_blinkDistance` (`+0x20`), `m_blinkHideTime` (`+0x24`), `m_blinkPos` (`+0x34`)

### 7.2 核心枚举定义

- **`BuildableType`（`L1518917`）**：`NONE = 0, MELEE = 1, RANGED = 2, ALL = 3`
- **`MotionMode` / `MotionMask`（`L1519082` / `L1519092`）**：`MotionMode: WALK = 0, FLY = 1, E_NUM = 2`；`MotionMask: NONE = 0, WALK_ONLY = 1, FLY_ONLY = 2, ALL = 3`
- **`TileData.HeightType` / `HeightTypeMask`（`L177820` / `L177831`）**：`LOWLAND = 0, HIGHLAND = 1, E_NUM = 2`；`NONE = 0, LOWLAND = 1, HIGHLAND = 2, ALL = 3`
- **`MapLayer` / `MapLayerMask`**：`MapLayer: NONE = -1, DEFAULT = 0, LAYER_A = 1, LAYER_B = 2, LAYER_C = 3, LAYER_D = 4, E_NUM = 5`；`MapLayerMask (byte): ALL = 0, LAYER_A = 2, LAYER_B = 4, LAYER_C = 8, LAYER_D = 16, NONE = 255`
- **`MapTags`**：`DEFAULT = 0, NIGHT = 1, MAGICCIRCUIT = 2, ENUM = 3`
- **`SharedConsts.Direction` / `EightWaysDirection`**：`Direction: UP = 0, RIGHT = 1, DOWN = 2, LEFT = 3, E_NUM = 4, INVALID = 4`；`EightWaysDirection: UP = 0, UP_RIGHT = 1, RIGHT = 2, DOWN_RIGHT = 3, DOWN = 4, DOWN_LEFT = 5, LEFT = 6, UP_LEFT = 7, E_NUM = 8, INVALID = 8`
- **`TilePathCostCategory` / `PathCostProfile`（`L376626` / `L376617`）**：`TilePathCostCategory: None = 0, Trench = 1`；`PathCostProfile: None = 0, IgnoreTrench = 1`
- **`TileTypesMask`（`L377072`，`[Flags]`）**：`NONE = 0, DEFAULT = 1, HOLE = 2, END = 4, START = 8, FAKE_HIGHLAND = 16, RESPAWN_ABNORMAL = 32`
- **`TileInfoMask`（`L377087`，`[Flags]`）**：`DEFAULT = 1, PROJECTILE_TRAP_VALID = 2, FIRST_REVEALED = 4, KEEP_REVEALED = 8`
- **`AdvancedBuildableMask`（`L377052`，`[Flags]`）**：`NONE = 0, DEFAULT = 1, DEEP_SEA = 2, TIDE_SEA = 4, NIGHT = 8, HIDE = 16, WOODRD_HOLE = 32, RIDGE_FIELD = 64, ENEMY_FTPRG = 128, RED_FOG = 256, ACT47SIDE_DURING_BALLOON_FLOAT = 512, ACT47SIDE_BANNED = 1024`（`AdvancedBuildableMasks.ALL = 2047`）
- **`CheckpointType`（`L177763`）**：`MOVE = 0, WAIT_FOR_SECONDS = 1, WAIT_FOR_PLAY_TIME = 2, WAIT_CURRENT_FRAGMENT_TIME = 3, WAIT_CURRENT_WAVE_TIME = 4, DISAPPEAR = 5, APPEAR_AT_POS = 6, ALERT = 7, PATROL_MOVE = 8, WAIT_BOSSRUSH_WAVE = 9, MAP_OFFSET_MOVE = 10, INVALID = 11`
- **`Enemy.States.State`（`L460304`）**：`DEFAULT = 0, MOVE = 1, ATTACK = 2, COMBAT = 3, STUN = 4, DEAD = 5, BORN = 6, REACH_EXIT = 7, REBORN = 8, UNBALANCE = 9, FALLDOWN = 10, DISAPPEAR = 11, BLINK = 12, FROZEN = 13, LEVITATE = 14, DIALOG = 15, PALSY = 16, TERMINAL = -1`

### 7.3 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.1–1.2 | `GridPosition::Encode` (`0x214E3B0`)<br>`GridPosition::Decode` (`0x214E370`)<br>`GridPosition::FromVectorPosition` (`0x214E4B0`)<br>`GridPosition::IsAdjacent` (`0x214E590`)<br>`GridPosition::IsAdjacent8Dirs` (`0x214E500`)<br>`GridPosition::RotateVector` (`0x214E640`)<br>`GridPosition::get_asLocalPosition` (`0x214EBC0`)<br>`Map::Init` (`0x8F3C20`)<br>`Map::OnFixedUpdate` (`0x8F43C0`)<br>`Map::TryGetWorldPositionByGridPosition` (`0x8F6AC0`)<br>`Map::GetTilesCenterWorldPosition` (`0x8F26D0`)<br>`Enemy::ChangeMotionMode` (`0xAE5490`)<br>`Enemy::ResetMotionMode` (`0xAEE580`)<br>`Enemy::ChangePathMotionMode` (`0xAE5530`)<br>`Enemy::_CheckMotionModeBlockable` (`0xAF25A0`)<br>`Enemy::CheckReadyToFallDown` (`0xAE5F20`)<br>`Enemy::FallDown` (`0xAE6C60`) | 网格坐标编码<br>网格坐标解码<br>连续坐标转换网格坐标<br>正交 4 邻域判定<br>8 邻域判定<br>朝向旋转变换<br>网格转本地 `Vector2` 坐标<br>地图数据结构初始化<br>地图逻辑帧固定更新<br>网格转世界坐标（`TransformPoint` 前硬置 `Z=0` 丢弃高台高度）<br>多格中心转世界坐标（均值整数截断且非法区返 `Vector3.zero`）<br>切换实体运动模式并紧接解除阻挡<br>还原实体运动模式<br>独立修改寻路流场运动模式<br>比对敌人运动模式与阻挡者对空能力<br>落穴触发前置校验<br>执行坠落坑洞状态切换 |
| §1.3–1.4 | `Tile::IsPassable` (`0x919610`)<br>`Tile::IsPassableGoTo` (`0x919530`)<br>`Tile::OverwriteAdvancedBuildableMask` (`0x91ABB0`)<br>`Tile::get_moveCost` (`0x909E60`)<br>`Tile::GetMoveCost` (`0x918450`)<br>`Enemy::AddPathCostProfile` (`0xAE3CA0`)<br>`Enemy::RemovePathCostProfile` (`0xAEE450`)<br>`Tile::get_isObstacleLike` (`0x909DD0`)<br>`Tile::get_isHoleLike` (`0x907B20`)<br>`Map::GetGotoDirectionalPassableMask` (`0x8F1170`)<br>`HoleTile::get_moveCost` (`0x909FF0`)<br>`HoleTile::get_isHoleLike` (`0x909F30`)<br>`HoleTile::get_isObstacleLike` (`0x909F90`)<br>`HoleTile::OnEnemyEnter` (`0x909B90`)<br>`HoleTile::OnEnemyMotionModeChanged` (`0x909C70`)<br>`BuffTile::OnCharacterEnter` (`0x9018A0`)<br>`BuffTile::OnCharacterLeave` (`0x901990`)<br>`BuffTile::ApplyBuffs` (`0x900F40`)<br>`BuffTile::CheckTargetInBlackList` (`0x901110`)<br>`DynamicBuffTile::SwitchMode` (`0x906880`)<br>`CastTile::OnTrigger` (`0x902820`)<br>`DynamicBuffWoodrdTile::get_isHoleLike` (`0x907CD0`)<br>`DynamicBuffWoodrdTile::SwitchMode` (`0x9079F0`)<br>`DynamicBuffWoodrdTile::CheckEnemiesFallDown` (`0x907300`)<br>`IceTile::OnEnemyEnter` (`0x90B560`)<br>`IceCornerTile::_NormalDirectionDamping` (`0x90AC30`)<br>`IceCornerTile::_AddCentripetalForce` (`0x90A4E0`)<br>`IceCornerTile::_DoOrbitInternal` (`0x90A8A0`)<br>`GravityButtonTile::_IsButtonPressed` (`0x908EE0`)<br>`GravityButtonTile::_CheckEnemiesMass` (`0x9085F0`)<br>`GravityButtonTile::_CheckCharacterBlockCount` (`0x9084A0`)<br>`ToggleTile::OnTrigger` (`0x9600C0`)<br>`WordTile::get_moveCost` (`0x961C90`)<br>`Tile::TryGetConveyorVelocityForEntity` (`0x91D460`) | 校验 `MotionMode` 单格通行性<br>入格有向边通行校验<br>按位叠改扩展部署掩码并在 `checkDefault` 时自动补回/剥离 `DEFAULT(1)`<br>读取默认移动代价<br>按 `PathCostProfile` 返回移动代价<br>引用计数叠加敌方 `PathCostProfile` 位掩码<br>递减引用计数并于归零时按位清除 `PathCostProfile`<br>判定类障碍格属性<br>判定类坑洞格属性<br>烘焙四向阻挡边与邻格通行掩码<br>坑洞格寻路代价<br>坑洞标志返回 `true`<br>坑洞类障碍标志<br>敌方踏入坑洞触发落穴<br>敌方行动模式切换触发落穴<br>干员侧单表 `m_charBuffUids` 叠放前先清旧单位 Buff<br>干员离格清 Buff 并清空共享 `m_charBuffUids`<br>以目标自源挂载地块 Buff，读私有 `_clearBuffsWhenLeft` 而非 `traceBuffUids`<br>校验 `Token._tokenCanBeOverlapDontAddTileBuff` 拒挂地块 Buff<br>切模式直接施加动态 Buff（跳过 `VerifyTarget` 与 `enemy.alive`）并重建特效<br>触发格对目标执行动作序列<br>木板破损后 `isHoleLike` 状态<br>木板完好/破损模式切换<br>遍历格内敌人按标记 Buff 区分 `FLY`/`WALK` 坠坑<br>进入冰面调整摩擦与转向<br>转角冰面法向阻尼力<br>转角冰面轨道向心力<br>转角冰面弧线轨道步进<br>重力机关按压状态判定<br>重力机关检查敌人重量总和<br>重力机关检查阻挡数<br>触发切换格覆写地块选项<br>字格自定义寻路代价<br>汇总地块传送带速度向量 |
| §2.1–2.3 | `Tile::CheckBuildable` (`0x9160D0`)<br>`Tile::RefreshTileOptionsViaToken` (`0x91B940`)<br>`Tile::TryUpdateOptions` (`0x91D650`)<br>`Tile::RewriteOptions` (`0x91CA70`)<br>`Tile::RefreshOptionsOnly` (`0x91B820`)<br>`Tile::RestoreOptionsOnlyViaToken` (`0x91C7C0`)<br>`Tile::RestoreOptions` (`0x91C930`)<br>`Tile::OnTokenFinished` (`0x91A940`)<br>`Tile::LocateCharacter` (`0x9196E0`)<br>`Tile::OnEntityWillBuild` (`0x91A560`)<br>`Tile::RegisterCharacter` (`0x91BB60`)<br>`Tile::AddEnemy` (`0x915C20`)<br>`Tile::OnCharacterFinished` (`0x919970`)<br>`Tile::OnCharacterLeave` (`0x919DA0`)<br>`Tile::GetEntities_DISPOSE` (`0x917CC0`)<br>`Tile::HasWalkEnemy` (`0x9188D0`)<br>`Map::BeginBatchTileUpdate` (`0x8EEC70`)<br>`Map::AccumulateDirtyRoutes` (`0x8EEB00`)<br>`Map::EndBatchTileUpdate` (`0x8EFC60`)<br>`Map::UpdatePassableMap` (`0x8F7310`)<br>`Map::CheckAllRoutesReachable` (`0x8EED40`)<br>`Map::UpdateAllRoutes` (`0x8F6F40`)<br>`Map::UpdateRoutes` (`0x8F7460`)<br>`Map::GenerateRuntimeTraceRoute` (`0x8F05D0`)<br>`Nodes.RewriteTileOptions::Execute` (`0x1204B00`)<br>`BuildCondition::CheckBuildable` (`0xB5B220`)<br>`BuildCondition::_CheckBuildable` (`0xB5C280`)<br>`BuildCondition::_CheckIgnoreBuildableType` (`0xB5CD80`)<br>`BuildCondition::CanBuildOrOverlap` (`0xB5B070`)<br>`BuildCondition::CheckTileKeyBuildableCondition` (`0xB5BDF0`)<br>`BuildCondition::CheckHostRangeRelatedBuildCondition` (`0xB5BA30`)<br>`BuildCondition::CheckIgnoreBuildableTypeByTileType` (`0xB5BD00`)<br>`UIController::_OnBlockAnyRoutes` (`0x13814C0`) | 地块可部署检查入口<br>箱子/装置改写地块选项并广播封路事件<br>动态覆写选项、校验连通性与 `m_originOptions` 回滚<br>写入 `m_cachedOptions` 并返回脏掩码<br>直接 24 字节覆写 `m_cachedOptions`（不刷通行图与路线）<br>装置退场还原 `m_originOptions` 并按标志回写（含 `keepCurrentPassableMask` 脱同步缺陷）<br>直接还原 `m_originOptions` 并重算通行图<br>装置退场还原入口（内联于 `OnCharacterFinished` 并调用 `RestoreOptionsOnlyViaToken`）<br>单位落格注册（`isHidden` 为真时跳过 `RefreshTileOptionsViaToken`）<br>叠放落地前先调 `OnEntityWillOverlap` 再 `VerifyOverlap` 二次复验<br>先 `OnCharacterEnter` 与 `OnOwnerOverlapped` 后清理失效槽并排序入槽<br>敌人先入 `m_enemies` 表再回调 `OnEnemyEnter`<br>4 步退场清理（还原装置选项、广播 `ON_TRAP_POST_FINISH`、`OnCharacterLeave`、移出槽位）<br>清理附加图形并固定向 `m_listeners` 传入 `null`<br>收集格内敌人与顶层单槽位友方（遗漏其余叠放单位）<br>按 `changeableMotionMode == WALK` 判定地面敌占格（不查 `alive`/`isHidden`）<br>开启批量地块更新模式<br>累积批量更新脏运动模式掩码<br>结束批量更新并统一重算路线<br>更新全局通行布尔图<br>校验 `m_routes`、`m_extraRoutes`、`m_runtimeRoutes` 可达性<br>重建全图路线<br>清对应模式寻路缓存并重建 5 类路线容器流场<br>生成追踪路线（`FLY` 偏移 `(1000,1000)` 键且命中缓存忽略新检查点）<br>技能动作节点动态改写/还原地块选项<br>部署条件校验入口<br>10 步完整部署条件、叠放、宿主范围与动态 Buff 校验<br>受管弹道盒形划区无视部署类型校验<br>空地 `excludeNoTargetTile` 与 `isTryingOverlapCharacater` 短路绕过双重 `VerifyOverlap`<br>单个 `string tileKey` 精确白名单比对（空返 `true`）<br>宿主技能/攻击范围约束（`canNotBuildInHostAttackRange` 在无 `rangeToShow` 时全拒）<br>特定 `TileTypesMask` 豁免校验<br>响应封路事件弹出提示文案 |
| §3.1–3.3 | `SPFA::GenerateNextMap` (`0x913010`)<br>`SPFA::_LoadedCacheMap` (`0x914080`)<br>`SPFA::_GenerateNextMapImpl` (`0x913A40`)<br>`SPFA::CheckPassableGoto` (`0x90C0F0`)<br>`LhshipSPFA::CheckPassableGoto` (`0x90BFD0`)<br>`SandboxV3RanchSPFA::CheckPassableGoto` (`0x915380`)<br>`SPFA::_PostprocessAndMakeNextMapSmoothly` (`0x914210`)<br>`SPFA::_RaycastBresenhamLine` (`0x9144E0`)<br>`SPFA::_CheckRectangeAllClear` (`0x9138C0`)<br>`SPFA::_RaycastSegmentLine` (`0x914B80`)<br>`SPFA::CheckReachable` (`0x912B10`)<br>`SPFA::_CheckCachedMapReachable` (`0x9136D0`)<br>`SPFA::ClearCache` (`0x912E90`)<br>`Route::ReconstructNextMap` (`0x910B80`)<br>`Route::_ReconstructNextMapInto` (`0x912120`)<br>`Route::_ComplementFinalDistance` (`0x9113B0`)<br>`Route::_GenerateNextTurn` (`0x9116D0`)<br>`Route::WalkAlongPath` (`0x910E80`)<br>`Route::GetDistToFinal()` (`0x910280`)<br>`Route::GetDistToFinal(GridPosition)` (`0x9101A0`)<br>`Route::CheckReachable(bool, bool)` (`0x90F870`)<br>`Route::CheckReachable(Vector2)` (`0x90FA90`)<br>`Route::CheckReachable(GridPosition)` (`0x90FBD0`)<br>`Map::GetNearestEndPointTile` (`0x8F1790`)<br>`Map::_GetNearestPointTile` (`0x8F7E00`)<br>`Enemy::TryReassignRouteAndCacheOrigin` (`0xAF0820`)<br>`Enemy::ReassignRouteEndPointOnly` (`0xAED810`)<br>`Enemy::RestoreCachedRoute` (`0xAEE600`)<br>`Enemy::ReconstructRouteWithTargetGridMove` (`0xAEDAB0`)<br>`MapUtil::SearchNearestAccessibleTile` (`0xB7B0A0`)<br>`MapUtil::_IsTilePassable` (`0xB7C180`) | 按 `PathRequest` 生成或读取流场缓存<br>从缓存字典加载流场节点<br>4 邻域反向 SPFA 松弛（飞行代价恒为 `1`）<br>邻格与有向阻挡边通行检查<br>特殊模式重载单步边通行判定<br>生息演算牧场模式重载单步边判定<br>贪心视线拉直并改写 `Route.Node.next`<br>Bresenham 射线与 2×2 双侧角格四边防穿角检查<br>窄幅包围矩形无障碍清空预检<br>禁斜切正交共线合并射线<br>连通性校验<br>缓存流场可达性判定（`avoidObstacleLike` 按扣除起格后总代价 `< 1000` 校验）<br>清空对应 `MotionMode` 寻路缓存<br>重建路线流场入口<br>逆向拼接终点与多检查点流场及 `APPEAR_AT_POS` 衔接<br>累加多段检查点全局 `distToFinal`<br>基于拉直后的 `next` 链预计算 `nextTurn`<br>沿路线推演路径<br>起点至终点距离查询（首检查点非移动类时直读 `null` 抛 NRE）<br>指定格至终点距离查询（同上 NRE 缺陷）<br>带 `avoidObstacleLike` 的全路线可达性校验<br>世界坐标单查终段默认流场 `m_targetNextMap[grid].isValid`<br>网格坐标单查终段默认流场 `m_targetNextMap[grid].isValid`<br>搜索最近可用蓝门终点格<br>原地 `LegacySort` 候选列表取首个可达且全失败时残留末次 `out route`<br>缓存原路线并尝试改道（不可达自动回滚）<br>仅替换终点并经 `AssignHostRouteProgress` 保留进度<br>恢复缓存的原路线与游标进度<br>重构为两段检查点（CP1 硬编码等待 `999999.0f` 秒）<br>非按层终止 BFS（不检有向阻挡边、按至终格直线平方距决胜）<br>任何 `GetCharacter() != null` 不可通，其余走单参 `Route.CheckReachable(GridPosition)`（忽略 `avoidObstacleLike`） |
| §4.1–4.3 | `DirectionCursor::CheckReached` (`0x8E8160`)<br>`DirectionCursor::PredictReached` (`0x8E9970`)<br>`DirectionCursor::PredictFuturePosition` (`0x8E9610`)<br>`DirectionCursor::_CheckNextCpShouldNotSkip` (`0x8EA8F0`)<br>`DirectionCursor::_ShouldStopBeforeCheckpointTarget` (`0x8EB360`)<br>`Route::GetPredictFuturePositionWithoutCheckpoints` (`0x9105C0`)<br>`DirectionCursor::GetNextDirection` (`0x8E8390`)<br>`DirectionCursor::OnTick` (`0x8E91F0`)<br>`BasicCursor.PatrolMoveCheckpoint::NextCursor` (`0x8FD370`)<br>`Map::GetDirectionToGoBackFromInvalidPos` (`0x8F0C80`)<br>`Enemy.States.MoveState::OnEnter` (`0xB11E30`)<br>`Enemy.States.MoveState::OnExit` (`0xB12050`)<br>`Enemy.States.MoveState::OnTick` (`0xB120E0`)<br>`FearController` (`0xB0C030`)<br>`Enemy.FearController::_TryGetFearRouteReachable` (`0xB0C6E0`)<br>`AttractController` (`0xB01A90`)<br>`Enemy.AttractController::_TryGetAttractRouteReachable` (`0xB02050`)<br>`Enemy.AttractController::TryGetAttractRouteReachable` (`0xB01980`)<br>`Enemy::Blink` (`0xAE47F0`)<br>`Enemy::BlinkWithoutSwitchToBlinkState` (`0xAE4630`)<br>`Enemy::_MoveByRoute` (`0xAF3B00`)<br>`Enemy::_MoveInFearArea` (`0xAF3CE0`)<br>`Enemy::_MoveInAttractArea` (`0xAF3BE0`)<br>`Enemy::_MoveByCursor` (`0xAF33D0`)<br>`Enemy::_CalculateFaceDirection` (`0xAF2140`)<br>`Enemy::UpdateCurrentTile` (`0xAF0F70`)<br>`Enemy::_UpdateCurrentTile` (`0xAF4960`) | 检查点抵达判定<br>前瞻抵达预测<br>沿检查点与终段流场前瞻预测未来坐标<br>仅检紧邻下一点是否为 `DisappearCheckpoint`（不拦截 `Wait*`，直调 `NextCursor` 会递增 `m_loopCursor`）<br>跳过中间非移动点向后扫描至首个 `DisappearCheckpoint` 或 `MoveCheckpoint`<br>终段未来坐标预测（误用总剩余距离 `curNode.distance` 作单段长度致首轮 `break` 仅直线外推）<br>过格心/节点心校准与检查点期望方向选取<br>游标每帧计时推进与抵达判定<br>巡逻回绕与 `m_loopCursor > 50` 死循环冻结<br>越界网格坐标计算直线回场单位方向<br>进入移动态<br>退出移动态<br>10 级短路抢占与移动策略调度<br>恐惧 LIFO 栈与随机偏移控制<br>`<= 5.0f` SPFA 距离上限与校验失败候选格 `RemoveAt` 永久剔除<br>诱导 LIFO 栈控制<br>无距离上限、硬编码 `ignoreStartTile = true` 的诱导路线可达性校验<br>公有探测入口（探测时就地 `ReconstructRoute` 覆写活跃 `m_attractRoute`）<br>闪现落点预测与通行校验<br>无切态瞬移（不脱阻挡、不检通行性）<br>沿主路线游标移动<br>恐惧区域内移动<br>诱导区域内移动<br>游标驱动位移、越界回场与不可通行格 $2\times$ 镜像反射<br>透视投影与前瞻拐点朝向计算<br>更新当前地块入口<br>主地块与多格 `m_currentSubTiles` 副地块全量注册、切层事件与摩擦同步 |
| §5.1–5.3 | `MoveController::OnTick` (`0x957920`)<br>`MoveController::CalculateMoveDelta` (`0x957180`)<br>`MoveController::CalculateIsHanging` (`0x956EA0`)<br>`MoveController::CalculateTotalForce` (`0x957570`)<br>`MoveController::_CalculateSteeringForce` (`0x958210`)<br>`MoveController::_CalculateObstacleAvoidForce` (`0x957B30`)<br>`SeparateMoveController::.ctor` (`0x9DACB0`)<br>`SeparateMoveController::CalculateIsHanging` (`0x9DA080`)<br>`SeparateMoveController::_CalculateSeparationForce` (`0x9DA220`)<br>`ConveyorEnemyTileListener::AccumulateConveyorVelocityForEntity` (`0x109A970`)<br>`MoveController::_ConveyorMove` (`0x958F00`)<br>`MoveController::_ClampConveyorDelta` (`0x958BF0`)<br>`MoveController::_ClampConveyorDeltaSingleStep` (`0x9588E0`)<br>`MoveController::_ClampConveyorDeltaByBodyEdge` (`0x9586E0`)<br>`MoveController::_CanConveyorEnterGrid` (`0x958550`)<br>`BlockBalancer::CalculateBlockOffset` (`0xB70EC0`) | 每帧驱动传送带位移与周期维护<br>速度与位移单帧积分<br>3 帧节流避障分离力汇总与悬停判定<br>合力汇总<br>`steeringEnabled` 转向力公式<br>8 邻域最近合法格返航力与 X 轴探针避障排斥力<br>默认初始化 `_separationForceFactor = 1000.0f`、`_separationRadius = 0.5f`、`_minSeparationSumDelta = 0.05f`、`_separationTickPeriod = 3`<br>周期节流重算分离力并按速度比 $\|\vec{v}_{\text{last}}\|_2 / \text{moveSpeed}$ 缩放叠加至 `resultForce`<br>L∞ 方盒过滤与忽略索敌追踪敌人的群体分离力<br>校验生效格与目标过滤器并累加传送带速度矢量<br>前置免疫检查与传送带位移入口<br>按 `ceil(\|delta\|)` 分步裁剪并在首次截断时 `break`<br>单步传送带位移边缘裁剪<br>基于身体边缘偏移的传送带边界校验<br>判定传送带能否推入目标格<br>多敌被阻挡时的站位偏移重平衡 |
| §6.1–6.2 | `Map::_InitMapLayers` (`0x8F86C0`)<br>`Map::_InitTilesAndWidgets` (`0x8F9420`)<br>`Map::CheckTileValid` (`0x8EF700`)<br>`Enemy::_UpdatePlayerSideAndMapLayer` (`0xAF5010`)<br>`TargetSelector::ValidateTarget` (`0xA98C90`)<br>`TargetOptions::Init` (`0xA978D0`)<br>`Nodes.ForEachTargetInRange::_IsValidTarget` (`0x11154D0`)<br>`Nodes.FilterTargetWithPlayerSide::Execute` (`0x11BA780`)<br>`Nodes.CreateBuffToUnitInCurrentMapLayer::Execute` (`0x10FB850`)<br>`CameraController::CheckSameLayer` (`0x6F3170`)<br>`CameraController::UpdateLayerCameraOrigins` (`0x6F69B0`)<br>`DraggableCameraPlugin::UpdateHull` (`0x712E80`)<br>`DraggableCameraPlugin::GetPosInHull` (`0x711DF0`)<br>`SchedulerDriver::GetSchedulerWrapper(MapLayer)` (`0x9B9F80`)<br>`AutoChessGameMode::get_isMultiLayerMap` (`0xC97640`)<br>`MultiplayerGameMode::get_isMultiLayerMap` (`0xD1C160`)<br>`SandboxV3MultiSceneHolder::DoSubSceneLoad` (`0xB65C40`) | 解析 `layerRects` 并 `FlipXY` 写入 `m_mapLayerRects`/`m_mapLayerCenters`<br>初始化地块并分配各 `Tile` 归属层<br>非默认层强制校验 `tile.mapLayer == mapLayer`<br>随 `m_currentTile` 同步实体 `mapLayer` 与 `playerSide`<br>`!ignoreMapLayer` 时的默认跨层索敌隔离校验<br>初始化目标选项来源 `MapLayer`<br>范围遍历节点显式传入 `sourceMapLayer` 过滤<br>多层/玩家阵营目标过滤动作节点<br>仅对当前 `MapLayer` 单位施加 Buff 节点<br>校验给定层是否与当前相机层一致<br>刷新各 `MapLayer` 对应的相机基准原点<br>基于地图角点构造大地图相机凸包 `m_mapHull`<br>将相机拖拽目标点约束在凸包边界内<br>按 `MapLayer` 检索独立波次调度器<br>卫戍协议模式开启多层地图标记<br>多人联机模式开启多层地图标记<br>生息演算 V3 多子场景加载入口 |
