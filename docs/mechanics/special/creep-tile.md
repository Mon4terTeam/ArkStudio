# 溟痕

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [病害与田地](./polluted-area.md) · [地图地块、SPFA 寻路与移动](../map/map-and-pathfinding.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

「愚人号」与「水月与深蓝之树」中的**溟痕**机制（底层核心类为 `CreepTile`）不经过 `GlobalEnvSystem` 统筹，客户端也不存在名为 `CreepManager` 的全局环境管理器。`CreepTile` 直接继承 `DynamicBuffTile -> BuffTile -> Tile`，作为独立地块实体以细胞自动机的方式自行执行源格门控、邻格蔓延、来向特效匹配与清除保护期管理（与「怀黍离」的全局连通域体系 [病害与田地](./polluted-area.md) 及半闲置河道玩法的 `HalfIdleLhkawaManager` 完全独立）。

![溟痕：独立地块触发、定向蔓延与净化保护期](../diagrams/special-creep-tile.svg)

---

## 1. 玩法表现与核心边界

- **源格被踩即停止向外蔓延**：干员站在已激活的溟痕格上，只要该干员满足阻断条件，就能阻止这一格继续向周围蔓延溟痕。
- **定向视觉蔓生与清除保护期**：溟痕向相邻可蔓延格扩散时，会呈现与传播来向匹配的蔓生动画；当溟痕被小车或清除技能净化、切回常态模式后，该地块会进入一段免疫保护期，期间不会立即被周边溟痕重新覆盖。

---

## 2. 客户端底层实现

`CreepTile` 直接继承 `DynamicBuffTile -> BuffTile -> Tile`，利用基类的 `_modeIndex`（常态 `_defaultMode` 与溟痕激活态 `_creepMode`）和 `_dynamicBuffs` 管理地块自身挂载的 Buff 与特效。

### 2.1 `OnTrigger()` 严格执行链路

```text
CreepTile.OnTrigger() (0xE46910)
 ├─ 1. _CheckTriggerable() ──▶ 返回 false 时直接 return（不执行基类触发与搜格）
 ├─ 2. Tile.OnTrigger(this)
 ├─ 3. _creepRange.FindTiles(this.mapPosition, m_cachedValidateTile[_ValidateTile])
 └─ 4. 若候选目标格数量 > 0：
      ├─ 遍历每个目标 CreepTile：
      │   ├─ 计算传播方向 dir = MapUtil.ParseDirection(targetPos - sourcePos)
      │   ├─ 先写入 target.m_switchDirection = dir  (target + 0x2B8)
      │   └─ 再调用 target.SwitchMode(_creepMode)   (触发 OnSwitchMode → _UpdateCreepEffects)
      └─ 在源格 worldPosition 播放音频 "ON_TILE_TRIGGER"
```

### 2.2 关键顺序与边界细节

- **源格先验门控**：`_CheckTriggerable()` 在扩散源格自身（`this`）上执行，结合当前模式是否处于 `_creepMode`、`m_creepProtectTime` 保护截止时间以及 `_stopCreepCharacterOption`（另支持符文覆写标记 `m_runeExtraCheck` 与阻挡阈值 `m_runeCheckBlockCnt`）校验本格是否允许向外扩散。一旦不通过，函数立即终止，基类 `Tile.OnTrigger()` 与范围搜索均跳过。
- **目标格过滤委托**：`OnTrigger()` 本身不维护去重集合，而是通过缓存委托 `m_cachedValidateTile` 将目标格的合法性、是否已处于 `_creepMode` 或是否正处保护期交由 `_ValidateTile` 在 `_creepRange.FindTiles` 阶段筛选。
- **先写来向再切模式**：对每个合法目标格，内联的 `_SwitchModeFromDirection` 必定**先写入 `target.m_switchDirection`**，**再调用 `target.SwitchMode(_creepMode)`**。这样当 `OnSwitchMode(_creepMode)` 触发 `_UpdateCreepEffects` 时，目标格就能准确按来向（`UP / RIGHT / DOWN / LEFT`）从 `_creepDirectionEffects` 中加权选取对应方向的蔓延特效。
- **清除保护期与局末统计**：当外部净化节点（`Nodes.SwitchDynamicBuffTileMode*`）将地块切回 `_defaultMode` 时，`OnSwitchMode` 记录 `m_creepModeStartTime` 并依据 `_creepProtectTime` 设置保护截止时间戳 `m_creepProtectTime`；战斗结束时 `CreepTileLogAbility._LogOnGameOver` 负责统计仍处于指定模式的溟痕格数量。

---

## 3. 系统摘要、核心字段偏移与参考源码索引

### 3.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **溟痕**<br>`CreepTile` | 独立 `Tile` 子类；地块 `OnTrigger` 细胞自动机 | 先验源格 `_CheckTriggerable`，再经 `_creepRange.FindTiles` 筛选邻格，先写 `m_switchDirection` 再切 `_creepMode` | 源格被合法干员踩住即终止扩散；切回常态触发 `_creepProtectTime` 保护期 |

### 3.2 核心类型字段偏移

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `CreepTile` | `0x1D8` / `0x1E0` (基类) | `_modeIndex (int)`、`_dynamicBuffs (TileBuffsAndEffectsPair[])`：常态与溟痕态切换索引及对应 Buff/特效 |
| `CreepTile` | `0x210` / `0x280` | `_stopCreepCharacterOption (TargetOptions, 0x70B)`、`_creepRange (Range)`：源格阻断单位过滤与蔓延搜索范围 |
| `CreepTile` | `0x288..0x298` | `_defaultMode`、`_creepMode`、`_creepProtectTime (float)`、`_creepDirectionEffects`：模式索引、保护时长与方向性特效表 |
| `CreepTile` | `0x2A8..0x2D0` | `m_creepModeStartTime`、`m_creepProtectTime (FP)`、`m_switchDirection`、`m_runeExtraCheck`/`m_runeCheckBlockCnt`、`m_cachedValidateTile` |

### 3.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| 溟痕蔓延与保护期 | `CreepTile::OnTrigger` (`0xE46910`)<br>`CreepTile::_CheckTriggerable` (`0xE46FC0`)<br>`CreepTile::_ValidateTile` (`0xE47600`)<br>`CreepTile::_TryCastOnTile` (`0xE47250`)<br>`CreepTile::_SwitchModeFromDirection` (`0xE471A0`)<br>`CreepTile::OnSwitchMode` (`0xE46850`)<br>`CreepTile::_UpdateCreepEffects` (`0xE473F0`)<br>`CreepTileLogAbility::_LogOnGameOver` (`0x1038B00`) | 源格阻断与保护期前置门控、`_creepRange` 搜索、先写 `m_switchDirection` 后切 `_creepMode` 与方向特效刷新 |
