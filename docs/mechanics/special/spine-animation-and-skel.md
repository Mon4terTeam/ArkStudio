# Spine 动画逻辑与 .skel 关键帧同步

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [攻击节拍、攻速取整与 Spine 同步](../unit/attack-rhythm.md) · [帧循环与单帧执行顺序](../engine/frame-loop.md) · [实体体系与单位状态机](../unit/entity-and-states.md) · [技能执行桥接](../unit/skill/execution-and-enemy.md) · [定点数与随机数](../engine/fixed-point-and-rng.md)

《明日方舟》战斗中的单位骨骼动画基于 **Spine 3.8** 运行时构建，但并非由 Unity 渲染帧自动推进，而是由 `Torappu.Battle` 封装层接入固定 **30 Hz** 逻辑帧循环，通过延迟姿态批处理与主线程事件队列排空，将 `.skel` 二进制资产中的 `EventTimeline` 关键帧（如 `OnAttack`、`OnAttackFinished`）以确定性顺序桥接至战斗能力与技能协程。

![Spine 3.8 .skel 懒加载解析、30Hz 批处理帧同步与关键帧事件桥接管线](../diagrams/special-spine-skel-pipeline.svg)

---

## 1. Spine 运行时架构与战斗封装层

### 1.1 三层模块分工与规模

客户端（`2.8.01`）战斗骨骼动画体系按职责自底向上分为三层：

| 层次与命名空间 | 类型规模 | 核心代表类型 | 职责范围 |
|---|---:|---|---|
| **核心运行时**<br>`Spine.*`（含 `Spine.Collections`） | `84`（外加 9 个嵌套类型与 3 个集合类型） | `Skeleton`、`Animation`、15 类 `Timeline`、`AnimationState`、`TrackEntry`、`EventQueue`、`SkeletonBinary` | 骨骼变换计算、时间轴插值与事件求值、轨道状态机与混播调度、`.skel` 二进制/JSON 解析 |
| **Unity 桥接层**<br>`Spine.Unity.*` | `74` | `SkeletonRenderer`、`SkeletonAnimation`、`SkeletonGraphic`、`SkeletonDataAsset`、`MeshGenerator`、`BoneFollower` | 将骨骼状态转换为 Unity 渲染网格、材质块与变换跟随，并暴露 `EnableManualUpdate` 与网格批处理钩子 |
| **战斗封装层**<br>`Torappu.Battle.*`（动画相关类型） | `70`（不含编译器生成类） | `UnitAnimator`、`SpineAnimator`、`SpineAnimatorBatchUpdater`、`BakeMuzzleController`、`SpineMixExtraLayer` | 接入 30 Hz 逻辑帧与额外帧步长合并、多面骨骼同步、皮肤烘焙事件防漂移、事件桥接与视野裁剪 |

### 1.2 `UnitAnimator` 派生体系与独立多轨叠层

战斗单位通过 `Unit.animator` 持有 `UnitAnimator` 组件。不同单位形态对应不同派生子类：

```text
UnityEngine.MonoBehaviour
└── Torappu.Battle.UnitAnimator
    ├── Torappu.Battle.EmptyAnimator                  // 无骨骼或纯特效占位单位
    ├── Torappu.Battle.MeshAnimator                   // Unity Legacy Animation / Mesh 装置与地形
    │   ├── MaterialChangeableAnimator
    │   ├── Act12SideTideCtrlAnimator
    │   └── MeshChangeableAnimator
    └── Torappu.Battle.SpineAnimator                  // 战斗 Spine 动画总控
        ├── Torappu.Battle.SingleSpineAnimator        // 单面骨骼（常见于敌方与召唤物）
        ├── Torappu.Battle.MultiSpineAnimator         // 多套 SubSpineConfig 动态切换
        └── Torappu.Battle.CharacterAnimator          // 干员标准双面（Front / Back）
            ├── Torappu.Battle.ThreeFaceAnimator      // 三面骨骼（Front / Back / Down）
            └── Torappu.Battle.CharacterSkin          // 皮肤特效覆写（_overrideEffects）
```

在轨道管理接口上，战斗封装层采取单主轨与独立行为组件分离的设计：

- **主轨道固定为 Track 0**：`SpineAnimator` 本身不暴露 `QueueAnim` 方法，也不提供公开的 `trackIndex` 参数；常规播放与强制重播均直接操作 `SkeletonAnimation.state` 的 Track 0。
- **多轨叠层由独立组件负责**：需要叠加额外动画轨道（如状态叠层或黑板驱动表现）时，通过挂载于 `UnitAnimator.m_behaviours`（`+0x30`）的独立行为组件 `SpineMixExtraLayer`（内部配置 `CustomAnimLayerMixSettingGroup`，含 `layerNum`、`animKey`、`mixedAnimName`）调用 `_SetAnimWithAlpha(animKey, alpha, isLoop)` 在指定高编号轨道上叠加权重混合。
- **动画重定向与切换拦截**：`UnitAnimatorHooker`（如 `SimpleUnitAnimatorHooker`、`ToggleableAnimatorHooker`）负责按 `animKey` 重定向动作名或通过 `ValidateAnimSwitchable` 校验切换合法性。

### 1.3 托管 C# 确定性核心与 Unity 渲染管线边界

在战斗运行时中，Spine 的逻辑求值与渲染绘制存在明确边界：

- **完全托管且确定性执行的部分**：30 Hz 帧步进、`.skel` 时间轴按需解码、`AnimationState.Update` / `Apply` / `ApplyEventTimelinesOnly`、骨骼世界变换（`Skeleton.UpdateWorldTransform`）、`EventTimeline` 关键帧事件收集与排空，以及网格顶点/三角形缓冲区计算（`BuildMeshBuffers`），全部位于 `GameAssembly.dll` 的托管 C# 代码中，不依赖 Unity 渲染帧率或引擎原生动画状态机。
- **依赖 Unity 原生渲染管线的部分**：仅限于渲染帧阶段将已构建的顶点缓冲提交至 GPU（`SkeletonRenderer.UploadMesh` → `Mesh.UploadMeshData`）、`MaterialPropertyBlock` 材质属性更新、屏幕描边绘制（`m_spineOutlineManager.DrawAll()`）以及摄像机视野裁剪判定回调。

---

## 2. 30Hz 逻辑帧驱动、批处理并行与渲染分离

### 2.1 手动更新模式与逻辑帧完整推进链

在标准 `Spine.Unity` 中，`SkeletonAnimation.Update()` 与 `BoneFollower.LateUpdate()` 会在每个 Unity 渲染帧自动推进骨骼。战斗场景初始化骨骼时，`SpineAnimator.InitSkeletonAnimation` 调用 `EnableSkeletonManualUpdate` → `_SetSkeletonManualUpdate`，将 `SkeletonAnimation.<EnableManualUpdate>k__BackingField`（`+0xF8`）与 `BoneFollower.<EnableManualUpdate>k__BackingField`（`+0x18`）置为 `true`，屏蔽 Unity 渲染帧的默认自动推进。

禁用自动更新后，骨骼动画完全转入固定步长 `dt = BattleController.deltaPlayTimeFP`（取自 `Time.fixedDeltaTime = 0.0333333015f`，实机十六进制原始值 **`0x08888800`**）的逻辑帧主循环中执行（完整阶段见 [帧循环与单帧执行顺序](../engine/frame-loop.md)）：

```text
BattleController.FixedUpdate (0x65A9D0) / ManualFrameTick (0x65F710)
 └─▶ BattleController.OnTick (0x662D60)
      ├─ [阶段 3]   ObjectManager.OnFixedUpdate → Entity.OnTick（状态机调用 Unit.PlayAnimation 切换动作）
      ├─ [阶段 6.1] CoroutineSimulator.SimulateTick（能力协程等待/消费 ON_ATTACK_EVENT）
      ├─ [阶段 6.3] ObjectManager.OnLateFixedUpdate (0x95B7E0)
      │    └─ 按 instanceUid 升序遍历快照对象 → Unit.OnLateTick(deltaFP) (0xB46280)
      │         └─ SpineAnimator.OnTick(deltaFP) (0x645810)
      │              ├─ [确定性模式] BakeMuzzleController.OnTick(deltaFP)
      │              ├─ _TryGetSpineTickDelta（处理额外帧跳帧累加）
      │              └─ SpineAnimatorBatchUpdater.TryDeferPose(this, spineDelta) (0x63FEC0)
      └─ [阶段 6.4] 尾调用 SpineAnimatorBatchUpdater.FlushPose() (0x63FB30)
           └─ _ApplyPendingPose(count) (0x6401B0)
```

该链路具有两处关键实现细节：

1. **`Unit.OnLateTick` 无额外状态守卫**：函数内仅依次执行 `base.OnLateTick(deltaTime)`（折叠为空返回）、判空调用 `this.get_animator().OnTick(deltaTime)` 以及 `m_graphicFollow.Tick()`，内部不检查 `isDummy`、`alive` 或可见性。单位是否进入骨骼推进完全取决于其是否处于 `ObjectManager` 的活跃逻辑对象列表中。
2. **同帧末尾强制尾调用 `FlushPose`**：`BattleController.OnTick` 在阶段 6.3 结束后直接尾调用 `SpineAnimatorBatchUpdater.FlushPose()`，确保所有延迟入队的骨骼在同一逻辑帧内完成姿态计算与事件队列排空，不跨帧滞留。

