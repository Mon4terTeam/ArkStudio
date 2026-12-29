# 明日方舟全量关卡功能机制盘点与自定义地图适配架构提案

> **文档状态**：**仅研究报告与架构方案提案（未实施，零引擎/SDK 代码改动，待讨论拍板）**  
> **数据基准**：PC 客户端 2.8.01 现网资源（Catalog `26-11-22-02-54-32-24526330--08bcf621cb371a05823aed72`）、`analysis/il2cpp/dump.cs`（51,530 类型）、`analysis/hotupdate/current/client_data/*.json`、`AB/Windows/battle/prefabs/[uc]*.ab`、`AB/Windows/scenes/` 与 `ark-battle/state/historical_ab/`（含 `act47side` 未许之地等已轮换活动场景）。  
> **配套原始实测数据**：
> - [`levels_scan.json`](../state/mechanics_audit/levels_scan.json) — 3,101 个现网官方关卡全量解码扫描
> - [`il2cpp_tiles_controllers.json`](../state/mechanics_audit/il2cpp_tiles_controllers.json) — IL2CPP `Tile` / `Tile.Behaviour` / `TileDynamicPositionController` 与 `CustomMapSystem` 耦合深潜
> - [`il2cpp_env_globalbuffs.json`](../state/mechanics_audit/il2cpp_env_globalbuffs.json) — IL2CPP `GlobalEnvSystem` / `GlobalBuff` / 控制器 / Shader 全局变量耦合深潜
> - [`scene_ab_components.json`](../state/mechanics_audit/scene_ab_components.json) — 2,709 个 `.unity` 场景 `.ab` 的 `MonoBehaviour` 全量审计（`0` 未解析脚本）

---

## 执行摘要：改变架构判断的 4 个核心实测结论

在深入扫描全游戏 3,101 个关卡、2,709 个 `.unity` 场景和 51,530 个 IL2CPP 类型后，我们得到了四个**彻底推翻直觉假设**的实证结论：

1. **玩法逻辑 0% 锁死在 `.unity` 场景中（`0 / 29`）**：全游戏 2,709 个场景里出现的全部 **29 个玩法地块 `MonoBehaviour` 脚本**（`BuffTile`、`CastTile`、`CreepTile`、`ReedTile`、`IceTile`、`IceCornerTile`、`GravityButtonTile`、`DynamicBuffQuickSandTile`、`DynamicBuffWoodrdTile`、`WordTile`、`ReplaceTile`、`UpdateTileHeight` 等）全部独立打包在全局共享包 `battle/prefabs/[uc]tiles.d4e70e.ab`（124 个 prefab）中。只要 `LevelData` 声明对应 `tileKey`，`Map.ImportData()` 会原生实例化全部玩法逻辑，**与宿主场景完全无关**。
2. **现代活动控制器高度解耦且零 `stageId` 硬编码（`79 / 91` 零场景视觉耦合）**：从 `act25side` 到最新 `act56side`、以及主线 12~17 章，官方已统一迁移到 `GlobalEnvSystem` 架构（`battle/prefabs/[uc]envsystems.ecd9bd.ab` 共 **91 个 prefab**，驱动 **80 个 `EnvManager`** 与 **23 个 `EnvEventExecutor`**），主激活路径是通过 `LevelData.runes[]` 中的 `env_system_new`（`LGlobalEnvSystem`）声明加载。全量 91 个环境系统中，**仅 12 个**带有任何视觉/场景耦合标记。
3. **最复杂的“现实之上六百米”浮力地块（`act47side` 未许之地）在场景里没有一行浮力逻辑脚本**：实测 `level_act47side_{02,08,ex08}.ab` 后确认，浮力地块 `tile_balloon` / `tile_balloon_fbd` 只是**最普通的基类 `Torappu.Battle.Tile`**；整个浮力平衡、升降动画、对空阻挡切换、干员状态快照重建、二阶段地面溶解全部封装在全局共享的 **`env_038_act47side.prefab`**（9 个组件）中——且该控制器甚至在现网肉鸽 **`ro6`（`level_rogue6_4-1` / `level_rogue6_4-1_dlc1`）中直接复用运行**！自定义地图适配它**不需要**借用 `act47side` 宿主场景，只需要在表现层打通两处 C++ 缺口（`GAP-1` 动态块样式支持 + `GAP-2` 溶解/隐藏与可选 `_DissolveClip`）。
4. **真正的“场景硬耦合”高度收敛在极少数渲染控制器上（仅 11 个脚本）**：在 2,709 个场景的 89 个脚本中，排除 23 个引擎样板脚本、29 个 `[uc]tiles` 玩法脚本、12 个通用渲染/雾效/后处理脚本与 14 个非标准模式/奇象巡展启动器后，**真正与关卡机制耦合的场景独占视觉脚本仅有 11 个**——核心就是 4 类可复用渲染子系统：
   - **水体渲染**：`HGSceneWaterEffect`（528 场景）、`HGSceneTileWaterEffect`（71 场景）——*其中 `HGSceneWaterEffect` 已在现有引擎 `special_surfaces.cpp` 实现零宿主动态挂载！*
   - **光照/夜战/污染遮罩相机**：`HighlightCamera`（84 场景）、`HighlightTile`（32）、`HighlightPolluteTile`（26）、`CollectCertainObjsInScene`（26）——*已有 `env_lighting_bridge.cpp` 桥接，仅差零宿主动态创建相机！*
   - **战争迷雾相机**：`FogCamera`（93 场景）、`FogTile`（88 场景）
   - **极少数专属视觉模拟**：`HGGlobalWindController` + `SceneShellGrass`（`act56side` 9 场景）、`SceneFluidSimulation`（`act42side`/`act54side` 4 场景）

---

## 第 1 节：全游戏机制盘点总览（精确实测数据）

### 1.1 四路扫描实测汇总表

| 统计维度 | 实测精确数值 | 数据来源与说明 |
|---|---:|---|
| 现网官方关卡解码总数 | **3,101 / 3,101**（`0` 失败） | `resources.sqlite` 全部关卡 FlatBuffers（剔除 2 个元数据文件 `enemy_database098f42`、`levels_meta`） |
| 覆盖系列总数 | **83 现网 + 90 历史仅表 + 124 场景池** | 覆盖全部 33 期现网 `act*side` + 12 期已轮换历史 `act*side` + 早期 `a001`/`act*d*` + 主线 `main_00..17`/`hard` + 肉鸽 `ro1..6` + 生息 `sandbox_1..2` + 危机合约 + 保全 + 剿灭 + 悖论模拟 |
| 现网关卡出现 `tileKey` | **95**（89 功能/特化 + 6 基础） | 基础 6 键：`tile_road`, `tile_floor`, `tile_wall`, `tile_forbidden`, `tile_start`, `tile_end` |
| `stage_table.TileInfo` 官方定义 | **96**（其中 19 仅见于历史/TileInfo） | 现网 95 ∪ TileInfo 96 = **114** 个 `tileKey`（含 18 个未进 TileInfo 的现网地块，如 `tile_act48side`/`tile_ristar_road*`/`tile_creep*`/`tile_pollution_*`） |
| `[uc]tiles.d4e70e.ab` 预制体 | **124**（123 地块 + 1 `edge` 阻挡边） | 覆盖 **120** 个去重内部 `_tileKey`（`tile_alchemy_wall`/`tile_characterf`/`tile_acempty` 复用配对 `_tileKey`）+ `edge.prefab`（`BlockedEdge`） |
| IL2CPP `Tile` / `Behaviour` / `TileGraphic` | **24 / 8 / 4** | 24 = `Tile` + 23 子类；8 = `Tile.Behaviour` + 7 子类；4 = `TileGraphic` + 3 子类；另有 9 `ITileListener`、13 `ITileBuildableChecker`、1 `IDynamicPositionDeltaProvider`、1 `IConveyorTileVelocitySource` |
| `[uc]envsystems.ecd9bd.ab` 环境系统 | **91 prefab**（**32** 现网符文实装） | 背后由 **80** 个 `GlobalEnvSystem.EnvManager` 子类 + **23** 个 `GlobalEnvSystem.EnvEventExecutor` 子类构成；仅 **12/91** 存在视觉/场景耦合标记 |
| `[uc]globalbuffs.685268.ab` 全局 Buff | **990 prefab**（**22** C# 类） | 21 个具体子类 + 1 个抽象基类 `AbstractBindingTileGlobalBuff`（952 基类 + 38 特化）；现网 `level.globalBuffs[]` 出现 **19** 种，`runes[env_gbuff_new*]` 出现 **26** 种；`buff_table.json` 共 115 条 |
| `[uc]dynamicabilities.29fae2.ab` 动态能力 | **208 prefab** | 541 个组件 100% 精确解析（`TargetValidator` 66、`AuraAbility` 56、`PassiveBuffAbility` 47 等） |
| 预设装置与召唤物（`trap_*`/`token_*`） | **312 现网放置** / **975 全表** | `character_table` + `token_table` 共 975 个，其中 312 个直接出现在现网 `predefines`/`hardPredefines`，其余 663 个（含已轮换活动装置）完整建档 |
| 关卡符文（`runes` / `optionalRunes`） | **69** / **31**（**32** `BasicLevelRune` 类） | 含 `env_system_new`（480 关）、`env_gbuff_new`（75 关）、`env_gbuff_new_with_verify`（45 关）、`map_tile_blackb_assign`（33 关）等 |
| 波次动作类型（`ActionType`） | **12 种**（`hiddenGroup` 688 关） | 含 `ACTIVATE_PREDEFINED`（783 关）、`PLAY_OPERA`（48 关）、`TRIGGER_PREDEFINED`（10 关）、`BATTLE_EVENTS`（13 关）、`WITHDRAW_PREDEFINED`（16 关）等 |
| 其他关卡级元数据 | `mapData.effects`=**0** / `tags`=**19** / `blockEdges`=**72** 关 | `options.configBlackBoard` 含 **77** 种键；`operaConfig` **58** 关（**21** 个 `OperaNode`）；`branches` **940** 关；`extraRoutes` **915** 关；`cameraPlugin` **6** 个 AB（现网 2 关）；`level_script_table` **3** 关（`act44side_sp01..03`）；`GameModeType` **27** 种（26 特化子类 + `DEFAULT`） |
| `.unity` 场景 `.ab` 审计 | **2,709 场景**（`124` 系列，`0` 未解析） | 2,654 Windows + 3 历史 Windows `act47side` + 52 历史 Android（1 文件损坏：`level_act18d0_06.ab`）；89 个去重脚本 = 23 样板 + 29 `[uc]tiles` + **37 场景独占**（仅 **11** 个机制耦合视觉脚本） |
| Shader 全局变量与常量 | **68 `ShaderStrings`** / **86 `_HG*`** | 覆盖 11 个渲染子系统；`ArkCustom/SceneRealtimeLights` 当前 `VS 2/21`、`PS 21/21`（紧贴 WineD3D DX11 `<=21 $Globals` 硬件红线） |

### 1.2 我方现有引擎与 SDK 能力基线（实测现状）

在讨论新架构前，先对齐当前仓库**已经具备**与**尚未打通**的边界（基于 `ark-battle/native/` 与 `ark-battle/tools/custom_map_kit/` 源码核查）：

- **C++ `battle.cpp` (`LoadSandboxLevel` / `ApplySandboxLevelOverrides`)**：已使用 `JsonConvert.DeserializeObject(json_text, typeof(Torappu.LevelData))` 整包反序列化 `custom_level.json`！这意味着 `Torappu.LevelData` 上的**所有官方字段**（`runes`、`globalBuffs`、`mapData.tags`/`blockEdges`/`effects`、`options.configBlackBoard`、`predefines`、`branches`、`operaConfig`、`cameraPlugin`、`waves[].actions[]`）**底层 C++ 已经原生可承接**，且沙盒覆盖层已支持追加/替换 `globalBuffs`。
- **Python SDK `level_builder.py` (`CustomLevelBuilder`)**：目前仅支持基础地块、`TILE_DEFAULTS`/`TILE_BLACKBOARD_DEFAULTS`（少量 A/B 类）、`link_portal_pair`、`add_trap` 与基础 `SPAWN` 波次；`to_level_dict()` 仍把 `globalBuffs`、`runes`、`optionalRunes`、`mapData.tags`/`blockEdges`/`effects`、`branches`、`operaConfig`、`cameraPlugin` 硬编码输出为 `None`，`from_stage()` 也尚未搬运这些字段。
- **C++ `CustomMapSystem` (`native/custom_map/`)**：
  - 已具备：`Map.ImportData` 钩子原生实例化 124 个 `[uc]tiles`；`has_vanilla_effect` 自动识别与 `+0.004u` 防遮挡；部署格 `MeshTileGraphic` 高亮；`dynamic_tiles.cpp` 对 `tile_balloon*` 的 6 面体独立块与 `RefreshDynamicTransformAnchors`；`special_surfaces.cpp` 的零宿主 `AttachDynamicWaterEffect`（24-bit Depth RT）；`env_lighting_bridge.cpp` 对宿主 `HighlightCamera`/`FogCamera` 的 `_HGHighlightMap` 桥接。
  - 已知 7 处明确缺口（`GAP-1` ~ `GAP-7`，详见第 5.1 节）。
- **C++ `CustomStageSystem` (`native/custom_stage_system.cpp`)**：引擎内其实**已有一套现成的 30Hz 确定性自定义关卡机制控制器**，支持 `StageZoneDef`（固定格/半径/跟随单位动态区域 + 零 JS 原生引用计数 `zone_buffs` + `Tile.RewriteOptions`/`RestoreOptions` 与 `Map.UpdatePassableMap`/`UpdateRoutes`）、`StageLinkDef`（区域连线与延迟传递）、`StageMeterDef`（关卡槽/阈值触发）与帧确定性 `Schedule` 队列，可与 QuickJS-NG 联动。

---

## 第 2 节：全量活动与常驻玩法机制全景一览表

> **场景耦合度图例**：`T0` = 纯 `LevelData` + `[uc]tiles`/`[uc]traps` 即可运行（零场景脚本）；`T1` = 需额外加载 `[uc]envsystems`/`[uc]globalbuffs`/`MapTags`/`Opera`（仍零场景脚本）；`T2` = 逻辑可移植，但视觉依赖可复用场景渲染控制器（如 `HighlightCamera`/`HighlightPolluteTile`/`FogCamera`/`HGSceneTileWaterEffect`）或命名场景节点（`MapSubGraphicHolder` / `Act48SideManager`）；`T3` = 强依赖专属相机双屏编排、`LevelScript` 或特殊模式 `GameMode`/专属 UI。  
> **状态标注**：`现网` = PC 2.8.01 实测解码关卡；`历史` = 关卡 AB 已轮换下线，基于 `stage_table`、`character_table`、`[uc]tiles`、`[uc]envsystems` 及 `historical_ab` 场景实测交叉验证。

### 2.1 早期活动与故事集（`a001` / `act3d0` ~ `act18d3` / `act*mini`）

