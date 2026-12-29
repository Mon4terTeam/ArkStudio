# 特殊机制专题

> 基线版本：PC 国服 `2.8.01`（热更 `26-12-04` / 数据 `80.2.0`）
> 相关词条：[概览](../index.md) · [核心战斗系统架构](../ARCHITECTURE.md) · [特殊玩法模式覆写](../modes/README.md) · [术语表](../GLOSSARY.md)

本分区收录不属于常规七大核心战斗主干、但在特定关卡、环境或专项分析中具有独立底层逻辑的特殊机制词条。

## 已收录专题（按主题集群索引）

| 主题集群 | 专题词条 | 核心底层类 | 机制涵盖要点 |
|---|---|---|---|
| **视野与光照** | [视野与迷雾](./vision-and-fog.md) | `ViewRangeFogManager`<br>`Mainline12SightManager` | 生息演算视野迷雾与残余视野；主线 12 章《惊霆无声》视野差分与鉴定 |
| | [黑夜](./night-map.md) | `NightMapController` | 《长夜临光》黑夜地块掩码、视野扩展与城市霓虹 |
| | [月光](./moonlight.md) | `Act45SideManager` | 《无忧梦呓》月光四向旋转照射与月影之茧/干员阻光截断 |
| **地表蔓延与污染** | [高危污染](./high-risk-pollution.md) | `Mainline16Manager` | 主线 16 章《反常光谱》严重污染设施、高危污染与矿工游击队临时清除 |
| | [病害与田地](./polluted-area.md) | `PollutedAreaManager` | 《怀黍离》病害田地、水域连通域、阻流阀与泵站 |
| | [溟痕](./creep-tile.md) | `CreepTile` | 溟痕地块蔓延扩散、定向蔓生与清除保护期 |
| **气象与束流场域** | [沙尘暴](./sandstorm.md) | `StormManager` | 全图布尔网格、风向解析与挡风体下风向整行/列避风投影 |
| | [雷暴与落雷](./thunderstorm.md) | `LightningManager` | 周期定时选格、固定延迟预警与两趟引雷重定位 |
| | [重整束流](./reformed-flux.md) | `MagicCircuitController` | 《尘影余音》重整束流传导、干员折射与回音壁反射 |
| **全局能量机制** | [Fever 机制](./fever-system.md) | `FeverSystemManager` | Ave Mujica 联动全局 Fever 能量累积与爆发倒计时 |
| **底层动画专项** | [Spine 动画逻辑与 .skel 关键帧同步](./spine-animation-and-skel.md) | `SpineController`<br>`BakeMuzzleController` | Spine 3.8 `.skel` 二进制结构与 `useLazyLoad` 懒解码、30Hz 逻辑帧批处理与并行姿态/网格管线、`EventTimeline` 左开右闭区间与 `float32` 漂移边界、皮肤防漂移机制及实测数据 |

## 规划与候选主题

以下机制的底层类与资产已在客户端代码库中定位，可按需逐步扩充为独立词条：

| 方向 | 核心底层类 / 资产 | 涵盖要点 |
|---|---|---|
| **大型玩法模式特化** | `SandboxV3`、`Legion`、`CooperateGameMode` | 生息演算 V3、保全派驻与联机合作模式覆写（详见 [特殊玩法模式覆写](../modes/README.md)） |
| **活动专属环境与机制** | `Act38SideBattleManager`（烟花发射器狂欢时刻）、`HalfIdleLhkawaManager` 等 | 各类单活动或特定章节的独立环境控制器 |
