# 敌人机制

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[实体体系与单位状态机](./entity-and-states.md) · [召唤物、装置与友方机制](./token-and-trap.md) · [天赋体系与模组装配](./talents-and-equips.md) · [Ability 桥接与敌方技能](./skill/execution-and-enemy.md) · [阻挡机制与重平衡](../map/blocking.md) · [推拉位移、失衡物理与落穴](../map/shift-physics.md) · [波次调度、敌人组与胜负](../stage/waves-and-enemies.md) · [术语表](../GLOSSARY.md)

《明日方舟》中的敌方单位以 `Torappu.Battle.Enemy` 为统一底座，共享 `Unit` 的状态机、多形态（`UnitMode`）与能力管线，并按配置分级划分为普通、精英与领袖（Boss）三档。绝大多数领袖与常规敌人使用同一个 `Enemy` 基类，通过预制体内的形态拓扑、假死重生天赋、技能树与数值配置组合出差异化机制；仅在需要多格占位与大血条、阵营对抗、物理弹射等特殊交互时，才派生专用子类或借助大血条装置代理。

![敌人分级、多阶段重生与巨型领袖核心机制架构](../diagrams/unit-enemy-overview.svg)

---

## 1. 敌人分级与引擎判定规则

### 1.1 敌人三级分类（普通 / 精英 / 领袖）

游戏内「普通 / 精英 / 领袖」对应敌人数据中的三级枚举 `Torappu.EnemyLevelType`（`NORMAL = 0`、`ELITE = 1`、`BOSS = 2`），领袖属于敌人分级的一档，而非与敌人并列的独立实体大类。每个敌人 ID 在 `enemy_database.json` 中定义基础属性与跨等级覆写（同一敌人 ID 跨等级不改变 `LevelType`），并在运行时绑定至 `enm_pfb_*.ab` 中的战斗预制体（部分变体通过 `PrefabKey` 复用同一预制体）。

| 敌人分级（`EnemyLevelType`） | 定位与战斗特征 | 典型配置构成 |
| --- | --- | --- |
| 普通 `NORMAL (0)` | 常规波次兵种，以地面近战与基础远程为主 | 常规属性面板，少量带基础被动或简单技能 |
| 精英 `ELITE (1)` | 高威胁中坚单位，常作为精英优先索敌与特定技能的筛选项 | 普遍挂载特化天赋、光环、阻挡条件或主动技能 |
| 领袖 `BOSS (2)` | 关卡核心首领，远程与近远程兼具比例显著高于普通敌人，普遍配备多形态与高权重机制 | 绝大多数同时配置 `TalentBlackboard`、多套 `EnemySkill` 与独立 `SpData`，少量为初始飞行单位（如“物欲拮抗者” `enemy_1532_minima`、女妖河谷的拂哀菈 `enemy_1579_nstmom`、“岁”与“岁躯” `enemy_2119_dyshhj` / `_2`） |

在物理重量方面，敌人属性统一采用 **`Attributes.MassLevel`**（经 `Enemy.get_massLevel` 读取，参与推拉位移力度计算与重量目标校验），而名称相近的 `overWeight` 仅存在于集成战略碎片背包（`FragmentBag`）的负重阈值判定中，与敌人系统无关。`MassLevel` 支持负值（如部分物理弹力球 `BounceEnemy` 为 `-2`）；多数领袖重量处于高档（常见 `5`–`10`，极端样本如界园领袖“妄躯” `enemy_2127_dysuih` 与“身形” `enemy_2128_dysuib` 可达 `13`）。

### 1.2 引擎层硬编码规则与配置驱动边界

战斗中关于领袖（Boss）的诸多表现，一部分由引擎代码直接检查 `EnemyLevelType` / `isBoss` 决定，另一部分则完全取决于配置表数值、Buff 或预制体参数。`Enemy.get_isBoss()` 本身没有任何额外运行时特判，仅返回 `data.levelType == EnemyLevelType.BOSS`。

| 判定环节 | 驱动方式 | 引擎实现与具体边界 |
| --- | --- | --- |
| 领袖入场演出与定位格 | **引擎硬编码**（`isBoss` / `isGiantBoss`） | `BattleController.OnBossEnter` 固定派发 `BattleEvent.ON_BOSS_ENTER (9)`、触发 `"ON_BOSS_ENTER"` 入场警示与演出，并在 `isGiantBoss && !disableRenderLocateRange` 时绘制巨型领袖占位格；退场时 `BattleController.OnEnemyFinished` 在 `isGiantBoss && isBoss` 时清除定位格显示 |
| 索敌筛选与行为树条件 | **引擎硬编码**（`EnemyLevelType` / `EnemyLevelMask`） | `AdvancedEnemyValidator.Validate` 按位校验 `_enemyLevelMask`（`NORMAL=1 / ELITE=2 / BOSS=4`）；肉鸽藏品 `RelicTargetSelector.BossFilterOption`、`KillAllEnemy`、`FilterUtil` 精英/领袖优先比较器及 `Nodes.CheckEnemyLevelType` / `CheckEnemyLevelMask` / `IsTargetGiantBoss` 等节点均直接读取分级 |
| 模式胜负与战报分类 | **引擎硬编码**（`EnemyLevelType`） | 多种玩法控制器维护 `isBossDead` / `isBossKilled` / `isBossFinished` / `isBossWin` 等胜负标记；`HalfIdleGameMode._GetEnemyLevelCapacity` 与 `BattleLogger.GetKilledEnemyCountByLevel` 按分级统计 |
| 进点扣血（`LifePointReduce`） | **纯配置表驱动** | 不因 `isBoss` 固定扣 2 点；常规领袖常见为 `2`、`3`、`5` 点，集成战略结局与特殊终局领袖可达 `30`、`50` 乃至 `999`（如 `enemy_2092_skzamy` “阿米娅”，炉芯终曲），亦有部分不移动或分身型领袖设为 `1` 或 `0` |
| 落穴即死（`Enemy.FallDown`） | **状态与属性驱动** | 函数体内**无 `isBoss`、`isGiantBoss` 或异常免疫硬编码拦截**；仅检查 `_allowFalldownWhenReborn` 或 `alive`、`aliveOrReborn`、当前 `MotionMode` 与当前主地块是否匹配穴格。领袖难以落穴源于高 `MassLevel`、飞行模式或 `UNBALANCE_IMMUNE` 阻止其被推拉至穴格上方 |
| 异常免疫与阻挡占用量 | **配置表 / Buff / 预制体驱动** | 各类控制免疫由属性配置或常驻 Buff 提供；阻挡占用量在配置表 `Attributes.BlockVolume` 全量设为 `-1`，运行时统一读取预制体 `Enemy._blockVolume` 序列化值 |

在目标筛选器 `AdvancedEnemyValidator.Validate` 中，引擎对候选敌方目标按顺序执行四重联检：① 当前可切换运动模式命中 `_motionMask`；② `data.levelType` 对应的位命中 `_enemyLevelMask`；③ 攻击方式 `allApplyWay` 命中 `_applyWay`（开启 `_allowNoneApplyWay` 时对 `NONE` 放行）；④ 若开启 `_checkIsBlockedByOwner`，目标必须正被施法者本人阻挡。

在落穴判定 `Enemy.FallDown(Tile tile, MotionMode mode)` 中，四项准入条件全部通过后，引擎依次调用 `buffContainer.OnBeforeFallDown()`、将状态机切换至 `FALLDOWN (10)`，最后调用 `FinishMe(Entity.FinishReason.FALLDOWN)` 完成坠落击杀（详见 [推拉位移、失衡物理与落穴](../map/shift-physics.md)）。

### 1.3 敌方初始化、阻挡关系、攻击状态边界与进点 / 死亡结算

