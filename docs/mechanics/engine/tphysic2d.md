# 2D 动态碰撞树（TPhysic2D）

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[术语表](../GLOSSARY.md) · [帧循环与单帧执行顺序](./frame-loop.md) · [定点数与随机数](./fixed-point-and-rng.md) · [阻挡机制与重平衡](../map/blocking.md) · [地图地块、SPFA 寻路与多层地图](../map/map-and-pathfinding.md) · [推拉位移、失衡物理与落穴](../map/shift-physics.md) · [攻击范围与盲区视野](../targeting/range-and-vision.md) · [弹道系统](../targeting/projectiles.md)

`Torappu.Battle.TPhysic2D` 是《明日方舟》战斗引擎内建的纯 C# 二维动态包围盒空间索引模块，整体结构移植自 Box2D 的 `b2DynamicTree`。该模块与核心定点数管线不同，所有坐标、包围盒、圆半径与树扩容常量均运行在 IEEE-754 单精度 `float` 与 `UnityEngine.Vector2` 上（未采用 Q32.32 定点数 `Torappu.FP`，比例常量 `TPhysicSettings.LENGTH_UNIT_PER_METER = 1`）。其核心工程目标是在主逻辑线程内以同步、顺序的显式栈遍历替代 Unity 原生 `Physics2D` 的空间宽相检索，从而避免引擎刚体休眠/唤醒状态抖动、物理步进与逻辑帧脱节以及异步回调次序不确定性。

![自研 2D 动态碰撞树（TPhysic2D）与物理管线分工概览](../diagrams/engine-tphysic2d.svg)

---

## 1. 与 Unity `Physics2D` 的职责边界

战斗引擎内的空间检索与刚体动力学并非由单一体系包办，而是按场景划分为四条职责清晰的管线：

| 子系统与核心类 | 底层物理体系 | 核心数据结构与接口 | 职责边界 |
|---|---|---|---|
| **阻挡索敌 / 敌军分离 / 多阵营索敌 / 轻量圆**<br>（`BlockManager`、`SeparateMoveController`、`TraceTargetQueryHelper`、`LiteCircleRange`） | **`TPhysic2D`** | `TPhysicManager`、`TDynamicTree<BObject>`、`TAABB`、`TCircle`、`TCollision` | 高频近邻宽相空间索引与圆/包围盒相交检测；纯 C# 同步单线程遍历，不依赖刚体唤醒或物理步进 |
| **常规技能与攻击范围**<br>（`PhysicsRange` 及其子类、`Box2dPhysicsUtil`） | **Unity `Physics2D`** | `Collider2D[]`、`BoxCollider2D`、`CircleCollider2D`、`ContactFilter2D`、`BattleController.s_colliderListPool` | 依托 Unity 2D 碰撞体与 `LayerMask` 执行矩形、圆形、扇形、射线及多边形范围重叠检测（非物理纯格子范围直接继承 `Range`） |
| **射弹命中触发与光环**<br>（`Projectile`、`Projectiles.*`、`Entity.HitRangeManager`） | **Unity `Physics2D` Trigger + 逻辑接口** | `Collider2D` 触发器（`OnTriggerEnter2D` / `Stay` / `Exit`）、`Unit.m_hitColliers`、`IHitRangeProvider` | 弹道轨迹接触触发与光环区域进出检测；`Projectile` 基类不持有 `TPhysic2D` 代理，多格或特殊受击区由 `HitRangeManager` 扩展 |
| **推拉位移与失衡地形碰撞**<br>（`Enemy.States.UnbalanceState`、`BattleController.m_physicObjects`） | **Unity `Physics2D` 刚体** | `Rigidbody2D`、`m_nonTriggerCollider`、`IPhysicObject`（全工程唯一实现类 `UnbalanceState`） | 推力与拉力失衡期间交由 `Physics2D.Simulate` 模拟动量与高台碰撞，并在逻辑帧阶段 5 的 `OnAfterPhysicSimulate` 回写逻辑位置 |