| 系列 ID | 官方中文名 | 状态(关/景) | 核心功能地块 | GlobalBuff / EnvSystem | 代表装置 (`trap_*`) | 场景耦合组件 | 评级 |
|---|---|---:|---|---|---|---|:-:|
| `a001` | 骑兵与猎人 | 现网(12/12) | `tile_corrosion`, `tile_grass`, `tile_hole` | 无 | `trap_001_crate`(障碍物) | 无（仅 `BuffTile`） | T0 |
| `act3d0` | 火蓝之心 | 现网(18/18) | `tile_volspread`(岩浆喷射), `tile_deepwater`, `tile_telin/out`, `tile_grass` | `mapData.tags:["water"]` | `trap_001_crate` | 无（`CastTile` 在 `[uc]tiles`） | T0 |
| `act5d0` | 喧闹法则 | 现网(18/18) | `tile_telin/out`, `tile_healing`, `tile_fence`, `tile_hole` | 无 | `trap_008_farm`(指挥终端), `trap_009_battery`(便携式补给站) | 无 | T0 |
| `act9d0` | 生于黑夜 | 现网(15/15) | `tile_bigforce`, `tile_telin/out`, `tile_flystart`, `tile_hole` | 无 | `trap_002_emp`(震撼装置), `trap_013_blower`(源石流发生装置) | 无 | T0 |
| `act11d0` | 沃伦姆德的薄暮 | 现网(20/20) | `tile_telin/out`, `tile_healing`, `tile_hole`（2 关含 `hardPredefines`） | 无 | `trap_014_tower`(L-44"留声机"), `trap_001_crate` | 无 | T0 |
| `act12d0` | 密林悍将归来 | 现网(18/18) | `tile_wooden_wall`, `tile_grass`, `tile_defup` | 无 | `trap_015_tree`(巨蕈), `trap_016_peon`(罗德岛临时雇员) | 无 | T0 |
| `act13d5` | 玛莉娅·临光 | 现网(17/17) | `tile_infection`, `tile_volcano`, `tile_healing`, `tile_telin/out` | 无 | 12 种（`trap_007_ballis` 弩炮、`trap_010_frosts` 源石冰晶、`trap_006_antidr` 等） | 无 | T0 |
| `act15d0` | 孤岛风云 | 现网(17/17) | `tile_telin/out`, `tile_fence`, `tile_hole` | 无 | `trap_025_prison`(禁锢装置), `trap_001_crate` | 无 | T0 |
| `act16d5` | 画中人 | 现网(19/19) | `tile_yinyang_road/wall`(晦明之印), `tile_yinyang_switch`(朝暮之印) | 无 | `trap_026_inverter`(改良型二踢脚) | 无（`DynamicBuffTile`） | T0 |
| `act18d0` | 遗尘漫步 | 现网(17/17) | `tile_telin/out`, `tile_flystart`, `tile_fence` | 无 | `trap_037_airsup`(可移动战术机库) | 无 | T0 |
| `act18d3` | 覆潮之下 | 现网(18/18) | `tile_telin/out`, `tile_hole`, `tile_flystart` | 无 | `trap_038_dsbell`(应急救治设施), `trap_039_dstnta`(子代) | `HGSceneWaterEffect`(18) | T0 |
| `act17d0` | 源石尘行动 | 历史(0/0,表25) | 联动源石尘沙暴/墙体机制 | 历史轮换 | 源石尘防暴/沙暴装置 | 无现网场景 | T0-1 |
| 故事集群 | `act4d0`/`act6d5`/`act7d5`/`act10d5`/`act13d0`/`act15d5` + `act7mini`~`act21mini` | 历史(共21期,景7) | 复用各期经典功能地块（`act16mini` 含 `CastTile`，`act19mini` 含 `UpdateTileHeight`/`BlockedEdge`，`act21mini` 含 `GravityButtonTile`） | 复刻同期 `EnvSystem`/装置 | 复用对应主题 `trap_*` | 0 个独占视觉脚本 | T0-1 |

### 2.2 全量 `act12side` ~ `act56side` SideStory 机制全景表（全部 45 期无遗漏）

| 系列 ID | 官方中文名 | 状态(关/景) | 核心功能地块 | EnvSystem / GlobalBuff / 特殊配置 | 核心装置 (`trap_*`) | 场景耦合组件 | 评级 |
|---|---|---:|---|---|---|---|:-:|
| `act12side` | 多索雷斯假日 | 现网(24/24) | `tile_deepsea`(深水区), `tile_deepwater`, `tile_telin/out`, `tile_healing` | `mapData.tags:["water"]`, `operaConfig`(11关: `screen_submerged_start`) | `trap_042_tidectrl`(涨潮控制), `trap_040_canoe`(水上平台), `trap_041_fcanon`(风筝), `trap_046_oxygen`(镀膜) | `HGSceneWaterEffect`(23) | T1-2 |
| `act13side` | 长夜临光 | 现网(25/25) | `tile_smog`, `tile_defbreak`, `tile_bigforce`, `tile_healing` | `globalBuffs:["night_map_default"]`, `mapData.tags:["night"]` (`NightMapController`) | `trap_048_neonlamp`(城市霓虹), `trap_049_candle`(骑士之徽) | `HighlightCamera`(25), `HighlightTile`(25) | T2 |
| `act14side` | 风雪过境 | 现网(18/18) | `tile_icestr`(冰面), `tile_icetur_{lb,lt,rb,rt}`(转角冰面) | 波次 `TRIGGER_PREDEFINED` 控制暴风雪风向 | `trap_050_blizzard`(暴风雪), `trap_001_crate` | 无（`IceTile`/`IceCornerTile` 在 `[uc]tiles`） | T0 |
| `act15side` | 将进酒 | 现网(17/17) | `tile_telin/out`, `tile_fence` | 敌方分裂/次数盾机制为主 | `trap_056_sfsuifire`(丹田) | `HGSceneWaterEffect`(9) | T0 |
| `act16side` | 吾导先路 | 现网(17/17) | `tile_telin/out`, `tile_hole`, `tile_flystart` | 弹药/甜品过载机制 | `trap_057_wpnsts`(“冰淇淋机”) | 无 | T0 |
| `act17side` | 愚人号 | 现网(28/28) | `tile_creep`, `tile_creepf`(溟痕), `tile_infection`, `tile_healing` | `env_gbuff_new:["heal_scale"]` | `trap_060_bouncy`(圣徒之手), `trap_061_creep`(溟痕) | `HGSceneWaterEffect`(6)（`CreepTile` 在 `[uc]tiles`） | T0 |
| `act18side` | 尘影余音 | 现网(18/18) | `tile_magic_circle`, `tile_magic_circle_h`(谐振器) | `globalBuffs:["character_in_magiccircuit_env"]`, `mapData.tags:["magiccircuit"]` (`MagicCircuitController`) | `trap_062_magicstart`(“低音号”), `trap_063_magicturn`(回音壁), `trap_064_magiccircle`(谐振器) | `HGSceneWaterEffect`(18) | T1 |
| `act19side` | 绿野幻梦 | 现网(19/19) | `tile_bigforce`, `tile_infection`, `tile_hole` | 动力装甲骑乘体系 | `trap_075~078_{bgarmn,bgarms,rmtarmn,rmtarms}`(4种动力装甲) | 无 | T0 |
| `act20side` | 理想城：长夏狂欢季 | 现网(25/25) | `tile_hole`, `tile_telin/out`, `tile_flystart` | `Act20SideGameMode`（自走车改装配件） | `trap_080_garage`(自走车出发点), `trap_081_turngear`(自走车单行道) | `HGSceneWaterEffect`(25) | T1 |
| `act21side` | 叙拉古人 | 现网(29/24) | `tile_infection`, `tile_defup`, `tile_hole` | `branches` 肃清时刻触发 | `trap_092_vgctrl`(复仇黑手) | 无 | T0 |
| `act22side` | 照我以火 | 现网(18/18) | `tile_reed`, `tile_reedf`, `tile_reedw`(芦苇丛), `tile_mire`(沼泽) | `map_tile_blackb_assign` / `add` | `trap_098_mire`(沼泽控制) | `HGSceneWaterEffect`(18)（`ReedTile` 在 `[uc]tiles`） | T0-1 |
| `act23side` | 登临意 | 现网(18/18) | `tile_stairs`(云梯), `tile_passable_wall`, `tile_passable_wall_forbidden`(玉门天灾工事) | `mapData.blockEdges`(18关) | `trap_097_hstone`(城防路障), `trap_103_ymdgct`(地形增伤控制) | 无（`UpdateTileHeight`/`BlockedEdge` 在 `[uc]tiles`） | T0-1 |
| `act24side` | 落叶逐火 | 历史(0/0,表27) | 联动怪物猎人地形/桶爆弹 | 历史轮换（`type=30`） | 联动狩猎装置 | 无现网场景 | T1 |
| `act25side` | 孤星 | 现网(29/27) | `tile_grvtybtn`(重力感应机关), `tile_ristar_road`, `tile_ristar_road_forbidden` | `env_006_act25side_extra` (`Act25SideExtraManager`), `tags:["act25side_extra"]` | `trap_121_gractrl`(重力) | 无（`GravityButtonTile` 在 `[uc]tiles`） | T1 |
| `act26side` | 空想花庭 | 现网(18/18) | `tile_woodrd`(临时步道, `DynamicBuffWoodrdTile`) | `mapData.blockEdges`(17关) | `trap_117_ltstat`(圣像), `trap_118_rockfl`(塌落墙垣), `trap_119_rdrepair`(备用木材), `trap_120_rdblock`(木篱) | 无（需修 `GAP-3` `IsPitKey`） | T0-1 |
| `act27side` | 火山旅梦 | 现网(27/27) | `tile_act27side`（含 `mapeff_pool_outline_01`） | `env_007_act27side` (`Act27SideBattleManager`), `gb:["act27sisde_enemy_global_buff"]`, `Act27SideGameMode`, `tags:["27sideday/night"]` | `trap_122_stmpq`(景观喷泉), `trap_123_stmbot`(水汽汽水瓶), `trap_018_bomb`, `trap_053_airbomb` | `HGSceneTileWaterEffect`(27) | T1-2 |
| `act28side` | 不义之财 | 现网(17/17) | `tile_volcano`, `tile_hole`, `tile_telin/out` | 弹药/废热控场 | `trap_124_eradio`(废热喷口) | 无 | T0 |
| `act29side` | 崔林特尔梅之金 | 现网(25/25) | `tile_telin/out`, `tile_hole` | `env_008_act29side_audio_type_switcher` (`Act29SideManager`), `blockEdges`(23关) | `trap_134_condtr`(调谐节点), `trap_135_portlent`(湮灭之相), `trap_136_portlexi`(创生之相) | `HGSceneTileWaterEffect`(9), `HGSceneWaterEffect`(6) | T1 |
| `act30side` | 银心湖列车 | 现网(17/17) | `tile_telin/out`, `tile_hole` | 暴风雪/寒冷升温体系 | `trap_050_blizzard`(暴风雪), `trap_137_winfire`(紧急供暖器), `trap_138_winstone`(点火石) | 无 | T0 |
| `act31side` | 怀黍离 | 现网(24/24) | 常规格 + 动态污染状态（注：`tile_pollution_*` 用于 `ro3`/主16） | `env_010_act31side_pollute` (`PollutedAreaManager` + `EnvPolluteTileExecutor`) | `trap_139_dhtl`(阻流阀), `trap_140_dhsb`(泵站), `trap_146_dhdcr`(天桩) | `HighlightCamera`(24), `HighlightPolluteTile`(24), `CollectCertainObjsInScene`(24), `HGSceneWaterEffect`(24) | T2 |
| `act32side` | 水晶箭行动 | 历史(0/2,表26) | 联动彩虹六号二期墙体/视野机制 | 历史轮换 | 联动战术装置 | 仅 `BuffTile`(1) | T1 |
| `act33side` | 巴别塔 | 现网(24/24) | `tile_merope`, `tile_rarope`(接驳地块/稳固铁链) | `env_012_act33side` (`Act33SideManager`) | `trap_147_spblls`(巫术弩炮), `trap_148_amblls`(幽影门扉) | 无 | T1 |
| `act34side` | 生路 | 现网(18/18) | `tile_creep`, `tile_creepf`(溟痕) | `operaConfig`(1关: `cannon_fire`/`kill_all`) | `trap_061_creep`(溟痕), `trap_155_aegiret`(航道信标), `trap_156_dsshell`(赘生甲壳), `trap_157_bounc2`(小帮手) | `HGSceneWaterEffect`(18) | T0-1 |
| `act35side` | 太阳甩在身后 | 现网(23/23) | `tile_infection`, `tile_hole`, `tile_telin/out` | `env_017_act35side` (`Act35SideBattleManager` + `Act35SideGemsTileBuildableChecker`) | `trap_181_sgray`(结晶消除桩), `trap_182_sglink`(纯净结晶) | `HGSceneTileWaterEffect`(23) | T1-2 |
| `act36side` | 泰拉饭 | 历史(0/2,表25) | 联动迷宫饭烹调机制 | `act36side_enemy_global_buff` 等 2 个 `[uc]globalbuffs` | 迷宫饭烹调装置 | `HGSceneWaterEffect`(2) | T1 |
| `act37side` | 追迹日落以西 | 现网(18/18) | `tile_bigforce`, `tile_hole`, `tile_telin/out` | 军工厂指令体系 | `trap_184_vtarsn`(军工厂指令平台) | 无 | T0 |
| `act38side` | 揭幕者们 | 现网(27/27) | `tile_cnvfuse`, `tile_cnvfuse_fbd`(引线地块) | `env_020_act38side` (`Act38SideBattleManager` + `EnvToEmitBranch`) + `env_033_fever` (`FeverSystemManager`) | `trap_186_cnvfwks`(烟花发射器), `trap_031_sleep`(起重机) | `HGSceneWaterEffect`(27) | T1 |
| `act39side` | 出苍白海 | 现网(17/17) | `tile_quicksand`(盐漠, `DynamicBuffQuickSandTile`), `tile_sandrope`, `tile_sandrope_2`(`DirectionTile`) | 盐漠流沙下沉 + 悬索桥 | `trap_196_cnnon`(盐坨子炮) | `SceneSpineIntersect`(17), `SceneDepth`(19) | T0-1 |
| `act40side` | 相见欢 | 现网(23/23) | `tile_infection`, `tile_hole`, `tile_telin/out` | 无专用 `EnvManager`；依赖火灶装置与夜战光源体系 | `trap_211_cjgtow`(火灶), `trap_212_cjbtow`(废弃火灶) | `HighlightCamera`(23), `HGSceneWaterEffect`(23), `SceneAddLight`(23) | T1-2 |
| `act41side` | 挽歌燃烧殆尽 | 现网(17/17) | `tile_ftplant_road/roadf/wall`(草毯), `tile_ftstart`(侵入点) | `env_026_act41side` (`Act41SideManager` + `EnvLineCoverTiles`), `env_028_act41side_boss` (`TileMarkManager`) | `trap_218_fttree`(树丛), `trap_219_fttreant`(盾与墙), `trap_221_ftshad`(空壳) | 无 | T1 |
| `act42side` | 众生行记 | 现网(24/24) | `tile_sleep_road/wall`(入梦砖), `tile_gazebo`, `tile_infection` | `env_act42side_level_ctrl` (`Act42SideBattleManager`), `env_gbuff_new:["defense_buff_add_if_cancelable_buff[enemy]"]` | `trap_250_hlctrl`(寻根圣事), `trap_235~237_hlnpc*`(圣堂扮演者), `trap_057_wpnsts` | `SceneFluidSimulation`(3), `HGSceneWaterEffect`(3) | T1-2 |
| `act43side` | 红丝绒 | 现网(17/17) | `tile_bigforce`, `tile_infection`, `tile_empty` | `env_031_act43side` (`Act43SideBattleManager` + `EnvLineCoverTiles`), `configBlackBoard: rect_1..4` | `trap_247_crfilm`(摄影机), `trap_248_crprop`(打光道具) | 无 | T1 |
| `act44side` | 墟 | 现网(25/25) | `tile_bnspck_road`(幸运宝座, `DynamicBuffTileFixed`), `tile_bigforce` | `env_act44side_level_ctrl` (`Act44SideBattleManager`), `level_script_table`(`sp01..03`), `act44side_enemy_fall_down_grade` | `trap_252_pckstp`(天命来袭), `trap_253_boxnma`, `trap_254_boxmac`, `trap_255_pckzhn`(“斩”) | 无 | T1 / T3(sp) |
| `act45side` | 无忧梦呓 | 历史(0/2,表25) | 旋转光源明暗判定 | `env_034_act45side_light` (`Act45SideManager`) + `MapSubGraphicHolder` 4向光源 | `trap_257_muulct`(迷幻反射镜) 等 | `HighlightCamera`(2), `HighlightTile`(2, `HighlightTile_Mujika`) | T2 |
| `act46side` | 雪山降临1101 | 现网(24/24) | `tile_icestr`, `tile_icetur_{lb,lt,rb,rt}` | `env_037_act46side` (`Act46SideBattleManager` + `Act46SideEnvEffectToGridPosition`), `operaConfig`(3关), `rect_1..4` | `trap_264_xdplat`(伊斯贝塔高台), `trap_265_xdice1`(圣女像), `trap_267~269_xdmac1..3`(雪崩三件套) | `SceneShaderEffect`(20) | T1 |
| **`act47side`** | **未许之地（现实之上六百米）** | **历史(0/3,表25; 控制器现网 `ro6` 存活!)** | **`tile_balloon`, `tile_balloon_fbd`(“可浮空区块”)** | **`env_038_act47side` (`Act47SideBattleManager` + `EnvActionToSetTileGraphicPos` + `EnvSetTileGraphicMat` + `EnvLineCoverTiles`, 9组件)** | 浮力由敌/友单位驱动（`enemy_10153_nsblon` 热气球 / `10150_nsheat` 螺旋桨 / `10151_nspace` 残骸 / `1579_nstmom` Boss） | **0 场景逻辑脚本**；仅可选 `MapSubGraphicHolder("fade")` + `mapeff_act47side_boss` | **T1(浮空) / T2(二阶溶解)** |
| `act48side` | 雅赛努斯复仇记 | 历史(0/3,表25; 现网 `camp_r_34` 存活!) | `tile_act48side` | `env_040_act48side` (`Act48SideManager` + `UnitHudPluginManager`, `allowAutoLoad=True`) | `trap_279_pirene`(喷泉水池) | `HGSceneWaterEffect`(3), `_CollectMapObjects` 命名场景节点 | T2 |
| `act49side` | 辞岁行 | 历史(0/3,表37; 现网 `crisis_v2_05-01` 存活!) | `tile_character`, `tile_characterf`(字格, `WordTile`) | `env_037_act49side_print_manager` (`Act49SidePrintingManager`), `env_040_act49side_boss_manager`, `act49side_camera_move_plugin` | `trap_285_tjggt`(山脊), `trap_287_baizi`, `trap_288_sunmao`(镇岁柱), `trap_289~295_zi*`(字块), `trap_293_suishan` | 无（`WordTile` 在 `[uc]tiles`） | T1 / T2(Boss镜头) |
| `act50side` | 泡影苍霆 | 历史(0/3,表27) | 泡影/御龙机制 | `env_039_act50side` (`Act50SideRidingManager`), `env_041_act50side_pycvol` | `trap_273~277_pyc*`, `trap_281~284_ctl*`(御龙四兽) | `HGSceneTileWaterEffect`(2) | T1-2 |
| `act51side` | 人们，我们 | 历史(0/2,表25) | 警戒塔扇区/火焰地块状态(`tile_fire_on/off`) | `env_044_act51side` (`Act51SideManager` + `EnvSwitchEffectToTile` + `EnvEnableBuffToTargetsOnTileWithDuration`) | `trap_316_ubtower`(警戒塔), `trap_317_ubprison`(禁闭所), `trap_318_ubodst`(伪装工具) | 无 | T1 |
| `act52side` | 昨日海 | 历史(0/2,表25) | `tile_alchemy_road/wall`(塑能砖) | `env_044_act52side` (`Act52SideBattleManager` + `EnvEffectToGridPosition`), `Act52SideFireSeedHudPlugin` | `trap_338_almytw`(能量束发生台) | `SceneShaderEffect`(2) | T1 |
| `act53side` | 直到大地变成一颗酸橙 | 历史(0/5,表37) | `tile_rabbithole_in_1`, `tile_rabbithole_out_1/2`(兔子洞) | 随机传送门 + 镜面水体 | 兔子洞/酸橙机制装置 | `HGSceneTileWaterEffect`(3), `SceneSpineIntersect`(1) | T0-1 |
| `act54side` | 月行水上 | 历史(0/2,表25) | `tile_replace_road/wall`(交接！, `ReplaceTile`) | 快速接力替换部署 | 接力机制装置 | `SceneFluidSimulation`(1), `HGSceneWaterEffect`(1) | T0-2 |
| `act55side` | 时间啊，向前！ | 现网(23/23) | `tile_trench`(战壕, `DynamicBuffTileWithExtraOptions` + `UpdateTileHeight`) | `env_048_act55side_trench` (`Act55SideManager`), `env_050_act55side_boss` (`Act55SideBossManager`), `act55side_camera_move_plugin` | `trap_341_dsjtzd`(自爆榴弹), `trap_342/347/355_dsj*ye`(翻板) | `SceneSRPBatch`(3)（Boss 含双屏镜头偏移） | T1 / T3(Boss双屏) |
| `act56side` | 星星不愿入睡 | 现网(9/9) | `tile_act56side_dream_road/wall`(明晰梦域, `BuffTile`) | `env_056_act56side_dreamkeeper_manager_iter2` (`Act56SideBattleManagerIter2` + `Act56SideChainStateMachine`), 5 个 `act56side_*` globalbuff | `trap_340_dctnode`(“觉醒道标”) | `HGGlobalWindController`(9), `SceneShellGrass`(9) | T1-2 |