敌人生成时依次执行 `Enemy.Init`、`Enemy._AssignData`、`Enemy.OnInit` 与 `Enemy.Born`：
1. **数据注入与图鉴覆写（`Enemy.Init` / `_AssignData` / `_AssignTalent`）**：
   - `Enemy.Init` 记录创建时间 `m_createdTime`，按 `get_sideTypeIndex()` 生成阵营掩码，从路径读取起止格与出生偏移、运动模式、初始高度 `_height` 及 `SpData`，构造主路径游标 `DirectionCursor`（战斗中可被恐惧 `FEAR_CURSOR`、诱导 `ATTRACT_CURSOR` 或动态坐标追踪 `TracePositionCursor` 接管），并按延迟刷新开关同步当前主地块与地图层；
   - **`Enemy._AssignData`**：当 `options.unharmful == true` 时强制将 `lifePointReduce` 清零（无视配置表原值）；`m_originBlockVolume` 读取 `data.attributes.blockVolume`，若 `< 0` 则回退至预制体 `_blockVolume`；解析图鉴 `handbookData` 写入 `m_isInvalidKilled`，若 `overrideKillCntInfos` 命中当前 `stageId`，则调用 `MathUtil.Clamp(val, -1, 1)` 将 `m_overrideKillCnt` **硬钳制在 `[-1, 1]` 区间**并置 `m_isOverrideKillCnt = true`；
   - **`Enemy._AssignTalent`**：当 `talentKey` 非空时仅从 `talentBlackboard` 截取前缀 `"{talentKey}."` 的子黑板，否则拷贝整份 `talentBlackboard`；随后校验隐藏布尔开关 **`"enemy_talent_disabled"`**——为 `true` 时直接调用 `BasicTalent.MarkInvalid()` 并禁用节点（效果等同从未挂载，完全独立于沉默机制且不受沉默免疫保护）；此外读取 `"range_id"` 写入 `TalentData.rangeId`，并固定传入 `UnitDataFlowConfig.Delta.NULL`（敌方天赋不走干员数据流系统）。
2. **控制器、技能装载与隐藏格出生（`Enemy.OnInit` / `Enemy.Born`）**：
   - `Enemy.OnInit` 初始化高度控制器 `HeightController`、恐惧/诱导/贴地控制器；遍历 `m_skills` 对全部敌方技能调用 `Init()`，挂载 `isRoot == true` 的常驻根技能，并激活满足当前形态条件的 `UnitMode` 天赋；
   - **`Enemy.Born` 隐藏地块半注册**：当 `originTile` 有效且 `originTile.isHidden == true` 时，虽然跳过 `BObject.Born()`，但仍会主动调用 `_UpdateCurrentTile(force: true)`，将该敌人注册入隐藏主地块（及多格 `_locateRange` 副地块）的敌人列表并同步 `mapLayer` 与 `additionalFriction`（与干员 `Character.Born` 在隐藏地块直接早退阻断注册不同）。

敌方同时作为被阻挡者与 `IBlocker` 存在：`Enemy.CheckBlockable(IBlocker)` 依次校验自身是否尚未被阻挡（`m_blocker` 无效）、是否位于阻挡者的 `CheckInBlockRange` 内，以及 `CheckBlockableWithoutCheckRange` 中的运动模式与特殊阻挡条件 `SpecialBlockCondition`（支持 `NONE`、`BUFF_KEY_PAIR_OR`、`BUFF_KEY_MATCH_AND`、`FILTER_TAGS`）。运行时还可通过 **`Enemy.SetSpecialBlockCondition`** 延迟实例化 `m_changealeSpecialBlockCondition (+0x400)` 动态覆写预制体默认特殊阻挡条件（阻挡类型、Buff 键对与过滤标签），该实例会在对象池回收 `Enemy.OnReset` 中置 `null` 还原，避免污染复用单位。详细阻挡分配与重平衡规则见 [阻挡机制与重平衡](../map/blocking.md)。

敌方在静止判定、攻击前钩子、能力打断与朝向控制上具备以下核心行为边界：
- **精确静止判定（`Enemy.IsStayStill`）**：返回 `true` 当且仅当同时满足全部 5 项条件：① 若处于移动态（`isInMoveState`），必须满足 `IsHanging()`（处于等待检查点或停驻中）；② `!isInBlinkState`；③ `!isUnbalanced`（推拉失衡期视为非静止）；④ 状态机当前状态 `!= BORN (6)`；⑤ `!isInRebornState`（假死重生态视为非静止）。因此 `ATTACK`、`COMBAT`、`STUN`、`FROZEN`、`LEVITATE`、`PALSY`、`DIALOG` 与 `DISAPPEAR` 均判定为静止，而推拉失衡、闪现、出生与假死重生态均判定为非静止。
- **攻击前钩子永不短路（`Enemy.OnBeforeAttack`）**：敌方遍历全部有效根/形态天赋调用 `talent.OnBeforeAttack(ability, isCombat)` 时**完全丢弃布尔返回值、永不短路**，随后无条件调用 `BuffContainer.OnBeforeAttack`。这与干员侧 `Character.OnBeforeAttack` 形成显著不对称——干员侧若主技能返回 `false` 会直接短路跳过 `OnCharacterAtkOrCbt`、全部天赋与 Buff，若任一天赋返回 `false` 也会立刻短路跳过后续天赋与 Buff（且此时 `OnCharacterAtkOrCbt` 已提前派发）。
- **双 Wrapper 打断与冷却清零（`Enemy.InterruptLastAbilityIfNot`）**：同时检查 `combatWrapper` 与 `attackWrapper` 的 `lastAbility`，当入参 `ability == null` 时会同时打断近战与远程两个最后能力；且当 `resetCooldown == true` 时调用 `Ability.ResetCooldown(waitFirstPeriod: false)`，将攻击冷却**直接清零**（立即可再次出手）而非重设为完整攻击间隔。
- **晕眩锁死朝向（`Enemy.OnFaceChanged`）**：函数外层包覆 `if (!this.isStunned)`，敌方处于晕眩状态时会完全屏蔽 `Unit.OnFaceChanged` 与 `SetBodyDirectionWithPolicy`，即便外部以 `force = true` 调用 `FaceTo` 亦会被静默忽略直至晕眩结束。

关卡右上角总敌数与进点/击杀结算由以下字段与链路协同控制：
- **总敌数排除（`NotCountInTotal`）**：由波次调度器 `Scheduler._NotCountInTotal` 在预统计时过滤，不计入总敌数分母，常用于分身、演习目标或机制衍生物（典型领袖示例：“行星碎屑” `enemy_1334_ristar`、“岁躯” `enemy_2119_dyshhj_2`、特蕾西娅，“魔王” `enemy_3006_tersia`、“执白者” `enemy_3014_wangw`）。
- **个体结算选项（`Enemy.Options`）**：运行时可动态设置 `unharmful`（`MarkUnharmful`）、`alwaysCountAsKilled`、`dontCountAsFinished`（`DontCountAsFinished`）与 `noLogInEnemyStatsWhenFinished`，配合图鉴与运行时标记 `m_isInvalidKilled`、`m_overrideKillCnt` 控制击杀与完成统计。
- **进点链路**：`m_canNotExit` 在寻路与终点检查阶段阻止单位进入保护目标点；允许进点时经 `Enemy.ReachExit()` 或 `Enemy.FinishWithReachExit(bool switchState)` 切入 `REACH_EXIT (7)`（后者的状态切换受 `switchState` 控制）并调用 `FinishMe(REACH_EXIT)`。两函数本身不直接扣除目标生命。
- **终结结算（`Enemy.FinishMe` → `Enemy.OnFinish` → `BattleController.OnEnemyFinished`）**：若结束原因为 `HP_ZERO (2)` 或 `HP_ZERO_WITH_NO_SOURCE (8)`，先切换状态机至 `DEAD (5)`；随后输出运行时快照，并在 `noLogInEnemyStatsWhenFinished == false` 时写入 `BattleLogger.OnEnemyFinish`（死亡原因同时记录击杀者、弹道、技能、标签、`applyWay` 与 `levelType`）。随后进入 `Entity.FinishMe` → **`Enemy.OnFinish`**：
  1. 执行 `Unit.OnFinish(reason)` 后，**不区分退场原因**（即使为 `REACH_EXIT` 或 `FALLDOWN`）均向关卡脚本派发 `GameLevelEvent.ON_ANY_ENEMY_DIE (3)`；
  2. 从主地块 `m_currentTile` 与全部多格副地块 `m_currentSubTiles` 逐一移除自身并调用 `ReleaseBlock()`；
  3. 当 `reason == REACH_EXIT (1)` 时检查 `options.unharmful`——**若为 `true`，完全跳过 `BattleController.OnEnemyReachedExit(this, tile)`**（既不扣血也不触发进点监听）；
  4. 逐一 `Detach` 全部 `m_skills` 并清空 `m_currentTile`，最后由 `BattleController.OnEnemyFinished` 转发至 `gameMode.OnEnemyFinished` 执行终局统计与胜负判定。

