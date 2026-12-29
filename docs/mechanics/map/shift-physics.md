# 推拉位移、失衡物理与落穴

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [地图地块、SPFA 寻路与移动](./map-and-pathfinding.md) · [阻挡机制与重平衡](./blocking.md) · [异常状态与抵抗免疫](../status/abnormal-states.md) · [伤害、治疗与元素损伤](../combat/damage.md)

本文说明《明日方舟》核心战斗中重量等级与推拉力度映射、拉拽四次方衰减曲线与多源刚体矢量叠加、`UnbalanceState`（Unity `Physics2D`）失衡物理与双阈值高台碰撞检测、落穴死亡判定，以及强制传送/闪现与传送/诱导免疫规则。

![推拉力度查表、UnbalanceState（Physics2D）失衡物理与落穴判定](../diagrams/map-shift-unbalance-hole.svg)

---

## 1. 重量等级、推拉力度查表与量纲

### 1.1 `MASS_LEVEL` 与 `BASE_FORCE_LEVEL`

- **重量等级（`AttributeType.MASS_LEVEL = 23`）**：`AttributesData.massLevel`（`+0x154`）**没有设置 `[0, ...]` 钳制上下界**，可为负值，也可随 Buff 或地形动态浮动（如 `mass_loss` 模板提供 `-1.0` 加算）。在客户端 [enemy_database.json](../assets/client_data/enemy_database.json) 中，敌方基础重量等级覆盖 **`-2` ~ `13`**：
  - `-2`：`enemy_1236_bouncy`（弹力球）
  - `0`：`enemy_10009_sggem`（结晶）
  - `3`：`enemy_10013_sgrob`（风情区小型车辇）
  - `7`：`enemy_1294_duchns`（焦竭之火）
  - `10`：`enemy_10091_hlsttu`（圣徒像）
  - `13`：`enemy_2127_dysuih`（妄躯）
- **基础推拉力度（`AttributeType.BASE_FORCE_LEVEL = 24`）**：存储于 `AttributesData.baseForceLevel`（`+0x168`），与技能/弹道指定的力度等级叠加参与计算；命中时还可通过 `ChangeForceWhenHitTgtBehaviour`（`_deltaForceLevel`）或 `SnsantChangeForceBehaviour` 动态修正力度档位。

### 1.2 原生查找表、`CalculatePushForce` / `CalculatePullForce` 与量纲差异

客户端 [gamedata_const.json](../assets/client_data/gamedata_const.json) 定义了两套独立的力度查找表与零点索引（分别对应 `GameDataConsts` 字段 `pushForces` `+0x1D0`、`pushForceZeroIndex` `+0x1D8`、`pullForces` `+0x1E8`、`pullForceZeroIndex` `+0x1F0`）：

- `PushForceZeroIndex = 3`，`PushForces = [0.0, 100.0, 200.0, 400.0, 450.0, 530.0, 580.0]`
- `PullForceZeroIndex = 3`，`PullForces = [0.0, 2.0, 10.0, 40.0, 42.0, 44.0, 46.0]`

`BattleFormula.CalculatePushForce`（3 个重载）与 `BattleFormula.CalculatePullForce` 均返回 **`float`** 浮点力值：

- **推力两步钳制公式（`CalculatePushForce` 完整重载）**：
  1. 原始索引：$i_0 = \text{pushForceLevel} + \text{pushForceZeroIndex} - \text{massLevel}$；
  2. 数组边界钳制：$i_1 = \text{Clamp}(i_0,\; 0,\; \text{pushForces.Length} - 1)$（即钳制到 `[0, 6]`）；
  3. 范围区间钳制：$i_2 = \text{Clamp}(i_1,\; \text{pushForceRange.x},\; \text{pushForceRange.y})$，写入 `out pushForceIndex = i_2` 并返回 `pushForces[i_2]`。
- **拉力查表公式（`CalculatePullForce`）**：
  $$i = \text{Clamp}(\text{pullForceLevel} + \text{pullForceZeroIndex} - \text{massLevel},\; 0,\; \text{pullForces.Length} - 1)$$
  返回 `pullForces[i]`。

**推力与拉力的量纲差异**：`Consts` 中定义 `KNOCKBACK_FACTOR = 0.02f` 与 `PULL_FACTOR = 1.0f`。推力采用瞬时冲量模式（`ForceMode2D.Impulse`）并乘以 `BattleOptions.MOVE_MULTIPLIER * 0.02f`（例如 `idx = 3` 的 `400.0 * 0.02 = 8.0`），而拉力采用持续作用力模式（`ForceMode2D.Force`）逐帧施加且不乘 `0.02f` 与 `MOVE_MULTIPLIER`。两者物理量纲与积分模型完全不同，不可横向直接对比数值或套用同一速度换算公式。

---

## 2. 推拉施力叠加、衰减曲线与动作节点

### 2.1 瞬时推力、持续拉力、矢量叠加与单源急停

标准干员推拉敌人不经由通用 `ApplyForce` 入口（`ApplyForce` 仅用于 `InteractableBounceEnemy`、`BoatMoveController`、`Nodes.MarblesApplyForceWithTarget` 等特定物理球体或载具机制），而是通过 `Enemy` 的推拉接口直接向 Unity `Rigidbody2D` 施力：