### 2.2 额外帧跳过与步长累加合并

当游戏以倍速运行或单次渲染帧内需要追赶多次逻辑帧时，`BattleController` 会将同渲染帧内的后续逻辑帧标记为 `isAdditionalFrame = true`。`SpineAnimator.OnTick`（及等价方法 `_TryGetSpineTickDelta`）按以下规则决定本帧是否步进骨骼：

1. 检查配置开关 `RemoteConfig.instance.spineTickInAdditionalFrame` 与状态 `BattleController.instance.isAdditionalFrame`：
   - 若 **`!spineTickInAdditionalFrame && isAdditionalFrame`**：执行 `m_skipTickTime += deltaTime`（`+0xA0`），输出 `spineDelta = FP.Zero` 并返回 `false`，跳过本帧骨骼更新。
   - 否则（非额外帧或开启了额外帧推进）：计算 `spineDelta = deltaTime + m_skipTickTime`，将 `m_skipTickTime` 清零并返回 `true`。
2. **与烘焙轨道的执行顺序差异**：`SpineAnimator.OnTick` 在检查 `EnableManualUpdate` 与额外帧跳帧之前，只要 `skeleton != null && BattleController.isDeterministic == true`，就会先行推进 `bakeMuzzleController.OnTick(deltaTime)`。
3. **合并步长的同步影响**：当连续多个额外帧累积进 `m_skipTickTime` 并在下一非额外帧合并为一个较大的 `spineDelta` 推进时，单个逻辑帧内的 `AnimationState.Update(spineDelta)` 会一次跨越较大的时间区间。常规情况下，`EventTimeline.Apply` 会将该区间内全部事件在同一帧收集并按序派发；若合并步长超过整条循环动画的周期，则会触发第 3.3 节所述的跨多周期边界。

### 2.3 `SpineAnimatorBatchUpdater._ApplyPendingPose` 并行确定性设计

当 `RemoteConfig.InternalConfig.enableSpineAnimatorBatchUpdater`（`+0x45`）开启时，`SpineAnimator.OnTick` 调用 `TryDeferPose` 将 `(this, spineDelta)` 依次追加至 `s_pendingPose` 与 `s_pendingPoseDelta`（若未开启，则在主线程直接顺序调用 `ApplySpinePose` 与 `ApplyBoneFollowers`）。

为在多线程计算骨骼姿态的同时严格保证战斗逻辑事件派发顺序的确定性，`SpineAnimatorBatchUpdater._ApplyPendingPose(int count)`（`0x6401B0`）将结算分为三个严格串行衔接的阶段：

1. **主线程前置预处理（`0 .. count - 1`）**：
   - 调用 `s_pendingPose[i].SetEventQueueDrainDisabled(true)`，冻结该骨骼的 `EventQueue.Drain()`，使后续并行期产生的全部 Spine 事件仅暂存于各自 `EventQueue.eventQueueEntries` 缓冲中，绝不触发任何战斗回调。
   - 调用 `s_pendingPose[i].EnsureAnimationTimelinesLoaded()`（`0x643020`），遍历所有活跃轨道的 `entry.animation`、`entry.next.animation` 及整个 `mixingFrom` 链表，提前在主线程触发 `Animation.get_Timelines()` 完成 `.skel` 懒解码。该前置步骤消除了无锁解码函数 `TORA_ReadAnimation` 在多线程共享同一 `SkeletonData` 时的竞态风险。
2. **并行或串行姿态结算**：
   - 当 `count >= PARALLEL_THRESHOLD`（静态字段 `+0x0`）时，调用 `Parallel.For(0, count, ...)` 多线程并行执行各单位的 `ApplySpinePose(spineDelta)`（内部将 `FP` 转为 `float` 调用 `SkeletonAnimation.Update(float)`）。
   - 当 `count < PARALLEL_THRESHOLD` 时，在主线程循环顺序调用 `ApplySpinePose`。
3. **主线程合流顺序收尾（`0 .. count - 1`）**：
   - 无论上一步走并行还是串行分支，均在合流点按 `s_pendingPose` 原始入队序（即 `ObjectManager` 的 `instanceUid` 升序）依次对每个非空实例执行：
     1. `anim.SetEventQueueDrainDisabled(false)`；
     2. `anim.DrainSpineEventQueue()`：将并行期累积的 `Event`、`Complete`、`Start` 等事件在主线程按确定性单位顺序派发至 `SpineAnimator._OnEvent` 与游戏逻辑层；
     3. 若 `skeleton != null && skeleton.Torappu_GetEnable()`，调用 `anim.ApplyBoneFollowers()` 同步骨骼挂点变换。
   - **实机并发确定性验证**：在 `s_enabled = true`、`PARALLEL_THRESHOLD = 8` 条件下同时部署/刷新 18 名活跃单位（`s_pendingPose.Count` 峰值 `20`，`260/271` 帧实际进入 `Parallel.For`），`realtime` 与两次 `fast` 步进对照全部录得 **0 例 `instanceUid` 排空乱序、0 例 `OnAttack` 与伤害帧差异、0 例逐帧状态差异**。

### 2.4 渲染帧可见性裁剪与 `FlushMesh` 网格批处理

渲染帧不推进逻辑状态，但承担视野显隐切换与 GPU 网格批处理上传两项职责：

1. **视野裁剪双路径与真实 `UpdateMode`（实机 GUI 与二进制反汇编核验）**：
   - **路径 A：`SpineAnimator.Update`（`0x648950`）→ `gameMode.CheckRenderInvisible(host, SPINE /* 1 */)` → `Torappu_OnBecameInvisible()`（`0x6473F70`）**：
     - 常规关卡的 `DefaultGameMode.CheckRenderInvisible`（`0xCE5C50`）**无条件返回 `true`**，不会触发此路径裁剪；仅 `SandboxGameMode`（`0xD28BD0`）、`CooperateGameMode`（`0xC9B800`）与 `AutoChessGameMode`（`0xC93FA0`）在 `!RemoteConfig.renderInvisibleSpine` 时按 `CameraController.IsVisible(pos, visibilityColliderBallRadius /* 默认 1 */)` 判定（距视锥边界约 `1` 世界单位 / `~0.08` 视口外扩缓冲，显隐切换延迟均为 **`+1` 渲染帧**）。
     - **关键实测修正**：`Torappu_OnBecameInvisible()`（`0x6473F70`）在关闭 `meshRenderer.enabled = false` 后，硬编码写入的是 **`UpdateMode.EverythingExceptMesh (2)`**（跳过网格重建/GPU 上传与 `ApplyBoneFollowers`，仍运行完整 `AnimationState.Apply`），**而非 `OnlyEventTimelines (4)`**。
   - **路径 B：Unity 原生视锥裁剪 `MeshRenderer` → `SkeletonRenderer.OnBecameInvisible()`（`0x64738B0`）**：
     - 当包围盒（AABB）移出视口边界 `x = 0` 时，延迟 **`+1` 渲染帧**触发 `OnBecameInvisible()`，将 `this.updateMode` 赋值为 `this.updateWhenInvisible (+0x48)`。常规单位预制体默认 `updateWhenInvisible = FullUpdate (3)`；仅当显式配置为 **`UpdateMode.OnlyEventTimelines (4)`** 时，逻辑帧中的 `SkeletonAnimation.Update(float)`（`0x646A890`）才会转向执行 `AnimationState.ApplyEventTimelinesOnly`（仅推进时间游标与 `EventTimeline`）。
   - **出伤一致性**：GUI 实机对照确认，在 `FullUpdate (3)`、`EverythingExceptMesh (2)` 与 `OnlyEventTimelines (4)` 三种模式下，`OnAttack` 派发与伤害结算帧率 **100% 一致**（后两者 `OnMeshUpdated = 0`）。
   - 仅当 `BattleController.isDeterministic == false`（非确定性演示/预览场景）时，`SpineAnimator.Update` 才会使用 `Time.deltaTime` 推进 `bakeMuzzleController.OnUpdate`。