### 2.3 主线章节（`main_00` ~ `main_17` 与 `hard` 绝境作战）

| 章节 | 官方名称 | 关/景 | 核心功能地块 | EnvSystem / GlobalBuff | 代表装置 (`trap_*`) | 场景耦合组件 | 评级 |
|---|---|---:|---|---|---|---|:-:|
| `main_00` | 序章 黑暗时代·上 | 11/11 | `tile_flystart`, `tile_empty` | 无 | 无 | 无 | T0 |
| `main_01` | 第一章 黑暗时代·下 | 12/12 | `tile_fence`, `tile_rcm_crate`, `tile_telin/out` | 无 | `trap_001_crate`(障碍物), `trap_002_emp`(震撼装置), `trap_346_msos`(紧急部署信标) | 无 | T0 |
| `main_02` | 第二章 异卵同生 | 22/22 | `tile_hole`, `tile_flystart`, `tile_bigforce`, `tile_gazebo`, `tile_healing`, `tile_rcm_crate/operator` | 无 | `trap_001_crate`, `trap_346_msos` | 无 | T0 |
| `main_03` | 第三章 二次呼吸 | 15/15 | `tile_grass`, `tile_defup`, `tile_hole`, `tile_flystart`, `tile_rcm_crate` | 无 | `trap_001_crate`, `trap_005_sensor`(侦测器), `trap_346_msos` | 无 | T0 |
| `main_04` | 第四章 急性衰竭 | 20/20 | `tile_infection`, `tile_volcano`, `tile_hole`, `tile_telin/out`, `tile_flystart` | 无 | `trap_001_crate` | 无 | T0 |
| `main_05` | 第五章 靶向药物 | 19/19 | `tile_flystart`, `tile_fence`, `tile_telin/out` | 无 | `trap_006_antidr`(干扰装置), `trap_007_ballis`(弩炮) | 无 | T0 |
| `main_06` | 第六章 局部坏死 | 19/19 | `tile_healing`, `tile_bigforce`, `tile_hole`, `tile_telin/out`, `tile_flystart` | 无 | `trap_007_ballis`, `trap_010_frosts`(源石冰晶) | 无 | T0 |
| `main_07` | 第七章 苦难摇篮 | 18/18 | `tile_infection`, `tile_telin/out`, `tile_flystart`, `tile_rcm_operator` | 无 | `trap_001_crate`, `trap_011_ore`(源石祭坛), `trap_012_mine`(干扰地雷) | 无 | T0 |
| `main_08` | 第八章 怒号光明 | 17/17 | `tile_infection`, `tile_volcano`, `tile_telin/out`, `tile_flystart`, `tile_empty` | `operaConfig`(2关: `fire_effect`) | `trap_001_crate`, `trap_020_roadblock`(道路障碍物), `trap_021_flame`(能量聚合体), `trap_022_frosts_friend`, `trap_023_ore_friend`, `trap_024_npcsld`(盾卫) | 无 | T0 |
| `main_09` | 风暴瞭望 | 21/21 | `tile_infection`, `tile_bigforce`, `tile_hole` | 无 | `trap_043_dupilr`(破碎支柱), `trap_045_dublst`(爆破装置) | 无 | T0 |
| `main_10` | 破碎日冕 | 30/15 | `tile_telin/out`, `tile_flystart` | `env_gbuff_new:["deploy_damage"]`, `tags:["main_10"]` | `trap_058_gunctrl`(伦蒂尼姆城防副炮) | 无 | T0-1 |
| `main_11` | 淬火尘霾 | 34/18 | `tile_healing`, `tile_infection`, `tile_hole` | `tags:["main_11"]` | `trap_086_larva`(“汲营枯枝”), `trap_087_allady`(阿勒黛的卫护) | `HGSceneWaterEffect`(4) | T0 |
| `main_12` | 惊霆无声 | 35/18 | `tile_telin/out`, `tile_flystart` | `env_005_mainline12_sightSystem` (`Mainline12SightManager`), `gb:["mainline12_sightManager"]`, `cbuff_max_cost`, `apply_elemental_damage` | `trap_111_wdfarm`(街头应急储备) | 视域信息由 `EnvTileInfoMaker` 驱动 | T1-2 |
| `main_13` | 恶兆湍流 | 38/19 | `tile_telin/out`, `tile_hole` | `tags:["main_13"]`, `branches`(26关) | `trap_125_bonore`(唤血祭坛), `trap_126_outset`(炸弹载荷点), `trap_127_bldore`(沥血王座), `trap_058_gunctrl` | 无 | T0-1 |
| `main_14` | 慈悲灯塔 | 38/20 | `tile_toxic`, `tile_toxicroad`, `tile_toxicwall`, `tile_toxichill`(源石污染区, `DynamicBuffTileFixed`) | `env_v050_mainline14_lrdeadP2Ctrl`, `gb:["mainline14_enemy_sign_effect"]`, `operaConfig`(1关) | `trap_158_lrsteam`(查尔斯·林奇), `trap_159_lrcore`, `trap_160_lrlgun`, `trap_161_lrcage`, `trap_162_lrctrl` | 无（`DynamicBuffTileFixed` 在 `[uc]tiles`） | T1 |
| `main_15` | 离解复合 | 18/18 | `tile_mpprts_enemy_born`(未授权重构界面), `tile_infection` | `env_v060_mainline15_prtsCtrl` (`Mainline15PrtsManager`), `env_030_random_tile_selector`, `optionalRunes`, `BATTLE_EVENTS:battle_event_prts_error` | `trap_227_mpweak`(弱化节点), `trap_228_mptxs`(特雷西斯), `trap_229~234_mp*`(饮料机/寒灾回响等8种) | 无 | T1 |
| `main_16` | 反常光谱 | 17/17 | `tile_pollution_roadf`(`DynamicBuffTileFixed`) | `env_v066_mainline16_ctrl` (`Mainline16Manager` + `EnvSceneEffectCoverTiles`), `env_gbuff:["mainline16_enemy_target_free"]`, `operaConfig`(1关) | `trap_270_spawnp`(隐蔽矿道), `trap_271_fowstn`(严重污染设施), `trap_272_nomstn`(阻道岩壁) | 运行时 `SceneTileEffectHandler` 256×256 RT | T1-2 |
| `main_17` | 相变临界 | 17/17 | `tile_infection`, `tile_hole`, `tile_telin/out` | `env_v073_mainline17_ctrl`, `env_v073_mainline17_boss_ctrl`, `mainline_17_camera_move_plugin` | `trap_329_rift`(泄漏标记), `trap_001_crate` | `HGSceneWaterEffect`(1)（Boss 含双屏镜头切换） | T1 / T3(Boss) |
| `hard` | 主线绝境(H关) | 53/53 | 复用主线各章（含 `tile_mpprts_enemy_born`, `tile_pollution_roadf`） | 同步复用 `main_12/14/15/16` 全部 `EnvSystem` 与 `globalBuffs` | 27 种主线装置 | 同步对应主线章节 | T0-2 |

### 2.4 常驻玩法与特殊模式全景表

| 系列 ID | 官方名称 | 状态(关/景) | 核心功能地块 | EnvSystem / GlobalBuff / Mode | 核心装置 (`trap_*`) | 场景耦合组件 | 评级 |
|---|---|---:|---|---|---|---|:-:|
| `ro1` | 傀影与猩红孤钻 | 现网(54/54) | `tile_infection`, `tile_healing`, `tile_volcano`, `tile_hole` | `gb:["periodic_damage"]`, `RoguelikeGameMode` | `trap_051_vultres`(无主的财富) 等 10 种 | 无 | T0-1 |
| `ro2` | 水月与深蓝之树 | 现网(60/60) | `tile_grass`, `tile_infection`, `tile_hole` | `env_027_rogue2enroll3` (`Rogue2InfectionManager`) | `trap_065/066/068_*box`, `trap_079_allydonq`(猎潮的骑士) 等 17 种 | `HGSceneWaterEffect`(53) | T1 |
| `ro3` | 探索者的银凇止境 | 现网(63/63) | `tile_pollution_road/wall`, `tile_defbreak`, `tile_volcano` | `env_005_mainline12_sightSystem`, `gb:["mainline12_sightManager", "character_in_magiccircuit_env"]` | `trap_108~110_sm*box` 等 27 种 | 无 | T1 |
| `ro4` | 萨卡兹的无终奇语 | 现网(169/74) | `tile_smog`, `tile_infection`, `tile_defbreak`, `tile_pollution_roadf`, `tile_toxic*` | `env_020_ro4dlc2_boss5`, `env_008_lightning_ally_enemy`, `gb:["rogue_4_parasitic_buff", "rogue_4_lock_all_entities_when_born"]`, `cameraPlugin:"rogue_4_boss4"`(2关) | `trap_760_skztzs`(年代之刺), `trap_764_skzshp`(驮兽), `trap_757~759` 等 32 种 | `HGSceneWaterEffect`(6) | T1-2 |
| `ro5` | 岁的界园志异 | 现网(179/232) | `tile_dygmny_1/2/3`(化境地块), `tile_yinyang_road/wall` | `env_026_act41side`, `gb:["rogue_5_heaven_inherit_unit_status", "rogue_5_deify_common_buff"]`, `level_predefine_tokens_random_spawn_on_tile`(98关) | `trap_251_buftrp`(遗物中枢), `trap_222_rgdysm`(雕伥), `trap_223~225_dy*box` 等 32 种 | `HGSceneWaterEffect`(52), `SceneUIVignette`(8) | T1 |
| `ro6` | 沉沦者的黑流树海 | 现网(113/81) | `tile_ftstart`, `tile_pollution_roadf`, `tile_infection` | **`env_038_act47side`（`level_rogue6_4-1` 现网存活！）**, `env_037_act46side`, `env_026_act41side`, `env_007_act27side`, `env_050_ro6dlc1_boss4`, `env_047_rogue6_storm` | `trap_320~323_sh*box`, `trap_343_shmetr`(祭台), `trap_344/348_shadvr` 等 37 种 | 无独占视觉脚本 | T1 |
| `sandbox_1` | 生息演算：沙中之火 | 现网(106/107) | `tile_xbdpsea`, `tile_puddle`(池沼), `tile_steam`(隐焰), `tile_corrosion_2`, `tile_pollution_road`, `tile_volspread` | `env_010_xb_catched_animal`, `env_004_fog`, `env_011_sandbox_1_construct`, `env_018/019`, `SandboxGameMode`, `configBlackBoard: rect_1..20` | `trap_459_xblight`, `trap_413_hiddenstone`, `trap_416_gtreasure` 等 43 种 | `FogCamera`(90), `FogTile`(88), `HGSceneWaterEffect`(93), `ConstructLandLauncher`(5) | T2-3 |
| `sandbox_2` | 生息演算：沙洲遗闻 | 现网(177/7) | `tile_richfd`(太阳谷预开发地块), `tile_xbdpsea`, `tile_grass` | `gb:["sandbox_v3_enemy_trace_base"]`, `env_v073_building_*`/`survival_*`(12个), `SandboxV3GameMode` | `trap_522_xb2dor`, `trap_516_xb2wod`, `trap_517_xb2stn`, `trap_518_xb2irn`, `trap_415_trademan` 等 47 种 | `levelprefabs/` 动态子地图预制体, `SandboxV3BuildLauncher`(5) | T2-3 |
| `crisis_v2` / `rune` / `recalrune` | 危机合约（V2/旧/复现） | 现网(57/49) | 跨活动全量混搭（含 `tile_character` `WordTile` 在 `crisis_v2_05-01` 现网存活！） | **`env_037_act49side_print_manager`**, `env_012_act33side`, `env_031_act43side`, `env_v066_mainline16_ctrl`, `gb:["night_map_default"]` | 33 / 22 / 8 种跨活动装置 | 视地图复用目标活动 | T0-2 |
| `legion` | 保全派驻 | 现网(239/117) | `tile_flower/f`, `tile_stairs`, `tile_passable_wall`, `tile_icestr`, `tile_reed*`, `tile_creep*`, `tile_deepsea` | `gb:["legion_mode_enemy_boost"]`(239关), `LegionGameMode`, `legion_aoe_damage_on_dead` | `trap_069~072/082_*card`(战术发讯器) 等 49 种 | `HGSceneWaterEffect`(27) | T1-3 |
| `campaign` | 剿灭作战 | 现网(37/37) | 跨活动大集合（含 **`tile_act48side` 在 `camp_r_34` 现网存活！**） | **`env_040_act48side`**, `env_007/008/010/012/017/act42side`, `night_map_default`, `character_in_magiccircuit_env` | 54 种跨活动装置 | `HGSceneWaterEffect`(11), `HighlightCamera`(3) | T0-2 |
| `act1museum` / `act3autochess` / 其他特殊活动 | 视相博物馆 / 卫戍协议 / 促融共竞 / 阵地足球 / 矢量突破 / 引航者试炼 | 现网(112/24) + 历史 | `tile_acbag`, `tile_achand`, `tile_acempty`, `tile_duel_grassland`, `tile_speedup`, `tile_start/end_cooperate`, `tile_football`, `tile_allygoal`, `tile_enemygoal` | `GameCityGameMode`, `AutoChessGameMode`, `CooperateGameMode`, `FootballCupGameMode`, `BossRushGameMode`, `env_021/023/025/049/074` | `trap_1105_accrate`, `trap_1112_acblzd`, `trap_187_arcgacha` 等 | 多为专属 `GameMode` + UI 规则（`act1/2autochess` 含 `FogCamera`） | T3 |
| `memory` / `training` / `weekly` / `promote` / `guide` | 悖论模拟 / 教学 / 资源 / 演习 | 现网(390/434) | 覆盖全部基础与主流活动地块 | 复用 `main_12/15/16/17`, `act29/31side`, `night_map_default`, `kill_to_add_cost`, `periodic_damage` | 50 + 16 种装置 | 同步对应来源活动 | T0-2 |

