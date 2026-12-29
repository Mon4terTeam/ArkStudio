# 沙尘暴

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[特殊机制专题](./README.md) · [雷暴与落雷](./thunderstorm.md) · [月光](./moonlight.md) · [病害与田地](./polluted-area.md) · [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md) · [全量 ID 与名称速查表](../ID_LOOKUP.md)

「源石尘行动」、生息演算及多类风沙关卡中的**沙尘暴**（底层核心类 `StormManager`）继承自 `GlobalEnvSystem.EnvManager`，运行在全局环境事件总线体系下。基类 `GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`），子类实例字段自 `0x30` 起排布；当受风区域发生变化时，管理器通过 `GlobalEnvSystem.OnEnvChanged` / `OnEnvEvent` 向同预制体下的 `EnvEventExecutor`（如 `EnvEnableBuffToTargetsOnTile`、`EnvSceneEffectCoverTiles`、`EnvEffectToTile`）广播，由下游执行器落盘具体 Buff 与场景特效（初始化顺序与总线机制见 [全局 Buff、环境系统与符文](../stage/global-buff-and-runes.md)）。

![沙尘暴：风向解析、整行避风投影与差分广播](../diagrams/special-sandstorm.svg)

---

## 1. 玩法表现与核心边界

- **整行/整列下风向避风**：沙尘暴沿固定四向之一（上、右、下、左）席卷全图。在地图中放置具备挡风能力的装置（如「源石尘行动」中的土石结构，或生息演算中符合规则的特定建筑）后，该挡风体沿风向正后方直到地图边缘的整行或整列均进入避风状态，无遮挡格数上限。
- **挡风体自身格不被自己遮挡**：挡风体保护的是严格处于其下风向的格子，挡风体自己所在的格子仍处于沙尘暴中（除非上风向另有其他挡风体为其挡风），因此土石结构自身会持续受到沙尘暴侵蚀。
- **高台与普通障碍物不挡风**：高台地形本身不提供任何风沙遮挡；普通干员是否能挡风不取决于硬编码，而取决于关卡预制体白名单与模式校验器配置——在常规风沙关中仅放行指定装置，故普通干员不挡风。

---

## 2. 客户端底层实现

1. **初始化与风向确定（`Init`）**：
   - 以 `system.side` 初始化 `_targetOption`；若存在 `StormManager.Metadata`（由 `IGameMode.FetchEnvSystemMetaData` 注入，如生息演算 `SandboxV3BattleManager._FetchStormMgrMetadata`），提取其 `validator` 存入 `m_validator`。
   - **风向解析**：先调用 `BattleController.randomImp.Range(0, 4)` 生成默认随机四向（`0=UP, 1=RIGHT, 2=DOWN, 3=LEFT`）；若黑板包含 `"direction"` 键则覆写 `m_stormDirection`；若配置了 `_directionKey`，将最终风向写回黑板供节点读取。
   - 分配 `bool[height, width]` 二维网格 `m_tileInStormBefore` 与 `m_tileInStorm`，扫描全图通过 `_CharacterValid` 登记初始挡风体及其占据格集合至 `m_tileContainStormBlocker`，随后调用 `_UpdateTileStatus()` 完成首次风区计算，并读取黑板 `"level"`（默认 `0`）在 `_effectSettings` 中匹配全图风沙特效 `m_effect`。

2. **挡风体准入与全图风区计算（`_CharacterValid` & `_UpdateTileStatus`）**：
   - 挡风体准入由 `_CharacterValid(Character)` 结合 `_targetOption`（单位过滤选项）、`_trapTagWhiteList`（装置标签白名单）及模式注入的 `m_validator`（如生息演算 `_StormMgrCharacterValidator`）联合裁定，并通过 `_GetLocatedTiles` 收集其占据的网格集合存入 `m_tileContainStormBlocker`；`StormManager` 订阅 `ON_UNIT_BORN` 与 `ON_UNIT_FINISH` 动态维护该字典。
   - `_UpdateTileStatus()` 的三步计算逻辑如下：
     1. **快照并全图置风**：将上一帧 `m_tileInStorm` 拷贝至 `m_tileInStormBefore`，随后将全图所有格子的 **`m_tileInStorm[r, c]` 无条件置为 `true`**。该循环**完全不检查 `tile.isHighland`（高台）或普通障碍物**。
     2. **沿风向投射避风区**：遍历 `m_tileContainStormBlocker` 中每个挡风体的全部占据格 `pos`，调用：
        ```csharp
        MapUtil.GetGridPositionsAlongTheDirection(outList, pos, m_stormDirection, includePos: false);
        ```
        将 `outList` 中所有格子的 `m_tileInStorm` 置为 `false`。由于 `includePos` 明确传参 `false`，挡风体自身格不会被自身置为避风。
     3. **状态差分广播**：遍历全图筛选 `m_tileInStormBefore[r, c] != m_tileInStorm[r, c]` 的格子，调用 `GlobalEnvSystem.OnEnvChanged(tile, m_tileInStorm ? _inStormKey : _notInStormKey)`。若变更格上的单位属于 `m_tileContainStormBlocker`（含多格挡风体），则对其所有占据格执行 `Any` 判定——**只要任意一格处于风沙中即广播 `_inStormKey`，全部占据格都被上风向遮挡才广播 `_notInStormKey`**，随后一次性标记该单位全部占据格为已通知。