---

## 2. 多阶段领袖转场、假死重生与形态切换

在游戏内，拥有多阶段机制的领袖主要通过两条底层路径实现：**假死重生（打空血条后进入倒计时/动画，随后满血或按比例复活并切形态）**与**无假死阈值切换（不经过死亡，直接按血量比例或事件切换 `UnitMode`）**。部分复杂领袖会同时混用两条路径。

### 2.1 路径 A：假死重生（`RebornTalent` 与 `Enemy.States.RebornState`）

具备二阶段或多条命的领袖常在预制体上挂载 `RebornTalent`（部分非领袖机制敌使用手动触发的 `ManualTriggerRebornTalent`）；单个预制体支持配置多次或串联多个 `RebornTalent` 以驱动三阶段乃至更多阶段（如“圣徒” `enemy_1567_pope`、沉沦之人 `enemy_2157_shadvr`）。

敌方与干员共用 `RebornTalent` 配置载体（干员侧流程见 [天赋体系与模组装配](./talents-and-equips.md)），但敌方在生命归零至重生落地的完整链路上具备多项专属行为：

1. **致死分流与重生态防重入（`Enemy.OnHpZero`）**：未处于 `REBORN (8)` 状态时，委托给基类 `Unit.OnHpZero` 执行 `CheckReborn` 判定；若当前已处于 `REBORN (8)` 状态，在非联机合作模式下直接返回，拦截二次致死（联机合作模式仅在 `CooperateGameMode.skipRestStage` 非零时放行）。
2. **假死脱阻挡（`Enemy.DoFakeDeath`）**：在进入基类 `Unit.DoFakeDeath` 之前，敌方先调用 `Enemy.ReleaseBlock()` 解除全部阻挡与被阻挡关系，随后切入 `Enemy.States.RebornState`（状态 `8`）。
3. **重生态异常掩码（与干员侧的关键差异）**：
   - `Enemy.States.RebornState.get_abnormalFlagMask()` 返回 **`296`**（`0x128`），即 **`BLOCK_FREE (3) | INVINCIBLE (5) | UNBALANCE_IMMUNE (8)`**；
   - `Enemy.States.RebornState.get_abnormalImmuneMask()` 返回 **`0`**。
   - 相比干员 `Character.States.RebornState` 的 `40`（`BLOCK_FREE | INVINCIBLE`），敌方重生态额外附带 **`UNBALANCE_IMMUNE`**，确保领袖在转阶段读条期间无法被推拉技能改变位置；但重生态本身不提供额外异常状态免疫，主要依靠 `INVINCIBLE` 与外挂无敌/免疫 Buff 维持转场稳定。
4. **锁血 `keepAlive` 与进入事件（`RebornState.OnEnter`）**：拷贝 `m_rebornData` 并装填 `m_remainingTime = rebornTime`；若 `keepAlive == true`，记录起始回复比例 `m_recoverStartHp = 1 / maxHp` 并强制调用 `SetHpInternal(1, force=true)` 将当前血量锁定在 `1` 点；随后派发事件 `Entity.Event.ON_REBORN_AFTER_FAKE_DEATH (28)`，并按 `clearEffectsAfterReborn` 决定特效交由全局托管或在复活后统一清除。
5. **波次后复活（`m_rebornAfterWave`）**：敌方独有机制。若配置开启 `rebornAfterWave`，进入重生态时会记录当前波次调度器已刷波数 `Scheduler.spawnedWavesCnt` 至 `m_currentWaveCnt`。此后每帧 `RebornState.OnTick` 检查：
   - `Scheduler.spawnedWavesCnt > m_rebornAfterWaveCnt + m_currentWaveCnt`（**严格大于**）；
   - 条件满足前，重生倒计时完全冻结；超过目标波数后才调用 `_CheckRemainingTime(deltaTime)` 开始倒计时。
6. **重生落地与全技能重置（`Enemy.DoReborn`）**：倒计时归零后调用 `Enemy.DoReborn(m_data)`。函数先执行 `Unit.DoReborn` 完成按 `_hpRechargeRatio` 回血、保留 `_buffsRetainedWhenReborn` 白名单 Buff 及触发目标形态切换；随后**遍历 `m_skills` 对所有 `EnemySkill` 逐一调用 `Init()`，将全部敌方技能的冷却与触发状态重置**，再调用 `stateMachine.Start(0)` 重启状态机，并通知 `BattleController.OnEnemyRebornAfterFakeDeath(this)`。

### 2.2 路径 B：无假死血量阈值切换与多形态（`UnitMode`）

单个敌人预制体可内置多组 `UnitMode` 形态（从常见 2–4 形态到火龙 `enemy_1537_mhrors` 的 8 形态），用于在不经过假死的前提下直接切换动作模组、攻击方式、技能组与被动光环。

不经过假死重生的阶段切换，通常由以下两种方式驱动：
- **血量阈值监听**：预制体挂载 `ToggleablePassiveBuffAbility` 与 `HpRatioToggleChecker`（配置 `_minHpRatio`、`_maxHpRatio`、`_restoreDelay` 与单次不可逆开关 `_toggleOnce`），每帧由 `HpRatioToggleChecker.OnTick` 检测血量比例，达标后激活形态切换 Buff（如 `switch_mode_restart_fsm` 或 `switch_mode_no_restore`）。
- **技能与出场事件驱动**：由入场天赋（`AppearTalent`）、技能动作树或受击技力（`SpData`）直接调用 `Unit.SwitchMode` 切入下一形态。

无论经由重生还是直接切换，形态变更都会回调 `Enemy.OnSwitchMode(UnitMode next, UnitMode last, bool restartFSM)`：在完成基类形态切换后，敌方遍历 `m_skills`，**跳过所有 `isRoot == true` 的常驻根技能**，其余技能按归属形态执行差异化装卸——`parentMode == next` 时调用 `Attach()` 启用，`parentMode == last` 时调用 `Detach()` 卸载（技能调度与冷却细节见 [Ability 桥接与敌方技能](./skill/execution-and-enemy.md)）。

### 2.3 消失、闪现与跨区传送