2. **渲染帧网格批处理（`BattleController.LateUpdate` → `SpineAnimatorBatchUpdater.FlushMesh`）**：
   - 启用批处理网格更新（`SkeletonRenderer.skipUnityLateUpdateForBatchedMesh` `+0x29` 置 `true`）后，各 `SkeletonRenderer.LateUpdate` 跳过各自独立的网格重建。
   - `BattleController.LateUpdate`（`0x65CEE0`）检查 `SpineAnimatorBatchUpdater.s_enabled`（`+0x4`）：若开启，先调用 `SpineAnimatorBatchUpdater.FlushMesh()`（`0x63F4D0`），再调用 `m_spineOutlineManager.DrawAll()`（`+0x1C8`）。
   - `FlushMesh()` 同样采用“主线程准备 → 并行计算 → 主线程上传”的三段式流程：
     1. 清理 `s_registeredMeshes` 中已销毁的对象，主线程遍历活跃渲染器并调用 `renderer.BeginMeshUpdate(out smartMesh, out updateTriangles)`，收集需重建的 `PendingMesh` 至 `s_meshBuildList`；
     2. 当 `s_meshBuildList.Count >= PARALLEL_THRESHOLD` 时使用 `Parallel.For` 并行调用 `renderer.BuildMeshBuffers(updateTriangles)` 构建 CPU 侧顶点与索引缓冲；否则主线程顺序构建；
     3. 回到主线程遍历调用 `renderer.UploadMesh(smartMesh, updateTriangles)` 上传至 Unity GPU 网格，随后清空 `s_meshBuildList`。

---

## 3. Spine.AnimationState、EventTimeline 与 EventQueue 精确同步边界

### 3.1 `AnimationState.Update`、`UpdateMixingFrom` 与 `delta == 0` 边界

`Spine.AnimationState.Update(float delta)`（`0x642BAC0`）先乘以全局倍速 `delta *= this.timeScale`（`+0x6C`），再按轨道编号 `0 .. tracks.Count - 1` 顺序更新各 `TrackEntry`：

1. **游标提交与单轨倍速**：无论 `delta` 是否为 `0`，先执行：
   ```csharp
   current.animationLast = current.nextAnimationLast;
   current.trackLast     = current.nextTrackLast;
   float entryDelta      = delta * current.timeScale;
   ```
2. **`delay` 排队延迟与 `next` 衔接**：
   - 若 `current.delay > 0.0f`，扣减 `current.delay -= entryDelta`；若仍大于 `0.0f`，直接跳过本轨后续推进；否则将负溢出 `-current.delay` 作为新的 `entryDelta` 并将 `delay` 归零。
   - 若存在队列后继 `next = current.next`，计算 `nextTime = current.trackLast - next.delay`。当 `nextTime >= 0.0f` 时激活后继：置 `next.delay = 0.0f`，按 `(nextTime / current.timeScale + delta) * next.timeScale`（若 `current.timeScale == 0.0f` 则增量为 `0.0f`）补偿 `next.trackTime`，推进 `current.trackTime += entryDelta`，调用 `SetCurrent(i, next, interrupt: true)`，并对 `next.mixingFrom` 整条混播链统一执行 `mixTime += delta` 后结束本轨处理。
3. **到期自动销毁（滞后一帧）**：若 `current.next == null && current.trackLast >= current.trackEnd && current.mixingFrom == null`，则清空 `tracks[i]`，入队 `queue.End(current)` 并调用 `DisposeNext(current)`。因判定依据是上一帧保存的 `trackLast` 而非本帧累加后的 `trackTime`，非循环动作在到达 `trackEnd` 当帧仍完整 `Apply` 一次并派发 `Complete`，下一帧 `Update` 才触发 `End` / `Dispose`。
4. **`mixingFrom` 混播链推进与清理**：递归调用 `UpdateMixingFrom(current.mixingFrom, delta)` 自链表深处回溯提交 `animationLast`/`trackLast`。当满足 `current.mixTime > 0.0f && current.mixTime >= current.mixDuration` 且 `(from.totalAlpha == 0.0f || current.mixDuration == 0.0f)` 时，摘除 `from`、继承 `interruptAlpha` 并入队 `queue.End(from)`；若深层已完全淡出，则切断残余链表逐一入队 `End`。未结束时执行 `from.trackTime += delta * from.timeScale` 与 `current.mixTime += delta`。
5. **主条目推进与排空**：执行 `current.trackTime += entryDelta`，全部轨道遍历完毕后调用 `queue.Drain()`。
6. **`delta == 0.0f`（或 `timeScale == 0.0f`）边界**：此时 `trackTime`、`mixTime`、`delay` 数值不变，但 **`animationLast = nextAnimationLast` 与 `trackLast = nextTrackLast` 依然执行**，会将游标追平至当前帧时间（消除首帧 `-1.0f` 状态）；同时，若此前 `mixTime > 0 && mixTime >= mixDuration` 或 `trackLast >= trackEnd` 已满足，零步长 `Update(0)` 仍会触发条目销毁与 `End` 事件。

### 3.2 `EventTimeline.Apply` 严格数学区间

设升序事件时间戳数组为 `frames[0 .. n - 1]`（$t_i = \text{frames}[i]$），`Spine.EventTimeline.Apply`（`0x6432090`）的触发判定严格遵循左开右闭区间：

$$\text{Triggered}(t_i) \iff \begin{cases} t_i \in (\text{lastTime},\ \text{time}], & \text{when } \text{lastTime} \le \text{time} \\ t_i \in (\text{lastTime},\ 2^{31}] \cup (-1.0,\ \text{time}], & \text{when } \text{lastTime} > \text{time} \end{cases}$$

执行细节与边界性质如下：

- **空容器短路**：`firedEvents == null` 时立即返回（混播截断即利用此入口）。
- **循环回绕拆分**：当 `lastTime > time`（如循环动画跨过周期尾部回绕至头部）时，先递归调用 `Apply(..., lastTime, 2147483648.0f, ...)` 收集旧周期尾部事件，再将 `lastTime` 置为 `-1.0f` 继续处理新周期头部 $(-1.0, \text{time}]$。
- **首帧 `0.0f` 关键帧必发**：`NewTrackEntry` 将 `animationLast` 初始化为 `-1.0f`。首帧 `time == 0.0f` 时满足 $-1.0 < 0.0 \le 0.0$，位于 `0.0f` 秒的关键帧事件（如阿米娅 `Skill` / `Skill_2` 的 `OnAttack @ 0.000000s`）在首帧必然触发。
- **`lastTime == time` 绝不重发**：在首帧之后，若 `delta == 0` 或 `timeScale == 0` 导致下一帧出现 `lastTime == time == T`，区间 $(T, T]$ 为空集；单关键帧命中 `lastTime >= frames[n - 1]` 提前返回，多关键帧经二分搜索定位首个严格大于 `lastTime` 的元素后因 `time < frames[frame]` 退出循环，绝不会重复触发。
- **同时间戳多事件保持顺序**：二分搜索定位到首个满足 `lastTime < frames[frame]` 的下标后，若前方存在与 `frames[frame]` 数值相同的事件帧，会向前回退至最左侧同时间戳下标，随后顺次收集全部满足 `frames[frame] <= time` 的事件（如凛御银灰 `Skill_3_Combat` 在 `7f` 同帧配置的 `OnActivateEffect` 与 `OnDeactivateEffect`）。

### 3.3 `QueueEvents` 入队顺序、单帧跨多周期与零时长特例

每条轨道执行完时间轴后，`AnimationState.QueueEvents(TrackEntry entry, float animationTime)`（`0x642AAD0`）负责将收集到的 `this.events` 与 `Complete` 按时间前后交错写入 `EventQueue`：

1. **三段式入队顺序**：
   - 计算 `duration = animationEnd - animationStart` 与旧相位 `extraTime = fmodf(entry.trackLast, duration)`。
   - **第一段**：从 `i = 0` 遍历 `this.events`，遇到 `e.time < extraTime`（代表已回绕至新周期头部）即 `break`；此前所有满足 `e.time <= animationEnd` 的旧周期尾部事件依次调用 `queue.Event(entry, e)`。
   - **第二段（`Complete` 判定）**：
     ```csharp
     bool complete;
     if (entry.loop) {
         complete = (duration == 0.0f) ? true : (extraTime > fmodf(entry.trackTime, duration));
     } else {
         complete = (animationTime >= animationEnd) && (entry.animationLast < animationEnd);
     }
     if (complete) queue.Complete(entry);
     ```
   - **第三段**：从中断下标 `i` 继续遍历剩余事件，所有满足 `e.time >= animationStart` 的新周期头部事件依次调用 `queue.Event(entry, e)`。
   - 因此跨周期单帧的标准入队序为：**旧周期尾部 `Event` → `Complete` → 新周期头部 `Event`**。
2. **单帧跨越多个周期的丢失边界**：
   - `complete` 为单一布尔变量，单次 `Apply` **至多入队 1 次 `Complete`**。
   - 当 `entry.loop == true` 且因极高倍速或 `m_skipTickTime` 合并步长导致单帧跨越至少 1 个完整周期、且落点相位满足 `fmodf(trackTime, duration) >= fmodf(trackLast, duration)` 时，`extraTime > fmodf(trackTime, duration)` 为假——**本次跨越的 `Complete` 会被完全跳过**；同时由于传给 `EventTimeline.Apply` 的 `lastTime <= time`，未触发回绕拆分，**中间被完整跨越的周期内所有 `EventTimeline` 事件也会被跳过**（仅按 $(lastTime, time]$ 触发一遍）。