---

## 第 3 节：四大机制要素分类详表

### 3.1 功能性地块全集（`114` 并集 + `124` `[uc]tiles` 预制体）

#### A. IL2CPP `Tile` 完整继承树（`24` 个 `Tile` 类 + `8` 个 `Tile.Behaviour` + `4` 个 `TileGraphic`）

`Map.ImportData()` -> `Map._CreateTile()` -> `BattleFactory.CreateTile(tileKey)` -> `ResourceRouter.GetTilePath(tileKey)`（精确映射 `battle/prefabs/[uc]tiles/{tileKey}`）加载以下类层次：

```text
Torappu.Battle.Tile (基类，44 个 prefab，含 tile_balloon / tile_balloon_fbd / tile_telin / tile_telout / tile_cnvfuse* / tile_merope / tile_rarope / tile_dygmny_* 等)
├── BuffTile (静态 Buff 地块，26 个 prefab：tile_infection, tile_healing, tile_defup, tile_defbreak, tile_corrosion*, tile_bigforce, tile_gazebo, tile_grass, tile_smog, tile_poison, tile_speedup, tile_sleep_*, tile_act56side_dream_*, tile_ftplant_*, tile_magic_circle*, tile_rabbithole_in_1, tile_yinyang_switch, tile_duel_grassland, tile_allygoal, tile_enemygoal)
│   ├── DynamicBuffTile (2 个：tile_yinyang_road/wall)
│   │   ├── CreepTile (2 个：tile_creep, tile_creepf)
│   │   ├── DynamicBuffWoodrdTile (1 个：tile_woodrd，9 种 mode)
│   │   ├── DynamicBuffTileWithExtraOptions (2 个：tile_deepsea, tile_trench，3 种 mode)
│   │   └── DynamicBuffTileFixed (11 个：tile_toxic*, tile_pollution_*, tile_bnspck_road, tile_flower/f)
│   │       ├── ReedTile (3 个：tile_reed, tile_reedf, tile_reedw，IUpdateable 30Hz 蔓延燃烧)
│   │       ├── DynamicBuffQuickSandTile (1 个：tile_quicksand，17 种 mode)
│   │       └── DynamicBuffTileFixedWithExtraOptions (6 个：tile_puddle, tile_xbdpsea, tile_codpsea, tile_start_dqq, tile_end_dqq, tile_infection_dqq)
│   │           ├── CooperateStartTile (tile_start_cooperate)
│   │           ├── CooperateEndTile (tile_end_cooperate)
│   │           └── CoopFootballTile (tile_football)
│   ├── IceTile (1 个：tile_icestr，降摩擦滑行 + 周期寒冷)
│   │   └── IceCornerTile (4 个：tile_icetur_{lb,lt,rb,rt}，绕 _orbitCenter 90° 转向滑行)
│   ├── ReplaceTile (2 个：tile_replace_road/wall，直接替换原干员并缩减再部署)
│   └── UpdateableBuffTile (4 个：tile_mire, tile_stairs, tile_passable_wall, tile_passable_wall_forbidden)
├── CastTile (周期施法/喷发，5 个：tile_volcano, tile_volcano_emp, tile_volcano_strife, tile_volspread, tile_steam)
├── DirectionTile (方向标记，2 个：tile_sandrope, tile_sandrope_2)
├── GravityButtonTile (重力踏板，1 个：tile_grvtybtn)
├── HoleTile (深坑即死，1 个：tile_hole)
├── InteractableTile -> ToggleTile (可点击交互地块基类)
└── WordTile (拓印字格，1 个：tile_character / tile_characterf)
```

- **7 个 `Tile.Behaviour` 子类**：`UniformRandomTrigger`（`CastTile`/`GravityButtonTile` 周期触发器）、`UpdateTileHeight`（`tile_stairs`/`tile_passable_wall*`/`tile_trench` 高度偏移）、`ResetTileWhenCharacterLeave`（`tile_deepsea`/`tile_trench` 离场重置）、`RunActionsForTile`（`tile_reed*`/`tile_richfd`）、`SandboxSeasonCheckerWithBlackboard`（`tile_puddle`/`tile_steam` 季节切换）、`TileBlackboard`（`tile_fence_bound`）、`AttachCharacterToAircraft`（`tile_aircraft`）。
- **4 个 `TileGraphic` 类**：`TileGraphic` -> `MeshTileGraphic`、`MultiMeshTileGraphic`、`SpriteTileGraphic`。
- **关键接口**：`9` 个 `ITileListener`（如 `MagicCircuitTile`、`EnvEnableBuffToTargetsOnTile.TargetOnTileListener`、`ConveyorEnemyTileListener`、`Act49SideTileListener`）、`13` 个 `ITileBuildableChecker`（如 `Act35SideGemsTileBuildableChecker`、`ACT42SideSleepTileBuildableChecker`、`Act49sideBuildableChecker`）、`1` 个 `IDynamicPositionDeltaProvider`（`EnvActionToSetTileGraphicPos`）、`1` 个 `IConveyorTileVelocitySource`（`ConveyorEnemyTileListener`）。

#### B. 全部功能性地块 5 大机制簇分类表

| 机制簇 | 包含 `tileKey`（官方中文名 / 现网出现关数） | 底层 C# 类 | 典型 `blackboard` 键 | 预制体 `_effect` 状态（`GAP-7` 核查） |
|---|---|---|---|---|
| **簇 1：静态增益 / 伤害 / 周期喷发符文** | `tile_infection`(活性源石,100), `tile_healing`(医疗符文,49), `tile_volcano`(热泵通道,43), `tile_bigforce`(特种战术点,36), `tile_mire`(沼泽,25), `tile_smog`(排气格栅,22), `tile_defbreak`(腐蚀,16), `tile_volspread`(岩浆喷射,14), `tile_defup`(防御符文,12), `tile_corrosion`/`_2`(腐蚀,13), `tile_gazebo`(防空符文,8), `tile_speedup`(优化模块,4), `tile_steam`(隐焰,3), `tile_poison`/`tile_volcano_emp`/`tile_volcano_strife`(历史), `tile_act56side_dream_road/wall`(明晰梦域,11), `tile_sleep_road/wall`(入梦砖,46), `tile_ftplant_road/roadf/wall`(草毯,19), `tile_duel_grassland`(隐匿模块,4) | `BuffTile`, `UpdateableBuffTile`, `CastTile` + `UniformRandomTrigger` | `damage`, `cd_min`, `cd_max`, `atk`, `attack_speed`, `duration`, `def`, `HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO`, `base_force_level`, `atk_scale`, `move_speed`, `sp_recovery_per_sec`, `enemy_key`, `interval` | **有默认 `_effect`**：`tile_infection`(`map_promote_01`), `tile_volcano*`(`map_eruption_02`), `tile_volspread`(`tile_volcano_01`), `tile_corrosion*`(`map_cave_02`), `tile_smog`, `tile_mire`, `tile_sleep_*`, `tile_act56side_dream_*`, `tile_duel_grassland`；**<br>空 `_effect`（无宿主会隐身！）**：`tile_healing`, `tile_defup`, `tile_defbreak`, `tile_bigforce`, `tile_gazebo`, `tile_speedup`, `tile_ftplant_*`, `tile_steam` |
| **簇 2：位移 / 传送 / 滑行 / 接力** | `tile_telin`(通道入口,804), `tile_telout`(通道出口,803), `tile_icestr`(冰面,37), `tile_icetur_{lb,lt,rb,rt}`(转角冰面,24), `tile_quicksand`(盐漠,19), `tile_sandrope`/`_2`(悬索桥起点,14), `tile_rabbithole_in_1`/`out_1`/`out_2`(兔子洞,历史), `tile_replace_road/wall`(交接！,历史), `tile_green`(中转点,历史) | `Tile`, `IceTile`, `IceCornerTile`, `DynamicBuffQuickSandTile`, `DirectionTile`, `BuffTile`, `ReplaceTile` | `falldown_stack_count`, `interval`, `move_speed`, `direction`, `branch_id`, `mode` | **几乎全为空 `_effect`**（除 `tile_green`）！传送门依赖路线 `DISAPPEAR(5)`/`APPEAR_AT_POS(6)` 与 `tileData.effects[]` 或底板 3D 表现 |
| **簇 3：特殊地形 / 遮挡 / 坑水 / 高度改写** | `tile_fence_bound`(围墙,833), `tile_hole`(地穴,580), `tile_flystart`(空袭侵入点,305), `tile_fence`(围栏,241), `tile_empty`(空洞,179), `tile_grass`(草丛,82), `tile_passable_wall`/`_forbidden`(玉门天灾工事,40), `tile_stairs`(云梯,33), `tile_deepwater`(深水区,31), `tile_wooden_wall`(木高台,23), `tile_trench`(战壕,22), `tile_shallowwater`/`tile_water`(历史), `tile_ftstart`(侵入点,11), `tile_mpprts_enemy_born`(19) | `Tile`, `HoleTile`, `BuffTile`, `UpdateableBuffTile` + `UpdateTileHeight`, `DynamicBuffTileWithExtraOptions` | `dsjkingdom2`, `avalanche_index`, `avalanche_state` | `tile_flystart`/`tile_ftstart` 有默认 `_effect`；`tile_hole`/`tile_grass`/`tile_stairs`/`tile_passable_wall*`/`tile_trench`/`tile_deepwater` 均为空 `_effect` |
| **簇 4：多态状态变化 / 扩散 / 污染 / 可破坏** | `tile_xbdpsea`(生息深水,126), `tile_toxic`/`road`/`wall`/`hill`(源石污染区,96), `tile_creep`/`f`(溟痕,75), `tile_reed`/`f`/`w`(芦苇丛,69), `tile_yinyang_road/wall/switch`(晦明/朝暮之印,60), `tile_deepsea`(潮汐深水,38), `tile_pollution_road/roadf/wall/wallf`(污染格,31), `tile_bnspck_road`(幸运宝座,20), `tile_woodrd`(临时步道,15), `tile_puddle`(池沼,7), `tile_flower`/`f`(保全花地,4), `tile_codpsea`(历史) | `DynamicBuffTile*` 系列、`CreepTile`, `ReedTile`, `DynamicBuffWoodrdTile` | `mode`, `dynamic`, `cooldown`, `buff_yinyang[same/diff].atk_scale`, `sandbox_hidden_tile` | 初始 `_effect` 多为空，但**运行时状态切换会自动通过 `DynamicBuffTile._UpdateEffects()` 从 `battle/prefabs/effects/` 动态生成对应态 VFX**！ |
| **簇 5：动态位置 / 浮力 / 重力 / 控制器联动专用格** | **`tile_balloon`/`tile_balloon_fbd`(可浮空区块, `act47side` 历史)**, `tile_dygmny_1/2/3`(化境地块,388), `tile_cnvfuse`/`_fbd`(引线地块,48), `tile_ristar_road`/`_forbidden`(滚石轨道,48), `tile_merope`/`tile_rarope`(接驳地块,47), `tile_grvtybtn`(重力机关,28), `tile_richfd`(预开发地块,50), `tile_magic_circle`/`_h`(谐振器,9), `tile_act27side`(3), `tile_act48side`(1), `tile_character`/`f`(字格,1), `tile_alchemy_road/wall`(塑能砖,历史), `tile_aircraft`(历史), `tile_acbag`/`tile_achand`/`tile_acempty`/`tile_acshop`(卫戍), `tile_*_cooperate`/`tile_football`/`tile_*_dqq`(联机/模式) | `Tile`, `GravityButtonTile`, `WordTile`, `BuffTile`, `Cooperate*Tile` + 外部 `GlobalEnvSystem` | `TILE_FLOAT_TARGET_HEIGHT`(运行时), `activate_block_cnt`, `source_direction`, `line_inedex`, `zi_tile_type`, `action_index`, `branch_id`, `token_key` | `tile_dygmny_*`(`mapeff_v063_ground_01`), `tile_ristar_road*`(`map_038_sign_force_03`), `tile_act27side`(`mapeff_pool_outline_01`) 自带 VFX；`tile_balloon*` 依赖 `EnvLineCoverTiles`(`mapeff_068_range_01`) + 独立 3D 块体表现 |

> **关键发现（`GAP-7`）**：实测 `[uc]tiles.d4e70e.ab` 证明，许多最经典的 Tier-0 功能地块（`tile_telin/out`、`tile_healing`、`tile_defup`、`tile_defbreak`、`tile_bigforce`、`tile_grass`、`tile_gazebo`、`tile_icestr`/`tile_icetur_*`、`tile_balloon*`）的预制体 `_effect` 字段为**空字符串 `""`**！原版靠“烘焙场景地板图标/3D地砖”或“关卡 `tileData.effects[]`”显示，因此在零宿主自定义地图上必须由主题包/通用功能视觉层兜底渲染。

---

### 3.2 关卡全局特殊效果、`GlobalEnvSystem`、`GlobalBuff` 与 Shader 耦合全集

#### A. 激活机制总览（零 `stageId` 硬编码）