当领袖或精英需要穿过禁行区域、退场换位或跨房间移动时，客户端通过路线节点与专用状态机完成位置迁移：
- **路线节点与消失态（`DisappearState` / `Enemy.OnDisappearChanged`）**：路径上的 `CheckpointType.DISAPPEAR (5)` 与 `APPEAR_AT_POS (6)` 节点驱动单位进入 `Enemy.States.DisappearState`（状态 `11`，淡隐与淡现基准时长各 `0.3` 秒）。`OnEnter` 将状态注册为属性修饰器并启动 `_DoDisappear()` 协程完成视觉淡隐与碰撞隔离。其 `get_abnormalFlagMask()` 同样返回 **`296`**（`BLOCK_FREE | INVINCIBLE | UNBALANCE_IMMUNE`），`get_abnormalImmuneMask()` 返回 **`0`**。当消失标志发生变更进入 `Enemy.OnDisappearChanged` 时：`newValue == true` 会强制切入 `DISAPPEAR (11)` 状态；而 `newValue == false`（重现）时**不主动切出该状态**，而是查询 `moveCursor.GetNextDirection()` 立即强制执行 `FaceTo(..., force: true)`（晕眩期受 `OnFaceChanged` 屏蔽），且无论真假均派发 `Entity.Event.ON_APPEAR_OR_DISAPPEAR (23)`。
- **闪现与跨区传送（`BlinkState` / `Enemy.TransportInternal`）**：短距突进走 `Enemy.States.BlinkState`（状态 `12`，起止各 `0.25` 秒）及 `Enemy.Blink`（按距离或网格）；强制重绑路线与坐标的跨区传送由 `Enemy.TransportInternal(dir, route, cursorIndex, targetPos)` 执行——若当前处于交战态（`isInCombat == true`），先调用 `ReleaseBlock()` 解除阻挡，再调用 `ReassignRoute(route, cursorIndex)` 重绑路线与游标索引，同步更新世界坐标与朝向，最后强制调用 `_UpdateCurrentTile(true)` 刷新所在主地块与地图层归属。

---

## 3. 巨型领袖、多格机关与大血条代理

### 3.1 统一大血条契约：`IUseGiantBossInfoPanel` 与双宿主架构

游戏中占据多格版图并在屏幕顶部或侧边投影巨型血条/技力预警条的单位，统一遵循接口 **`IUseGiantBossInfoPanel`**。该接口向 UI 面板暴露血量（`hpToShow` / `maxHp`）、屏障（`esToShow` / `maxEs`）、技力与预警（`spController`）、元素损伤（`epController`）、面板偏移与缩放、位置锁定（`lockHudPosition`）及样式类型（`giantBossInfoType`：`DEFAULT = 0` / `VGCTRL = 1`）。

客户端采用**双宿主架构**实现该接口，使场景机关无需伪装成移动敌人即可共享巨型领袖 UI：

| 宿主类型与继承链 | 所在资产包 | 典型定位与代表实例 |
| --- | --- | --- |
| `EnemyGiantBoss`（继承 `Enemy`）及 `TeamSideEnemyGiantBoss`（二级子类） | `enm_pfb_*.ab` | 巨型领袖本体，常用 `BoxCollider2D` + `EntityLocateRange` 多格占位；代表：盐风主教昆图斯（`enemy_1521_dslily`）、岁相（`enemy_1526_sfsui`）、PRTS，“源代码”（`enemy_1564_mpprts`）、“萨米的意志”（`enemy_2054_smdeer`）、“岁”/“岁躯”（`enemy_2119_dyshhj` / `_2`）；阵营对抗版岁相与“萨米的意志”（`enemy_15068_dqsui` / `15069_dqdeer`） |
| `BossHudTrap`（继承 `Trap : Token : Character`） | `btl_pfb_tokens_*.ab` | 纯机制倒计时与大血条代理装置，可设 `EmptyAnimator` 无实体占位并隐藏血条仅投影 SP 预警；代表：伦蒂尼姆城防副炮（`trap_058_gunctrl`）、复仇黑手（`trap_092_vgctrl`） |
| `GiantTrap`（继承 `BossHudTrap`） | `btl_pfb_tokens_*.ab` | 大型多格场景建筑与生态设施，兼顾多格地块注册、方向碰撞体适配与地形属性改写；代表：核心能源基站（`trap_638_xb2oafkp`）、“纪念”（`trap_444_xbexbi`） |

### 3.2 `EnemyGiantBoss` 延迟出场与定位格生命周期

`EnemyGiantBoss` 在初始化与出场阶段支持延迟显形与协同等待，并直接接入大血条与定位格渲染：
1. **初始化即挂载大血条（`EnemyGiantBoss.OnInit`）**：调用 `Enemy.OnInit` 后，从 `data.talentBlackboard` 读取 `"delay_to_appear"`（延迟显形秒数）与 `"wait_other_finish"`（等待其他单位退场计数）。若开启延迟出场，将自身 `GameObject` 设为非激活隐藏；**无论是否延迟出场，均在 `OnInit` 末尾立即调用 `BattleController.OnGiantBossHudUsed(this)` 挂载大血条面板**。
2. **延迟注册与事件监听（`EnemyGiantBoss.OnBorn`）**：若处于延迟出场模式，跳过 `_DoBorn()`，仅向 `BattleController.RegisterUnit(this)` 注册单位并将 `spController.MarkInvalid()` 置为无效（冻结技力条）；否则立即调用 `_DoBorn()`（内部负责生成 `_tokenToSpawn` 衍生物与播放 `_locateTileEffectKey` 占位特效）。无论是否延迟，末尾都会订阅 `BattleEvent.ON_UNIT_FINISH (6)`，以响应 `wait_other_finish` 条件触发显形。
3. **定位格显示与清理**：如第 1.2 节所述，巨型领袖入场时由 `BattleController.OnBossEnter` 绘制占位格，退场时由 `BattleController.OnEnemyFinished` 清理占位格渲染。

### 3.3 `GiantTrap` 多格占位与大血条面板挂载规则

对于继承自 `Trap` 的多格大型机关与代理装置，客户端按如下流程完成占位与 HUD 绑定：
- **`BossHudTrap.OnBorn`**：执行基类 `Trap.OnBorn` 后，检查 `enableNormalHud`；当关闭普通血条（`enableNormalHud == false`）时，调用 `BattleController.OnGiantBossHudUsed(this)` 将大血条面板挂载到该装置上。
- **`GiantTrap.LocateOnTile`**：
  1. 根据 `buildCondition.rangeId` 从 `RangeDB` 查找范围定义（为空则回退普通 `Character.LocateOnTile`）；
  2. 遍历范围内每个格点，加上 `_locateRangeOffset` 并按自身朝向旋转，映射到地图格位后存入 `m_locatePositions` 与 `m_locateTiles`，并对每个占位格调用 `Tile.RegisterCharacter`；
  3. 若开启 `_rewriteTileOptionsOnAllLocateTiles` 且自身为 `Token`，遍历所有非主占位格调用 `Tile.RefreshOptionsOnly` 重写地块属性；
  4. 调用 `Born()` 完成出生后，若需要调整碰撞体，则按当前朝向匹配 `m_directionColliderDatas`，同步更新主 `BoxCollider2D` 的 `offset` 与 `size`。
- **`UIEnemyGiantBossInfoPanel.Attach`**：经 `UIController._OnGiantBossHudUsed` 调度后，读取宿主的 `giantBossInfoType` 与 `lockHudPosition`——当 `lockHudPosition == true` 时，**同时禁用世界坐标跟随组件 `_follower` 并隐藏小头像 `_smallAvatarImage`**，使面板固定于屏幕顶/侧栏；为 `false` 时则开启世界跟随并显示小头像。随后启动异步协程 `_DoAttach(owner)` 完成绑定，并在 `_UpdateInternal` 中持续刷新血条、护盾、SP 预警与元素损伤。

### 3.4 多部位血条与多房间 / 双领袖协同管理