3. **`animationEnd == 0` 特例**（设 `animationStart == 0`）：
   - `loop == true` 时 `duration == 0.0f` 恒成立，每次 `Apply`（即使 `delta == 0`）均入队 1 次 `Complete`。
   - `loop == false`（如空占位动作 `Default`）时，仅首帧因 `animationLast == -1.0f < 0.0f && animationTime >= 0.0f` 入队 1 次 `Complete`，下一帧 `animationLast` 更新为 `0.0f` 后不再触发。

### 3.4 `Apply` / `ApplyMixingFrom` 与视野外精简版差异

标准 `Apply`（`0x6429230`）与定制的 `ApplyEventTimelinesOnly`（`0x6427E20`，用于 `UpdateMode.OnlyEventTimelines = 4`）的核心差异如下：

| 执行环节 | `AnimationState.Apply` (`0x6429230`) | `AnimationState.ApplyEventTimelinesOnly` (`0x6427E20`) |
|---|---|---|
| **`animationsChanged` 与 `ComputeHold`** | 若 `+0x68` 为真，清空 `propertyIDs` 并重算全链 `timelineMode` | 完全跳过，不读写 `animationsChanged` 与 `propertyIDs` |
| **混播旧轨 `mixingFrom`** | 调用 `ApplyMixingFrom` (`0x64284F0`) 计算全属性淡出并按需调用 `QueueEvents(from)` | 调用定制 `ApplyMixingFromEventTimelinesOnly` (`0x64281F0`)，仅处理事件轨道并在阈值截断时短路 |
| **时间轴遍历与附件复位** | 执行全部 15 类 `Timeline`，并在尾部按 `unkeyedState` 恢复未关键帧插槽附件 | 仅筛选 `timeline is EventTimeline` 执行，完全跳过骨骼/附件插值与 `unkeyedState` 维护 |
| **游标保存与队列排空** | `QueueEvents` → `events.Clear()` → 写回 `nextTrackLast`/`nextAnimationLast` → `queue.Drain()` | 与左完全一致，保证关键帧事件状态机与可见单位等价 |

在混播旧轨的阈值门控上，`ApplyMixingFrom`（`0x64284F0`）按如下公式计算旧轨淡出进度 `alpha`：

$$\text{alpha} = \begin{cases} 1.0f, & \text{if } \text{to.mixDuration} == 0.0f \\ \min\left(1.0f,\ \dfrac{\text{to.mixTime}}{\text{to.mixDuration}}\right), & \text{otherwise} \end{cases}$$

- **事件截断规则**：`events = (from.eventThreshold > alpha) ? this.events : null`（`attachmentThreshold` 与 `drawOrderThreshold` 比较方向一致）。即 **`alpha >= from.eventThreshold` 时立即截断旧轨骨骼事件**。由于 `NewTrackEntry`（`0x642A8A0`）将 `eventThreshold` 默认初始化为 `0.0f`，在进入混播首帧（`alpha = 0.0f`）即满足 `0.0f > 0.0f` 为假，旧动作被切入混播的瞬间即停止触发 `EventTimeline` 事件。
- **两版混播函数的截断差异**：
  - 完整版 `ApplyMixingFrom` 在 `events == null` 截断骨骼事件后，只要 `to.mixDuration > 0.0f`，尾部**仍会执行 `QueueEvents(from, animationTime)`** 并更新 `from.nextTrackLast`/`nextAnimationLast`（因此旧轨若在淡出期跨过 `animationEnd` 仍可能产生 `Complete`）。
  - 定制版 `ApplyMixingFromEventTimelinesOnly` 在算出 `alpha` 后直接判定 `if (from.eventThreshold <= alpha) return alpha;`，**整体短路跳过**后续 `EventTimeline` 遍历、`QueueEvents(from)` 以及旧轨游标写回。

### 3.5 `SetCurrent`、同帧连续两次 `SetAnimation` 与 `EventQueue.Drain`

1. **常规切换（`oldCurrent.nextTrackLast != -1.0f`）**：`SetAnimation`（`0x642AE40`）先经 `DisposeNext` 清理 `oldCurrent.next` 队列，创建新 `TrackEntry` 并按 `AnimationStateData.GetMix(oldCurrent.animation, anim)` 写入 `mixDuration`，随后调用 `SetCurrent(index, entry, interrupt: true)`（`0x642B0C0`）将 `oldCurrent` 挂入 `entry.mixingFrom`、入队 `Interrupt(oldCurrent)` 与 `Start(entry)` 并触发 `AnimationsChanged`，尾部调用 `queue.Drain()`。若发生多段连续打断（`last.mixingFrom != null && last.mixDuration > 0`），按 `current.interruptAlpha *= min(1, last.mixTime / last.mixDuration)` 累乘打断权重。
2. **同帧连续两次 `SetAnimation`（未经过 `Update`/`Apply`）**：
   - 第一次 `SetAnimation(0, anim1, loop1)` 创建的 `entry1` 尚未被 `Apply`，其 `nextTrackLast` 保持初始值 **`-1.0f`**。
   - 第二次 `SetAnimation(0, anim2, loop2)` 检测到 `current.nextTrackLast == -1.0f` 时：
     1. 将 `tracks[0]` 回退为 `entry1.mixingFrom`（即 `oldCurrent`）；
     2. 入队 `Interrupt(entry1)` 与 `End(entry1)`（`Drain` 时连带 `Dispose(entry1)` 并回收到对象池），并执行 `DisposeNext(entry1)`；
     3. 令 `current = oldCurrent` 且 `interrupt = false`，调用 `NewTrackEntry(0, anim2, loop2, oldCurrent)`——**此时 `entry2.mixDuration` 查找的是 `(oldCurrent.animation, anim2)`，而非 `(anim1, anim2)`**；
     4. 调用 `SetCurrent(0, entry2, interrupt: false)`，不再重复对 `oldCurrent` 派发 `Interrupt`，最终派发序列为 `Interrupt(entry1) → End(entry1) → Dispose(entry1) → Start(entry2)`。
3. **`EventQueue.Drain`（`0x64317D0`）双重锁定与贯穿回收**：
   - `EventQueue.drainDisabled`（`+0x18`）一旗两用：入口若为 `true` 直接返回；正常进入时立即置 `true` 充当重入锁，若回调中再次触发 `SetAnimation`/`Drain`，内层直接返回并将新事件追加至 `eventQueueEntries` 尾部，由外层 `while (i < eventQueueEntries.Count)` 动态读取最新长度顺次派发，全部完成后清空列表并复位置 `false`。`AnimationState.SetEventQueueDrainDisabled`（`0x642B7E0`）正是直接读写该字节以协同批处理并行。
   - 每条事件严格先调用 `TrackEntry` 局部委托，再调用 `AnimationState` 全局委托；其中 `End (2)` 执行完毕后会**直接贯穿落入 `Dispose (3)`**，触发 `Dispose` 回调并将 `entry` 归还 `trackEntryPool`。

### 3.6 `SpineAnimator` 播放控制与多面同步边界

`SpineAnimator` 的播放控制逻辑具有以下边界行为：

- **同名去重与强制重播（`PlayAnimation`, `0x645F30`）**：写入 `m_currentAniState`、`scaledSpeed = speed * data.speed`、`skeleton.loop = data.loop` 后，若未命中自定义过渡，通过赋值 `skeleton.AnimationName = animName` 依赖 `SkeletonAnimation.set_AnimationName` 的同名字符串比较实现去重；随后的强制重播分支条件为 **`if (forceFromStart && !data.loop)`**，仅非循环动画在 `forceFromStart == true` 时显式调用 `state.SetAnimation(0, animName, data.loop)`，循环动画即使传入 `forceFromStart == true` 也不会进入该重播分支。
- **自定义过渡动画路由（`TryApplyCustomMixAnimSettings`, `0x647830`）**：遍历 `_mixSettings`（`+0x60`），该表**不修改 Spine 的 `mixDuration` 混播时长**，而是承担两类逻辑：
  1. 命中过渡规则 `(acceptAllSource || sourceAnimName == curAnimName) && targetAnimName == nextAnimName` 时，在 Track 0 上连续调用 `SetAnimation(0, mixAnimName, false)` 与 `AddAnimation(0, targetAnimName, loop, 0.0f)`（同步通知 `bakeMuzzleController`），直接改写 `skeleton._animationName = targetAnimName` 并返回 `true`；
  2. 命中非法切换黑名单 `(acceptAllSource || illegalSourceAnimName == curAnimName) && illegalTargetAnimName == targetAnimName` 时，直接返回 `true` 静默拦截本次动画切换。
- **多面骨骼换面同步（`SyncAnimationState`, `0x647440`）**：双面/三面干员（`CharacterAnimator` / `ThreeFaceAnimator`）或 `MultiSpineAnimator` 换面时，复制 `timeScale` 与 `loop`，经 `GetSyncTargetAnimName` 映射目标动作名；若目标动作存在且 `fromTrack.animationEnd > 0`：
  - 复制 **`toTrack.AnimationLast = fromTrack.AnimationLast`**，防止换面瞬间重复触发已过时间点的 `OnAttack` 等事件；
  - 按比例换算 `newTrackTime = (fromTrack.trackTime / fromTrack.animationEnd) * toTrack.animationEnd`，并将其**显式钳制在 `[0.0f, 1.0f]` 区间**后写入 `toTrack.trackTime`；随后同步 `bakeMuzzleController.OnSyncAnimationState` 并调用 `_ForceUpdateAnimation`。