关于上述各关联管线的帧内时序与细则，详见 [帧循环与单帧执行顺序](./frame-loop.md)、[攻击范围与盲区视野](../targeting/range-and-vision.md)、[弹道系统](../targeting/projectiles.md) 与 [推拉位移、失衡物理与落穴](../map/shift-physics.md)。

---

## 2. `TPhysicManager` 双树路由与事件驱动增量更新

### 2.1 双树布局与按 C# 运行时类型分树

`BattleController.m_physicManager`（`+0x1D8`，经属性 `physicManager` / `get_physicManager` `0x67AEA0` 访问）在整局战斗中维护两棵独立的 `TDynamicTree<BObject>`：

- **`m_enemyTree`（`+0x10`）**：存放 `Enemy` 及其子类代理，对外另提供只读属性 `enemyTree`（`get_enemyTree` `0x52E660`）；
- **`m_characterTree`（`+0x18`）**：存放 `Character` 及其子类代理。

`TPhysicManager.CreateProxy`（`0xBC12E0`）与 `TPhysicManager.MoveProxy`（`0xBC1640`）的分树路由严格遵循 **C# 运行时继承类型**，而**不检查阵营字段 `SideType`**：

1. 若目标为空则抛出空引用异常；
2. 优先判断 `obj is Character`：命中即路由至 `m_characterTree`；
3. 否则判断 `obj is Enemy`：命中即路由至 `m_enemyTree`；
4. 两者皆不匹配时输出错误日志（`Debug.LogError`），`CreateProxy` 不创建代理，`MoveProxy` 直接返回 `false`。

因此，在包含中立单位、友方移动单位或阵营转化机制的玩法中，只要单位的运行时类型仍继承自 `Enemy`，其空间代理依然位于 `m_enemyTree` 中（除非特定玩法通过重写 `IGameMode.OnUnitRegistered` / `OnUnitUnregistered` 改变注册逻辑）。

### 2.2 全工程事件驱动生命周期与单点更新

`TPhysicManager` **没有** `OnTick` 或 `OnFixedUpdate` 方法，引擎不会在每帧集中重建碰撞树，而是通过三处固定入口进行事件驱动的增量维护：

1. **代理创建（唯一注册入口：`DefaultGameMode.CreateTDynamicTreeProxyForUnit` `0xCE5DE0`）**
   - 单位注册进入战场时，经 `BattleController.RegisterUnit` → `IGameMode.OnUnitRegistered`（`0xCE8060`）调用该方法。
   - 先通过 `VisualObject.get_mapPosition` 与 `MapUtil.MapToWorldPos` 将地图坐标换算为二维世界坐标 `worldPos`。
   - 按单位类型叠加静态模板包围盒：
     - 若 `unit is Enemy`：以 `TAABB.ENEMY_COMMON_AABB`（静态偏移 `+0x20`）的 `lowerBound` 与 `upperBound` 分别加上 `worldPos`；
     - 否则若 `unit is Character`：以 `TAABB.CHAR_COMMON_AABB`（静态偏移 `+0x10`）叠加 `worldPos`；
     - 两者皆非则记录错误日志并返回。
   - 最后调用 `physicManager.CreateProxy(aabb, unit)` 插入对应动态树。
2. **代理销毁（`DefaultGameMode.OnUnitUnregistered` `0xCE80E0`）**
   - 单位注销或退场时调用 `physicManager.DestroyProxy(unit)`（`0xBC14A0`），从对应树中摘除叶节点、释放节点回空闲链表，并从反查字典移除映射。