除单一实体与巨型血条外，大型活动与联动关卡还会组合部位插件与专项管理器实现跨区域或双目标联动：

| 协同组件 / 管理器 | 适用场景 | 核心机制实现 |
| --- | --- | --- |
| `MhPartHpHudPluginTalent` / `MhWeaknessHudPluginTalent` | 部位破坏与弱点领袖（如火龙 `enemy_1537_mhrors`、狡兽系） | 在领袖血条外挂载独立部位血条（如火龙断尾）与正/背面弱点条（`FacePosition.FRONT = 1 / BACK = -1`），按受击朝向扣除部位血量并触发破位 Buff |
| `Act49SideLevelBossManager` | 多房间分段领袖关卡 | 统筹 `HeadRoom` / `TailRoom` / `LeftHandRoom` / `RightHandRoom` 与 `MainField` 五区域，以 `holderTrapId` 占位并借 `Nodes.Act49sideBossSyncHPRatio` 跨区同步血量比例 |
| `Mainline17BossManager` | 主线防火墙交互领袖关卡 | 动态维护 `m_bossFirewallMap` 防火墙地块矩形、区分墙体外部伤害（`IsDamageFromOutside`）并管理场景点击计数按钮 |
| `Act55SideBossManager` | 双领袖协同关卡 | 管理双领袖（`_blksnkEnemyKey` / `_hlystpEnemyKey`）退场互加 Buff、共享技力倒计时施法与领域锚点 |
| 免疫共享与状态继承节点 | 全局机制辅助 | 敌方无独立 `EnemyBuff*` 基类，统一使用 `BuffContainer`；跨单位共享免疫走 `AbnormalImmuneShareManager`（监听领袖生效的异常免疫同步给白名单小怪），跨场次/单位状态继承走 `Nodes.RoguelikeInheritEnemyHp` 与 `Nodes.SandboxV3ImportantEnemyInheritStatus` |

---

## 4. 高度层、浮空状态与特化敌人派生体系

### 4.1 空地运动模式切换与高度控制器（`HeightController`）

敌人的「地面 / 飞行」逻辑判定与「视觉悬空高度」分别由运动模式和高度控制器协同管理：
- **运动模式切换（`Enemy.ChangeMotionMode` / `ResetMotionMode`）**：当敌人动态切换 `WALK` 与 `FLY` 时，`Enemy.ChangeMotionMode` 在更新实体运动模式并触发变更事件后，**立即调用 `Enemy.ReleaseBlock()` 强制解除当前阻挡关系**，确保地面单位升空瞬间脱阻挡，并联动近战与防空索敌判定。典型运行时起降领袖通过技能动作树内嵌 `ChangeMotionMode`、`ChangeEnemyRouteMotionMode` 与 `AddHeightOffsetToSpine` 节点实现（如“物欲拮抗者” `enemy_1532_minima`、德莱昂 `enemy_2140_shsgzd`、玻利瓦尔，症结之核 `enemy_2150_shchmr`）。
- **高度控制器（`Enemy.HeightController`）**：内嵌于 `Enemy` 实例（并非独立 `MonoBehaviour`），管理常规高度偏移（`SetEnemyHeightOffset`，在 2.5D 坐标系下沿 Z 轴负向抬升，支持立即生效或平滑插值）、浮空高度偏移（`SetEnemyLevitateOffset`，贴地单位基于贴地高度计算，其余基于目标高度计算）以及 `OnTick` 每帧结合地形落差与 Spine 高度比例的平滑插值。
- **典型高度配置**：部分飞行或悬空领袖会配置非零初始 `_height`（如“邪恶巫婆” `enemy_1599_dctwch` 为 `1.8`、“物欲拮抗者”为 `1.2`、女妖河谷的拂哀菈 `enemy_1579_nstmom` 为 `0.6`），启用 `_useSpineLikeHeightUpdate` 后可令 Spine 模型随逻辑高度实时联动。

### 4.2 浮空异常状态（`Enemy.States.LevitateState`）

当敌人被施加「浮空」异常控制时，状态机切入 `Enemy.States.LevitateState`（状态 `14`）：
1. **`OnEnter` 执行序**：① `Enemy.ReleaseBlock()` 解除阻挡；② 将状态自身注册到 `attributes` 修饰器；③ 播放 `"Idle"` 动画；④ 派发 `Entity.Event.ON_LEVITATE (33)`；⑤ 回调 `buffContainer.OnEnterLevitateState()`；⑥ 启动抬升与抖动表现动画。
2. **状态掩码**：`LevitateState.get_abnormalFlagMask()` 返回硬编码位掩码 **`2312`**（`0x908`）= **`BLOCK_FREE (3) | UNBALANCE_IMMUNE (8) | DISARMED (11)`**，即浮空期间同时处于不可阻挡、免疫推拉失衡与缴械（无法攻击）状态；而 `AbnormalFlag.LEVITATE (25)` 标志本身由外部施加的浮空 Buff 提供。

### 4.3 `Enemy` 特化派生子类体系

绝大多数常规与领袖敌人直接挂载基类 `Torappu.Battle.Enemy`；仅在需要特定移动物理、阵营对抗或专用 UI 契约时派生特化子类。客户端 `2.8.01` 中 `Enemy` 共有以下派生子类（含抽象基类 `FixedDirectionEnemy`；客户端不存在名为 `EnemyProjectile` 的类，弹幕玩法的敌方投射物实为 `Danmaku.Act3FunProjectileEnemy`）：

| 派生类名与继承链 | 核心覆写机制 | 代表单位 |
| --- | --- | --- |
| `EnemyGiantBoss`（`Enemy`） / `TeamSideEnemyGiantBoss` | 巨型领袖基类，实现 `IUseGiantBossInfoPanel`，支持延迟显形、衍生占位与大血条；二级子类兼顾阵营对抗接口 | 岁相、`PRTS`、“萨米的意志”、阵营对抗版岁相 |
| `TeamSideEnemy`（`Enemy`） / `ArkDexEnemy`（`Enemy`） | 实现 `IUseTeamSide` / `IUseTeamIndex` 与 `IUseEnemyTrace`，支持红蓝阵营切换与索敌追踪 | 促融共竞/阵营对抗与活动生态对抗单位 |
| `PropLikeEnemy`（`Enemy`） | 覆写 `DoApplyModifier`，可限定仅接受特定伤害类型或仅在特定 `modeIndex` 生效 | 书画器物、引火的死魂灵衍生物等 |
| `BounceEnemy`（`Enemy`） / `InteractableBounceEnemy` / `RO4DLC2BounceEnemy` | 物理弹射族（禁用普通血条）；`BeginPull` 清空 `PhysicsMaterial2D` 防乱弹；`ApplyForce` 累加伤害 `dmgValue` 至 `m_triggerTotalDmg` 触发方向弹射 | 反弹弹力球（`enemy_1236_bouncy_3`）、“仅剩的创意”（`enemy_2094_skzamb`） |
| `FootballPlayerEnemy` / `FootballEnemy` / `MarblesLikeEnemy` | 球类与弹珠物理移动族，内置寻球/传射行为树或独立弹珠游标 `MarblesCursor` | 球赛活动单位、“某种天命”（`enemy_10111_ymgpck`） |
| `RacingEnemy` / `TraceTargetEnemy` / `ControllableEnemy` | 独立竞速控制器（`RacingMoveController`）、脱离固定路线主动追踪目标或玩家直接操控（`Act6FunEmptyCursor`） | 竞速赛车、追踪敌、“最后的蒸汽骑士” |
| `BObjectFollowerEnemy` / `FollowerEnemy` | 覆写 `_MoveByRoute`，跟随任意 `BObject` 或指定宿主 `Enemy` 移动 | 反巫术变位炸弹（`enemy_1370_bmbcar2`）等附随单位 |
| `FixedDirectionEnemy`（抽象） / `Danmaku.Act3FunProjectileEnemy` | 沿固定方向向量直线移动 | 愚人号弹幕模式敌方投射物（`enemy_5010_catrdg`） |
| `EnemyRistar` / `TakeDamageMoveBackEnemy` / `GameCityRouteEnemy` / `EnemyLikeNeutral` | 次数盾免位移、累计受击后退、按检查点序列等待推进、中立化判定等单机制特化类 | “行星碎屑”（`enemy_1334_ristar`）、冲击之械（`enemy_9027_acfnca`）、喷泉“汽水侠”（`enemy_5507_arctolm`）、心烛（`enemy_5601_entlec`） |