- **`Enemy.KnockBack(direction, force, changeFaceByDirection)`（瞬时冲量）**：
  1. 校验 `alive && !isUnbalanceImmune`（`AbnormalFlag.UNBALANCE_IMMUNE = 8`）；
  2. 仅当 `!MathUtil.IsZero(direction) && changeFaceByDirection` 时调用 `FaceTo(-direction, false, false)` 将朝向转向推力来源方向；
  3. 调用 `rigidbody2D.AddForce(direction * force * BattleOptions.MOVE_MULTIPLIER * 0.02f, ForceMode2D.Impulse /* 1 */)`；
  4. 调用 `blackboard.UpdateUnbalanceProtectTime()` 刷新 `0.1s` 保护期并切入 `Enemy.States.State.UNBALANCE (9)`。
- **`Enemy.BeginPull(source, direction, force)`（持续作用力起手）**：
  1. 校验 `alive && !isUnbalanceImmune`；
  2. 将 `ObjectPtr<BObject>(source)` 加入活跃拉拽源集合 `m_pullSources`（`+0x478`）；
  3. 调用 `rigidbody2D.AddForce(-direction * force, ForceMode2D.Force /* 0 */)`（方向取反，无 `0.02f` 与 `MOVE_MULTIPLIER` 缩放）；
  4. 刷新 `0.1s` 保护期、切入 `UNBALANCE (9)`，并定位施力源实体（若 `source` 为 `Projectile` 且 `projectile.source != null` 取其来源实体，否则取 `source as Character`）回调 `buffContainer.OnMakeEnemyUnbalanced(this)`。
- **`Enemy.StillPull(source, direction, force)`（每帧持续牵引）**：
  1. 校验 `alive && !isUnbalanceImmune && isUnbalanced`；
  2. 检查拉拽黑名单 `m_disabledPullSources`（`+0x480`，可由 `DisableCurrentStillPull` 或强制移位节点的 `_disableCurrentStillPull` 写入）：若 `source` 在黑名单内直接返回 `false`；
  3. 调用 `rigidbody2D.AddForce(-direction * force, ForceMode2D.Force /* 0 */)`。
- **连续推拉与多源叠加**：由于 `KnockBack`、`BeginPull` 与 `StillPull` 全部经由 `Rigidbody2D.AddForce` 作用于同一刚体，连续多段推拉或多个拉拽源同时作用时遵循**物理动量与作用力的矢量叠加**。
- **`Enemy.TryEarlyStopPull(source)`（单源急停条件）**：
  先执行 `_RemoveInvalidPullSources()` 清理已失效拉拽源，再检验 **`m_pullSources.Count == 1 && m_pullSources[0] == source`**：
  - 仅当 `source` 为当前唯一活跃拉拽源时，将 `rigidbody2D.velocity` 置为 `Vector2.zero` 并返回 `true`（该方法不会将 `source` 从 `m_pullSources` 移除，移除由 `EndPull` 或后续清理执行）；
  - 当多个拉拽源并存（`Count != 1`）或唯一源不匹配时，不改动刚体速度并返回 `false`，单源急停不生效。

### 2.2 拉拽四次方距离衰减曲线（`BattleUtil.CalculatePullAttenuationFactor`）

在钩索等持续牵引逻辑中，引擎每帧调用 `BattleUtil.CalculatePullAttenuationFactor(Vector2 offset, float totalDistance)` 计算拉力衰减系数。令当前距离 $d = \|\text{offset}\|_2 = \sqrt{\text{offset}_x^2 + \text{offset}_y^2}$：

$$f(\text{offset}, \text{totalDistance}) = \begin{cases} 1.0, & d > \text{totalDistance} \\ \left(\dfrac{d}{\text{totalDistance}}\right)^4, & d \le \text{totalDistance} \end{cases}$$

当目标距源点小于 `totalDistance` 时，拉力系数随剩余距离比呈四次方快速衰减。

### 2.3 推拉动作节点与牵引弹道组件

- **`Nodes.Knockback` 与方向力转径向力**：
  - 当开启 `_useSourceDirection` 时，仅当 `MapUtil.ParseDirection(targetPos - sourcePos) == source.direction` 且距离平方 `> TOO_CLOSE_TOLERANCE_SQR (0.0625f)`（即 `> 0.25` 格）时才沿干员正交朝向推动；
  - 否则按 `_decreaseForceLevelWhenNotInDirection`（通常扣除 `2` 档力度）惩罚力度等级，并退化为由发起者指向目标的径向单位向量；
  - 其余推击节点包括 `Nodes.KnockBackWithDirection`（指定方向或黑板方向）、`Nodes.KnockBackTargetsByRootTile`（按所在格相对推离）与 `Nodes.KnockBackWithCharacterDirection`（沿角色朝向推离）。
- **`Nodes.DragTowardSource`**：按 `rangeId` 范围对目标施加向源点拉拽的持续拖拽力。
- **`PullHitTargetBehaviour` / `PullCastTargets`**：弹道命中（`OnHitTarget`）或技能施放（`OnCastOnTarget`）后启动 `_DoLink` 协程在 `_pullDuration` 内持续牵引；同类位移命中组件还包括 `VortexMultiHitBehaviour`、`ForcerSkill2HitBehaviour` 与 `SelectorForceHitBehaviour`。
- **`HarpoonProjectile.<DoLink>`**：
  - 当 `forceLevel - massLevel <= -2.0f`（`Consts.HARPOON_BROKEN_FORCE_LEVEL_OFFSET = -2`）时判定钩索断裂，将牵引时长缩短至 `Consts.HARPOON_BROKEN_DURATION = 0.5s`；
  - 每帧调用 `BattleUtil.CalculatePullAttenuationFactor` 缩放拉力，并校验 `CheckDistance` 或 `BattleUtil.CheckTargetWithinBlockRange`（含 `0.05f` 平方半径收缩）触发 `Enemy.TryEarlyStopPull` 提前急停；
  - 字段 `_stopAfterPulledBack`、`_ignoreTargetMess`、`_stopWhenCollideWithHighLand`、`_notInfluencedByBlock` 控制拉回停拉、无视质量、撞墙中止与无视阻挡限制等行为。