3. **位置增量更新（唯一移动入口：`BObject._AssignLocalPosInternal` `0x6B6700`）**
   - 所有受管单位的坐标写入最终都会汇总至此（`Character._AssignLocalPosInternal` `0xAC50F0` 先调用基类 `BObject._AssignLocalPosInternal` 再刷新 `SpineAnimator`；`Enemy` 未重写该方法，直接继承 `BObject` 实现）。
   - 执行步骤如下：
     1. 调用 `VisualObject._AssignLocalPosInternal` 更新底层 Transform 坐标；
     2. 调用 `physicManager.ContainsProxy(this)`（`0xBC1180`）检查当前对象是否已入树，未注册则直接结束；
     3. 将 `localPos.xy` 经 `MapUtil.MapToWorldPos` 换算为 `worldPos`；
     4. **统一以 `TAABB.CHAR_COMMON_AABB`（静态偏移 `+0x10`）叠加 `worldPos`** 构造新的紧致包围盒（无论当前对象是 `Character` 还是 `Enemy`，此处均不读取 `ENEMY_COMMON_AABB`）；
     5. 调用 `physicManager.MoveProxy(this, taabb, Vector2.zero)`（`0xBC1640`），**位移参数固定传入 `Vector2.zero`**，实际移动容错完全依赖树内胖包围盒（`fatAABB`）的扩边与双层滞回机制。

---

## 3. `TDynamicTree<T>` 树算法与 `TCollision` 几何判定

### 3.1 连续节点池、反查字典与 `CreateProxy`

`TDynamicTree<T>` 使用数组池 `TDynamicTreeNode<T>[] m_nodes` 连续存放所有内部节点与叶节点，以 `NULL_NODE = -1` 标识空指针，并以 `m_freeList` 串联节点 `next` 字段实现 $O(1)$ 节点分配（`_AllocateNode` `0x56BB160`）与回收（`_FreeNode` `0x56BC4A0`），容量不足时自动扩容数组。相比原始 Box2D，该类额外维护反查表 `Dictionary<T, int> m_userDataMap`，支持直接凭 `BObject` 引用定位 `proxyId`。

调用 `CreateProxy(TAABB taabb, T userData)`（`0x56B93C0`）时：

1. 调用 `_AllocateNode()` 获取节点下标 `proxyId`；
2. 以 `TAABB_EXTENSION = 0.1f` 向四周外扩形成叶节点的 `fatAABB`：
   $$\text{fatAABB.lowerBound} = (\text{lowerBound}.x - 0.1\text{f},\ \text{lowerBound}.y - 0.1\text{f})$$
   $$\text{fatAABB.upperBound} = (\text{upperBound}.x + 0.1\text{f},\ \text{upperBound}.y + 0.1\text{f})$$
3. 写入 `nodeData = userData`、`height = 0`、`moved = true`，并在反查字典登记 `m_userDataMap[userData] = proxyId`；
4. 调用 `_InsertLeaf(proxyId)`（`0x56BC510`）按表面周长增量启发式选择兄弟节点插入，随后沿父链回溯调用 `_Balance` 并重算祖先 AABB 与高度。

### 3.2 `MoveProxy` 位移预测与双层滞回跳过

`TDynamicTree<T>.MoveProxy(int proxyId, TAABB taabb, Vector2 displacement)`（`0x56B9D10`）负责判断叶节点是否需要摘除重插，核心逻辑保留了 Box2D 的预测扩边与双层滞回机制：