---

## 5. 典型领袖机制分析示例

以下选取 12 个覆盖主线、活动、联动与集成战略的代表性领袖（并附 1 例 `BossHudTrap` 装置对照），展示客户端如何通过配置表、根类、多形态与重生/高度/大血条组件组装出各具特色的战斗机制：

| 领袖 / 装置（客户端 ID） | 根类 / 形态数 / 重生 | 关键配置参数 | 核心组件与机制组合 |
| --- | --- | --- | --- |
| 爱国者（`enemy_1506_patrt`） | `Enemy` / 2 形态 / 1 次 `RebornTalent` | `MELEE` / `WALK`、`LPR=2`、`Mass=7`、免疫沉默 | `Default`（四连近战+盾/嘲讽）经 `RebornTalent`（`_hpRechargeRatio=0.85`、读条技能 `Reborning` 与无敌 Buff）切换至 `Rage` 并解锁投矛 `EnemySkill` |
| 霜星，“冬痕”（`enemy_1510_frstar2`） | `Enemy` / 2 形态 / 1 次 `RebornTalent` | `RANGED` / `WALK`、`LPR=2`、`Mass=6`、免疫冻/浮/沉/晕 | `RebornTalent`（`_hpRechargeRatio=0.5`、无独立读条技能）切入 `Reborn` 形态，强化封格技能并解锁一次性召唤；对照一代霜星（`enemy_1505_frstar`）仅 1 形态原地复活叠 Buff |
| 塔露拉（`enemy_1503_talula`） | `Enemy` / 2 形态 / **无 `RebornTalent`** | `ALL` / `WALK`、`LPR=2`、`Mass=6` | 经 `HpRatioToggleChecker`（50% 血量单次触发）直接切换至 `HalfState` 缩短技能 CD；对照“不死的黑蛇”（`enemy_1515_bsnake`）为 4 形态 + `_maxRespawnCnt=2` 驱动全屏火雨演出 |
| 岁相（`enemy_1526_sfsui`） | `EnemyGiantBoss` / 4 形态 / 无重生 | `RANGED` / `WALK`、`LPR=1`、`Mass=9`、全控免疫 | `BoxCollider2D` + `EntityLocateRange` 多格占位；`S0` 出场模式自动切 `S1–S3` 递进技能组，内置 540s 限时狂暴 `TimeUpDoom` |
| “萨米的意志”（`enemy_2054_smdeer`） | `EnemyGiantBoss` / 1 形态 / 无重生 | `RANGED` / `WALK`、`LPR=1`、`Mass=10`、8 项免疫 | 单形态巨型领袖，`HpRatioToggleChecker` 半血开启高额减伤与多目标攻击强化；600s 限时技能 `Doom` 自毁并直接扣除 30 目标生命 |
| PRTS，“源代码”（`enemy_1564_mpprts`） | `EnemyGiantBoss` / 2 形态 / 无重生 | `NONE` / `WALK`、`LPR=1`、`Mass=6`、`SpType=4`（受击回 SP，上限 50） | 全形态无常规普攻；`Dizzy` 瘫痪态下靠受击攒满 50 次技力触发 `DizzyEnd` 退出瘫痪，全局光环联动拟态机械并受 420s 限时驱动 |
| 火龙（`enemy_1537_mhrors`） | `Enemy`（`_blockVolume=3`） / **8 形态** / 1 次 `RebornTalent` | `ALL` / `WALK`、`LPR=2`、`Mass=3`、13 个技能 | 全游最多 `UnitMode`（陆/空 × 完好/断尾 + 硬直/坠机/眩晕/睡眠），挂载 `MhPartHpHudPluginTalent` 断尾部位血条与 `MhWeaknessHudPluginTalent` 弱点条 |
| 女妖河谷的拂哀菈（`enemy_1579_nstmom`） | `Enemy` / 2 形态 / 1 次 `RebornTalent` | `MELEE` / `FLY`、`LPR=2`、`Mass=5`、`_height=0.6` | 唯一启用 `_useSpineLikeHeightUpdate=1` 的领袖，同时设 `_allowFalldownWhenReborn=1`，重生读条挂载在 `Default` 形态子树内并支持射线地块监听 |
| “物欲拮抗者”（`enemy_1532_minima`） | `Enemy` / 3 形态 / 1 次 `RebornTalent` | `RANGED` / `FLY`、`LPR=2`、`Mass=6`、`_height=1.2` | 重生序列内嵌 `ChangeMotionMode`、`ChangeEnemyRouteMotionMode` 与 `AddHeightOffsetToSpine` 实现击落坠地；对照玻利瓦尔，症结之核（`enemy_2150_shchmr`，6 形态）实现“地面 ↔ 飞行”双向切换 |
| “岁”与“岁躯”（`enemy_2119_dyshhj` / `_2`） | `EnemyGiantBoss` / 5 形态（本体）、3 形态（分身） | `MELEE` / `FLY`、`Mass=10`、本体 `LPR=50`、分身 `LPR=0` 且 `notCountInTotal=true` | 双体协同巨型飞行领袖，开启 SP 预警条；通过选边形态切换实施封格与全图轰炸，本体独占场外 3D 巨型模型控制与终局自毁 |
| “变形者集群”（`enemy_1542_wdslm`） | `Enemy` / 3 形态 / 1 次 `RebornTalent` | `MELEE` / `WALK`、`LPR=2`、`Mass=3` | `CivilianMode` 伪装态 + `P1` / `P2`；借专用 `WdslmsStandAbility` 协调破隐、计数无敌层、伤害分摊与碎片同步重生，转场读条附带范围真伤光环 |
| 特蕾西娅（`enemy_1554_lrtsia`） | `Enemy` / 4 形态 / `_maxRespawnCnt=2` | `RANGED` / `WALK`、`LPR=1`、`Mass=4` | 全形态关闭常规普攻，完全由天赋与技能驱动；使用 `RangedAttackWithProjectilesRotatingAround` 生成环绕护体飞剑弹幕，并用两段重生衔接阶段转场 |
| 对照：伦蒂尼姆城防副炮（`trap_058_gunctrl`） | `BossHudTrap`（非 `Enemy`） / 1 形态 | `_useNormalHud=0`、`_hideHpSlider=1`、`_hideSpSlider=0` | 位于装置资产包，以 `EmptyAnimator` 无实体占位并借 `IUseGiantBossInfoPanel` 向屏幕顶栏投影巨型 SP 蓄力预警条 |

从上述样本可以看出客户端的典型装配范式：
- **标准底座 + 模块化组合**：爱国者、霜星、塔露拉、火龙、变形者集群与特蕾西娅均未新建 `Enemy` 子类，全部基于标准 `Enemy` 叠加 `UnitMode`、`RebornTalent` / `HpRatioToggleChecker` 与专用能力节点实现；
- **纯数据与纯逻辑边界清晰**：数值、免疫、进点扣血（`LifePointReduce`）、SP 规则与技能冷却位于 `enemy_database.json`，而碰撞体类型、多形态拓扑、高度同步参数、阻挡占用量（`_blockVolume`）与技能动作树全部固化在预制体中。