| 机制系统 | 核心控制器类 | 实测激活路径（优先级从高到低） |
|---|---|---|
| **`GlobalEnvSystem`**（91 prefab） | `BattleController.m_globalEnvSystemController` (`GlobalEnvSystemController`) | ① **`LevelData.runes[]` 符文 `env_system_new`** (`LGlobalEnvSystem`, 参数 `env_key` + `blackboard`，覆盖 480 个现网关卡，**正常活动/主线主路径**)；② `GameModeFactory.*GameMode.GatherEnvSystems()`（特殊玩法模式）；③ 运行时懒加载 `GetEnvSystemByKey(..., tryRuntimeLoad=true)`（当 `allowAutoLoad==true`，共 11 个 prefab）；④ `Opera` 节点 `TriggerEnvSystemOpera`；⑤ 运行时 API `CreateAndInitGlobalEnvSystem()` |
| **`GlobalBuff`**（990 prefab） | `BattleController.m_globalBuffs` | ① `LevelData.globalBuffs[]`（19 种现网实装）；② `LevelData.runes[]` 中的 `env_gbuff_new` / `env_gbuff_new_with_verify` / `env_gbuff_add` / `env_gbuff_mul`（26 种现网实装）；③ `GameMode.GatherGlobalBuffs()`；④ 运行时 API |
| **`MapController`**（3 类） | `Map.m_mapControllers` | 纯由 `LevelData.mapData.tags[]` 匹配 `MapTags` 枚举激活：`NIGHT` -> `NightMapController`、`MAGICCIRCUIT` -> `MagicCircuitController` |
| **`MapEffect`** | `BattleController._InitCameraAndMapEffects()` | `LevelData.mapData.effects[]`（现网 3,101 关中均为 0，官方均改由 `tile.effects[]`、`EnvSystem` 或 `Opera.PlayMapEffect` 挂接 `battle/prefabs/effects/` 预制体） |
| **`LevelScript`** | `BattleController.m_levelScriptManager` | `level_script_table.json`（仅 `level_act44side_sp01..03`）或符文 `env_level_script_new` (`LGlobalLevelScript`) |

#### B. 91 个 `GlobalEnvSystem` 预制体按功能分组与耦合审计

在全部 91 个 `[uc]envsystems.ecd9bd.ab` 预制体中，**79 个完全无场景视觉耦合标记**（纯逻辑 + 通用 `battle/prefabs/effects/` 粒子），**仅 12 个**带有视觉/场景耦合标记：

| 视觉耦合标记类型 | 命中 `env_*` 预制体（精确 12/91） | 核心组件 | 耦合实质与零宿主可移植性 |
|---|---|---|---|
| **高亮/视野/污染/迷雾相机（4 个）** | `env_004_fog`, `env_v073_survival_fog`, `env_005_mainline12_sightSystem`, `env_010_act31side_pollute` | `ViewRangeFogManager`, `Mainline12SightManager`, `PollutedAreaManager`, `EnvPolluteTileExecutor`, `EnvTileGraphicMaker`, `EnvTileInfoMaker` | 逻辑 100% 独立；视觉写入 `HighlightCamera` / `FogCamera` 的 `_HGHighlightMap`（可在 C++ 中像水体一样动态挂载合成相机！） |
| **动态地块位移 + 材质溶解 + 副场景（1 个）** | **`env_038_act47side`** | `Act47SideBattleManager`, `EnvActionToSetTileGraphicPos`, `EnvSetTileGraphicMat`, `EnvLineCoverTiles` | 位移走 `TileDynamicPositionController`（已有基础）；溶解走 `_DissolveClip` + `simplySetNotActive=1`；`MapSubGraphicHolder("fade")` 仅 Boss 装饰性背景渐隐 |
| **运行时 256×256 覆盖 RT（2 个）** | `env_046_arkdexquadrant`, `env_v066_mainline16_ctrl` | `EnvSceneEffectCoverTiles` (`SceneTileEffectHandler`) | 运行时自建 `RtCamera` + `256×256 RtTexture`，无需宿主场景；自定义材质如需采样该 RT 才需桥接 |
| **动态区域描边 `LineRenderer`（4 个，含 `env_038` 为 5 个）** | `env_026_act41side`, `env_031_act43side`, `env_037_act46side`, `env_044_act52side` | `EnvLineCoverTiles` / `EnvEffectToGridPosition` | 仅从 `battle/prefabs/effects/` 加载线框特效（如 `mapeff_068_range_01`、`map_067_xian_01`、`map_V074_line_05_01`），**完全零宿主兼容！** |
| **屏幕相机特效（1 个）** | `env_025_act1enemyduel` | `EnemyDuelBattleManager` + `EnvCameraEffect` | 直接挂 `Camera.main`，零宿主兼容 |

> 其余 **79 个零耦合 `env_*`** 涵盖：天气类（`env_001_storm`, `env_002_lightning`, `env_003_bigsun`, `env_008_lightning_ally_enemy`, `env_047_rogue6_storm`）、活动核心类（`env_006_act25side_extra`, `env_007_act27side`, `env_008_act29side_audio_type_switcher`, `env_012_act33side`, `env_017_act35side`, `env_020_act38side`, `env_028_act41side_boss`, `env_033_fever`, `env_034_act45side_light`[注:运行期调用 `MapSubGraphicHolder`], `env_037_act49side_print_manager`, `env_039_act50side`, `env_040_act48side`[注:运行期 `_CollectMapObjects` 查命名 GO], `env_040_act49side_boss_manager`, `env_041_act50side_pycvol`, `env_043_stone_trigger`, `env_044_act51side`, `env_048_act55side_trench`, `env_050_act55side_boss`, `env_051_oxi_fire_rain_slot`, `env_056_act56side_dreamkeeper_manager_iter2`, `env_act42side_level_ctrl`, `env_act44side_level_ctrl`）、主线类（`env_v050_mainline14_lrdeadP2Ctrl`, `env_v060_mainline15_prtsCtrl`, `env_v073_mainline17_ctrl`, `env_v073_mainline17_boss_ctrl`）、肉鸽/生息/特殊模式类（`env_020_ro4dlc2_boss5`, `env_027_rogue2enroll3`, `env_050_ro6dlc1_boss4`, `env_v073_building_*` 等 14 个生息建筑控制器等）。

#### C. `GlobalBuff` 全集（990 prefab / 22 C# 类）

- **现网 `level.globalBuffs[]` 19 种**：`legion_mode_enemy_boost`(239), `rogue_4_parasitic_buff`(170), `mainline12_sightManager`(52), `rogue_5_heaven_inherit_unit_status`(42), `night_map_default`(38), `act27sisde_enemy_global_buff`(36), `character_in_magiccircuit_env`(24), `game_city_mode_feature`(12), `periodic_damage`(12), `rogue_5_deify_common_buff`(10), `kill_to_add_cost`(9), `enemy_damage_scale_when_whether_blocked`(6), `legion_enemy_first_atk_up`(6), `legion_mode_damage_resistance[danger_level]`(6), `mainline14_enemy_sign_effect`(4), `sandbox_v3_enemy_trace_base`(4), `sandbox_inherit_status`(3), `rogue_4_lock_all_entities_when_born`(2), `rogue_5_enemy_fall_down_log`(1)。
- **现网 `runes[env_gbuff_new*]` 26 种**：`defense_buff_add_if_cancelable_buff[enemy]`(25), `mainline16_enemy_target_free`(25), `sandbox_inherit_status`(16), `enemy_damage_scale[mag]`(13), `enemy_damage_scale[phy]`(13), `legion_aoe_damage_on_dead`(12), `apply_elemental_damage`(5), `deploy_damage`(4), `act44side_enemy_fall_down_grade`(3), `enemy_attr_up_no_enemy_in_range`(3), `character_not_withdrawable`(2), `heal_scale`(1) 等。
- **21 个具体 `GlobalBuff` 子类（+ 抽象基类 `AbstractBindingTileGlobalBuff`）**：952 个 prefab 使用基类 `GlobalBuff`；其余 38 个按功能集中在**地块绑定 Buff**（`CertainTileGlobalBuff`, `CertainTileWithExtraRangeGlobalBuff`, `CertainTileAndChoseColTilesGlobalBuff`, `RandomTileGlobalBuff`, `RandomTileWithCertainKeyGlobalBuff`, `RandomTileWithExtraRangeGlobalBuff`, `SharedRandomTileGlobalBuff`, `RemovableSharedRandomTileGlobalBuff`）、**周期/时间动态 Buff**（`GlobalBuffWithInterval`, `DynamicGlobalBuff`）与**特殊模式专用**（`AutoChessTimeOutGlobalBuff`, `CooperateCommon/FortressGlobalBuff`, `BossRushLastWaveNotUseGlobalBuff`, `GameCityModeGlobalBuff`, `StrifeModeGlobalBuff`, `Act7FunSpecialConditionGlobalBuff`, `Rogue1GlobalCardBuffByLifePoint`, `Rogue6GlobalCardBuffByInventory`, `FunLiveEventDataTransmission`）。

#### D. Shader 全局变量与 RenderTexture 耦合矩阵（11 大子系统）

> **WineD3D DX11 硬件红线**：`ArkCustom/SceneRealtimeLights` 的 `PSMain` 当前已占满 **`21 / 21` `$Globals` 变量**（超过 21 个变量会导致 WineD3D DX11 透明/环境光失效）。因此任何未来接入自定义地形 Shader 的新全局参数，必须打包进现有未用 `float4` 通道（如 `_ArkLightUpH[127].yzw`、`_EmissionColor.a`），或作为 `Texture2D`（`t7+`）或独立 Pass/变体实现。

| 渲染子系统 | 关键 Shader 全局变量 / RT / Keyword | 现有引擎支持状态 | 零宿主自定义地图缺口 |
|---|---|---|---|
| **1. 夜战/视野/污染/迷雾遮罩** | `_HGHighlightMap`(RT), `_HGShadowMatrix`, MPB `_Strength`/`_Color` | **有宿主相机时已支持**（`env_lighting_bridge.cpp` + `ark_scene_realtime_lights.hlsl`） | 缺**零宿主动态创建** `HighlightCamera`/`FogCamera` + `HighlightTile*`/`FogTile` 工厂 |
| **2. 水体深度/平面反射/水下折射/Spine 交界** | `_HGWaterDepthTex`(24-bit Depth RT), `_HGWaterReflTex`, `_HGUnderWaterTex`, `_HGWaterSurfaceZ`, `_HGCOPYDEPTH`, `_SpineOnWaterTile`, `_HGSpineClipFlag` | **水体区域已零宿主支持**（`special_surfaces.cpp` `AttachDynamicWaterEffect`） | 缺 `HGSceneTileWaterEffect`(单格动态潮汐)、`SceneSpineIntersect` 与 `WaterRippleEffect` 动态挂载 |
| **3. 逐地块溶解与材质动画（`act47side`）** | `_DissolveClip`（`env_038_act47side` `0->1` / `0.5s`）, `_Dissolve`, `_DissolveTex` | **缺口**（`ArkCustom/SceneRealtimeLights` 未声明 `_DissolveClip`；目前靠 `simplySetNotActive=1` 在 0.5s 末直接隐藏） | 需给非部署地面支持可选独立 `MeshTileGraphic` + 在不破 `21 $Globals` 下提供溶解裁剪（或平滑缩放/隐藏回退） |
| **4. 动态区域覆盖 RT** | `SceneTileEffectHandler` 自建 `256×256 RtTexture` + `RtCamera` | 运行时逻辑自包含 | `ArkCustom/SceneRealtimeLights` 未采样自定义 `RtTexture` |
| **5. 全局风场与壳层草** | `_HG_GlobalWind`, `_HG_GlobalWindTime`, `_WindStrength` | 未桥接 | 仅影响 `act56side`（9 场景）草地摇曳视觉，不影响玩法 |
| **6. 高度雾 / 方向雾** | `_HGHeightFog*`, `_HGDirectionalFog*`, `HG_HEIGHT_FOG`, `HG_DIRECTIONAL_FOG` | 未桥接（保留宿主雾效节点） | 纯大气表现层，可按需作为独立后处理/打包通道扩展 |
| **7. 相机后处理（调色/暗角/景深/震屏）** | `_HGColorGradingLut`, `_HGColorGradingExposure`, `HG_COLOR_GRADING`, `EnvCameraEffect`, `Opera` | **原生支持**（直接作用于 `Camera.main`，与地形 Shader 解耦） | 静态截图脚本会禁 `CameraController`，实时对战完全生效 |
| **8. 实时流体模拟** | `_FluidColorRT`, `_FluidVelocityRT`, `_FluidFlowMap`, `_FluidVorticity` | 未桥接（场景烘焙） | 仅 `act42side`(3) + `act54side`(1) 共 4 个场景 |
| **9. 场景阴影图 / Spine 阴影** | `_HGShadowMap`, `_HGShadowMatrix`, `_HGSpineShadowMap` | **已被我方 Tier 1+2 实时阴影替代**（`env_lighting_bridge` 自动关闭冲突 `ShadowCamera`） | 无（已解决 `_HGShadowMatrix` 冲突） |
| **10. 场景附加光 / Spine 光照** | `_HGRealTimeAddLight*`, `_SpineLightPos/Col`, `_SpineSRP*` | 地形由 127 盏实时 LTC PBR 灯光替代；Spine 未桥接 `SpineLightManager` | 纯光影表现增强项 |
| **11. 反射探针 / 多重平面反射** | `_HGReflectionTex`, `_HGEnvProb` | 地形由 Trilight 半球 IBL 替代；多反射有 `RebindCompanionWaterEffects` | 无玩法影响 |

---

### 3.3 预设装置、波次触发动作、符文与关卡脚本控制器全集

#### A. 预设装置与召唤物（`predefines.tokenInsts` / `tokenCards`：312 现网 / 975 全表）

全游戏 312 个现网实装装置全部独立打包在全局角色/装置资源包中，通过 `LevelData.predefines.tokenInsts[]`（场上预置，支持 `alias`、`hidden`、`overrideSkillBlackboard`）或 `tokenCards[]`（手牌可部署装置）直接生效，**与宿主 `.unity` 场景完全解耦**。按机制角色分为 6 大类：

1. **战术障碍与地形改造**：`trap_001_crate`(障碍物，70 关手牌), `trap_020_roadblock`(道路障碍物), `trap_097_hstone`(城防路障), `trap_040_canoe`(水上平台), `trap_119_rdrepair`(备用木材), `trap_264_xdplat`(伊斯贝塔高台), `trap_1105_accrate`(阻隔工事)。
2. **环境机制核心控制体（隐形/场上中枢装置）**：`trap_042_tidectrl`(涨潮控制), `trap_050_blizzard`(暴风雪), `trap_058_gunctrl`(伦蒂尼姆城防副炮), `trap_061_creep`(溟痕), `trap_092_vgctrl`(复仇黑手), `trap_098_mire`(沼泽控制), `trap_103_ymdgct`(地形增伤控制), `trap_121_gractrl`(重力), `trap_162_lrctrl`(十四章机制控制器), `trap_250_hlctrl`(寻根圣事), `trap_252_pckstp`(天命来袭)。
3. **交互型战场装置（充能/触发/攻击/阻流）**：`trap_002_emp`(震撼装置), `trap_005_sensor`(侦测器), `trap_007_ballis`(弩炮), `trap_008_farm`(指挥终端), `trap_009_battery`(便携式补给站), `trap_010_frosts`(源石冰晶), `trap_011_ore`(源石祭坛), `trap_013_blower`(源石流发生装置), `trap_014_tower`(留声机), `trap_025_prison`(禁锢装置), `trap_043_dupilr`(破碎支柱), `trap_048_neonlamp`(城市霓虹), `trap_057_wpnsts`(冰淇淋机), `trap_062~064_magic*`(低音号/回音壁/谐振器), `trap_139_dhtl`(阻流阀), `trap_140_dhsb`(泵站), `trap_146_dhdcr`(天桩), `trap_181_sgray`/`182_sglink`(结晶桩), `trap_186_cnvfwks`(烟花发射器), `trap_196_cnnon`(盐坨子炮), `trap_211/212_cj*tow`(火灶), `trap_267~269_xdmac*`(雪崩装置), `trap_340_dctnode`(觉醒道标), `trap_341_dsjtzd`(自爆榴弹)。
4. **可拾取/采集/肉鸽宝箱与遗物**：`trap_251_buftrp`(遗物中枢,180关), `trap_760_skztzs`(年代之刺,163关), `trap_764_skzshp`(驮兽旅行家,150关), `trap_757~759`/`trap_222~225`/`trap_320~323`/`trap_065~068`/`trap_108~110`（各代肉鸽宝箱/雕伥/葫芦/恶笼草）、`trap_516~522_xb2*`（生息资源与清理障碍）。
5. **友方 NPC / 助战中立单位**：`trap_024_npcsld`(盾卫,72关), `trap_016_peon`(临时雇员), `trap_075~078_*arm*`(动力装甲), `trap_079_allydonq`(猎潮的骑士), `trap_158_lrsteam`(查尔斯·林奇), `trap_228_mptxs`(特雷西斯)。
6. **特殊模式指令卡**：`trap_069~072/082_*card`（保全派驻战术发讯器）。