1. **前置校验**：要求 `0 <= proxyId < m_nodeCapacity` 且 `m_nodes[proxyId].child1 == -1`（确认为叶节点），否则直接返回 `false`。
2. **构造新 `fatAABB`**：先对 `taabb` 四周各扩边 `TAABB_EXTENSION = 0.1f`，再计算预测位移向量 `d = displacement * TAABB_MULTIPLIER`（`TAABB_MULTIPLIER = 4.0f`），对 $x$、$y$ 两轴分别执行负向扩 `lowerBound`、非负向扩 `upperBound`。（由于 `BObject._AssignLocalPosInternal` 固定传入 `Vector2.zero`，常规移动时 `d = (0, 0)`，新 `fatAABB` 仅保留四向 `0.1f` 扩边。）
3. **双层 `Contains` 滞回判定**（记树上原有包围盒为 `oldFat`）：
   - **第一层（越界检测）**：检查 `oldFat.Contains(ref taabb)`。若为 `false`，说明紧致包围盒已移出旧胖盒，立即进入重建分支；
   - **第二层（防过度膨胀检测）**：若第一层为 `true`，则在新 `fatAABB` 基础上四边再各外扩 **`0.4f`**（即 `4 * TAABB_EXTENSION`）构造容差外盒 `hugeAABB`，检查 `hugeAABB.Contains(ref oldFat)`：
     - 若为 `true`（旧胖盒既能完整包住新位置，又未臃肿超出 `hugeAABB`），**直接返回 `false` 跳过摘除与重插**；
     - 若为 `false`（旧胖盒过大需要收紧），进入重建分支。
4. **重建流程**：依次执行 `_RemoveLeaf(proxyId)`（`0x56BCF70`）、覆盖 `node.aabb = newFatAABB`、`_InsertLeaf(proxyId)`（`0x56BC510`），最后置位 `node.moved = true` 并返回 `true`。

### 3.3 `_Balance` AVL 高度平衡与四向旋转

在 `_InsertLeaf` 与 `_RemoveLeaf` 沿父链回溯时，每个祖先节点都会调用 `_Balance(int iA)`（`0x56BB510`）。当节点为叶节点（`child1 == -1`）或 `height < 2` 时直接返回 `iA`；否则取左右子节点 `iB = A.child1`、`iC = A.child2`，计算平衡因子 `balance = C.height - B.height`。仅当 `|balance| > 1` 时触发局部单旋转（记 `D = B.child1`、`E = B.child2`、`F = C.child1`、`G = C.child2`）：

| 平衡条件 | 子孙高度比较 | 新根与节点指针重连 | AABB 与高度重算 |
|---|---|---|---|
| `balance < -1`（左高，右旋提 `iB`） | `D.height > E.height` | `B.child1 = iA`、`B.child2 = iD`、`A.child1 = iE`（同步更新 `parent` 及祖父/根引用） | 先算 `A = Combine(C, E)`、`1 + Max(C.h, E.h)`；再算 `B = Combine(A, D)`、`1 + Max(A.h, D.h)` |
| `balance < -1`（左高，右旋提 `iB`） | `D.height <= E.height` | `B.child1 = iA`、`B.child2 = iE`、`A.child1 = iD`（同步更新 `parent` 及祖父/根引用） | 先算 `A = Combine(C, D)`、`1 + Max(C.h, D.h)`；再算 `B = Combine(A, E)`、`1 + Max(A.h, E.h)` |
| `balance > 1`（右高，左旋提 `iC`） | `F.height > G.height` | `C.child1 = iA`、`C.child2 = iF`、`A.child2 = iG`（同步更新 `parent` 及祖父/根引用） | 先算 `A = Combine(B, G)`、`1 + Max(B.h, G.h)`；再算 `C = Combine(A, F)`、`1 + Max(A.h, F.h)` |
| `balance > 1`（右高，左旋提 `iC`） | `F.height <= G.height` | `C.child1 = iA`、`C.child2 = iG`、`A.child2 = iF`（同步更新 `parent` 及祖父/根引用） | 先算 `A = Combine(B, F)`、`1 + Max(B.h, F.h)`；再算 `C = Combine(A, G)`、`1 + Max(A.h, G.h)` |

旋转将较高子孙保留在新根侧、较矮子孙挂回 `A` 原先空出的一侧，保证旋转后子树高度收敛且包围盒严格紧贴子节点并集。

### 3.4 迭代栈 DFS 查询与 `TCollision` 几何判定