---

## 6. 数据布局、状态掩码对照与参考源码索引

### 6.1 特殊状态异常掩码对照

| 状态机节点 | `get_abnormalFlagMask()` | `get_abnormalImmuneMask()` | 掩码解码与生效语义 |
| --- | --- | --- | --- |
| `Character.States.RebornState`（干员重生态） | `40`（`0x28`） | 见干员重生实现 | `BLOCK_FREE (3) \| INVINCIBLE (5)`：不可阻挡、无敌，不含位移免疫 |
| `Enemy.States.RebornState`（敌方重生态） | **`296`**（`0x128`） | **`0`** | `BLOCK_FREE (3) \| INVINCIBLE (5) \| UNBALANCE_IMMUNE (8)`：转阶段不可阻挡、无敌且不可推拉 |
| `Enemy.States.DisappearState`（敌方消失态） | **`296`**（`0x128`） | **`0`** | `BLOCK_FREE (3) \| INVINCIBLE (5) \| UNBALANCE_IMMUNE (8)`：淡隐/淡现（各 `0.3s`）期间屏蔽交互与位移 |
| `Enemy.States.LevitateState`（敌方浮空态） | **`2312`**（`0x908`） | — | `BLOCK_FREE (3) \| UNBALANCE_IMMUNE (8) \| DISARMED (11)`：不可阻挡、不可推拉、缴械；`LEVITATE (25)` 标志由外部浮空 Buff 施加 |

### 6.2 关键类字段偏移汇总

所有偏移均核验自 [dump.cs](../assets/il2cpp/dump.cs)（`2.8.01`，x64 IL2CPP 布局）。

| 类型（`dump.cs` 行号） | 核心字段偏移 | 用途说明 |
| --- | --- | --- |
| `LevelData.EnemyData`（`L177150`） | `0x40 notCountInTotal`、`0x50 lifePointReduce`、`0x60 levelType` | 配置表注入字段（`AttributesData.massLevel` 位于 `0x78`） |
| `Torappu.Battle.Enemy`（`L462099`） | `0x328 _height`、`0x358 _specialBlockCondition`、`0x362 _canNotExit`、`0x364 _allowFalldownWhenReborn`、`0x365 _alwaysCheckCurrentPoint`、`0x366 _ignoreBlockMode`、`0x368 _specificBlockMask`、`0x398 m_currentTile`、`0x3A8 m_cursor`、`0x3B0 m_cachedRoute`、`0x3B8 m_cachedCursorIndex`、`0x3C8 m_traceTargetCursor`、`0x3D8 m_blocker`、`0x3F0 m_heightCtrl`、`0x400 m_changealeSpecialBlockCondition`、`0x418 m_fearController`、`0x420 m_attractController`、`0x428 m_groundBoundController`、`0x458 m_canNotExit`、`0x490 m_allSkills`、`0x498 m_rebornData`、`0x4E0 m_isInvalidKilled`、`0x4E1 m_isOverrideKillCnt`、`0x4E4 m_overrideKillCnt`、`0x4E8 m_originBlockVolume`、`0x4EC m_blockVolumeAddition`、`0x4F8 m_createdTime`、`0x500 m_routeEndPosition`、`0x508 m_routeSpawnPosition`、`0x510 m_delayToRecycle`、`0x528 m_skills`、`0x530 m_runtimeSnapshotTimer`、`0x55C lifePointReduce`、`0x570 options`、`0x5C8 m_blockManager` | 敌方核心路径、阻挡、高度、技能、进点扣血与结算控制字段 |
| `Enemy.Options`（`L460268`） | `0x00 unharmful`、`0x01 alwaysCountAsKilled`、`0x02 dontCountAsFinished`、`0x28 noLogInEnemyStatsWhenFinished` | 运行时结算与统计行为开关 |
| `Enemy.HeightController`（`L462005`） | `0x18 m_curHeight`、`0x1C m_lastRootTileHeight`、`0x20 m_targetHeight`、`0x24 m_levitateHeight`、`0x28 m_rootTileHeightOffset`、`0x2C m_changeHeightImmediately` | 敌方常规高度、浮空高度与地块落差插值状态 |
| `Enemy.States.RebornState`（`L461470`） | `0x18 m_remainingTime`、`0x20 m_data`、`0x70 m_rebornAfterWave`、`0x74 m_rebornAfterWaveCnt`、`0x78 m_currentWaveCnt`、`0x80 m_effectList`、`0x88 m_recoverStartHp` | 敌方转阶段倒计时、波次后复活计数、特效列表与锁血起始比例 |
| `RebornTalent`（`L443229`） | `0x94 _modeIndex`、`0xC4 _hpRechargeRatio`、`0xC8 _buffsRetainedWhenReborn`、`0xD0 _detachAbilityWhenReborn`、`0xD1 _rebornAfterWave`、`0xD4 _rebornAfterWaveCnt` | 重生目标形态、回血比例、白名单保留 Buff 与波次复活配置 |
| `HpRatioToggleChecker`（`L562382`） | `0x20 _minHpRatio`、`0x24 _maxHpRatio`、`0x28 _useLTForMax`、`0x2C _restoreDelay`、`0x30 _toggleOnce`、`0x31 _setInitialToggle`、`0x33 _loadMinHpRatioFromBlackboard` | 血量比例阈值触发器配置 |
| `EnemyGiantBoss`（`L463890`） | `0x5D0 _delayToAppear`、`0x5D8 _locateTileEffectKey`、`0x5E0 _tokenToSpawn`、`0x5E8 _lockHudPosition`、`0x61C _giantBossInfoType`、`0x628 m_delayToAppear`、`0x630 m_delayToAppearRemain`、`0x638 m_delayToWaitOtherFinish` | 巨型领袖延迟显形、衍生占位、定位特效与大血条参数 |
| `GiantTrap`（`L464671`） | `0x640 _locateRangeOffset`、`0x64C _rewriteTileOptionsOnAllLocateTiles`、`0x658 m_directionColliderDatas`、`0x660 m_locatePositions`、`0x668 m_locateTiles` | 多格大型装置占位格集合、地形改写开关与方向碰撞体组 |
| `UIEnemyGiantBossInfoPanel`（`L649444`） | `0x20 _follower`、`0x60 _smallAvatarImage`、`0xE8 m_coroutine`、`0x124 m_giantBossInfoType` | 大血条世界跟随组件、小头像显隐与异步挂载协程句柄 |
| `AdvancedEnemyValidator`（`L455997`） | `0xA0 _enemyLevelMask`、`0xA4 _motionMask`、`0xA8 _allowNoneApplyWay`、`0xAC _applyWay`、`0xB0 _checkIsBlockedByOwner` | 敌方多维掩码与阻挡归属目标校验器 |
| `InteractableBounceEnemy`（`L465266`） | `0x5D8 _phyTalent`、`0x5E0 _triggerForceFilterType`、`0x5E8 _actionsToSelfWhenCollide`、`0x5F0 _actionsToTargetWhenCollide`、`0x608 m_triggerTotalDmg`、`0x638 m_cachedForceInfo` | 物理蓄力弹射阈值、合力缓存与碰撞回调动作 |

### 6.3 参考源码索引

以下方法签名与 RVA 对应客户端 `2.8.01` [dump.cs](../assets/il2cpp/dump.cs)。