- **`NetCatcherProjectile`**：采用两段式牵引（`DoLink` / `DoLink_SecondPart` / `_DoPull`），定义超重过滤重量等级门槛 `FILTER_TOO_HEAVY_MASS_LEVEL = 3`。

---

## 3. `UnbalanceState`（Unity `Physics2D`）失衡物理、摩擦与高台碰撞

### 3.1 `OnEnter` 初始化、`IPhysicObject` 调度与边界墙

`Enemy` 持有 `Rigidbody2D rigidbody2D`（`+0x5A8`）、实体碰撞体 `Collider2D m_nonTriggerCollider`（`+0x460`）与触发器 `Collider2D m_mainTriggerCollider`（`+0x468`）。常规移动受 `onlyCollideWhenUnbalance` 控制关闭实体刚体碰撞，进入失衡态时才启用物理碰撞与 `Physics2D` 步进。

`Enemy.States.UnbalanceState` 实现 `Attributes.IAttributesModifier` 与 `IPhysicObject` 接口，进入状态（`OnEnter`）按顺序执行以下步骤：
1. **立即解除阻挡**：调用 `enemy.ReleaseBlock()`（先执行 `ReleaseFromBlocker()` 脱离当前阻挡者；若该敌人自身具备阻挡能力，则同时清空其阻挡表 `ClearAllBlockees()`）；
2. **附加 `BLOCK_FREE` 标志**：向 `enemy.attributes` 挂载自身为属性修改器；`get_abnormalFlagMask()` 返回 `8`（`1L << 3`），仅注入 **`AbnormalFlag.BLOCK_FREE (3)`**（不附加晕眩、无敌或不可选中）；
3. **注册物理对象**：经 `BattleController.OnPhysicObjectInit` 注册到 `m_physicObjects`（`+0xD0`；退出 `OnExit` 时经 `OnPhysicObjectRecycle` 注销并触发 `Buff.Event.ON_BEFORE_EXIT_UNBALANCED_STATE = 39`）；
4. **激活刚体碰撞体**：若 `m_nonTriggerCollider != null`，将其 `enabled` 置为 `true`；
5. **播放失衡动画**：调用 `enemy.PlayUnbalanceAnimation()`；
6. **写入 `0.1s` 保护期**：置 `blackboard.m_unbalanceProtectDueTime = BattleController.fixedPlayTime + FP(0.1f)`（`Consts.UNBALANCE_PROTECT_TIME = 0.1f`），防止失衡起始帧因初始低速或物理尚未步进而立刻退出；
7. **通知进入失衡事件**：调用 `enemy.buffContainer.OnEnterUnbalancedState()`；
8. **拉取有效格集合**：通过 `gameMode.FetchValidMapGrids(enemy.mapLayer)` 拉取允许停留的地图格集合 `m_mapValidGrids`（`+0x18`）。

物理步进与边界处理：
- **位置写回**：每轮 `Physics2D` 模拟步进后，主循环回调 `UnbalanceState.OnAfterPhysicSimulate`，调用 `enemy.SetPosition(enemy.mapPosition)` 将刚体坐标写回逻辑与视觉位置；
- **地图四边边界墙**：`DeathArea`（`EXTEND_LENGTH = 2`）在地图四周布设 `_up`、`_down`、`_left`、`_right` 四个 `BoxCollider2D`（经 `UpdateToMatch(Map)` 对齐地图尺寸），防止失衡单位飞出有效地图；另有 `BounceEnemy`、`FootballEnemy`、`InteractableBounceEnemy` 等特殊单位复用 `Physics2D` 弹性碰撞回调；
- **引擎黑盒边界**：UnityPlayer 原生层 `Physics2D.Simulate` 内部的 Box2D 接触求解、穿透修正与法向反弹冲量属于引擎原生黑盒实现，战斗脚本层仅通过 `Rigidbody2D.AddForce`、`velocity`、碰撞体开关与 `OnAfterPhysicSimulate` 回调与之交互。

### 3.2 线性摩擦减速方程（`_UpdateFriction`）与地形摩擦

`UnbalanceState._UpdateFriction(float deltaTime)` 每帧对刚体速度执行线性滑动摩擦衰减并派发 `Entity.Event.ON_FRICTION_UPDATED (32)`：

1. **综合摩擦系数（`Enemy.get_frictionFactor`）**：
   $$\mu = \max\big(0.0,\; \text{m\_frictionFactor} + \text{m\_frictionFactorAdditional}\big)$$
   地面单位默认 `m_frictionFactor = 1.0f`；进入冰面地形（`IceTile` / `IceCornerTile`）或由 `Nodes.UpdateFrictionFactor` 调整时，经 `Enemy.UpdateFrictionFactor` 设为 `0.5f`，同时地块附加摩擦 `Tile.additionalFriction` 写入 `m_frictionFactorAdditional`。