1. **非递归显式栈遍历（`QueryEntity(TCircle, List<Entity>)` `0x56BA9D0`）**
   - 查询前清空成员复用的 `Stack<int> m_queryStack` 并压入 `m_root`，避免递归调用栈开销与 GC 分配。
   - 循环弹出 `nodeId`：若等于 `NULL_NODE (-1)` 则跳过；否则取 `node = m_nodes[nodeId]` 并调用 `TCollision.TestOverlap(node.aabb, circle)`。
   - 若相交测试通过：
     - **叶节点**（`node.child1 == -1`）：尝试将 `node.nodeData` 转为 `Entity`，经 Unity 对象判空（`entity != null`）后追加至 `result`；
     - **内部节点**：按固定顺序先压入 `node.child1`、再压入 `node.child2`，因栈后进先出特性呈稳定的先右后左深度优先遍历次序。
   - `QueryEntity(TAABB, List<Entity>)`（`0x56BA780`）与泛型 `Query` 重载（`0x56BAE40`、`0x56BAC20`）均遵循相同遍历骨架。
2. **`TCollision` 重叠检测边界语义**
   - **`TCollision.TestOverlap(TAABB a, TAABB b)`（`0xBC0F60`）**：连续执行 4 次 `Torappu.MathUtil.GT(float, float)`（严格大于 `>`）分离轴判定，任一轴分离即短路返回 `false`，4 次全假时返回 `true`。由于否定分支为严格大于，边界差值为 `0`（相切接触）视为重叠。
   - **`TCollision.TestOverlap(TAABB a, TCircle b)`（`0xBC10A0`）**：计算圆心到 AABB 最近点的平方距离并与半径平方比较，末尾直接返回 `Torappu.MathUtil.LE(float, float)`（`<=`）的结果，同样允许圆与包围盒边界相切接触。`MathUtil` 浮点比较容差规则见 [定点数与随机数](./fixed-point-and-rng.md)。

---

## 4. 战斗业务消费方与远程开关回退

`TPhysic2D` 的线上启用受远程配置开关 `RemoteConfig.instance.enableDynamicTree`（`+0x75`，`get_enableDynamicTree` `0x6B0E6F0`）统一门控。当前战斗逻辑中共有四类空间查询业务实际接入 `BattleController.physicManager`：

| 业务消费方 | 查询入口 | 开启动态树路径 | 关闭开关 / 异常回退路径 |
|---|---|---|---|
| **近战阻挡宽相查询**<br>（`BlockManager.SearchBlockee`） | `physicManager.QueryEnemy(TCircle, List<Entity>)` | 借用 `EntityList_DISPOSE`，以阻挡圆宽相查树，再经 `FilterUtil.FilterWithVolume_DISPOSE` 精筛并添加阻挡目标 | 直接遍历 `unitManager.typEnemies`（`+0x30`）执行全量体积过滤 |
| **敌方移动群体分离力**<br>（`SeparateMoveController._CalculateSeparationForce`） | `physicManager.QueryEnemy(TCircle, List<Entity>)` | 以 `worldPosition` 与 `_separationRadius` 更新 `m_circle`，查树写入 `m_relevantUnitsPtr` | 调用 `Map.GetAdjacentTilesEnemies` 读取邻近地块敌人列表 |
| **多阵营对立单位索敌**<br>（`TraceTargetQueryHelper.TryQueryOppositeByEnemyTree`） | `physicManager.QueryEnemy(TCircle, List<Entity>)` | 取 `CircleRange.radius` 与自身位置查 `m_enemyTree`，过滤 `isTargetFree` 与 `isOpposite` 谓词 | 直接返回 `false`，交由调用方走常规索敌路径 |
| **轻量圆形范围查询**<br>（`LiteCircleRange`、`DynamicTreePhysicsUtil`） | `BattleController.physicManager` 圆形动态树查询 | 绕过 Unity `Collider2D` 物理重叠，在 `_useTTree` 或专用工具入口下直接按圆形检索候选实体 | 走 `LiteCircleRange` 常规纯数学过滤或基类 `CircleRange` 路径 |