- **倍速与停止**：`UpdateTimeScale`（`0x6487D0`）无 `0` 倍速特殊分支，直接计算 `speed * data.speed` 写入 `skeleton.timeScale` 与 `bakeMuzzleController.OnUpdateTimeScale`；`Stop`（`0x647310`）调用 `skeleton.state.ClearTracks()` 清空**全部轨道**（不仅限于 Track 0），并将 `skeleton.AnimationName` 与 `m_currentAniState.animKey` 重置为空串，同时通知 `bakeMuzzleController.OnAnimatorStop()`。

---

## 4. 皮肤防漂移机制（`BakeMuzzleController`）与战斗逻辑关键帧桥接

### 4.1 `SpineAnimator._OnEvent` 全量事件映射

当主线程排空 `EventQueue` 并分发至 `SpineAnimator._OnEvent(TrackEntry, Event)`（`0x649350`）时，首先检查前置守卫 **`if (!this.gameObject.activeInHierarchy) return;`**（未激活层级直接丢弃事件）。`_OnEvent` 完整处理以下 6 类关键帧事件名（常量集中于 `Torappu.Battle.AnimationConsts`）：

| Spine 事件名（`e.Data.Name`） | 附加门控条件 | 分发目标与参数 | 对应 `Entity.Event` |
|---|---|---|---|
| `"OnAttack"` | `!bakeMuzzleController.isValid` **且** `(m_useSkinSpineIfBakeMuzzleInvalid \|\| !(skinHooker?.battleLogicConfig?.enabled ?? false))` | `host.eventPool.Emit(19, null)` | `ON_ATTACK_EVENT (19)` |
| `"OnAttackFinished"` | 无 | `host.eventPool.Emit(20, null)` | `ON_ATTACK_FINISHED_EVENT (20)` |
| `"OnPlayEffect"` | `m_spineEffectEmitter != null`（`+0xE8`） | `m_spineEffectEmitter.PlayEffect(e.Int)` | —（粒子特效） |
| `"OnActivateEffect"` | 无 | `host.eventPool.Emit(37, null)` | `ON_ACTIVATE_EFFECT_EVENT (37)` |
| `"OnDeactivateEffect"` | 无 | `host.eventPool.Emit(38, null)` | `ON_DEACTIVATE_EFFECT_EVENT (38)` |
| `"OnPlayAudio"` / `"OnPlayAudio_1"` / `"_2"` / `"_3"` | `!string.IsNullOrEmpty(e.String) && host != null` | 拼接 `"{host.id}.{e.String}"` 调用 `BattleController.PlayAudioAtPos("ON_SPINE_EVENT_TRIGGER", ...)` | —（战斗音效） |

### 4.2 `BakeMuzzleController` 皮肤防漂移与双模式推进

干员更换时装后，时装骨骼的绘制动作节奏、发射挂点与 `OnAttack` 帧位可能与原皮存在视觉差异。为确保时装不会改变干员的攻击前摇、弹道发射点及实战轴，`SpineAnimator` 通过 `BakeMuzzleController`（`+0x90`）将原皮逻辑轨道烘焙为 `BakedSpineData` / `BakedEventTimeline` 并与骨骼事件解耦：

1. **皮肤 `"OnAttack"` 屏蔽门控**：由上表可见，当皮肤启用了 `skinHooker.battleLogicConfig.enabled == true`（且未开启回退标志 `m_useSkinSpineIfBakeMuzzleInvalid`），或者 `bakeMuzzleController.isValid == true` 时，`SpineAnimator._OnEvent` 会**主动抑制时装骨骼自身触发的 `"OnAttack"`**，避免与烘焙事件轨道冲突或因时装骨骼改动导致前摇帧漂移。
2. **确定性与非确定性双推进路径**：
   - **确定性战斗模式**（`BattleController.isDeterministic == true`）：在阶段 6.3 的 `SpineAnimator.OnTick(deltaFP)` 中直接调用 `bakeMuzzleController.OnTick(deltaFP)` 按 30 Hz 固定步长推进；
   - **非确定性模式**（`BattleController.isDeterministic == false`）：转而在渲染帧 `SpineAnimator.Update` 中以 `Time.deltaTime` 推进 `bakeMuzzleController.OnUpdate`。
3. **烘焙事件触发判定（`_CheckBakedEvent`, `0x6883B0`）**：顺序遍历 `m_bakedEventTimeline.events`（`+0x60`），跳过已触发槽位（`m_hasTriggeredEvent[i] == true`，`+0x70`），以**单精度浮点 `float` 严格大于条件**判定是否越过关键帧：
   $$\text{m\_currentAnimTime}\ (+0\text{x}38) > \text{m\_bakedEventTimeline.eventTime}[i]$$
   当事件名等于 `"OnAttack"` 时，直接调用 `m_host.host.eventPool.Emit(19, null)` 发射 `ON_ATTACK_EVENT (19)` 并将 `m_hasTriggeredEvent[i]` 置 `true` 确保单次触发。

### 4.3 能力协程等待与下一逻辑帧出伤闭环

无论是标准骨骼路径（`_OnEvent`）还是烘焙轨道路径（`_CheckBakedEvent`），发射的 `ON_ATTACK_EVENT (19)` 均由 `EasyToStartAbility` 的前摇等待协程消费（技能侧调用见 [技能执行桥接](../unit/skill/execution-and-enemy.md)）：

1. **订阅与超时兜底（`<WaitForNextEvent>d__19.MoveNext`, `0xFCE6B0`）**：
   - 状态 `0`：若 `owner == null`，挂起一帧默认等待后退出；否则调用 `_EnsureWaitCallbacks()` 重置 `m_receivedEvent = false`（`+0x148`），通过 `owner.eventPool.Once(ev, m_onReceiveEventCb)` 注册一次性回调。
   - 根据 `ability._interuptIfTargetDead`（`+0x139`），挂起 `AsyncUtil.WaitWhileForFixedSeconds(checkFunc, maxWaitingTime)`，同时具备“事件到达提前退出”、“目标死亡提前中断”与“`maxWaitingTime` 定点数超时兜底”三重退出条件。
   - 状态 `2` / `3`（任意原因结束等待后）：统一执行 `owner.eventPool.Remove(ev, m_onReceiveEventCb)` 清理监听器并重置 `m_receivedEvent = false`。
2. **跨阶段出伤闭环**：
   - 第 `N` 帧阶段 6.4（`FlushPose` 排空队列）触发 `_OnReceiveEvent`（`0xFCC210`）将 `m_receivedEvent` 置为 `true`；
   - 由于 `CoroutineSimulator.SimulateTick` 位于每帧**阶段 6.1**，该等待协程会在**第 `N + 1` 帧的阶段 6.1** 恢复退出，紧接着执行 `AbilityStandard.ExecuteSpell`（`0x605C40`）完成伤害结算、治疗或生成弹道。
3. **`ON_ATTACK_FINISHED_EVENT (20)` 下游消费**：`AbilityStandard._EnsureOwnerEventCallbacks` 订阅事件 `20` 置位 `isAttackFinished`；三段式引导动画行为 `ThreePartChannelingAnimation._OnReceiveAttackFinishEvent` 据此衔接循环与收招动作；`BasicSkill` 在开启 `_earlySkillFinishAtAttackFinished` 时通过事件 `20` 提前结束技能。

---

## 5. `.skel` 二进制格式、`useLazyLoad` 懒解码与全量客户端资产实测

### 5.1 Spine 3.8 `.skel` 二进制布局与编码规范

`Spine.SkeletonBinary.ReadSkeletonData(Stream file)`（`0x6444290`）采用标准 Spine 3.8 二进制编码：