2. **速度衰减与写回（`Consts.GRAVITY = 9.81f`，`Consts.FRICTION_FACTOR = 0.5f`）**：
   $$v_{\text{next}} = \max\Big(0.0,\; \|\vec{v}\|_2 - \mu \cdot (\text{Consts.GRAVITY} \cdot \text{enemy.mass} \cdot 0.5) \cdot \Delta t\Big)$$
   实测运行时 `Consts.GRAVITY = 9.81000042f`、`Rigidbody2D` 线性阻尼 `drag = 0.0`（零指数衰减）：标准地面敌人在 `mass = 1, \mu = 1` 下每帧精确线性减速 `dv = 9.81000042 * 0.5 * 0.0333333015 = 0.1634999` 格/秒（实测最大误差 `2.09 × 10⁻⁸`）；同帧多源推拉冲量/持续力在 Box2D 内严格线性矢量叠加（`Impulse + Force * dt - friction`）。写回 `rigidbody2D.velocity = rigidbody2D.velocity.normalized * v_next`，随后派发 `Entity.Event.ON_FRICTION_UPDATED (32)`（参数为 `enemy`）。
3. **失衡维持判断**：
   当 $v_{\text{next}} > 0.1\text{f}$（`Consts.UNBALANCE_MIN_SPEED`）或 `BattleController.fixedPlayTime < blackboard.m_unbalanceProtectDueTime`（`0.1s` 保护期内）时返回 `true`，否则返回 `false`。

### 3.3 高台双阈值碰撞检测（`_CheckCollideWithHighLand`）与退出回退优先级

1. **高台 8 邻域几何检测（`_CheckCollideWithHighLand(enemy, scopeOffset)`）**：
   - 仅当 `enemy != null && enemy.pathMotionMode == MotionMode.WALK (0) && enemy.m_nonTriggerCollider != null` 时执行；
   - 计算扩展半宽与碰撞体中心：
     $$\text{halfW} = \frac{\text{bounds.size.x}}{2} + \text{scopeOffset}, \quad \text{halfH} = \frac{\text{bounds.size.y}}{2} + \text{scopeOffset}$$
     $$c_x = \text{mapPos.x} + \text{collider.offset.x}, \quad c_y = \text{mapPos.y} + \text{collider.offset.y}$$
   - 遍历当前网格 `curGrid` 的 8 邻域（`GridPosition.GRID_EIGHT_WAYS`），仅筛选地图有效且 `Tile.heightType == 1`（`HIGHLAND` 高台）的邻格，计算轴向有向间隙：
     $$g_x = |\text{dir.col}| \cdot \big(|\text{neighbor.col} - c_x| - \text{halfW} - 0.5\big)$$
     $$g_y = |\text{dir.row}| \cdot \big(|\text{neighbor.row} - c_y| - \text{halfH} - 0.5\big)$$
     - 四正邻格（`dir.manhattan == 1`）：$(g_x < 0) \lor (g_y < 0)$ 即判定命中；
     - 四斜邻格：需 X、Y 两轴同时满足 $(g_x < 0) \land (g_y < 0)$ 才判定命中。
2. **双阈值无防抖派发（实机已核验）**：
   `UnbalanceState.OnTick` 每帧连续执行两次检测且不设防抖冷却：
   - 以 `scopeOffset = 0.005f`（`Consts.TILE_COLLIDE_DISTANCE`）命中时，调用 `enemy.buffContainer.OnCollideWithHighLand()`（触发 `Buff.Event.ON_COLLIDE_WITH_HIGHLAND = 38`，供撞墙 Buff 与碰撞伤害动作节点结算）；
   - 以 `scopeOffset = 0.01f`（`Consts.TILE_COLLIDE_DISTANCE_WIDE`）命中时，派发 `Entity.Event.ON_COLLIDE_WITH_HIGHLAND (46)`；
   - 退出状态时，`UnbalanceState.OnExit` 亦以 `0.005f` 复检一次 `buffContainer.OnCollideWithHighLand()`（不派发事件 `46`）。
   - **实机 Box2D 碰撞与派发细节**：常规地面敌人非触发碰撞体为 `CapsuleCollider2D(size=(0.2,0.4), offset=(0,-0.1))`，默认材质等效 Box2D 库仑摩擦 `μ = 0.4`、弹性 `e = 0.0`；受 `b2_linearSlop ≈ 0.005` 影响，贴高台边滑行时间隙稳定在 `~0.0048 < 0.005f`，**连续 17/17 帧每帧稳定各触发 1 次 `Buff.Event 38` 与 `Entity.Event 46`**，退出当帧额外触发 1 次 `Buff.Event 38`；间隙落在 `(0.005, 0.01)` 区间时仅触发 `Entity.Event 46`。高台角点斜撞若擦边则按 `μ = 0.4` 折减切向速度沿墙滑行，正面撞击 `90°` 顶点则瞬间归零停顿并在 `0.1s` 保护期后退出失衡。弹球类（`FootballEnemy` `enemy_4020_muboun`，`friction_factor = 0.12f`）材质为完全弹性无摩擦（`e = 1.0, μ = 0.0`），跨越两块相邻高台拼缝时会触发 Box2D 内部缝隙幽灵顶点偏转（动能严格守恒），且 `BounceEnemy.BeginPull / EndPull` 会临时卸载并在结束时恢复 `sharedMaterial`。同帧同时穿过触发器（如 `AuraAbility`）并撞击高台时，Box2D 先完成整步求解与反弹（进入回调时速度已是反弹后值），再按**全部 `OnTriggerEnter2D` → 全部 `OnCollisionEnter2D` → `OnAfterPhysicSimulate`** 的固定类别顺序派发。