各消费方的核心执行细则如下：

1. **近战阻挡宽相查询（`BlockManager.SearchBlockee` `0xB1B330`）**
   - 非强制搜索（`!force`）时按 `FIND_BLOCKEE_TICK = 3` 帧节流（`m_findBlockeeTicker`）；依次校验可近战阻挡性（`ignoreBlockMode == 1` 或脚下地块 `Tile.isMeleeBlockable`）、`!isBlockFree`、`!isStunned` 与剩余阻挡容量 `remVol > 0`。
   - 开启 `enableDynamicTree` 时，从对象池借用 `EntityList_DISPOSE`，结合阻挡圆半径与 `VisualObject.worldPosition` 构造 `TCircle`，调用 `physicManager.QueryEnemy` 获取宽相候选，再经 `FilterUtil.FilterWithVolume_DISPOSE`（配合缓存委托 `BlockManager._CheckBlockable`）执行精确阻挡圈与权重/阻挡数准入判定，逐一执行 `BlockManager.AddBlockee`。若开关关闭或查询出现异常，则回退扫描 `unitManager.typEnemies`（详见 [阻挡机制与重平衡](../map/blocking.md)）。
2. **敌方移动群体分离力（`SeparateMoveController._CalculateSeparationForce` `0x9DA220`）**
   - 按 `_separationTickPeriod`（`+0x6C`）周期触发；当 `m_target` 为 `Enemy` 且开启 `enableDynamicTree` 时，以自身 `worldPosition` 和 `_separationRadius`（`+0x64`）填充 `m_circle`（`+0x78`），通过 `physicManager.QueryEnemy` 收集周边敌人至 `m_relevantUnitsPtr`（`+0x70`）；关闭或回退时改由 `Map.GetAdjacentTilesEnemies` 收集。
   - 遍历候选列表时，在地图坐标下执行方形窗口精筛 `|dx| < _separationRadius && |dy| < _separationRadius`，排除自身与处于 `IUseEnemyTrace` 激活态的单位，按曼哈顿距离归一化累加合向量，再经 `double` 精度开方做欧氏归一化与反向缩放：
     $$m = \max(|dx| + |dy|,\ \text{\_minSeparationSumDelta}), \qquad \vec{F}_{\text{acc}} \mathrel{+}= \left(\frac{dx}{m},\ \frac{dy}{m}\right)$$
     $$\text{len} = \text{(float)}\sqrt{F_{\text{acc}.x}^2 + F_{\text{acc}.y}^2}, \qquad \vec{F}_{\text{out}} = \begin{cases} -\dfrac{\vec{F}_{\text{acc}}}{\text{len}} \times \text{\_separationForceFactor}, & \text{len} > 10^{-5}\text{f} \\ \vec{0}, & \text{otherwise} \end{cases}$$
3. **多阵营对立单位索敌（`TraceTargetQueryHelper.TryQueryOppositeByEnemyTree` `0xB33CD0`）**
   - 服务于 `ArkDexEnemy`（`m_searchCircle` `+0x5D8`，`UpdateTargetInRange` `0xAB3190`）与 `TeamSideEnemy`（`m_searchCircle` `+0x5EC`，`UpdateTargetInRange` `0xB2F4B0`）等支持敌方阵营互攻的单位。
   - 仅当 `self != null`、`isOpposite != null` 且 `RemoteConfig.instance.enableDynamicTree == true` 时生效（否则直接返回 `false`）。函数从能力组件与 `RangeSelector` 提取 `CircleRange.radius` 填入 `reusableCircle`，经 `physicManager.QueryEnemy`（`0xBC19D0`）检索 `m_enemyTree`，过滤掉失效对象与 `isTargetFree == true` 的单位，仅保留满足 `isOpposite(entity)` 的目标。
