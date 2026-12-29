# 雷暴与落雷

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [沙尘暴](./sandstorm.md) · [重整束流](./reformed-flux.md) · [病害与田地](./polluted-area.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

极端天气与雷暴关卡中的**雷暴与落雷**（底层核心类 `LightningManager`）继承自 `GlobalEnvSystem.EnvManager`，运行在全局环境事件总线体系下。基类 `GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`），子类实例字段自 `0x30` 起排布；当落雷预警或正式落雷阶段触发时，管理器通过 `GlobalEnvSystem.OnEnvChanged` / `OnEnvEvent` 向同预制体下的 `EnvEventExecutor`（如 `EnvEffectToTile`、`EnvActionToTile`）广播，由下游执行器落盘预警圈特效、真实伤害、眩晕或充能效果（初始化顺序与总线机制见 [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md)）。

![雷暴与落雷：周期预警、两趟引雷重定位与同格叠加](../diagrams/special-thunderstorm.svg)

---

## 1. 玩法表现与核心边界

- **固定周期、两段式预警-落雷**：雷暴按固定周期触发，每次触发先选定若干落雷格并立即显示地面预警，经过固定预警延迟后才在目标格结算真实落雷效果（伤害、眩晕或充能等）。
- **引雷与避雷重定位**：在配置了后处理引雷规则的关卡中，落雷初始随机选格后会被避雷针、引雷装置或特定单位按范围与轮次拉走重定位。当多道落雷被吸引到同一避雷针格时，落雷列表不做去重，同一格在同一轮次可接收多次落雷事件叠加。

---

## 2. 客户端底层实现

1. **周期驱动与延迟协程（`OnTick` & `TryTriggerLightning`）**：
   - `Init` 从黑板初始化周期 `m_interval`、预警到伤害延迟 `m_delayToDamage`、单次最大目标格数 `m_tileCount` 及规则对象 `m_rule`。
   - `OnTick(FP deltaTime)` 推进 `PeriodicTimer m_intervalTicker`；到期时调用 `m_intervalTicker.Reset(m_interval, true)` 并立即进入 `TryTriggerLightning()`：
     1. 清空 `m_targeTiles`，调用 `m_rule.GetCandidateTiles(m_tiles, ref m_targeTiles, m_tileCount)` 产出目标落雷格；
     2. 立即调用 `EmitEvnet(_readyToLightningStatus)` 向全部目标格广播预警状态（驱动预警圈特效或预警 Action）；
     3. 通过 `AsyncUtil.InvokeFixedDelayGlobal(<TryTriggerLightning>b__17_0, (float)m_delayToDamage)` 开启全局固定延迟协程，并将句柄入队 `m_coroutines`（在 `OnEnvDestroy` 中统一回收）；
     4. 延迟到期后回调 `<TryTriggerLightning>b__17_0`，调用 `EmitEvnet(_lightningStatus)` 广播正式落雷事件。

2. **三大 `LightningRule` 选格策略**：

| 规则类 | 选格与重定位逻辑 | 典型用途 |
|---|---|---|
| `PriorityOrRandomRule` | 优先选取 `_prioritizedTargetId` 对应单位所在格，数量不足 `maxCount` 时从候选格 `rawTiles` 中随机补足 | 单一高优先级目标引雷 |
| `PriorityPairThenRandomRule` | 配置多组 `(targetIds, priority)` 按优先级降序依次选格，不足 `maxCount` 再随机补足 | 多档位优先目标选格 |
| `RandomThenPostprocessAttractRule` | 先随机抽取初始目标格，再串行执行 `FIRST_PASS` 与 `SECOND_PASS` 两轮 `_PostprocessAttract` 引雷重定位 | 避雷针、范围引雷与二次全局重定向 |

3. **两轮引雷重定位细节（`RandomThenPostprocessAttractRule._PostprocessAttract`）**：
   - **在场单位 5 项过滤**：清空 `PriorityQueue<AttractSource> m_attractSource` 后遍历 `BattleController.unitManager` 全部单位，同时满足以下条件才入队：
     1. `m_attractPairs.TryGetValue(unit.id, out pair)` 命中；
     2. `pair.pass == pass`（`FIRST_PASS = 0` 或 `SECOND_PASS = 1`）；
     3. 单位有效性前置检查通过；
     4. `unit.alive == true`；
     5. `!unit.isDummy`（排除傀儡/占位假体）。
   - **三种引雷范围模式（`AttractRangeType`）**：枚举 `m_attractSource` 匹配当前 `result` 列表中的初始落雷格 `tile`，命中则写入映射 `redirectMap[tile] = unit.rootTile`：
     - `CONST (0)`：按 `pair.rangeId` 从 `RangeDB.instance` 取模板，依 `unit.direction` 旋转（`GridPosition.RotateVector`）并偏移至 `unit.gridPosition` 后检查覆盖；
     - `ATTACK_RANGE (1)`：将单位强转为 `Character`，校验 `hasRangeToShow` 后取 `character.rangeToShow`（`IDrawableRange`），以 `CheckTargetIn(tile)` 判定；
     - `GLOBAL_RANGE (2)`：将 `result` 中所有落雷格全部重定位至 `unit.rootTile`。
   - **覆写、串行与不去重边界**：
     - **同 `pass` 内后者覆写前者**：重定位表使用 `Dictionary<Tile, Tile>.set_Item` 写入，同一 `pass` 中若多个引雷源覆盖同一初始格，按 `PriorityQueue` 枚举顺序后遍历到的引雷源会覆盖先前写入的目标格；
     - **同 `pass` 不链式传递，跨 `pass` 串行递进**：同一 `pass` 全部扫描完毕后才统一改写 `result`，随后将改写后的 `result` 直接作为 `SECOND_PASS` 的输入；
     - **回写不去重与同格多倍结算（实机已证）**：写回逻辑依次执行 `result.Remove(origTile); result.Add(targetTile);`，**不检查 `targetTile` 是否已存在于 `result`**。实机使用 `env_v073_xb2_weather_lightning` + `trap_550_xb2ltr`（引雷针）验证，当单轮有 2 道随机落雷落入引雷范围时，`m_targeTiles` 字面保留重复项 `[(5,1), (3,2), (3,2)]`，`+90f`（`3.0s`）后下游 `EnvActionToTile` **不做去重**，同帧对邻格干员连续结算 **2 次 `900 PURE` 真实伤害（合计 `1800`）**。
     - **跨两趟引雷的字典折叠边界（实机新发现）**：由于每趟 `_PostprocessAttract` 均以 `Dictionary<Tile, Tile> redirectMap[origTile] = targetTile` 记录映射并执行 `foreach (kv in redirectMap) { result.Remove(kv.Key); result.Add(kv.Value); }`，当 **`FIRST_PASS`**（如全局引雷 `trap_614_xb2oltr`）先将 `k` 道候选落雷合并为 `k` 个相同坐标 `X` 后，若 **`SECOND_PASS`**（如 `trap_550_xb2ltr`）覆盖了 `X`，`k` 个重复 `X` 在 `redirectMap` 中会被折叠为**单一键 `X → R`**，最终仅挪走 **1 道**落雷至 `R`，剩余 **`k - 1` 道仍留在 `X` 处叠加**（实测 `[(3,4),(3,4),(3,4)] → [(3,4),(3,4),(3,2)]`）。
   - *注*：`ChainLightningEffectBehaviour` 与 `ChainLightningHitBehaviour` 属于投射物（`Projectile.Behaviour`）链式弹射组件，不归 `LightningManager` 管辖。

---

## 3. 系统摘要、核心字段偏移与参考源码索引

### 3.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **雷暴与落雷**<br>`LightningManager` | `GlobalEnvSystem.EnvManager`；`PeriodicTimer` + `AsyncUtil` 固定延迟协程 | `LightningRule` 选格 → 立即广播预警 → 延迟 `m_delayToDamage` 后广播落雷 | `_PostprocessAttract` 分两轮重定位；同 `pass` 后者覆写前者，写回 `Remove+Add` 不去重 |

### 3.2 核心类型字段偏移

基类共享偏移：`GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`）。

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `LightningManager` | `0x30` / `0x38` / `0x48` | `_readyToLightningStatus`、`_lightningStatus`、`_rule (SerializedLightingRule)`：预警/落雷状态键与选格规则 |
| `LightningManager` | `0x50..0x68` | `m_intervalTicker (PeriodicTimer)`、`m_tiles`、`m_targeTiles`、`m_effect`：周期计时器、候选格与目标格列表 |
| `LightningManager` | `0x78..0x90` | `m_tileCount (int)`、`m_interval (FP)`、`m_delayToDamage (FP)`、`m_coroutines (Queue<CoroutineId>)`：数量、周期、预警延迟与延迟协程队列 |

### 3.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| 雷暴与两趟引雷 | `LightningManager::OnTick` (`0x8A3D70`)<br>`LightningManager::TryTriggerLightning` (`0x8A3E70`)<br>`RandomThenPostprocessAttractRule::_PostprocessAttract` (`0x8AC7C0`)<br>`LightningManager::Init` (`0x8A3510`)<br>`LightningManager::EmitEvnet` (`0x8A3310`)<br>`LightningManager::<TryTriggerLightning>b__17_0` (`0x8A4090`) | `PeriodicTimer` 触发、预警与延迟落雷两段式协程、两轮引雷重定位及同格不去重叠加 |