| 章节 | 类与方法（`2.8.01` RVA） | 机制要点 |
| --- | --- | --- |
| §1.1 / §1.2 | `LevelData.EnemyData::get_isBoss` (`0x2469FF0`)<br>`Enemy::get_isBoss` (`0xAF8340`)<br>`Enemy::get_isGiantBoss` (`0xAF84D0`)<br>`EnemyGiantBoss::get_isGiantBoss` (`0xB0A080`)<br>`Enemy::get_massLevel` (`0xAF9230`) | 领袖与巨型领袖属性判定（纯数据映射）及物理重量读取入口 |
| §1.2 | `BattleController::OnBossEnter` (`0x660F00`)<br>`BattleController::OnEnemyFinished` (`0x661E50`)<br>`AdvancedEnemyValidator::Validate` (`0xAB26E0`)<br>`Nodes.CheckEnemyLevelType::Execute` (`0x120F9C0`)<br>`HalfIdleGameMode::_GetEnemyLevelCapacity` (`0xD08880`) | 领袖入场事件/演出与巨型占位格渲染、退场结算与占位格清理、四重掩码索敌校验及分级容量查询 |
| §1.2 / §1.3 | `Enemy::FallDown` (`0xAE6C60`)<br>`Enemy::CheckReadyToFallDown` (`0xAE5F20`)<br>`HoleTile::OnEnemyEnter` (`0x909B90`) | 落穴四项准入条件与 `FALLDOWN` 状态切入（无 `isBoss` 硬编码拦截） |
| §1.3 | `Enemy::Init` (`0xAE83B0`)<br>`Enemy::_AssignData` (`0xAF1170`)<br>`Enemy::_AssignTalent` (`0xAF1D20`)<br>`Enemy::OnInit` (`0xAEAFD0`)<br>`Enemy::Born` (`0xAE51C0`)<br>`Enemy::_MoveByRoute` (`0xAF3B00`)<br>`Enemy::_MoveByCursor` (`0xAF33D0`)<br>`Enemy::CheckBlockable` (`0xAE5AA0`)<br>`Enemy::SetSpecialBlockCondition` (`0xAEF150`)<br>`Enemy::IsStayStill` (`0xAE8DD0`)<br>`Enemy::OnBeforeAttack` (`0xAE9CF0`)<br>`Character::OnBeforeAttack` (`0xABD6D0`)<br>`Enemy::InterruptLastAbilityIfNot` (`0xAE8900`)<br>`Enemy::OnFaceChanged` (`0xAEA7D0`) | 敌方数据/游标/控制器/技能初始化、`unharmful` 清零 `lifePointReduce` 与 `overrideKillCnt` 钳制 `[-1, 1]`<br>天赋前缀隔离与 `"enemy_talent_disabled"` 隐藏总开关、隐藏格半注册地块、动态特殊阻挡覆写<br>精确 5 条件静止判定、敌方 `OnBeforeAttack` 永不短路（对照干员短路）、打断双 Wrapper 清零冷却与晕眩锁死朝向 |
| §1.3 | `Enemy::OnHpZero` (`0xAEAE40`)<br>`Enemy::FinishMe` (`0xAE7020`)<br>`Enemy::OnFinish` (`0xAEA8E0`)<br>`Enemy::ReachExit` (`0xAED740`)<br>`Enemy::FinishWithReachExit` (`0xAE7800`)<br>`Enemy::MarkUnharmful` (`0xAE9420`)<br>`Enemy::DontCountAsFinished` (`0xAE6720`) | 生命归零与重生态防重入、死亡/进点终结、无条件派发 `ON_ANY_ENEMY_DIE` 并清主副地块、`unharmful` 跳过 `OnEnemyReachedExit` 与统计排除选项 |
| §2.1 | `Enemy::DoFakeDeath` (`0xAE6490`)<br>`Enemy::DoReborn` (`0xAE6590`)<br>`Enemy::OnReborn` (`0xAEB590`)<br>`Enemy.States.RebornState::OnEnter` (`0xB14350`)<br>`Enemy.States.RebornState::OnTick` (`0xB14BA0`)<br>`Enemy.States.RebornState::_CheckRemainingTime` (`0xB14EA0`)<br>`Enemy.States.RebornState::get_abnormalFlagMask` (`0xB15760`)<br>`Enemy.States.RebornState::get_abnormalImmuneMask` (`0xB157C0`) | 假死先脱阻挡、重生态掩码 `296`/`0`、`keepAlive` 锁血 1 点、波次后复活严格大于判定及重生重置全部 `EnemySkill` |
| §2.2 | `Enemy::OnSwitchMode` (`0xAEBF70`)<br>`HpRatioToggleChecker::OnTick` (`0xFF2E80`)<br>`HpRatioToggleChecker::_CheckCondition` (`0xFF2F50`) | 形态切换时跳过根技能并按 `parentMode` 装卸技能、血量比例阈值轮询 |
| §2.3 | `Enemy.States.DisappearState::OnEnter` (`0xB07930`)<br>`Enemy.States.DisappearState::get_abnormalFlagMask` (`0xB086A0`)<br>`Enemy.States.DisappearState::get_abnormalImmuneMask` (`0xB08700`)<br>`Enemy::OnDisappearChanged` (`0xAEA610`)<br>`Enemy::Blink` (`0xAE47F0` / `0xAE4D40`)<br>`Enemy::TransportInternal` (`0xAEF890`) | 消失态协程与掩码 `296`/`0`、隐匿单向切态与重现强制转向、闪现位移与跨区传送（脱阻挡/重绑路线游标/强刷主地块） |
| §3.1–§3.3 | `EnemyGiantBoss::OnInit` (`0xB08B00`)<br>`EnemyGiantBoss::OnBorn` (`0xB08880`)<br>`EnemyGiantBoss::OnTakeDamage` (`0xB08D60`)<br>`BossHudTrap::OnBorn` (`0xAB6780`)<br>`GiantTrap::LocateOnTile` (`0xB215F0`)<br>`GiantTrap::CheckInBlockRange` (`0xB213E0`) | 巨型领袖延迟出场与大血条挂载、装置大血条代理、多格地块注册与方向碰撞体更新 |
| §3.3 | `BattleController::OnGiantBossHudUsed` (`0x662570`)<br>`UIController::_OnGiantBossHudUsed` (`0x1381B20`)<br>`UIEnemyGiantBossInfoPanel::Attach` (`0x1367750`)<br>`UIEnemyGiantBossInfoPanel::_SetLockedPosition` (`0x1368D00`)<br>`UIEnemyGiantBossInfoPanel::_UpdateInternal` (`0x136ADE0`) | 大血条绑定链路、位置锁定时禁用跟随与小头像、面板数据实时同步 |
| §4.1 / §4.2 | `Enemy::ChangeMotionMode` (`0xAE5490`)<br>`Enemy::ResetMotionMode` (`0xAEE580`)<br>`Enemy.HeightController::SetEnemyHeight` (`0xB10610`)<br>`Enemy.HeightController::SetEnemyHeightOffset` (`0xB10510`)<br>`Enemy.HeightController::SetEnemyLevitateOffset` (`0xB106A0`)<br>`Enemy.HeightController::OnTick` (`0xB102F0`)<br>`Enemy.States.LevitateState::OnEnter` (`0xB11230`)<br>`Enemy.States.LevitateState::get_abnormalFlagMask` (`0xB11CE0`) | 空地模式切换立即脱阻挡、高度控制器偏移与插值、浮空态入场流程与掩码 `2312` |
| §4.3 | `BounceEnemy::OnInit` (`0xAB7490`)<br>`BounceEnemy::BeginPull` (`0xAB7320`)<br>`InteractableBounceEnemy::ApplyForce` (`0xB24F40`)<br>`PropLikeEnemy::DoApplyModifier` (`0xB29570`)<br>`EnemyLikeNeutral::get_isEnemyLikeNeutral` (`0xB0A660`) | 弹射敌人拉扯清弹性材质、伤害蓄力弹射、机关化敌人过滤与中立化判定 |