3. **退出条件与状态回退优先级（`UnbalanceState.OnTick`）**：
   1. 入口检查 `isActuallyLevitate` → 切 `LEVITATE (14)`；
   2. 若 `isUnbalanceImmune` 为真，按 **`STUN (4)` > `FROZEN (13)` > `DEFAULT (0)`** 回退并返回；
   3. 若 `_UpdateFriction` 返回 `false`（速度 $\le 0.1$ 且已过保护期）且 `_UpdatePullSources` 清理无效源后 `m_pullSources.Count == 0`，按 **`LEVITATE (14)` > `STUN (4)` > `FROZEN (13)` > `DEFAULT (0)`** 顺序回退（回到 `DEFAULT` 后经 `MoveState` 恢复寻路并在下一 `FIND_BLOCKEE_TICK = 3` 帧周期内重新接受阻挡）；
   4. 若 `m_mapValidGrids` 非空且 `!m_mapValidGrids.Contains(enemy.gridPosition)`（越出有效停留格），强制切回 `DEFAULT (0)`。

---

## 4. 落穴判定（`HoleTile` / `FallDownState`）与强制传送

### 4.1 坑洞触发源与免落穴边界

- **坑洞触发源**：
  - **`HoleTile`**（`TileTypesMask.HOLE = 2`，`isHoleLike = true`、`isObstacleLike = true`、危险障碍寻路代价 `1000000`）：
    - `HoleTile.OnEnemyEnter(enemy)`：调用基类入格逻辑后直接调用 `enemy.FallDown(this, MotionMode.WALK /* 0 */)`；
    - `HoleTile.OnEnemyMotionModeChanged(enemy, oldMode, newMode)`：确认 `m_enemies.Contains(enemy)`（敌人仍位于该坑洞格内）后，调用 `enemy.FallDown(this, MotionMode.WALK /* 0 */)`——覆盖飞行或浮空单位在坑洞上方落地转为 `WALK` 时的即时坠坑。
  - **`DynamicBuffWoodrdTile`**（临时木板步道）：经 `SwitchMode` 破损切换为坑洞态（`get_isHoleLike == true`）时调用 `CheckEnemiesFallDown` 触发格上敌人落穴检测。
  - **`Nodes.EnemyFallDown`**：关卡或技能动作节点可直接触发目标落穴（支持 `_exceptDisappearedEnemy` 过滤）。
- **无 `HOLE_IMMUNE` 标志与无 `isBoss` 过滤（实机已证实）**：
  - `AbnormalFlag` 与 `AttributesData` 中**不存在** `HOLE_IMMUNE` 枚举或免疫字段；
  - `Enemy.CheckReadyToFallDown` 与 `Enemy.FallDown` 中**均不包含 `isBoss` 过滤逻辑**。实机将真 Boss 爱国者（`enemy_1506_patrt`，`levelType = BOSS`，无 `UNBALANCE_IMMUNE`）降重至 `MASS_LEVEL = 0` 并用歌蕾蒂娅拉入 `tile_hole`，进入坑洞格次帧即经 `HoleTile.OnEnemyEnter → Enemy.FallDown` **直接坠落即死（`FinishReason.FALLDOWN`，绕过 45,000 HP 与二阶段 `RebornTalent` 重生）**；且无论低速还是高速入洞，`HoleTile.OnEnemyEnter` 均直接调用 `Enemy.FallDown`，实测 **`Enemy.CheckReadyToFallDown` 调用次数为 `0`**。Boss 单位不落穴仅由关卡地形、高重量等级、`UNBALANCE_IMMUNE` 或飞行行动模式约束。

### 4.2 `Enemy.CheckReadyToFallDown` 与 `Enemy.FallDown` 精确判定

- **`Enemy.CheckReadyToFallDown`（高速滑过不停留保护）**：
  1. 要求 `this.alive == true`；
  2. 若处于失衡态（`this.isUnbalanced == true`），必须满足 **`m_pullSources.Count == 0 && MathUtil.IsZero(rigidbody2D.velocity)`**（全部拉拽源清空且刚体速度归零）才允许坠坑；若仍有牵引源或刚体速度非零则返回 `false`，因此敌人高速滑过坑洞而未停在坑洞格内时不会半途落穴；
  3. 要求 `stateMachine.currentState != State.FALLDOWN (10)`。
- **`Enemy.FallDown(Tile tile, MotionMode mode = 0)` 执行链**：
  1. 若 `_allowFalldownWhenReborn`（`+0x364`）为 `false`，校验 `this.alive == true`（开启该字段时允许重生阶段落穴）；
  2. 校验 `this.aliveOrReborn == true` 且 `this.changeableMotionMode == mode`（地面坑洞要求 `WALK = 0`，飞行单位不触发）；
  3. **当前落格校验**：要求 `tile == m_currentTile`（`+0x398`，即敌人当前逻辑格已更新为该坑洞格），函数本身不额外检验距格心欧氏距离阈值，也不直接调用 `CheckReadyToFallDown`；
  4. 依次执行 `buffContainer.OnBeforeFallDown()`（`Buff.Event.ON_BEFORE_FALLDOWN = 71`）、切入不可打断的 `Enemy.States.FallDownState (10)`（使用 `FALLDOWN_TIME`、`FALLDOWN_HEIGHT_OFFSET`、`FALLDOWN_SHRINK_SCALE` 播放坠坑动画），并调用 `FinishMe(Entity.FinishReason.FALLDOWN /* 3 */)` 完成落穴死亡结算。

### 4.3 强制传送、闪现（`BlinkState`）与传送/诱导免疫