- **基础读入规范（`SkeletonInput`）**：`ReadFloat` 与 `ReadInt()` 均为 **4 字节大端序（Big-Endian）**；`ReadInt(bool optimizePositive)` 为 7-bit LEB128 Varint（`optimizePositive == false` 时附加 ZigZag 解码 `(n >> 1) ^ -(n & 1)`）；`ReadString()` 先读字节数 `len`（`0` 为 `null`，`1` 为 `""`，`> 1` 读 `len - 1` 字节 UTF-8）；`ReadStringRef()` 为 Spine 3.8 引入的 **1-based 字符串表索引**（`0` 为 `null`，`> 0` 映射 `strings[idx - 1]`）。
- **文件段落严格顺序**：
  1. **文件头**：`hash`（`ReadString`）→ `version`（`ReadString`，**显式拒绝 `"3.8.75"`**，命中则抛出不支持异常）→ `x, y, width, height`（4 个大端 `float`）→ `nonessential`（`bool`，为真时续读 `fps`、`imagesPath`、`audioPath`）。
  2. **String 表**：`stringCount = ReadInt(true)` 后连续读入全局复用字符串表。
  3. **骨架拓扑段**：依次读入 `Bones`、`Slots`、`IKConstraints`、`TransformConstraints`、`PathConstraints`、`DefaultSkin`、额外 `Skins` 并回填 `linkedMeshes`。
  4. **`EventData` 全局事件表**（`SkeletonData.events +0x38`）：每条记录含 `name`（`ReadStringRef`）、`Int`（ZigZag）、`Float`、`String`（内联）、`AudioPath`（非空时续读 `Volume` 与 `Balance`）。
  5. **Animations 段**（`SkeletonData.animations +0x40`）：单条动画由 `ReadAnimation`（`0x64415F0`）按固定 **8 类区块顺序**解析（覆盖 15 种 `TimelineType`）：
     `Slot`（`Attachment 4 / Color 5 / TwoColor 14`）→ `Bone`（`Rotate 0 / Translate 1 / Scale 2 / Shear 3`）→ `IK (9)` → `Transform (10)` → `Path (11/12/13)` → `Deform (6)` → `DrawOrder (8)` → **`EventTimeline`（`TimelineType.Event = 7`，`PropertyId = 0x07000000`）**。
  6. **`EventTimeline` 关键帧记录**：`eventCount = ReadInt(true)`，若 `> 0` 逐条读取 `time`（大端 `float`）、`eventIndex`（索引 `SkeletonData.events`）、`intValue`（ZigZag）、`floatValue`、`hasString`（为真读内联字符串，否则继承 `EventData.String`），若 `EventData.AudioPath != null` 再读 `volume` 与 `balance`。

### 5.2 定制 `useLazyLoad` 切片与 `TORA_ReadAnimation` 懒解码

客户端在 `SkeletonBinary` 上新增了静态开关 `useLazyLoad`（`+0x8`，受 `RemoteConfig.enableBattleAnimationLazyLoad` 控制）以降低战局初始化时的托管内存峰值。由于标准 Spine 3.8 `.skel` 动画段**没有字节长度前缀**，客户端采用了“临时解析探测边界 + 内存字节切片”方案：

1. **加载期探测与切片（`ReadSkeletonData`, `useLazyLoad == true`）**：
   - 记录 `startPos = stream.Position` 并读出 `animName`；
   - 临时调用 `ReadAnimation(animName, input, skeletonData)`，推进流游标以取得精确的 `endPos = stream.Position` 与动画总时长 `tmp.duration`；
   - 分配长度为 `endPos - startPos` 的 `byte[] buffer`，将 `stream.Position` 倒回 `startPos` 读入原始字节切片（包含开头 `animName`），再恢复游标至 `endPos`；
   - 通过定制构造函数 `new Animation(animName, buffer, this, skeletonData, input.strings)`（`0x642D580`）保存 `_buffer (+0x40)`、`_binary (+0x30)`、`_data (+0x38)`、`_strings (+0x48)` 与 `duration (+0x28)`，立即丢弃临时解析出的 `Timeline[]` / `float[]` / `Event[]` 数组交由 GC 回收。
2. **使用期按需解码（`TORA_ReadAnimation`, `0x642CF30`）**：
   - 当首次调用 `Animation.get_Timelines()`（含批处理前的 `EnsureAnimationTimelinesLoaded`）或 `AnimationState.Apply` / `ApplyMixingFrom` / `ApplyEventTimelinesOnly` 时，若 `_binary != null`：
   - 用 `MemoryStream(_buffer)` 构造 `SkeletonInput` 并挂载 `_strings`，调用 `SkeletonBinary.ReadAnimation`（`0x6443020`）解码全部时间轴写入 `this.timelines (+0x18)`，遍历 `Timeline.PropertyId` 重建 `this.timelineIds (+0x20)`，同步 `duration`，最后将 `_binary`、`_data`、`_buffer`、`_strings` 全部置为 `null` 释放切片内存。
   - **无锁特性**：`TORA_ReadAnimation` 内部不含互斥锁，依赖第 2.3 节主线程前置 `EnsureAnimationTimelinesLoaded()` 保障多线程只读安全。

### 5.3 客户端全量战斗 AB 资产实测统计

对 PC 国服 `2.8.01` 客户端 `StreamingAssets/AB/Windows/` 下全量干员与敌人资产包进行只读解包统计（干员默认皮肤包 `chararts` 482 个共 `942` 份战斗 `.skel` 与 `475` 个 `SpineAnimator`；敌人逻辑包 `enm_pfb` 39 个共 `2,177` 个 `SpineAnimator`、美术包 `enm_art` 32 个共 `1,824` 份 `.skel` 与 `1,830` 个 `SkeletonDataAsset`）：

| 统计维度 | 干员战斗资产 | 敌人战斗资产 | 特征说明 |
|---|---|---|---|
| **Spine 二进制版本** | `3.8.99`：`936/942`（99.4%）<br>`3.8.84`：`6/942` | `3.8.99`：`1,808/1,824`（99.1%）<br>`3.8.84`：`16/1,824` | 100% 属于 Spine 3.8 系列，导出头 `fps` 开启 `nonessential` 时 100% 为 `30.0` |
| **`SkeletonDataAsset.scale`** | `0.01`（`942/942`，100%） | `0.01`（`1,830/1,830`，100%） | 像素坐标到 Unity 世界单位统一按 `1/100` 缩放 |
| **`defaultMix` 默认混播** | `0.0`：`931/942`（98.8%）<br>`0.1`：9；`0.2`：2 | `0.0`：`1,716/1,830`（93.8%）<br>`0.1`：59；`0.2`：55 | 绝大多数战斗单位默认硬切无混播；陈、维什戴尔为 `0.1` |
| **显式混播对与 `_mixSettings`** | 显式混播对：`58` 份<br>`_mixSettings`：`198` 个预制体 | 显式混播对：`85` 份<br>`_mixSettings`：`94` 个预制体 | 典型混播对：能天使 `Idle↔Attack=0.2s`、缄默德克萨斯 `Attack→Idle=0.1s`、陈 `Skill_3→Skill_End_3=0.0s`、爱国者 `Attack_1→Move_1=0.3s` |

此外，对 **271 份战斗 `.skel`**（前 50 名干员 `chararts` 与 3 个敌人 `enm_art` 包）进行全量时间轴解析验证：

- **30 fps 网格 100% 整数对齐**：全部 **`2,647` 条动画的 `duration`** 与 **`1,305` 个 `EventTimeline` 关键帧的 `time`** 均严格落在 `1/30 s` 整数帧网格上，检出 **0 例** 非整数帧时间戳。
- **事件名分布（按出现骨架数）**：`OnAttack`（247）、`OnStart`（103）、`OnPlayAudio`（18）、`OnAttackFinished`（4）、`skill_storage_w`（2）、`OnActivateEffect`（2）、`OnDeactivateEffect`（2）、`OnPlayEffect`（2）、`beat`（1）。
- **双面干员正背面关键帧差异**：干员通常包含 `Front` 与 `Back` 两份独立 `.skel`，绝大多数单位正背面关键帧一致，但部分干员存在差异（如凛御银灰 `Attack_A` `OnAttack` 正面 `15f` / 背面 `17f`，`Attack_B` 正面 `17f` / 背面 `16f`；维什戴尔 `Skill_3_Loop` `skill_storage_w` 正面 `144f` / 背面 `142f`）。

### 5.4 典型单位 `.skel` 关键帧与 30Hz `float32` 步进算例

下表汇总 12 个典型战斗单位（均取 `Front` 或单面骨架）的实测动画总时长与 `OnAttack` 关键帧位置（单位 `f` 表示 `1/30 s` 逻辑帧号）：