#### B. 波次动作（`12` 种 `ActionType`）、符文（`69+31`）、演出（`21 OperaNode`）与全局选项

| 控制器层 | 现网覆盖规模 | 核心枚举 / 类清单与用途 |
|---|---:|---|
| **波次 `ActionType`** | 12 种（`hiddenGroup` 688 关） | `SPAWN`(0, 3024关), `PREVIEW_CURSOR`(1, 491关), `STORY`(2, 193关), `PLAY_BGM`(4, 16关), `DISPLAY_ENEMY_INFO`(5, 808关), **`ACTIVATE_PREDEFINED`(6, 783关 — 按 alias 唤醒隐藏预置装置/单位)**, **`PLAY_OPERA`(7, 48关 — 触发演出/全屏水淹/改格/镜头)**, **`TRIGGER_PREDEFINED`(8, 10关 — 向预置装置发信号如 `trap_050_blizzard#1:Left`、`trap_250_hlctrl:ShownNextTile`)**, `BATTLE_EVENTS`(9, 13关 — `WaitBase`/`battle_event_prts_error`), `WITHDRAW_PREDEFINED`(10, 16关), `DIALOG`(11, 26关), `EMPTY`(13, 149关) |
| **`BasicLevelRune`** | 32 类（69 `runes` + 31 `optionalRunes`） | 核心机制注入符文：`LGlobalEnvSystem`(`env_system_new`, 480关), `LGlobalBuffNew`(`env_gbuff_new`, 75关), `LGlobalBuffNewWithUnitVerify`(`env_gbuff_new_with_verify`, 45+6关), `LGlobalLevelScript`(`env_level_script_new`), `LHiddenGroupEnable/Disable`(341+31关), `LPredefinesInstEnable`(49关), `LPredefinesTokensRandomSpawnOnTile`(98关), `LForbidLocation`(84关), `map_tile_blackb_assign/add/mul`(37关), `enemy/char_dynamic_ability_new`(60关) |
| **`OperaController`** | 58 关 / **21 `OperaNode`** | 表现与玩法混合演出：`CameraShake`, `MoveCamera`, `ColorGrading`, `GlobalAudio`, `PlayAudio`, `PlayEffect`, `PlayScreenEffect`, `PlayCameraEffect`, `PlayMapEffect`, `FinishHoldEffectIfExist`, `FinishTileHoldEffect`, **`RewriteTileOptionsInArea`(动态改写区域可部署性)**, **`CreateBuffInArea`**, **`CreateBuffToCertainId`**, `PauseGame`, `SetSpawnEnemyAllowance`, **`TriggerEnvSystemOpera`**, `KillAllEnemy/Neutral/Character`, `Act46SideCreateOrCleanMapEffect` |
| **`options.configBlackBoard`** | 77 种键 | 最高频集中在生息演算/大地图相机与区域划分（`CAMERA_START_GRID`, `CAMERA_VIEW_LEVEL`, `enable_camera`, `enable_war_fog`, `rect_1..20`, `disable_character/enemy_gbuff`）、保全发牌（`legion_*`）、卫戍布局（`default_pos_*`）及战前/战后对话（`dialog_before/after_battle`） |
| **`branches` / `extraRoutes`** | 940 关 / 915 关 | 供 Boss 阶段转换、装置销毁（`branch_id`）及 `EnvToEmitBranch` 动态派发支线波次与额外路线 |
| **`CameraPlugin`** | 6 个 AB（现网 2 关） | `CommonCameraMovePlugin`(`0.5s`/`5.0s`), `CommonDitherCameraPlugin`, `Act49sideCameraMovePlugin`(`5.0s`), `CameraMoveAdvancedPlugin`(`act55side`: `_originOffset=(-19,0,0)`; `main_17`: `_originOffset=(0,-4,0)`) |
| **`TileDynamicPositionController`** | `Tile` 内置懒加载控制器 | 唯一内置实现 `EnvActionToSetTileGraphicPos`（`act47side`），详见第 4.6 节 |

---

### 3.4 强场景绑定组件清单（2,709 个 `.unity` 场景实测）

2,709 个场景共解析出 **89 个脚本（0 未解析）**：23 个引擎样板 + 29 个已在 `[uc]tiles` 的地块逻辑脚本 + **37 个场景独占脚本**。在 37 个场景独占脚本中：

| 分组 | 数量 | 精确脚本类名（场景出现次数 / 涉及系列） | 对零宿主自定义地图的影响 |
|---|---:|---|---|
| **① 机制耦合视觉控制器** | **11** | • `HGSceneWaterEffect` (528 / 34系列)<br>• `HGSceneTileWaterEffect` (71 / 9系列：`act27/29/35/50/53side` 等)<br>• `HighlightCamera` (84 / 7系列：`act13/31/40/45side` 等)<br>• `HighlightTile` (32 / 5系列：`act13/45side` 等)<br>• `HighlightPolluteTile` (26 / 3系列：`act31side` 等)<br>• `CollectCertainObjsInScene` (26 / 3系列：`act31side` 等)<br>• `FogCamera` (93 / `sandbox_1`, `act1/2autochess`)<br>• `FogTile` (88 / `sandbox_1`)<br>• `HGGlobalWindController` (9 / `act56side`)<br>• `SceneShellGrass` (9 / `act56side`)<br>• `SceneFluidSimulation` (4 / `act42side`, `act54side`) | **零宿主地图上默认缺失**。<br>其中 `HGSceneWaterEffect` 已实现动态挂载；`HighlightCamera` / `HighlightTile` / `HighlightPolluteTile` / `FogCamera` / `FogTile` 具备高度通用性，**可通过 C++ 工厂动态挂载（Tier 2A）**；`HGSceneTileWaterEffect`、`SceneFluidSimulation`、`HGGlobalWindController` 属特化渲染（Tier 2B） |
| **② 通用渲染 / 相机 / FX** | **12** | `SceneDirectionalFog`(1280), `PostProcessVolume`(1240), `EnvMapRepack`(549), `ShadowCamera`(392), `CameraController`(293), `SetEnvProbPos`(149), `SceneAddLight`(103), `SceneShaderEffect`(73), `SceneSpineIntersect`(21), `SceneDepth`(19), `SceneUIVignette`(8), `SceneSRPBatch`(3) | 纯氛围/光影渲染，已有 `ArkCustom/SceneRealtimeLights` + Tier 1&2 阴影 + Theme Pack 灯光体系覆盖，**不影响机制运行** |
| **③ 非标准模式 / 奇象巡展启动器** | **14** | `ArkventSceneConfigContainer`/`Graphic`, `ConstructLandLauncher`/`PageBinder`, `SandboxV3BuildLauncher`, `SceneDitherTrigger`, `SceneDofController`, `SceneSpineDepth`, `SpineLightManager`, `FxUVTweener`/`Advance`, `SceneMultiReflection`, `UIViewStatusDriver`, `SceneWaterTrigger` | 仅生息建造界面与奇象巡展 Hub 使用，与标准战斗自定义地图无关 |
| **④ 隐式命名场景对象查找（非独立脚本但强依赖层级命名）** | **2 处** | • `MapSubGraphicHolder`：`act47side_08/ex08` 查找 `key="fade"`（172/216 渲染对象，Boss 二阶段背景溶解）；`act45side` 查找 4 向光源网格<br>• `Act48SideManager._CollectMapObjects()`：按名称查找 `_poolParentName` / `_poolName` / `_poolFlowerName` | 零宿主地图上查找返回空时，多数会跳过视觉表现（不影响玩法），如需完整表现需提供可选命名字典绑定钩子 |

---

## 第 4 节：从简到难 6 大典型机制解剖（逻辑层 × 控制器层 × 表现层三层拆解）

### 4.1 简单类：传送门 / 活性源石 / 热泵通道 / 医疗符文（Tier 0）

| 机制 | 逻辑层（`LevelData` + `[uc]tiles`） | 控制器层（C# 类与生命周期） | 表现层（VFX 与自定义地图要点） |
|---|---|---|---|
| **传送门**<br>`tile_telin` / `tile_telout` | `MapData.tiles[]` 放置两格（基类 `Torappu.Battle.Tile`），**无自身逻辑代码**；真正的传送完全由敌方路线 `routes[].checkpoints[]` 的 `DISAPPEAR(5)` → `WAIT(1)` → `APPEAR_AT_POS(6)` 驱动 | 无专用控制器（`Route` 路径点状态机直接执行消失/等待/再出现） | **预制体 `_effect=""`（空！）**。原版靠烘焙 3D 楼梯/门洞区分；零宿主自定义地图必须由 `_common_functional` 3D 楼梯/传送环或 `tileData.effects[]` 提供明确出入口标识（`CustomLevelBuilder.link_portal_pair` 已生成规范路线点） |
| **活性源石**<br>`tile_infection` | `BuffTile`，黑板键：`damage`(100), `atk`(0.5), `attack_speed`(50), `duration`(300) | `BuffTile` 挂载 1 条静态 `BuffData`，单位进入/停留自动挂 Buff | **自带 `_effect="map_promote_01"`**，进入 `tile.effectHolder`；我方引擎 `tile_styling.cpp` 已自动识别 `has_vanilla_effect` 并下沉地砖 `+0.004u` 防遮挡，零宿主开箱即用 |
| **热泵通道**<br>`tile_volcano`（及 `tile_volspread`） | `CastTile` + `UniformRandomTrigger` + `PhysicsRange`，黑板键：`damage`(800), `cd_min`(10), `cd_max`(15) | `UniformRandomTrigger` 周期触发 `CastTile` 施放无视双抗伤害（`tile_volspread` 附带 `preEff="tile_volcano_03"` 预警与 8 格溅射） | **自带 `_effect="map_eruption_02"`**（`tile_volspread` 为 `tile_volcano_01`），喷发粒子与预警均从 `battle/prefabs/effects/` 动态加载，零宿主开箱即用 |
| **医疗符文**<br>`tile_healing`（及 `defup` / `bigforce` / `gazebo` / `defbreak`） | `BuffTile`，黑板键如 `HP_RECOVERY_PER_SEC_BY_MAX_HP_RATIO`(0.03) / `def` / `base_force_level` / `atk_scale` | `BuffTile` 静态 Buff，零外部依赖 | **预制体 `_effect=""`（空！）**，若零宿主不补发功能底板贴花（`GAP-7`），玩家看不出此处是医疗/特种/防御格！ |

---

### 4.2 中等·潮汐涨落：`act12side` 多索雷斯假日（Tier 1–2）

- **逻辑层**：
  - 核心地块：`tile_deepsea`（`DynamicBuffTileWithExtraOptions`，3 种动态模式：退潮平地 / 浅水 / 涨潮深水，挂 `ResetTileWhenCharacterLeave`）与 `tile_deepwater`（深水禁入区）。
  - 核心装置：`trap_042_tidectrl`（涨潮控制，通过 `overrideSkillBlackboard` 配置 `duration`、`sea_drown[ally].ep_damage_ratio`/`value`、`sea_drown[enemy].attack_speed`/`damage`）、`trap_040_canoe`（特制水上平台，手牌可部署于深水格）、`trap_046_oxygen`（防水蚀镀膜装置）。
  - 关卡标签：`mapData.tags = ["water"]`。
- **控制器层**：
  - 无需专用 `GlobalEnvSystem`！潮汐周期完全由 `trap_042_tidectrl` 的技能状态机驱动，涨潮时切换 `tile_deepsea` 的 `DynamicBuffTileWithExtraOptions` mode 并施加水蚀元素损伤；11 关同时配合 `operaConfig` + 波次 `PLAY_OPERA("screen_submerged_start")` 播放潮涌全屏演出。
- **表现层与自定义地图耦合**：
  - 水面渲染依赖 `HGSceneWaterEffect`（23/24 场景），我方引擎 `special_surfaces.cpp` 已实现零宿主 `AttachDynamicWaterEffect`（支持 24-bit Depth RT 与 5 大官方水体家族）。唯一欠缺是涨潮瞬间水面上涨动画与 `Opera` 全屏水幕的视觉同步（逻辑与 `tile_deepsea` 模式切换特效完全独立可跑）。

---

### 4.3 中等·夜战与视野体系：`act13side` 长夜临光 × `act40side` 相见欢 × `main_12`（Tier 1–2）

Arknights 存在**两代视野/夜战实现**，必须区分：

1. **第一代夜战（`act13side` 长夜临光，复用至 `campaign`/`legion`/`rune`/`memory`）**：
   - **逻辑层**：`mapData.tags = ["night"]` + `level.globalBuffs = ["night_map_default"]` + `predefines` 中的 `trap_048_neonlamp`（城市霓虹）与 `trap_049_candle`（骑士之徽）。
   - **控制器层**：`Map._CreateController(MapTags.NIGHT)` 实例化 **`Torappu.Battle.NightMapController`**（仅 `3` 个 `MapController` 之一），通过 `RewriteTileOptions(tile, AdvancedBuildableMask)` 和 `_UpdateBrightTiles(tile)` 动态开关每个格子的可部署视野权限。
   - **表现层**：场景中烘焙 `HighlightCamera`（渲染至全局 `_HGHighlightMap` 与 `_HGShadowMatrix`）+ 逐格 `HighlightTile`（`HighlightTile_KXML2.0`）。我方 `env_lighting_bridge.cpp` + `ark_scene_realtime_lights.hlsl` **已完整支持采样 `_HGHighlightMap` 调制地形明暗**；但在零宿主自定义地图上，缺少一个类似 `AttachDynamicWaterEffect` 的**零宿主合成 `HighlightCamera` + `HighlightTile` 工厂**（`GAP-5`）。
2. **第二代视野/火灶（`main_12` 惊霆无声、`act40side` 相见欢）**：
   - `main_12` 采用 **`env_005_mainline12_sightSystem`**（`Mainline12SightManager` + `EnvTileInfoMaker`）+ `globalBuffs: ["mainline12_sightManager"]` + `cbuff_max_cost`，**无需场景烘焙 `HighlightTile`**，由 `EnvTileInfoMaker` 运行时动态挂接视野组件。
   - `act40side` 相见欢由 `trap_211_cjgtow`（火灶）/ `trap_212_cjbtow`（废弃火灶）提供逻辑，场景中搭配 `HighlightCamera` + `SceneAddLight` + `HGSceneWaterEffect` 表现灯火明暗。

---

### 4.4 中等·农田污染扩散与天师桩：`act31side` 怀黍离（Tier 1 逻辑 / Tier 2 视觉）

- **逻辑层**：
  - **关键实测纠偏**：`act31side` 关卡网格本身使用**普通 `tile_road`/`tile_floor`/`tile_wall`**（而 `tile_pollution_road*` 是 `ro3`/`sandbox_1`/`main_16` 使用的另一套 `DynamicBuffTileFixed`）。
  - 核心装置：`trap_139_dhtl`（阻流阀，13 关手牌）、`trap_140_dhsb`（泵站，15 关手牌）、`trap_146_dhdcr`（天桩）。