4. **轻量圆形范围查询（`LiteCircleRange.GetUnitToCheck_DISPOSE` `0xA22470` 与 `DynamicTreePhysicsUtil.FindTargetsInCircleByDynamicTree_DISPOSE` `0xA1C360`）**
   - `LiteCircleRange`（继承自 `CircleRange`，含开关字段 `_useTTree` `+0x70`）与静态工具类 `DynamicTreePhysicsUtil` 通过 `BattleController.physicManager` 执行圆形空间查询，供无需完整 `Box2D` 碰撞体检测的技能范围复用（详见 [攻击范围与盲区视野](../targeting/range-and-vision.md)）。

---

## 5. 核心字段偏移与参考源码索引

### 5.1 核心类字段偏移

| 类 / 结构体 | 偏移 / 常量 | 类型、字段名与语义 |
|---|---|---|
| `TAABB` | 静态 `+0x0` / `+0x10` / `+0x20`<br>实例 `+0x0` / `+0x8` | `DEFAULT` / `CHAR_COMMON_AABB` / `ENEMY_COMMON_AABB`（静态模板）<br>`Vector2 lowerBound` / `Vector2 upperBound`（实例下界与上界） |
| `TCircle` | 静态 `+0x0` / `+0xC`<br>实例 `+0x0` / `+0x8` | `BLOCK_CIRCLE` / `BLOCK_LARGE_CIRCLE`（标准与大型阻挡圆模板）<br>`Vector2 center` / `float radius`（圆心与半径） |
| `TDynamicTreeNode<T>` | `+0x10` / `+0x14` / `+0x18` / `+0x1C`<br>`+0x20` / `+0x28` / `+0x3C` | `int parent` / `child1` / `child2` / `height`（拓扑与高度）<br>`T nodeData` / `TAABB aabb`（`0x28..0x34`）/ `bool moved`（另有 `int next` 空闲链指针） |
| `TDynamicTree<T>` | 常量 `-1` / `0.1f` / `4.0f`<br>`+0x10` / `+0x14` / `+0x20` / `+0x30` / `+0x38` | `NULL_NODE` / `TAABB_EXTENSION` / `TAABB_MULTIPLIER`<br>`int m_root` / `m_nodeCapacity` / `TDynamicTreeNode<T>[] m_nodes` / `Dictionary<T, int> m_userDataMap` / `Stack<int> m_queryStack`（另有 `m_nodeCount`、`m_freeList`、`m_insertionCount`） |
| `TCollision` | — | 静态工具类（无字段），提供 `TAABB` vs `TAABB` 与 `TAABB` vs `TCircle` 两种重叠测试 |
| `TPhysicManager` | `+0x10` / `+0x18` | `TDynamicTree<BObject> m_enemyTree`（由 `enemyTree` 属性暴露） / `TDynamicTree<BObject> m_characterTree` |
| `TPhysicSettings` | 常量 `1f` | `LENGTH_UNIT_PER_METER = 1`（物理长度换算系数） |
| `BattleController` | `+0x1D8` | `TPhysicManager m_physicManager`（全局动态碰撞树管理器） |
| `RemoteConfig` | `+0x75` | `bool enableDynamicTree`（动态碰撞树远程开关） |
| `SeparateMoveController` | `+0x60` / `+0x64` / `+0x68` / `+0x6C`<br>`+0x70` / `+0x78` | `float _separationForceFactor` / `_separationRadius` / `_minSeparationSumDelta` / `int _separationTickPeriod`<br>`List<ObjectPtr<Enemy>> m_relevantUnitsPtr` / `TCircle m_circle` |
| `LiteCircleRange` | `+0x70` | `bool _useTTree`（轻量圆形范围是否走动态树查询） |
| `ArkDexEnemy` / `TeamSideEnemy` | `+0x5D8` / `+0x5EC` | `TCircle m_searchCircle`（多阵营对立单位索敌复用查询圆） |