- **传送与闪现入口**：`Enemy` 提供 `Blink`（距离/网格多重载）、`BlinkWithDirection`、`BlinkWithoutSwitchToBlinkState`、`ForceSetPositionByWorldCoords` 与 `TransportInternal`；对应动作节点包括 `Nodes.BlinkNode`、`Nodes.Transport`、`Nodes.TryBlink`、`Nodes.ForceSetToTilePosition`（含 `_checkTeleportImmune` 开关）与 `Nodes.ForceSetToSourcePosition`（含 `_disableCurrentStillPull` 选项以打断当前持续拉拽）。
- **`Enemy.States.BlinkState (12)` 常量**：`BLINK_BEGIN_TIME = 0.25f`、`BLINK_END_TIME = 0.25f`、`MIN_BLINK_DISTANCE = 0.01f`；黑板字段 `m_blinkDistance`（`+0x20`）、`m_blinkHideTime`（`+0x24`）、`m_blinkPos`（`+0x34`）。
- **传送免疫（`AttributesData.teleportImmune`，`+0x32D`，对应 `AbnormalFlag.TELEPORTED = 44`）**：不仅免疫 `Nodes.Transport` / `Enemy.TransportInternal` 的强制传送或闪烁，还同步免疫传送带 `MoveController._ConveyorMove` 的位移推动（详见 [地图地块、SPFA 寻路与移动](./map-and-pathfinding.md)）。
- **诱导免疫（`AttributesData.attractImmune`，`+0x32C`，对应 `AbnormalFlag.ATTRACTED = 41`）**：免疫诱导移动控制。另 `AttributesData.groundBoundImmune`（`+0x32E`）对应 `AbnormalFlag.GROUND_BOUND (45)`。

---

## 5. 重量与力度算例

### 算例 1：推力等级、重量等级与方向惩罚查表

设某干员技能施加推力 `forceLevel = 3`（较大力），`useSourceDirection = true`，`_decreaseForceLevelWhenNotInDirection = 2`：

1. **正对干员朝向推动标准敌人（`massLevel = 1`）**：
   - 未触发方向惩罚，有效力度等级为 `3`；
   - 查表索引 `idx = Clamp(3 + 3 - 1, 0, 6) = 5`；
   - 对应 `PushForces[5] = 530.0`，经 `KNOCKBACK_FACTOR = 0.02f` 换算后基础冲量系数为 `530.0 * 0.02 = 10.6`。
2. **斜向未对准朝向推动重量 `-2` 弹力球（`enemy_1236_bouncy`，`massLevel = -2`）**：
   - 方向校验 `ParseDirection(targetPos - sourcePos) != source.direction`，触发惩罚：有效力度等级 `3 - 2 = 1`，方向退化为径向向量；
   - 查表索引 `idx = Clamp(1 + 3 - (-2), 0, 6) = Clamp(6, 0, 6) = 6`；
   - 对应 `PushForces[6] = 580.0`，即使被扣减 `2` 档力度仍达到最高推力档。

### 算例 2：冰面摩擦减半与失衡保护期

设一地面敌人（`mass = 1.0f`）受推击获得初始速度 `speed = 3.0f` 格/秒，以常量字段 `Consts.GRAVITY` 运行时值参与运算：

- 在普通地面（`frictionFactor = 1.0f`）每帧（`dt = 1/30 s`）减速度为 `1.0 * (GRAVITY * 1.0 * 0.5) * dt`；
- 在冰面（`frictionFactor = 0.5f`）每帧减速度降至普通地面的 **`50%`**（`0.5 * (GRAVITY * 1.0 * 0.5) * dt`），滑行距离明显延长；
- 若在极短脉冲推力下（例如 `idx = 1`、`PushForces[1] = 100.0`、`newSpeed <= 0.1f`），在失衡起手前 `0.1s`（`3` 逻辑帧）内因满足 `fixedPlayTime < m_unbalanceProtectDueTime`，`_UpdateFriction` 仍返回 `true` 维持 `UNBALANCE (9)`，直至 `0.1s` 保护期结束才因低速退出失衡。

---

## 6. 数据结构、常量与参考源码索引

### 6.1 字段偏移与核心常量

- **`Torappu.AttributesData` 推拉与移动相关字段（`L167090`）**：
  - `moveSpeed` (`+0x8C`, `[Meta(6, 0.1)]`)、`massLevel` (`+0x154`, `[Meta(23)]`)、`baseForceLevel` (`+0x168`, `[Meta(24)]`)、`attractImmune` (`+0x32C`)、`teleportImmune` (`+0x32D`)、`groundBoundImmune` (`+0x32E`)
- **`Torappu.GameDataConsts` 力度表字段（`L175794`）**：
  - `pushForces` (`+0x1D0`)、`pushForceZeroIndex` (`+0x1D8`)、`pullForces` (`+0x1E8`)、`pullForceZeroIndex` (`+0x1F0`)
- **`Torappu.Battle.Enemy` 推拉、物理与落穴字段（`L462099`）**：
  - `_allowFalldownWhenReborn` (`+0x364`)、`m_currentTile` (`+0x398`)、`m_nonTriggerCollider` (`+0x460`)、`m_mainTriggerCollider` (`+0x468`)、`m_pullSources` (`+0x478`)、`m_disabledPullSources` (`+0x480`)、`rigidbody2D` (`+0x5A8`)、`m_frictionFactor` (`+0x5C0`)、`m_frictionFactorAdditional` (`+0x5C4`)
- **`Torappu.Battle.Enemy.States.Blackboard`（`L460329`）与状态字段**：
  - `isHanging` (`+0x10`)、`isStruggling` (`+0x11`)、`m_unbalanceProtectDueTime` (`+0x18`, `FP`)、`m_blinkDistance` (`+0x20`)、`m_blinkHideTime` (`+0x24`)、`m_blinkPos` (`+0x34`)
  - `UnbalanceState.m_mapValidGrids` (`+0x18`)