- **控制器层**：
  - 由 `LevelData.runes[]` 中的 `env_system_new` 注入 **`env_010_act31side_pollute`**，包含 4 个组件：`GlobalEnvSystem` + **`PollutedAreaManager`**（将连通水田划分为 `PolluteAreaData` 区域，按 `init_pollut_value` 周期扩散/由天师桩与阻流阀净化）+ **`EnvPolluteTileExecutor`** + `EnvActionToUnit`。
- **表现层与场景耦合**：
  - 全部 24 个 `act31side` 场景同时烘焙了 4 个场景独占组件：**`HighlightCamera`** + **`HighlightPolluteTile`**（全活动共 1,928 个实例）+ **`CollectCertainObjsInScene`** + **`HGSceneWaterEffect`**。
  - `EnvPolluteTileExecutor` 调用每个地块 `TileGraphic` 下的 `HighlightPolluteTile.SetHighlightStrength(strength)`，由 `HighlightCamera` 渲染污染遮罩贴图并叠加到水田/地表。
  - **自定义地图现状**：`env_lighting_bridge.cpp` 已实现 `HighlightPolluteTile` 状态快照与恢复，但零宿主自定义地图需要动态创建 `HighlightCamera` + `HighlightPolluteTile`（`GAP-5`），即可零宿主还原紫黑色病害田地扩散视觉。

---

### 4.5 中偏难·行星重力与滚石赛道：`act25side` 孤星（Tier 1）

- **逻辑层**：
  - 核心地块：`tile_grvtybtn`（**`GravityButtonTile`**，黑板 `activate_block_cnt` / `source_direction`）、`tile_ristar_road` / `tile_ristar_road_forbidden`（基类 `Tile`，自带 `_effect="map_038_sign_force_03"` 轨道标记）。
  - 核心装置：`trap_121_gractrl`（重力控制器，覆写 `gractrl_s_ally[equal/opposite].attack_speed`）+ 滚石敌人 `EnemyRistar`。
  - 标签与符文：`mapData.tags = ["act25side_extra"]`，2 关额外加载 **`env_006_act25side_extra`**。
- **控制器层**：
  - `GravityButtonTile` 挂载 `UniformRandomTrigger` + `GlobalRange`，周期检测格上干员阻挡数（`>=1`）或敌人重量（`>=3`），向 `trap_121_gractrl` 发送信号翻转全图重力方向并播放方向流光特效；`env_006_act25side_extra` 中的 **`Act25SideExtraManager`** 负责行星滚石交互与 `[env]block_gractrl`。
- **表现层与场景耦合**：
  - **零场景独占逻辑脚本！** 全活动 27 个场景中除通用的 `SceneDirectionalFog` / `EnvMapRepack` / `SetEnvProbPos` 外，没有任何重力专属场景脚本。只需把 `tile_grvtybtn`、`tile_ristar_road*`、`trap_121_gractrl` 与 `env_006_act25side_extra` 写入 `LevelData`，再给 `tile_grvtybtn` 补一个清晰的 3D 踏板样式（`GAP-7`）即可 100% 零宿主运行！

---

### 4.6 复杂标杆解剖：`act47side` 未许之地（现实之上六百米）浮力地块（Tier 1–2）

用户点名重点考察的**“现实之上六百米”浮力地块**，是本次全量审计中**最具架构启发意义的案例**。以下全部细节均直接核验自 `analysis/il2cpp/dump.cs`、`[uc]envsystems.ecd9bd.ab -> env_038_act47side.prefab`、`[uc]tiles.d4e70e.ab`、`enemy_handbook_table.json` 与 `historical_ab/level_act47side_{02,08,ex08}.ab`：

```mermaid
flowchart TD
    A["LevelData.runes[]: env_system_new = env_038_act47side<br/>+ MapData.tiles[]: tile_balloon / tile_balloon_fbd (普通基类 Tile)"] --> B["GlobalEnvSystem (env_038_act47side.prefab, 9 组件)"]
    B --> C["Act47SideBattleManager (EnvManager)<br/>将相邻 tile_balloon* 聚类为多个 FloatAreaHolder 浮空岛"]
    U["单位出生/退场 (UnitBornFinishManager)<br/>+ 2x EnvActionToUnit -> Nodes.Act47SideAddForceToBalloon<br/>+ 敌方热气球/螺旋桨(+upForce) / 残骸(-up/+downForce)"] --> C
    C -->|"upForce > downForce<br/>_TriggerFloat / _TriggerDrop -> _FloatCoroutine"| D["① 缓存岛上干员 BuildInfo (dir/pos/cardUid/spRatio/hpRatio)<br/>② 写入地块黑板 TILE_FLOAT_TARGET_HEIGHT (0.4f)<br/>③ 派发事件 floating_start / floating_end / tile_center_float"]
    D --> E["EnvActionToSetTileGraphicPos<br/>(实现 IDynamicPositionDeltaProvider)<br/>驱动 Tile.TileDynamicPositionController"]
    E --> F["30Hz OnFixedUpdate 平滑插值 m_delta:<br/>• 沿 -Z(上) 移动 tile._graphic / _allGraphicList / effectHolder<br/>• 高度 >= 0.1f 时翻转 charMotionMode 赋予干员阻挡飞行单位能力!<br/>• _RebuildArea/_RebuildCard 按新高度无损重建干员(act47side_hide_hand_rebuild)"]
    D --> G["EnvLineCoverTiles (mapeff_068_range_01, followTileDynamicHeight=1)<br/>+ EnvAudioSignalToTile (tile_float / tile_drop)"]
    Boss["UR-8 Boss enemy_1579_nstmom 二阶段<br/>Nodes.Act47SideSwitchToBanGroundMode"] --> C
    C -->|"SwitchToBanGroundMode()<br/>派发 drop_out / drop_out_all"| H["EnvSetTileGraphicMat:<br/>• 地面地块: _DissolveClip 0->1 (0.5s) + simplySetNotActive=1<br/>• Boss场景背景: MapSubGraphicHolder('fade') _DissolveClip 1->0"]
```

#### 三层精确拆解

1. **逻辑层（100% 零场景锁死）**：
   - 地块定义：`tile_balloon`（“可浮空区块”，`heightType=0, buildableType=3, passableMask=3`）与 `tile_balloon_fbd`（不可部署组成格，`buildableType=0`），二者在 `[uc]tiles.d4e70e.ab` 中均为**最普通的基类 `Torappu.Battle.Tile`**，无任何自定义子类。
   - 浮力实体（经 `enemy_handbook_table.json` 核实）：
     - 上升浮力（`+1 upForce`）：`enemy_10153_nsblon`/`_2`（热气球/强力热气球）、`enemy_10150_nsheat`/`_2`（炙烤/焦香螺旋桨）。
     - 下降重力（`+1 downForce`）：任何部署在浮空岛上的我方干员（由 `env_038_act47side` 内置两个 `EnvActionToUnit` 监听 `unit_born`/`unit_finish` 自动调用 `Nodes.Act47SideAddForceToBalloon` 加减 `force=1`）、`enemy_10151_nspace`/`_2`（行天卫生间/救护车，首次击倒掉落重型残骸抵消 1 点浮力）、Boss `enemy_1579_nstmom`（女妖河谷的拂哀菈，技能【归于遗忘】施加 `+2 downForce`，二阶段调用 `Nodes.Act47SideSwitchToBanGroundMode` 进入 600 米高空禁地面模式）。
   - **现网存活铁证**：虽然 `act47side` 活动关卡已轮换，但 **`env_038_act47side` 当前就在 PC 2.8.01 现网肉鸽 `ro6` 的 `level_rogue6_4-1` 与 `level_rogue6_4-1_dlc1` 中直接通过 `runes[env_system_new]` 运行**！
2. **控制器层（`env_038_act47side.prefab` 全部 9 个精确组件）**：
   - `GlobalEnvSystem`（`allowAutoLoad=0`, `_sideType=1`）
   - `Act47SideBattleManager`（`_balloonTileKeys=["tile_balloon","tile_balloon_fbd"]`, `_floatingHeight=0.4`, `_floatTime=0.4`, `_floatTwest=0.04`, `_floatAllowDropProtectionTime=1.3`, 内部 `FloatAreaHolder` 维护 `upForce`/`downForce`/`isFloating`/`buildCaches`）
   - `EnvActionToSetTileGraphicPos`（**全游戏唯一的 `Tile.TileDynamicPositionController.IDynamicPositionDeltaProvider` 实现**，监听 `floating_start`/`floating_end` 读取 `TILE_FLOAT_TARGET_HEIGHT`）
   - `Tile.TileDynamicPositionController`（`Tile` 懒加载内置组件，首次 `BindDynamicPositionDeltaProvider` 时快照 `_graphic` / `_allGraphicList` / `effectHolder` 初始位姿到 `m_defaultTransformStatus`；30Hz 沿 `-Z` 向上位移；当高度 `>= HEIGHT_CHANGED_TO_FLY_BLOCK_MOTION_MODE (0.1f)` 时自动允许岛上近战干员阻挡飞行敌人！）
   - `UnitBornFinishManager` + `2× EnvActionToUnit`（干员上下场自动增减 `downForce`）
   - `EnvSetTileGraphicMat`（二阶段 `drop_out` 驱动 `_DissolveClip 0->1` / `0.5s` 并设 `simplySetNotActive=1`；`drop_out_all` 驱动 `MapSubGraphicHolder("fade")`）
   - `EnvLineCoverTiles`（沿 `in_balloon_area` 边缘绘制 `mapeff_068_range_01` 发光框，且 `followTileDynamicHeight=1` 自动随岛升降！）
   - `EnvAudioSignalToTile`（播放 `tile_float` / `tile_drop` 音效）
3. **表现层与我方 `CustomMapSystem` 现状核查**：
   - 核查 `level_act47side_{02,08,ex08}.ab` 实测：**0 个场景自定义逻辑脚本**，仅包含 35 个（`08` 关）独立 `MeshTileGraphic`（`S_playground_high*`/`Low*`/`path*`）+ Boss 关的 `MapSubGraphicHolder("fade")`（172/216 个背景节点）。
   - **我方引擎已经做对的部分**：`map_topology.cpp` 已将 `tile_balloon`/`tile_balloon_fbd` 标记为 `is_dynamic_block`，`dynamic_tiles.cpp` 已生成 6 面封闭独立块并直接挂在 `__DynamicTiles` 下（避免挂在 `effectHolder` 引发 2 倍位移 BUG），且 `RefreshDynamicTransformAnchors()` 已安全避开 `m_dynamicPositionController == null` 的提前初始化崩溃！
   - **仅剩的 2 个明确表现缺口**：
     - **`GAP-1`**：`tile_styling.cpp` 跳过了 `is_dynamic_block`，导致 `tile_balloon*` 无法使用 Theme Pack 3D 材质/样式（目前只能画程序化平色方盒）；
     - **`GAP-2`**：若要完整还原 UR-8 Boss 二阶段“地面溶解脱落”，非部署地面格目前被合批进 `__Terrain_LowlandRoad`/`__Terrain_HighlandForbidden` 而没有逐格 `MeshTileGraphic`，且 `ArkCustom/SceneRealtimeLights` 尚未声明 `_DissolveClip`（目前仅能依赖 `simplySetNotActive=1` 在 0.5s 末瞬间隐藏）。

#### 附：现代多系统联动活动横向对比（`act34side` ~ `act56side`）

| 活动 | 核心机制组合 | 逻辑是否零宿主便携 | 视觉/特殊依赖 |
|---|---|---|---|
| `act34side` 生路 | `CreepTile`(溟痕扩散) + `trap_155~157` + `Opera` | **是（T0–1）** | `HGSceneWaterEffect`（已零宿主支持） |
| `act38side` 揭幕者们 | `tile_cnvfuse*` + `env_020_act38side` + `env_033_fever` + `ConveyorEnemyTileListener` | **是（T1）** | `EnvCameraEffect`（原生支持）+ 水体 |
| `act46side` 雪山降临1101 | `env_037_act46side`（雪崩区+边缘线 `map_067_xian_01`）+ `IceTile` + `trap_264~269` + `Opera` | **是（T1）** | `Act46SideSceneEffectBehaviour` 仅装饰背景 |
| `act49side` 辞岁行 | `WordTile`(`tile_character*`) + `env_037_act49side_print_manager` + 9 种字块 `trap`（**`crisis_v2_05-01` 现网存活**） | **是（T1）** | Boss 关可选 `act49side_camera_move_plugin` |
| `act52side` 昨日海 | `tile_alchemy_road/wall` + `env_044_act52side` + `trap_338_almytw` + `map_V074_line_05_01` | **是（T1）** | `Act52SideFireSeedHudPlugin`（HUD 插件） |
| `act55side` 时间啊，向前！ | `tile_trench`(`UpdateTileHeight`) + `env_048_act55side_trench` + `trap_341/342/347/355` | 普通关 **是（T1）**；Boss 关 **T3** | 需修 `GAP-4` 战壕高度对齐；Boss 关依赖 `act55side_camera_move_plugin`（`-19` 双屏镜头） |
| `act56side` 星星不愿入睡 | `tile_act56side_dream_road/wall` + `env_056_act56side_dreamkeeper_manager_iter2` + `Act56SideChainStateMachine` + `trap_340_dctnode` | **是（T1）** | 场景风场草地（`HGGlobalWindController` + `SceneShellGrass`）纯视觉装饰 |

---

## 第 5 节：自定义地图功能机制适配架构思路与方案对比（未实施，待拍板）

> **核心原则重申**：本项目首先是**自定义地图引擎**（让创作者能像拼乐高一样，在零宿主原创地图上自由组合功能地块、装置、天气、环境控制器与自定义规则），官方活动复刻仅作回归验证与能力标尺。本节所有设计均为**提案**，在您拍板前不修改任何代码。

### 5.1 现有引擎缺口总清单（实测精准定位）

综合 IL2CPP 与引擎源码核查，当前距离“零宿主自定义地图自由使用全游戏绝大多数功能机制”，仅隔着以下 **7 项 C++ 表现缺口 + 1 项 SDK 序列化缺口**：

| 编号 | 级别 | 定位 | 精确问题描述 | 影响范围 |
|---|---|---|---|---|
| **SDK-1** | **高** | `level_builder.py` | `CustomLevelBuilder` 尚未暴露 `add_env_system()`、`add_global_buff()`、`add_rune()`、`set_map_tags()`、`add_block_edge()`、`add_wave_action(ACTIVATE/TRIGGER/WITHDRAW_PREDEFINED/PLAY_OPERA)`、`add_branch()`、`set_config_blackboard()`（`to_level_dict()` 硬编码写 `None`），尽管底层 `battle.cpp` 已整包反序列化 `Torappu.LevelData`！ | 阻塞全部 Tier 1 机制（含 `act47side`/`act25side`/`act38side`/`act46side`/`act49side` 等）在 SDK 中声明 |
| **GAP-1** | **高** | `tile_styling.cpp:166,200` / `dynamic_tiles.cpp:240` | `tile_styling.cpp` 跳过 `is_dynamic_block`，导致 `tile_balloon*` 无法使用 Theme Pack 3D 样式与材质 | `act47side` 浮力地块外观 |
| **GAP-2** | **高** | `custom_map_system.cpp:365-390` / `ark_scene_realtime_lights.hlsl` | ① 合批的非部署地面无逐格 `MeshTileGraphic`，`EnvSetTileGraphicMat` 无法对它们执行溶解/隐藏；② `ArkCustom/SceneRealtimeLights` 无 `_DissolveClip`（且 PS 在 `21/21 $Globals` 红线）；③ 零宿主无 `MapSubGraphicHolder` 注册表 | `act47side` 二阶段地面溶解、`act45side` 定向光网格 |
| **GAP-7** | **中高** | `special_surfaces.cpp` / `_common_functional` | `[uc]tiles` 中大量经典 Tier-0 地块（`tile_telin/out`, `tile_healing`, `tile_defup/defbreak`, `tile_bigforce`, `tile_grass`, `tile_gazebo`, `tile_icestr/icetur_*`, `tile_grvtybtn`, `tile_balloon*`）默认 `_effect=""`，零宿主无烘焙地标会“隐身” | 几乎所有零宿主功能地块的可读性 |
| **GAP-3** | **中** | `map_topology.cpp:13-15` | `IsPitKey()` 把 `tile_woodrd` 硬编码为永久静坑，隐藏了未破坏状态的木桥 | `act26side` 可破坏步道 |
| **GAP-4** | **中** | `map_topology.cpp` / `custom_map_system.cpp` | `UpdateTileHeight` 地块（`tile_stairs`, `tile_passable_wall*`, `tile_trench`）需核验 `ReadMapGrid` 读取 `ImportInit` 后真实高度并生成过渡台阶/凹槽 | `act23side` 玉门工事、`act55side` 战壕 |
| **GAP-5** | **中** | `env_lighting_bridge.cpp` / `scene_harvester.cpp` | 零宿主场景无 `HighlightCamera` / `FogCamera`；虽已支持 `_HGHighlightMap` 采样，但缺动态创建相机的工厂（参照已成功的 `AttachDynamicWaterEffect`） | `act13side` 夜战、`act31side` 农田污染、`sandbox_1` 战争迷雾 |
| **GAP-6** | **低中** | 场景层级契约 | `Act48SideManager._CollectMapObjects()` 查命名 GO、`Act45SideManager` 查 4 向 `MapSubGraphicHolder`、`Act55SideBossManager`/`Mainline17BossManager` 双屏镜头切换 | 极少数活动专属视觉编排 |