3. **状态未翻转格的事件补发（`_UpdateStormBlocker`）与数值解耦**：
   - 当新单位部署到某格时，若本次部署未导致该格 `m_tileInStorm` 与 `m_tileInStormBefore` 发生翻转，`_UpdateTileStatus` 的差分广播不会覆盖该格。`_UpdateStormBlocker(IBuildable)` 正是负责此场景的补发：取 `unit.rootTile` 后比较 `m_tileInStorm[r, c]` 与 `m_tileInStormBefore[r, c]`——**若二者不等（状态刚翻转，已由 `_UpdateTileStatus` 广播）则直接返回；仅当二者相等时向 `rootTile` 补发当前 `_inStormKey` 或 `_notInStormKey`**，保证新单位及时挂载对应环境 Buff。
   - **顺/逆风数值解耦**：`StormManager` 自身不修改攻速、移速或伤害数值，而是通过广播 `_inStormKey` / `_notInStormKey` 驱动同环境预制体下的 `EnvEnableBuffToTargetsOnTile`（挂载具体风沙 Buff）、`EnvSceneEffectCoverTiles` 与 `EnvEffectToTile`；节点层另提供 `Nodes.Rogue6StormDirectionCheck` 与 `Nodes.FilterByStormDirectionValue` 读取风向实现顺/逆风方向判定。

---

## 3. 系统摘要、核心字段偏移与参考源码索引

### 3.1 机制摘要

| 机制与核心类 | 底层架构与驱动方式 | 核心传播 / 结算规则 | 关键边界与解耦下游 |
|---|---|---|---|
| **沙尘暴**<br>`StormManager` | `GlobalEnvSystem.EnvManager`；单位进退场重算全图布尔网格 | 全图先置 `true`，再对合法挡风体沿风向以 `includePos = false` 将整行/列置 `false` | 高台与普通障碍物不挡风，挡风体自身格不被自己遮挡；顺/逆风数值由 `EnvEnableBuffToTargetsOnTile` 等下游结算 |

### 3.2 核心类型字段偏移

基类共享偏移：`GlobalEnvSystem.Behaviour` 持有 `system`（`0x18`）与 `m_map`（`0x20`），`EnvManager` 持有 `_metadata`（`0x28`）。

| 类型 | 偏移 | 字段名与用途说明 |
|---|---:|---|
| `StormManager` | `0x30` / `0x38` / `0x40` | `_inStormKey`、`_notInStormKey`、`_trapTagWhiteList (List<string>)`：风沙/避风广播键与挡风装置标签白名单 |
| `StormManager` | `0x48` / `0xB8` / `0xC0` | `_targetOption (TargetOptions, 0x70B)`、`_effectSettings`、`_directionKey`：挡风单位过滤、天气特效配置与风向黑板键 |
| `StormManager` | `0xC8..0xF8` | `m_tileContainStormBlocker`、`m_tileInStormBefore`/`m_tileInStorm (bool[,])`、`m_stormDirection`、`m_effect`、`m_validator` |

### 3.3 参考源码索引

以下字段偏移与 RVA 对应 PC 国服 2.8.01 [dump.cs](../assets/il2cpp/dump.cs)。

| 模块 | 类与方法（`2.8.01` RVA） | 机制要点 |
|---|---|---|
| 沙尘暴核心 | `StormManager::Init` (`0x8D8C40`)<br>`StormManager::_UpdateStormBlocker` (`0x8DA000`)<br>`StormManager::_UpdateTileStatus` (`0x8DA2F0`)<br>`StormManager::get_eventGroups` (`0x8DB000`)<br>`StormManager::_OnUnitBorn` (`0x8D9C80`)<br>`StormManager::_OnUnitFinish` (`0x8D9E80`)<br>`StormManager::_CharacterValid` (`0x8D9940`)<br>`StormManager::_GetLocatedTiles` (`0x8D9A50`) | 默认随机四向与 `"direction"` 覆写、挡风准入、`includePos=false` 整行/列避风投射、未翻转格事件补发与差分广播 |
| 沙尘暴玩法扩展 | `SandboxV3BattleManager::_FetchStormMgrMetadata` (`0xEAF910`)<br>`SandboxV3BattleManager::_StormMgrCharacterValidator` (`0xEB2D70`)<br>`Nodes.Rogue6StormDirectionCheck` (`0x11CCB50`)<br>`Nodes.FilterByStormDirectionValue` (`0x11C9810`) | 生息演算风沙挡风校验器注入与顺/逆风方向判定 ActionNode |