| 单位（ID） | 代表动画名 | 时长（秒 / 30Hz 帧） | `OnAttack` 关键帧位置（`s` / 帧号） |
|---|---|---:|---|
| 银灰（`char_172_svrash`） | `Attack` / `Combat`（S3） | `1.333333s` (`40f`) / `1.333333s` (`40f`) | `0.500000s` (`15f`) / `0.733333s` (`22f`) |
| 阿米娅（`char_002_amiya`） | `Attack` / `Skill` / `Skill_2` | `1.766667s` (`53f`) / `1.000s` (`30f`) / `0.400s` (`12f`) | `0.633333s` (`19f`) / `0.000s` (`0f`) / `0.000s` (`0f`) |
| 陈（`char_010_chen`） | `Attack` / `Skill_3`（绝影） | `1.500000s` (`45f`) / `2.933333s` (`88f`) | `13f, 30f` / `18, 24, 30, 36, 42, 48, 54, 60, 66, 85, 88f` |
| 能天使（`char_103_angel`） | `Attack` | `1.000000s` (`30f`) | `0.300000s` (`9f`) |
| 新约能天使（`char_1041_angel2`） | `Attack_Loop` / `Skill_3_Loop` | `1.333333s` (`40f`) / `1.333333s` (`40f`) | `8f` / `5f, 6f, 7f, 8f, 9f`（连续 5 帧） |
| 凛御银灰（`char_1045_svash2`） | `Attack_A` / `Attack_B` / `Skill_3_Combat` | `1.200000s` (`36f`) / `1.200s` (`36f`) / `1.200s` (`36f`) | `15f` / `17f` / `15f`（另 `7f` 含双特效事件） |
| 缄默德克萨斯（`char_1028_texas2`） | `Attack` / `Skill_2_Loop` / `Start_3` | `0.933333s` (`28f`) / `0.933s` (`28f`) / `1.000s` (`30f`) | `11f` / `8f, 11f` / `4f` |
| 桃金娘（`char_151_myrtle`） | `Attack` / `Skill_Loop` | `1.333333s` (`40f`) / `3.333333s` (`100f`) | `0.500000s` (`15f`) / 无 `OnAttack` |
| 凯尔希（`char_003_kalts`） | `Attack` | `1.000000s` (`30f`) | `0.433333s` (`13f`) |
| Mon3tr（`token_10002_kalts_mon3tr`） | `Attack` / `Skill` / `Skill_2` | `0.933333s` (`28f`) / `1.000s` (`30f`) / `1.267s` (`38f`) | `7f` / `11f` / `20f` |
| 爱国者（`enemy_1506_patrt`） | `Attack_1` / `Attack_2` / `Skill` | `1.500000s` (`45f`) / `1.367s` (`41f`) / `3.433s` (`103f`) | `19, 22, 25, 28f` / `16f` / `51f`（另 `15f` 音效） |
| 岁躯 2（`enemy_2119_dyshhj_2`） | `Skill_Begin_A` / `Skill_Loop_A` / `Die_2_A` | `1.000000s` (`30f`) / `3.000s` (`90f`) / `3.000s` (`90f`) | `4f` / `22f, 34f, 58f` / `50f` |

结合 `SpineAnimator.ApplySpinePose` 将定点数 `dt = BattleController.deltaPlayTimeFP`（实机值 **`0x08888800`**，即 Unity 工程配置的 `Time.fixedDeltaTime = 0.0333333015f`）转为单精度浮点逐帧累加至 `trackTime` 的机制，以下两个实机核验算例展示了离散步进下的真实数值行为：

#### 算例 1：`dt = 0.0333333015f < 1/30` 导致 `scale = 1.0` 全程精确 `k/30` 关键帧统一 `+1 tick`

由于工程 `Time.fixedDeltaTime` 实际为 `0.0333333015f`（每帧比数学真值 `1/30` 严格小 `3.18 × 10⁻⁸` 秒，而非理论 `0.0333333351f`），在 `scale = 1.0` 下，**并非仅 `>= 45f` 才延迟，而是每一个精确对齐 `k/30` 秒的 `.skel` 关键帧在第 `k` 次 `OnTick` 时累加和均严格不足，统一延后至第 `k + 1` 次 `OnTick`（`frame = f_play + k`，因起播当帧阶段 6.3–6.4 即执行第 1 次 tick）才触发**：

- **陈 `Skill_3` 绝影（`duration = 2.933333s = 88f`，`f_play = 385, skel_ts = 1.0`）实测**：全 11 个 `OnAttack` 关键帧（`18, 24, 30, 36, 42, 48, 54, 60, 66, 85, 88f`）均严格在第 `k + 1` tick 触发——例如 `18f (0.600000s)` 实测 `0.599999 -> 0.633333` 落于 tick 19（`f=403`）、`30f (1.000000s)` 实测 `0.999999 -> 1.033332` 落于 tick 31（`f=415`）、`85f` 落于 tick 86（`f=470`）、`88f` 落于 tick 89（`f=473`）。

#### 算例 2：高攻速多段 `OnAttack` 同帧合并（新约能天使 S3）与超长步长跨周期跳过

1. **新约能天使 `Skill_3_Loop`（`duration = 40f`，`OnAttack` 排布在 `5f, 6f, 7f, 8f, 9f`）实测**：
   - 在 `ASPD = 100 / 200 / 400 / 480 / 600`（对应 `skel.timeScale = 1.0256 / 2.0513 / 4.1026 / 4.9231 / 6.1538`）下，单帧合并 `OnAttack` 分别达到 **`1/f`**、**`2+2+1`**、**`4+1`**、**`ASPD=480` 单帧全收 `5` 个 `[5,6,7,8,9f]`** 与 **`ASPD=600` `2+3`**；
   - **全部 5 档攻速下均保持精确 `5/5` 出伤（0 丢伤）**：实测其 S3 `MultiRangedAttack` 配置 `_additionalTimes = 4`、`m_triggerDelta = 0.1f` 且 **`_waitAttackEventForAllAttacks = false`**——仅第 0 枪（`spellCnt = 0`）监听首个 `ON_ATTACK_EVENT (19)`（次帧阶段 6.1 发射），其余 4 个 `OnAttack` 无活跃监听者，第 `1..4` 枪由 `AsyncUtil.WaitForFixedSeconds(0.1 * m_animScale)`（`max(1, RoundToInt(t/dt))`）定时驱动，因此 `ASPD = 100` 下 5 枪间距 `+3f`，而 `ASPD >= 200` 均钳位为连续 `+1f` 逐帧出伤。
2. **超长步长跨多周期跳过实测（验证 `QueueEvents` 条件 `fmodf(trackLast, D) > fmodf(trackTime, D)`）**：
   - 对强置循环的能天使 `Attack`（`D = 1.0s`，`OnAttack @ 9f`）注入 `ts = 61.0`（单步 `2.033331s > 2D`），10 帧跨越 20 个周期但 `mod` 单调递增，实测 **`Complete = 0`（20/20 全跳过）**、**`OnAttack = 1`（跳过 19/20 周期）**；对新约能天使 `Skill_3_Loop`（`D = 1.3333s`）注入 `ts = 45.0`（单步 `1.125D`），8 帧跨越 8 周期实测 **`Complete = 0`（8/8 全跳过）**、**`OnAttack = 5`（35/40 跳过）**，与 `QueueEvents` 公式 100% 逐帧吻合。

---

## 6. 核心数据布局、枚举与参考源码索引

### 6.1 核心类型字段偏移

| 类型 | 偏移 | 字段名（类型） | 用途说明 |
|---|---:|---|---|
| `Torappu.Battle.SpineAnimator` | `0x50` / `0x60` | `_animations` / `_mixSettings` | 逻辑键映射表与自定义过渡/黑名单路由表 |
| `Torappu.Battle.SpineAnimator` | `0x90` / `0x98` | `bakeMuzzleController` / `m_useSkinSpineIfBakeMuzzleInvalid` | 皮肤烘焙事件控制器及失效回退开关 |
| `Torappu.Battle.SpineAnimator` | `0xA0` / `0xB0` | `m_skipTickTime (FP)` / `m_skinHooker` | 额外帧跳过累加步长与皮肤钩子（含 `battleLogicConfig`） |
| `Torappu.Battle.SpineAnimator` | `0xC8` / `0xD8` / `0xE8` | `m_boneFollowers` / `m_currentAniState` / `m_spineEffectEmitter` | 手动跟随挂点、当前动作键/倍速缓存与特效发射器 |
| `SpineAnimatorBatchUpdater` | `0x00` / `0x04` | `PARALLEL_THRESHOLD (int)` / `s_enabled (bool)` | `Parallel.For` 并行阈值与批处理总开关（静态字段） |
| `SpineAnimatorBatchUpdater` | `0x08` / `0x10` | `s_registeredMeshes` / `s_meshBuildList` | 注册网格集合与渲染帧待构建列表（静态字段） |
| `SpineAnimatorBatchUpdater` | `0x18` / `0x20` | `s_pendingPose` / `s_pendingPoseDelta` | 阶段 6.3 收集的待姿态结算队列及对应步长（静态字段） |
| `BakeMuzzleController` | `0x10` / `0x18` / `0x20` | `m_host` / `m_spineBakedData` / `m_inheritedBattleLogic` | 宿主动画器、烘焙数据包与继承皮肤逻辑配置 |
| `BakeMuzzleController` | `0x38` / `0x60` / `0x70` | `m_currentAnimTime (float)` / `m_bakedEventTimeline` / `m_hasTriggeredEvent` | 当前单精度时间游标、烘焙事件轨道与已触发标记数组 |
| `BakeMuzzleController` | `0xD8` / `0xE0` | `<isValid>k__BackingField` / `m_animationName` | 烘焙数据有效性与当前同步动画名 |
| `Spine.AnimationState` | `0x10` / `0x18` / `0x20` | `data` / `tracks` / `events` | 混播时长表、轨道数组与单次 `Apply` 事件暂存缓冲 |
| `Spine.AnimationState` | `0x58` / `0x68` / `0x6C` | `queue` / `animationsChanged` / `timeScale` | 延迟事件队列、拓扑变更标记与全局倍速 |
| `Spine.TrackEntry` | `0x10` / `0x18` / `0x20` | `animation` / `next` / `mixingFrom` | 绑定动画、队列后继与淡出混播前序链表 |
| `Spine.TrackEntry` | `0x68..0x70` | `eventThreshold` / `attachmentThreshold` / `drawOrderThreshold` | 旧轨混播淡出期的事件、附件与绘制顺序截断阈值 |
| `Spine.TrackEntry` | `0x74..0x80` | `animationStart` / `End` / `Last` / `nextAnimationLast` | 动画区间与事件时间轴游标（初始 `-1.0f`） |
| `Spine.TrackEntry` | `0x84..0x94` | `delay` / `trackTime` / `trackLast` / `nextTrackLast` / `trackEnd` | 排队延迟、轨道累计时间、游标与结束时间 |
| `Spine.TrackEntry` | `0x98` / `0xA0` / `0xA4` | `timeScale` / `mixTime` / `mixDuration` | 单条目倍速、已混播时长与混播总时长 |
| `Spine.EventQueue` | `0x10` / `0x18` / `0x28` | `eventQueueEntries` / `drainDisabled` / `trackEntryPool` | 待排空队列、批处理/重入共用禁排空标志与对象池 |
| `Spine.Animation` | `0x18` / `0x20` / `0x28` | `timelines` / `timelineIds` / `duration` | 已解码时间轴列表、属性 ID 集合与动画时长 |
| `Spine.Animation` | `0x30` / `0x38` / `0x40` / `0x48` | `_binary` / `_data` / `_buffer` / `_strings` | 懒加载解码器引用、原始字节切片与共享字符串表 |