- **失衡、推拉、落穴与闪现常量**：
  - `Consts`：`KNOCKBACK_FACTOR = 0.02f`、`PULL_FACTOR = 1.0f`、`FRICTION_FACTOR = 0.5f`、`UNBALANCE_MIN_SPEED = 0.1f`、`UNBALANCE_PROTECT_TIME = 0.1f`、`HARPOON_BROKEN_FORCE_LEVEL_OFFSET = -2`、`HARPOON_BROKEN_DURATION = 0.5f`、`TILE_COLLIDE_DISTANCE = 0.005f`、`TILE_COLLIDE_DISTANCE_WIDE = 0.01f`、`LEVITATE_TIME_REDUCE_MASS_LEVEL = 3`、`GROUND_BOUND_TIME_REDUCE_MASS_LEVEL = 3`
  - `Nodes.Knockback`：`TOO_CLOSE_TOLERANCE_SQR = 0.0625f`
  - `NetCatcherProjectile`：`FILTER_TOO_HEAVY_MASS_LEVEL = 3`
  - `DeathArea`：`EXTEND_LENGTH = 2`
  - `Enemy.States.BlinkState`：`BLINK_BEGIN_TIME = 0.25f`、`BLINK_END_TIME = 0.25f`、`MIN_BLINK_DISTANCE = 0.01f`

### 6.2 参考源码索引