### 5.2 参考源码索引

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §2 | `BattleController::get_physicManager` (`0x67AEA0`)<br>`TPhysicManager::get_enemyTree` (`0x52E660`)<br>`TPhysicManager::CreateProxy` (`0xBC12E0`)<br>`TPhysicManager::ContainsProxy` (`0xBC1180`)<br>`TPhysicManager::MoveProxy` (`0xBC1640`)<br>`TPhysicManager::DestroyProxy` (`0xBC14A0`)<br>`TPhysicManager::QueryEnemy(TCircle, List<Entity>)` (`0xBC19D0`) | 管理器访问入口、按 `Character` / `Enemy` 运行时类型分树路由与敌方树圆形查询转发 |
| §2 | `DefaultGameMode::OnUnitRegistered` (`0xCE8060`)<br>`DefaultGameMode::CreateTDynamicTreeProxyForUnit` (`0xCE5DE0`)<br>`DefaultGameMode::OnUnitUnregistered` (`0xCE80E0`)<br>`BObject::_AssignLocalPosInternal` (`0x6B6700`)<br>`Character::_AssignLocalPosInternal` (`0xAC50F0`) | 代理唯一注册/销毁入口与坐标变更统一驱动 `MoveProxy`（固定使用 `CHAR_COMMON_AABB` 与 `Vector2.zero`） |
| §3 | `TDynamicTree<object>::CreateProxy` (`0x56B93C0`)<br>`TDynamicTree<object>::MoveProxy(int, TAABB, Vector2)` (`0x56B9D10`)<br>`TDynamicTree<object>::MoveProxy(T, TAABB, Vector2)` (`0x56BA070`)<br>`TDynamicTree<object>::DestroyProxy(int)` (`0x56B9830`)<br>`TDynamicTree<object>::_AllocateNode` (`0x56BB160`)<br>`TDynamicTree<object>::_FreeNode` (`0x56BC4A0`)<br>`TDynamicTree<object>::_InsertLeaf` (`0x56BC510`)<br>`TDynamicTree<object>::_RemoveLeaf` (`0x56BCF70`)<br>`TDynamicTree<object>::_Balance` (`0x56BB510`) | 节点池管理、`0.1f` 扩边、`4.0f` 位移预测与 `0.4f` `hugeAABB` 双层滞回、AVL 四向旋转平衡 |
| §3 | `TDynamicTree<object>::QueryEntity(TAABB, List<Entity>)` (`0x56BA780`)<br>`TDynamicTree<object>::QueryEntity(TCircle, List<Entity>)` (`0x56BA9D0`)<br>`TAABB::Combine` (`0xBC0A40` / `0xBC0B60`)<br>`TAABB::Contains` (`0xBC0C70`)<br>`TCollision::TestOverlap(TAABB, TAABB)` (`0xBC0F60`)<br>`TCollision::TestOverlap(TAABB, TCircle)` (`0xBC10A0`) | 复用栈非递归 DFS 查询、包围盒合并/包含检测，以及允许相切接触的 `MathUtil.GT` / `MathUtil.LE` 重叠判定 |
| §4 | `RemoteConfig::get_enableDynamicTree` (`0x6B0E6F0`)<br>`BlockManager::SearchBlockee` (`0xB1B330`)<br>`SeparateMoveController::_CalculateSeparationForce` (`0x9DA220`)<br>`TraceTargetQueryHelper::TryQueryOppositeByEnemyTree` (`0xB33CD0`)<br>`ArkDexEnemy::UpdateTargetInRange` (`0xAB3190`)<br>`TeamSideEnemy::UpdateTargetInRange` (`0xB2F4B0`)<br>`LiteCircleRange::GetUnitToCheck_DISPOSE` (`0xA22470`)<br>`DynamicTreePhysicsUtil::FindTargetsInCircleByDynamicTree_DISPOSE` (`0xA1C360`) | 远程开关门控与阻挡索敌、敌军分离力、多阵营对立索敌、轻量圆形范围四类业务消费方与回退逻辑 |