---

### 5.2 四级复杂度分级（Tier 0 ~ Tier 3）

基于实测耦合度，全游戏机制天然收敛为 4 个清晰层级：

| 分级 | 定义与技术实质 | 覆盖比例（按标准 `actside`+主线机制估测） | 代表机制清单 |
|---|---|---:|---|
| **Tier 0：零控制器即插即用** | 纯 `LevelData`（地块 + 黑板 + 路线点 + `predefines` 装置）直接驱动客户端自带 `[uc]tiles`/`[uc]traps`。引擎仅需做好“防遮挡 + 空 `_effect` 地块视觉兜底（`GAP-7`）+ 修 `tile_woodrd`/`UpdateTileHeight`（`GAP-3/4`）”。 | **~50%** | 传送门、活性源石、热泵通道、岩浆喷射、医疗/防御/特种/防空/腐蚀符文、地穴、草丛、排气格栅、冰面与转角冰、芦苇丛、溟痕、盐漠流沙、晦明之印、临时步道、云梯、交接格、兔子洞、及 312 种官方装置（箱子/留声机/弩炮/冰晶/祭坛/城防炮/暴风雪/火灶等） |
| **Tier 1：纯数据加载便携控制器** | 在 Tier 0 基础上，于 `LevelData` 声明 `runes[env_system_new]` / `globalBuffs[]` / `mapData.tags[]` / `blockEdges[]` / `Opera` 即可在零宿主地图 100% 驱动官方运行时控制器（**零场景独占脚本**）。动态位移动块（`tile_balloon*`）补齐 `GAP-1` 即可完美呈现主题化浮空岛！ | **~35%**（累计 **~85%**） | **`act47side` 浮力地块核心玩法（浮空/升降/对空阻挡/热气球与残骸平衡/边缘发光框）**、`act25side` 孤星重力与滚石、`act18side` 留声机法术回路、`act33side` 接驳铁链、`act38side` 狂欢烟花与引线、`act41side` 草毯树丛、`act42side` 入梦砖、`act43side` 摄影机区域、`act46side` 雪崩区域、`act49side` 活字拓印、`act51side` 警戒塔、`act52side` 塑能束、`act55side` 战壕、`act56side` 明晰梦域、`main_12/14/15/16` 主线机制、全图暴雨/落雷/烈日天气 |
| **Tier 2：可复用渲染控制器动态挂载** | 逻辑 100% 在 `EnvSystem`/`MapController` 中，但视觉强依赖特定场景渲染组件（`HighlightCamera`/`HighlightPolluteTile`/`FogCamera`/`HGSceneTileWaterEffect`）或每格溶解材质（`_DissolveClip` + `MapSubGraphicHolder`）。可通过 C++ **动态组件工厂**在零宿主地图合成挂载（完全复刻已验证成功的 `AttachDynamicWaterEffect` 模式）。 | **~12%**（累计 **~97%**） | `act13side` 夜战探照灯、`act31side` 农田污染遮罩、`act12side`/`act27side`/`act35side` 动态格水体、`act47side` UR-8 Boss 二阶段地面溶解与 `fade` 背景渐隐、`sandbox_1` 战争迷雾、`act45side` 旋转光束、`act48side` 喷泉水池命名节点桥接 |
| **Tier 3：专属模式 / 双屏演出 / 定制脚本** | 强依赖专属 `GameMode`（自走棋/生息建造/联机/足球/保全发牌 UI）、专属双屏镜头插件（`act55side`/`main_17` Boss 切换半场）、或 `LevelScript` 定制脚本（`act44side_sp01..03`）。 | **~3%**（尾部长尾） | 卫戍协议、促融共竞、阵地足球、生息演算建造模式、保全派驻卡牌循环、`act55side`/`main_17` Boss 双屏切场、`act44side_sp01..03` |

---

### 5.3 三种架构路线对比与取舍

| 维度 | 路线 A：纯官方数据透传 + 表现层桥接（“原生优先”） | **路线 B：双轨融合架构 — 原生官方机制库（Tier 0–2）+ `CustomStageSystem` 原创机制 DSL（推荐）** | 路线 C：自研 C++ 全量重写机制逻辑 |
|---|---|---|---|
| **核心思想** | 仅打通 `LevelData` 全部字段序列化（SDK-1）+ 修复 C++ `GAP-1..7` 并增加动态 `HighlightCamera`/`FogCamera` 工厂，**100% 复用客户端原版 `[uc]tiles`/`[uc]envsystems`/`[uc]globalbuffs`/`[uc]traps`** | **左轨（官方机制积木库）**：完全采用路线 A，将全游戏 Tier 0–2 机制封装为声明式 **Mechanic Preset**（如 `enable_buoyancy_600m()`、`enable_night_vision()`、`enable_lonetrail_gravity()`），自动注入对应的 `tileKey` + `runes[env_system_new]` + `traps` + 视觉样式包。<br>**右轨（原创自定义机制）**：复用意外发现已存在于仓库中的 **`CustomStageSystem`（`StageZone` + `StageLink` + `StageMeter` + `Schedule` + QuickJS）**，供创作者编写官方没有的原创机制（如自定义周期涨潮、原创元素反应地块、自定义浮力规则等），并通过统一的 `TileDynamicPositionController` / 视觉桥接层渲染！ | 抛弃官方 `[uc]envsystems`/`[uc]tiles` 子类，用我方 C++ 钩子重实现所有地块与环境逻辑 |
| **工程量与风险** | **最小**（Python SDK + 少量高内聚 C++ 表现补丁，零新增游戏逻辑 Hook） | **适中且分阶段**（Phase B1~B2 零风险落地左轨，Phase B3 按需开放右轨与高级动态渲染） | **极大**（需逆向重写 80 个 `EnvManager` + 24 个 `Tile` 子类 + 990 个 `GlobalBuff`，且极易与官方 30Hz 定点数物理/仇恨/AI 出现偏差） |
| **官方机制保真度** | **100%**（与官方同源 30Hz 定点数逻辑） | **100% 官方保真 + 无限原创扩展** | 难以保证 100% 数值与边界一致 |
| **自定义地图创作体验** | 可自由混搭官方所有机制（如“莱塔尼亚高台 + 未许之地浮空块 + 孤星重力 + 怀黍离污染”），但无法改写官方 `EnvManager` 写死的内部常数 | **最佳**：既能一键混搭官方机制积木（零脚本），也能用 `CustomStageSystem` 造全新玩法（如自定浮空高度/触发条件/原创地块 Buff） | 自由度高，但前期投入周期过长 |
| **与现有展示层架构的兼容性** | 100% 正交，不污染 121 Theme Packs v2 | 100% 正交：Theme Pack 专注视觉，新增独立的 **Mechanic Pack / Functional Visual Registry**，双层自由正交组合 | 容易侵入 `CustomMapSystem` 核心管线 |

> **推荐结论**：强烈推荐 **路线 B（双轨融合架构）**，并严格按“先左轨（零风险快速解锁 85%+ 官方机制）→ 再补 Tier 2 动态渲染桥 → 最后按需打通右轨原创机制”节奏推进。

---

### 5.4 推荐的分阶段落地路径（待批准后启动）

#### Phase B1：打通 Tier 0 + Tier 1 底座（解锁全游戏 ~85% 机制，改动最小、收益最大）
1. **SDK 完备化（`SDK-1`）**：扩展 `CustomLevelBuilder`，支持一等声明式 API：`add_env_system(env_key, blackboard)`（生成标准 `runes[env_system_new]`）、`add_global_buff(prefab_key, blackboard)`、`add_rune()`、`set_map_tags()`、`add_block_edge()`、`add_wave_action()`（支持 `ACTIVATE_PREDEFINED` / `TRIGGER_PREDEFINED` / `WITHDRAW_PREDEFINED` / `PLAY_OPERA`）、`add_branch()`、`set_config_blackboard()`，并同步更新 `from_stage()` 保留上述字段。
2. **功能地块视觉兜底体系（`GAP-7`）**：盘点所有空 `_effect` 的常用功能地块（传送门、医疗、防御、特种、防空、腐蚀、冰面、草丛、重力踏板、浮空区块等），统一建立数据驱动的 **Functional Visual Registry**（优先复用/补全 `_common_functional` 的 3D 资产与主题自适应贴花，确保零宿主一眼可读、绝不与主题割裂）。
3. **3 个定向 C++ 小补丁（`GAP-1`, `GAP-3`, `GAP-4`）**：
   - `GAP-1`：`dynamic_tiles.cpp` 支持按 `tile_key_styles`（自定义材质/3D 块）构建 `tile_balloon*` 动态封闭块；
   - `GAP-3`：`map_topology.cpp` 将 `tile_woodrd` 从无条件静坑改为可切换表面；
   - `GAP-4`：校验 `UpdateTileHeight`（`tile_stairs`/`tile_passable_wall*`/`tile_trench`）的 `ImportInit` 后高度采样与网格生成。
4. **30Hz 实机冒烟矩阵**：用 4 张零宿主原创测试图实机验证——① 经典组合图（传送门+活性源石+热泵+医疗+冰面+路障）；② 孤星重力+滚石图（`tile_grvtybtn`+`trap_121_gractrl`+`env_006_act25side_extra`）；③ **零宿主浮力地块图（`tile_balloon*` + `env_038_act47side` + 热气球/干员起降/对空阻挡 30Hz 实测！）**；④ 现代机制混搭图（如 `act46side` 雪崩或 `act49side` 活字拓印）。

#### Phase B2：Tier 2 通用渲染控制器动态挂载（解锁 ~97% 机制视觉完整度）
1. **动态 `HighlightCamera` / `FogCamera` 工厂（`GAP-5`）**：复刻 `special_surfaces.cpp::AttachDynamicWaterEffect` 的成熟模式，在 `env_lighting_bridge.cpp` 中增加零宿主自动生成 `HighlightCamera` + `HighlightTile` / `HighlightPolluteTile` / `FogCamera` + `FogTile` 的能力，让 **夜战探照灯（`act13side`）、农田污染遮罩（`act31side`）、战争迷雾（`sandbox_1`）** 在任何零宿主主题上完整呈现！
2. **动态逐格隐藏/溶解支持（`GAP-2`）**：为配置了 `EnvSetTileGraphicMat` 的地图提供按需非部署格独立 `MeshTileGraphic`（`per_cell_ground_graphics` 开关，默认关闭不影响常规地图合批性能），并在严守 WineD3D `<=21 $Globals` 红线前提下支持溶解/淡出视觉（如打包通道或独立溶解变体）与可选 `MapSubGraphicHolder` 背景分组绑定（完整支持 `act47side` UR-8 Boss 二阶段地面脱落）。

#### Phase B3：高级组合预设（Mechanic Presets）与 `CustomStageSystem` 原创机制打通
1. **声明式 Mechanic Presets 库**：封装 15~20 个高频官方机制包（如 `buoyancy_600m`, `lonetrail_gravity`, `night_vision`, `cropland_pollute`, `kjerag_ice_blizzard`, `tide_flood`, `magic_circuit`, `reed_fire`, `avalanche`, `word_printing`），让创作者一行代码即可把机制组合到任意 Theme Pack 地图上。
2. **右轨原创机制桥接**：为 `CustomStageSystem` 的 `StageZone` 暴露可选的视觉叠加（区域描边、动态高度驱动、贴花切换）与 `TileDynamicPositionController` 通用自定义高度接口，使创作者不仅能复刻 `act47side` 浮力，还能发明自己的“电梯/浮岛/机关桥”原创机制。

#### Phase B4（按需/低优先级）：Tier 3 特殊长尾
- 对 `act48side` 命名节点、`act45side` 定向光网格、`act55side`/`main_17` 双屏镜头及专属 `GameMode` 保持明确边界说明，仅在用户有明确单点需求时做按需适配，不污染核心引擎。

---

### 5.5 需你拍板的 5 个关键设计决策

在启动任何代码修改之前，建议优先确认以下 5 个问题：

1. **路线选择**：是否认可 **路线 B（双轨融合：优先复用官方 `[uc]tiles`/`[uc]envsystems`/`[uc]traps` 零风险覆盖 Tier 0–2，再结合已有 `CustomStageSystem` 支持原创自定义机制）**？
2. **空 `_effect` 功能地块的视觉风格策略（`GAP-7`）**：对于 `tile_telin/out`、`tile_healing`、`tile_defup`、`tile_bigforce`、`tile_balloon*` 等原版靠烘焙地板图标展示的地块，在零宿主原创地图上你更倾向于：
   - **选项 A（推荐）**：统一由“功能贴花/3D 配件层”叠加在当前主题包的真实地砖材质之上（保留每个主题的风格统一性，同时清晰传达功能语义）；
   - **选项 B**：直接复用原版活动专属 3D 地砖整块替换（辨识度最像原版，但在跨主题混搭时风格可能跳戏）；
   - **选项 C**：两层兼顾——默认走主题融合贴花（A），支持在 `tile_key_styles` 一键切换为原版 3D 地砖（B）。
3. **首批实机验证标杆优先级（Phase B1）**：我们计划优先拿 **4 个从简到难的零宿主标杆**跑通 30Hz 实机闭环：① 经典功能地块全家桶（传送门/源石/热泵/医疗/冰面）；② `act25side` 孤星重力+滚石；③ **`act47side` 现实之上六百米浮力地块（起浮+对空阻挡）**；④ `act13side` 夜战或 `act31side` 农田污染（Tier 2 动态相机）。你希望优先把哪些机制放在第一批？
4. **`act47side` Boss 二阶段溶解（`GAP-2`）的取舍**：在零宿主地图上，普通浮空岛的起浮/降落/对空阻挡只需 `GAP-1`（极轻量）；而 Boss 二阶段整片地面溶解（`_DissolveClip` + 逐格拆分地面 Mesh + `fade` 背景）属于额外工作量（`GAP-2`）。你是希望**一期先打通通用浮空岛升降与对空阻挡，二阶段整图溶解放 Phase B2**，还是**一期就一步到位支持地面溶解**？
5. **跨机制混搭的冲突边界**：官方 `EnvManager` 之间大部分是正交可叠加的（例如 `env_038_act47side` + `env_006_act25side_extra` + 常规装置理论上可同时出现在一张自定义地图的 `runes[]` 中），但部分机制共用同一渲染通道（如 `HighlightCamera` 同时被夜战和污染使用）。是否需要我们在 SDK `validate()` 阶段加入**机制兼容性静态检查（Conflict Linter）**，提前拦截已知的渲染/状态冲突组合？