> 所有行号与 RVA 均取自 Client `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1.2 | `BattleFormula::CalculatePushForce` (`0x6BB0B0` / `0x6BAFA0` / `0x6BAE70`)<br>`BattleFormula::CalculatePullForce` (`0x6BAD80`) | 推力两步钳制查表（`[0, len-1]` 后钳制 `pushForceRange`）并返回 `float`<br>拉力索引钳制与 `PullForces` 查表并返回 `float` |
| §2.1–2.3 | `Enemy::KnockBack` (`0xAE9070`)<br>`Enemy::BeginPull` (`0xAE3F10`)<br>`Enemy::StillPull` (`0xAEF590`)<br>`Enemy::TryEarlyStopPull` (`0xAEFD40`)<br>`Enemy::EndPull` (`0xAE68C0`)<br>`Enemy::DisableCurrentStillPull` (`0xAE63B0`)<br>`BattleUtil::CalculatePullAttenuationFactor` (`0xB6D880`)<br>`BattleUtil::CheckTargetWithinBlockRange` (`0xB6DCD0`)<br>`Nodes.Knockback::Execute` (`0x11BD660`)<br>`Nodes.KnockBackWithDirection::Execute` (`0x11BD1A0`)<br>`Nodes.KnockBackTargetsByRootTile::Execute` (`0x11BC690`)<br>`Nodes.KnockBackWithCharacterDirection::Execute` (`0x11BCD70`)<br>`Nodes.DragTowardSource::Execute` (`0x11B3500`)<br>`Nodes.UpdateFrictionFactor::Execute` (`0x11C4BA0`)<br>`PullHitTargetBehaviour::OnHitTarget` (`0xE12F20`)<br>`PullHitTargetBehaviour::_DoLink` (`0xE13510`)<br>`PullCastTargets::OnCastOnTarget` (`0x109F890`)<br>`HarpoonProjectile::DoLink` (`0x94DE00`)<br>`HarpoonProjectile.<DoLink>::MoveNext` (`0x960230`)<br>`NetCatcherProjectile::DoLink` (`0x9598D0`)<br>`NetCatcherProjectile::_DoPull` (`0x95B090`) | `ForceMode2D.Impulse` 瞬时推击（`* MOVE_MULTIPLIER * 0.02f`）与 `0.1s` 保护期<br>`ForceMode2D.Force` 持续拉拽、登记 `m_pullSources` 与 `OnMakeEnemyUnbalanced`<br>过滤 `m_disabledPullSources` 后按帧叠加持续拉力<br>清理无效源后仅在唯一源匹配时速度置零（不移除该源）<br>结束指定拉拽源牵引<br>将当前持续拉拽加入禁用黑名单<br>四次方距离衰减曲线（$d > D \Rightarrow 1$，否则 $(d/D)^4$）<br>校验目标是否已拉入带 `0.05f` 平方收缩的阻挡范围<br>方向力检测、`0.0625f` 距离平方阈值与扣档径向退化<br>指定方向或黑板方向推击节点<br>按所在格相对方向推离节点<br>沿角色朝向推离节点<br>范围内向源点施加持续拖拽力<br>修改目标摩擦系数动作节点<br>弹道命中触发持续牵引协程<br>持续牵引协程主体<br>技能施放目标牵引入口<br>钩索牵引协程入口<br>力度差 `<= -2` 时缩短牵引至 `0.5s` 并调用衰减与急停<br>捕网投射物两段牵引入口（超重门槛 `3`）<br>捕网投射物牵引执行 |
| §3.1–3.3 | `BattleController::OnPhysicObjectInit` (`0x6627E0`)<br>`BattleController::OnPhysicObjectRecycle` (`0x662890`)<br>`Enemy.States.UnbalanceState::OnEnter` (`0xB190D0`)<br>`Enemy.States.UnbalanceState::OnExit` (`0xB19560`)<br>`Enemy.States.UnbalanceState::OnTick` (`0xB19860`)<br>`Enemy.States.UnbalanceState::get_abnormalFlagMask` (`0xB1A6E0`)<br>`Enemy.States.UnbalanceState::_CheckCollideWithHighLand` (`0xB19CA0`)<br>`Enemy.States.UnbalanceState::_UpdateFriction` (`0xB1A160`)<br>`Enemy.States.UnbalanceState::_UpdatePullSources` (`0xB1A450`)<br>`Enemy.States.UnbalanceState::OnPhysicObjectInit` (`0xB19740`)<br>`Enemy.States.UnbalanceState::OnAfterPhysicSimulate` (`0xB19000`)<br>`Enemy.States.UnbalanceState::OnPhysicObjectRecycle` (`0xB197D0`)<br>`Enemy.States.Blackboard::UpdateUnbalanceProtectTime` (`0xB023B0`)<br>`Enemy.States.Blackboard::ResetUnbalanceProtectTime` (`0xB02360`)<br>`Enemy::UpdateFrictionFactor` (`0xAF1000`)<br>`Enemy::get_frictionFactor` (`0xAF77A0`)<br>`Enemy::get_onlyCollideWhenUnbalance` (`0xAF9CB0`)<br>`Enemy::get_mass` (`0xAF92D0`)<br>`Enemy::get_velocity` (`0xAFB250`)<br>`Enemy::set_velocity` (`0xAFBF10`)<br>`DeathArea::UpdateToMatch` (`0x76F8E0`)<br>`Entity::get_isUnbalanceImmune` (`0x74A3D0`) | 注册 `IPhysicObject` 到物理模拟列表<br>回收注销 `IPhysicObject`<br>立刻 `ReleaseBlock`、启用刚体碰撞、`0.1s` 保护期与拉取有效格<br>退出失衡态、复检 `0.005f` 撞高台与注销物理对象<br>免疫/低速退出回退优先级、双阈值高台检测与有效格越界退出<br>返回掩码 `8` 注入 `AbnormalFlag.BLOCK_FREE (3)`<br>8 邻域高台重叠检测（`0.005f` 触发 Buff `(38)` / `0.01f` 派发事件 `(46)`）<br>线性摩擦减速方程、派发 `ON_FRICTION_UPDATED (32)` 与 `0.1` 停滞阈值<br>清理已失效的拉拽源<br>物理对象初始化回调<br>Physics2D 步进后调用 `SetPosition` 同步地图坐标<br>物理对象回收回调<br>刷新失衡 `0.1s` 保护期截止时间<br>重置失衡保护期<br>更新地形摩擦系数（如冰面 `0.5f`）<br>计算 `Max(0, m_frictionFactor + m_frictionFactorAdditional)`<br>控制是否仅失衡时启用实体刚体碰撞<br>读取刚体质量<br>读取 `Rigidbody2D` 当前速度<br>设置 `Rigidbody2D` 速度<br>按地图边界更新四边 `BoxCollider2D` 围墙<br>读取 `AbnormalFlag.UNBALANCE_IMMUNE (8)` |
| §4.1–4.3 | `HoleTile::OnEnemyEnter` (`0x909B90`)<br>`HoleTile::OnEnemyMotionModeChanged` (`0x909C70`)<br>`HoleTile::get_isHoleLike` (`0x909F30`)<br>`HoleTile::get_moveCost` (`0x909FF0`)<br>`DynamicBuffWoodrdTile::SwitchMode` (`0x9079F0`)<br>`DynamicBuffWoodrdTile::get_isHoleLike` (`0x907CD0`)<br>`DynamicBuffWoodrdTile::CheckEnemiesFallDown` (`0x907300`)<br>`Enemy::FallDown` (`0xAE6C60`)<br>`Enemy::CheckReadyToFallDown` (`0xAE5F20`)<br>`Enemy.States.FallDownState::OnEnter` (`0xB0B3A0`)<br>`Enemy.States.FallDownState::OnExit` (`0xB0B4E0`)<br>`Enemy.States.FallDownState::CheckSwitchOut` (`0xB0B330`)<br>`Enemy.States.FallDownState::_PlayAnimation` (`0xB0B5C0`)<br>`Enemy::TransportInternal` (`0xAEF890`)<br>`Enemy::Blink` (`0xAE47F0` / `0xAE4D40`)<br>`Enemy::BlinkWithDirection` (`0xAE43F0`)<br>`Enemy::ForceSetPositionByWorldCoords` (`0xAE78F0`)<br>`Enemy.States.BlinkState::OnEnter` (`0xB026B0`)<br>`Enemy.States.BlinkState::OnExit` (`0xB02870`)<br>`Enemy.States.BlinkState::CheckSwitchOut` (`0xB02550`) | 敌人中心入格后直接调用 `FallDown(this, WALK)`<br>确认 `m_enemies.Contains(enemy)` 后调用 `FallDown(this, WALK)`<br>标识坑洞属性<br>返回危险障碍寻路代价<br>临时步道切换破损坑洞模式<br>标识破损状态下的坑洞属性<br>破损切换时检测格上敌人落穴<br>校验存活/重生放行、`changeableMotionMode`、`m_currentTile` 并切 `FALLDOWN (10)`（无 `isBoss` 过滤）<br>失衡中必等拉拽源清空且刚体速度归零才允许坠坑<br>进入落穴状态并执行 `FALLDOWN (3)` 死亡流程<br>退出落穴状态<br>不可被打断切出的落穴状态门限<br>播放坠坑缩放与高度偏移过渡动画<br>受 `teleportImmune` 制约的内部传送实现<br>敌人闪现位移入口（距离/网格重载）<br>指定方向闪现位移<br>强制设定世界坐标位置<br>进入闪现状态 `BLINK (12)`<br>退出闪现状态<br>闪现状态切出校验 |