### 6.2 关键枚举定义

| 枚举类型 | 枚举项与数值 | 说明 |
|---|---|---|
| `Spine.Unity.UpdateMode` | `Nothing = 0`, `OnlyAnimationStatus = 1`, `EverythingExceptMesh = 2`, `FullUpdate = 3`, `OnlyEventTimelines = 4` | `Torappu_OnBecameInvisible` 硬编码切入 `EverythingExceptMesh (2)`；原生 `OnBecameInvisible` 仅在 `updateWhenInvisible=4` 时切入 `OnlyEventTimelines (4)` |
| `Spine.EventQueue.EventType` | `Start = 0`, `Interrupt = 1`, `End = 2`, `Dispose = 3`, `Complete = 4`, `Event = 5` | `End (2)` 排空完毕后贯穿执行 `Dispose (3)` 并回收 `TrackEntry` |
| `Entity.Event`（Spine 桥接子集） | `ON_ATTACK_EVENT = 19`, `ON_ATTACK_FINISHED_EVENT = 20`, `ON_ACTIVATE_EFFECT_EVENT = 37`, `ON_DEACTIVATE_EFFECT_EVENT = 38` | 对应 `AnimationConsts` 中的 `"OnAttack"`、`"OnAttackFinished"`、`"OnActivateEffect"`、`"OnDeactivateEffect"` |

### 6.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| §1 | `SpineAnimator::InitSkeletonAnimation` (`0x644570`)<br>`SpineAnimator::EnableSkeletonManualUpdate` (`0x642F00`)<br>`SpineAnimator::_SetSkeletonManualUpdate` (`0x649CC0`)<br>`SpineMixExtraLayer::_SetAnimWithAlpha` (`0x6324A0`) | 启用手动更新屏蔽 Unity 自动步进，独立多轨叠层混合 |
| §2 | `BattleController::FixedUpdate` (`0x65A9D0`)<br>`BattleController::ManualFrameTick` (`0x65F710`)<br>`BattleController::OnTick` (`0x662D60`)<br>`BattleController::LateUpdate` (`0x65CEE0`)<br>`ObjectManager::OnLateFixedUpdate` (`0x95B7E0`)<br>`Unit::OnLateTick` (`0xB46280`) | 逻辑帧总入口、阶段 6.3 驱动、阶段 6.4 尾调用 `FlushPose` 与渲染帧 `FlushMesh` / `DrawAll` |
| §2 | `SpineAnimator::OnTick` (`0x645810`)<br>`SpineAnimator::_TryGetSpineTickDelta` (`0x64A1B0`)<br>`SpineAnimator::ApplySpinePose` (`0x6427C0`)<br>`SpineAnimator::DrainSpineEventQueue` (`0x642DF0`)<br>`SpineAnimator::EnsureAnimationTimelinesLoaded` (`0x643020`)<br>`SpineAnimator::Update` (`0x648950`) | 额外帧跳过累加 `m_skipTickTime`、批处理入队、主线程预加载时间轴与顺序排空、视野可见性裁剪 |
| §2 | `SpineAnimatorBatchUpdater::TryDeferPose` (`0x63FEC0`)<br>`SpineAnimatorBatchUpdater::FlushPose` (`0x63FB30`)<br>`SpineAnimatorBatchUpdater::_ApplyPendingPose` (`0x6401B0`)<br>`SpineAnimatorBatchUpdater::FlushMesh` (`0x63F4D0`) | 禁排空 + 预加载 → `Parallel.For` 并行算姿态/构建网格 → 主线程顺序排空与上传 GPU |
| §2 | `SkeletonAnimation::Update(float)` (`0x646A890`)<br>`SkeletonRenderer::BeginMeshUpdate` (`0x6472190`)<br>`SkeletonRenderer::BuildMeshBuffers` (`0x6472510`)<br>`SkeletonRenderer::UploadMesh` (`0x6474120`) | 托管层单步驱动入口与三段式批处理网格构建/上传 |
| §3 | `Spine.AnimationState::Update` (`0x642BAC0`)<br>`Spine.AnimationState::UpdateMixingFrom` (`0x642B980`)<br>`Spine.AnimationState::Apply` (`0x6429230`)<br>`Spine.AnimationState::ApplyEventTimelinesOnly` (`0x6427E20`)<br>`Spine.TrackEntry::get_AnimationTime` (`0x6436DE0`) | `trackTime` 推进、`delta == 0` 游标提交与视野外仅事件求值分支 |
| §3 | `Spine.AnimationState::ApplyMixingFrom` (`0x64284F0`)<br>`Spine.AnimationState::ApplyMixingFromEventTimelinesOnly` (`0x64281F0`)<br>`Spine.AnimationState::QueueEvents` (`0x642AAD0`) | `eventThreshold` 截断、两版混播短路差异、三段入队序与跨多周期丢失边界 |
| §3 | `Spine.AnimationState::SetAnimation` (`0x642AE40`)<br>`Spine.AnimationState::SetCurrent` (`0x642B0C0`)<br>`Spine.AnimationState::NewTrackEntry` (`0x642A8A0`)<br>`Spine.AnimationState::DisposeNext` (`0x642A690`)<br>`Spine.AnimationState::SetEventQueueDrainDisabled` (`0x642B7E0`)<br>`Spine.AnimationState::DrainEventQueue` (`0x642A7B0`) | 同帧二次 `SetAnimation` 摘除 `entry1` 回退查 `mixDuration` 与批处理排空控制 |
| §3 | `Spine.EventTimeline::Apply` (`0x6432090`)<br>`Spine.EventQueue::Drain` (`0x64317D0`) | 左开右闭触发区间、回绕拆分、首帧 `0.0f` 必发与 `drainDisabled` 双重锁 |
| §3 | `SpineAnimator::PlayAnimation` (`0x645F30`)<br>`SpineAnimator::TryApplyCustomMixAnimSettings` (`0x647830`)<br>`SpineAnimator::SyncAnimationState` (`0x647440`)<br>`SpineAnimator::UpdateTimeScale` (`0x6487D0`)<br>`SpineAnimator::Stop` (`0x647310`) | 同名去重、`forceFromStart && !loop` 重播、过渡动画路由、换面 `AnimationLast` 复制与 `[0,1]` 钳制 |
| §4 | `SpineAnimator::_OnEvent` (`0x649350`)<br>`BakeMuzzleController::OnTick` (`0x6876F0`)<br>`BakeMuzzleController::_CheckBakedEvent` (`0x6883B0`) | 6 类关键帧事件映射、皮肤 `"OnAttack"` 屏蔽门控与单精度 `>` 烘焙事件派发 |
| §4 | `EasyToStartAbility::WaitForNextEvent` (`0xFCBBC0`)<br>`EasyToStartAbility::<WaitForNextEvent>d__19::MoveNext` (`0xFCE6B0`)<br>`EasyToStartAbility::_OnReceiveEvent` (`0xFCC210`)<br>`AbilityStandard::ExecuteSpell` (`0x605C40`) | `ON_ATTACK_EVENT (19)` 一次性订阅、`maxWaitingTime` 超时兜底与下一帧阶段 6.1 出伤闭环 |
| §5 | `Spine.SkeletonBinary::ReadSkeletonData(Stream)` (`0x6444290`)<br>`Spine.SkeletonBinary::ReadAnimation` (`0x64415F0` / `0x6443020`)<br>`Spine.Animation::.ctor(byte[])` (`0x642D580`)<br>`Spine.Animation::TORA_ReadAnimation` (`0x642CF30`)<br>`Spine.Animation::get_Timelines` (`0x642D670`) | Spine 3.8 `.skel` 格式解析、`"3.8.75"` 拒绝校验、探测切片懒加载与无锁按需解码 |
