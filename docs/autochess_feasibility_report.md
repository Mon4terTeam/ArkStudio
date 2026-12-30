# 卫戍协议（`act3autochess` / 规程）本地可玩化深度可行性调研报告

> 调研基准：明日方舟 PC 端 2.8.01 客户端资产（`resources.sqlite`、`level12`、`activity_table`、`battle_misc_table`、100 个 `level_act3autochess_*` FlatBuffers）、`dump.cs` 与 `GameAssembly.dll` x86-64 反汇编。

---

## 一、核心结论：好不好做？值不值得做？

**结论：比肉鸽局外更可控、护城河极高、完全可行，但工作量集中在“Python 服务端规则引擎”而非客户端逆向。**

之所以社区几乎没人做出本地可玩的卫戍协议，真正卡住大家的是 **三道门槛**：
1. 必须有能脱离官服登录、直启战斗与 `level12` UI 系统的原生运行宿主（ArkStudio 已有 `ArkStudioPlayer.exe` 底座）；
2. 卫戍协议（哪怕单人模式）强制走自定义大端二进制 TCP 协议 + Boss 回合 20Hz 帧同步，不能像肉鸽那样靠纯 HTTP JSON；
3. 客户端只负责 30Hz 战斗模拟，商店/三合一/经济/盟约判定/服务端卫戍特质/分队技能必须由服务端驱动。

本次深度逆向证实，**这三道门槛全部没有死路（零加密、零缺包、零 `home.unity` 依赖、全部 15 回合波次与 16 个 Boss 均在客户端内）**，并且做好本地 TCP 服务器后还能 **天然附赠 2~4 人局域网联机合作**。

---

## 二、五大关键技术实锤

### 1. 可以 100% 跳过 `home.unity` / 登录 / 24 个大厅 HTTP，3~5 秒直启
- **独立战斗内 UI 场景**：客户端内置 **`battle_additive_modules.unity`（`level12`，13.9 KB）**，专门在战斗中独立挂载 `UIPageController`、UI 相机、`DataBindSystem` 与 `UIAssetLoader`。
- **前后端 UI 彻底解耦**：全部战斗内商店、备战席、盟约面板、装备/替换弹窗、分队技能、回合与 Boss HUD 均在 `ui/autochess/[uc]autochessbattle`（4.46 MB）与 `[uc]autochesscommon`（4.71 MB）中，**完全不依赖 `home.unity` 和 18.92 MB 的大厅 `[uc]autochessouter`**。
- **官方现成直连入口**：客户端自带 `AutoChessService.StartReconnectBattle(CommonJoinEntry, AutoChessServiceParam)`，直接连 `127.0.0.1:<port>` 的战斗 TCP 服即可跳进第 1 回合备战，彻底绕过登录、大厅 HTTP 和 `AutoChessTeamServer`。
- **单人/多人共用同一套协议**：反汇编 `AutoChessUtil._IsMultiServiceMode`（`0x1828E44B0`）证实 `SINGLE (1)` 与 `MULTI (2)` 均走 `AutoChessDataBridgeMultiPlayer` + `AutoChessBattleServer` TCP；只有教程 `mode_training_2` (`LOCAL=0`) 走 `AutoChessDataBridgeLocalPlayer`。

### 2. 为什么不复用 `AutoChessDataBridgeLocalPlayer`？
- 反汇编证实 `AutoChessDataBridgeLocalPlayer` 是给 `mode_training_2` 写死的 **4 回合教程脚本**：
  - 16 个关键接口为空实现（包含 `ReqAddBondStackCount`、`ReqUseMagic`、`ReqSelfChoiceSelect`、`ReqPauseSingleMode` 等）；
  - `ReqUsePlayerSkill` 忽略技能 ID 写死发棋子，`ReqBattleFinish` 永远判胜且不扣玩家生命；
  - 开启 `is_training=true` 会激活 `AutoChessTutorialManager` 拖拽锁并把表切换到 `#training` 数据。
- **结论**：
  - **单回合战斗沙盒（Milestone 1）**：可进程内直接填充 `AutoChessDataCenter`（保持 `is_training=false`）实现无网络极速 30Hz 战斗测试；
  - **完整 9/14/15 回合可玩循环（Milestone 2 & 3）**：采用 **本地 Python TCP 服务器 + 官方 `AutoChessDataBridgeMultiPlayer`** 是最干净的架构——战斗内零侵入 Hook、100% 复用原版精美商店/棋盘 UI、规则在 Python 里易测易热更，且无缝扩展到 2~4 人局域网联机。

### 3. TCP 协议：零加密、零压缩、大端二进制（仅 ~25 个核心战斗包）
- 反汇编 `ServerNetMsgSerializer`、`RRPairMsgProcessor` 与 `Torappu.DataStream.ByteArray` 确认：
  - **零 TLS、零加密、零压缩、零 HMAC**；
  - **外层 8 字节大端帧头**：`[uint32_be payloadLen][uint32_be msgId][payload]`；
  - 仅 3 对 `IRRPProtocol` 请求-响应包（`317/354` 买棋、`359/360` 死亡观战、`823/824` 大厅名片）在 `payload` 最前多 4 字节 `[int32_be reqId]`；
  - **内层编码**：`Torappu.DataStream.ByteArray` 大端二进制（`String` 为 1B 长度、`String2` 为 2B 长度、`ByteEnum` 为 1B、`List2` 为 2B 数量）。实现编解码器时需逐个核对 `OnRead`/`OnWrite` RVA，注意部分 C# `int` 字段在线路上会窄化为 1 字节（如 `ShopBuyChessUp.slotId`）。
- 全战斗协议 `AutoChessBattleProtocol` 共 **47 个 MsgId**，单人可玩核心只需实现 **~25 个**（心跳 `1/2`、加入 `5/6`、全量同步 `300`、加载就绪 `303`、状态切换 `302`、备战同步 `306`、就绪 `307/310`、商店操作 `315/317/354/319/320/321`、装备 `323`、出售 `325`、移子 `327/328`、特殊/自选 `331/332/333`、技能/法术 `351/376`、战斗上报 `311/313/335/337/339/371`、Boss 帧同步 `341/343/344/348`、暂停/退出 `372/374/105/110`）。
- 战斗内反作弊元数据 `ID 371`（`AutoChessBattleInfoCheckMeta`）直接发往本地 TCP 服，可安全忽略；战后加密战报 `CommonFinishBattleRequest` 由 `ArkStudioPlayer` 已有结束拦截逻辑直接绕过。

### 4. 客户端波次、资产与战斗模拟完整度（100% 齐全）
- **资产零缺失**：全客户端 99 个 `*autochess*` AB 包（164.43 MB，直启战斗仅需约 118 MB 子集），**112 / 112** 个全局 Buff Prefab 与 **14 / 14** 个动态能力 Prefab 全部就绪。
- **100% 波次与 Boss 都在客户端**：100 个 `level_act3autochess_*` FlatBuffers 文件包含：
  - 12 张大地图模板（`m01..m12`，36×55 多层大棋盘）+ 36 个子场 Prefab（`_sub_01` 个人防线、`_sub_02` 援助防线、`_sub_03` Boss 战，整局在同一个 Unity 场景内靠 `SetActive` 切换，回合间不重载场景）；
  - 全部第 1~13 回合波次（`01..07`、`h01..h06`）+ 10 个 14 回合 Boss（`h07_*`）+ 6 个 15 回合隐藏 Boss（`h08_*`）+ 援助关卡（`escaped_single`/`escaped_multi`）。
- **动态换怪器就在客户端**：`AutoChessLevelEnemyManager.RandomEnemyGenerater` 会在客户端根据 `stageSeed` 自动替换 6 类占位敌怪生成整局 15 回合波次，并在 **`LoadingReadyUp (ID 303)`** 中上报给服务器！本地服务器直接消费并分配 `instId` 即可，不用重造换怪器。
- **三种战斗执行模型**：
  1. **普通战 `BATTLE`（R1~R13）**：客户端本地 30Hz 跑完，中途流式上报击杀/漏怪/叠层，结束发 `SelfBattleFinishUp (311)`。
  2. **援助战 `HELP_BATTLE`**：客户端本地 30Hz 跑完，结束发 `HelpBattleFinishUp (313)`。
  3. **Boss 战 `BOSS_BATTLE`（R14/R15，含单人模式）**：客户端进入 **`inStepMode = true`（20.00 Hz，`0.05s/帧`）**，仅在收到服务器 **`StepDn (ID 348)`** 时推进帧，通过 `ActionUp (ID 341)` 上报伤害/击杀/叠层。本地服务器只需每 50ms 广播一帧 `StepDn` 并汇总 `COST_BOSS_HP`（需在 90 帧内确认 `BOSS_STATE_CHANGED`，否则客户端会回滚 Boss 血量）。

### 5. 数据完备度与服务端规则引擎工作量（清晰的 80/20 分布）

| 模块 | 客户端已自带 | 必须由本地服务端补齐 |
|---|---|---|
| **基础配置** | 26 模式（无 PvP，纯单人/2~4人合作）、10 活跃地图、16 Boss 血表、61 策略分队、73 技能定义、26 盟约触发条件、312 干员棋子、116 装备（含全部融合配方）、商店升级价与槽位、买卖价 | 仅 ~6 张小表：各商店等级抽卡概率、卡池张数（社区已测 T1~T6 为 `24/28/36/32/16/10`）、每回合基础金币、高难 `aceffect_enemy_*` 排期、95 个特殊选择池、漏怪扣血权重 |
| **467 条 `effectBuffInfoDataDict`（97 Opcode）** | **188 条（40.3%）纯客户端执行**（11 个战斗 Opcode），无需服务端实现 | **272 条需服务端执行**（86 Opcode）：前 **25 个 Opcode 即覆盖总计 85.2%**（398/467）；长尾约 55 个是一次性单分队技能（每个 10~30 行 Python，可增量补全） |
| **345 条 `garrisonDataDict`（卫戍特质）** | **176 条（51.0%）`IN_BATTLE` 纯客户端执行** | **169 条 `SERVER_*` 需服务端执行**（32 类）：前 **12 类即覆盖 81.1%**（137/169），且所有参数/黑板全部写在客户端表里 |

---

## 三、与集成战略（肉鸽）局外对比

| 维度 | 集成战略（`rogue_6` 局外） | 卫戍协议（`act3autochess` 本地服） |
|---|---|---|
| **外围系统复杂度** | 184 关、27 区域、357 剧情事件、420 选项、4 结局、平面图/零件/行动力/商店状态机 | 10 张静态图 + 线性 9/14/15 回合循环，零剧情分支与地图生成 |
| **UI 复用成本** | 需接入 `home.unity` 动态页或重做复杂网页 UI | **100% 原生战斗内 UI 复用**（`level12` + `autochessbattle`），Web 只做开局选图/选策略 |
| **网络协议** | 62 个无状态 HTTP JSON REST | 1 个有状态无加密二进制 TCP 服（~25 核心战斗包 + 20Hz Boss 步进） |
| **服务端规则量** | ~71 个局外藏品 Opcode + 420 事件脚本 + 大量隐藏权重 | 核心 ~25 效果 Opcode + ~12 卫戍特质即可达到 >80% 完整可玩，长尾逐个补齐 |
| **额外亮点** | 纯单人 | **天然可扩展 2~4 人局域网联机合作** |
| **社区竞品** | 已有多个肉鸽战斗/模拟工具 | **社区基本空白，差异化价值极高** |

---

## 四、分阶段落地路线与工作量评估

### 阶段 0：直启技术验证（POC，~3~5 天）
- **目标**：验证 `ArkStudioPlayer.exe` 不加载 `home.unity`，直接加载 `ActivityDB` + `level12`（`battle_additive_modules`）+ `AutoChessMultiSceneHolder` + 时间窗 Hook（`_GetVersionedActData -> V3_1`）+ 连上本地极简 Python TCP 桩（`1/2/5/6/300/303/302`），**成功进入 `m01` 第 1 回合备战界面并弹出原版商店 UI**。
- **关键验收**：确认 `level12` 不会与 `battle_loader` 冲突、`FogCamera` / `PrefabLightmapData` 渲染正常、`AutoChessBattleUIPage` 可正常点击交互。

### 阶段 1：单人 14/15 回合核心可玩闭环 MVP（~2~3 周）
- **Python 二进制 Codec（~3 天）**：按 `GameAssembly.dll` 精确宽度实现 ~25 个核心战斗包与 ~30 个嵌套 DTO。
- **Python 规则引擎核心（~1.5~2 周）**：
  - 商店卡池/刷新/冻结/升级/买棋/卖棋/三合一精锐/装备穿戴与合成；
  - 棋盘站位校验与 26 盟约实时激活计算；
  - 消费客户端 `ID 303` 上报的波次生成第 1~13 回合战斗 + `HELP_BATTLE` 援防；
  - 20Hz `BOSS_BATTLE` 帧同步器（`ID 341 -> ID 348`）完整打通第 14/15 回合 Boss 战与结算；
  - 接入前 25 个高频效果 Opcode 与前 12 类高频服务端卫戍特质（覆盖 >80% 体验）。
- **Web 入口（~2 天）**：在 ArkStudio Web 里选地图（`m01..m10`）、难度模式（`mode_single_funny / 1..20`）、策略分队、自定义高阶卡池，点击一键启动直进第 1 回合。

### 阶段 2：全内容高保真补全（~2~3 周，可按优先级增量推进）
- 补齐剩余 ~55 个长尾分队专属技能 Opcode、剩余 20 类服务端卫戍特质、95 个特殊准备/自选事件与 20 阶单人难度敌方强化排期。

### 阶段 3：2~4 人局域网联机合作（~1.5~2 周，可选杀手级扩展）
- 同一个本地 TCP 服务器增加多客户端状态屏障、共享/轮抽 `SP_PREPARE`、双人 `HELP_BATTLE` 援防合并、观战（`355/357/378/379`）与多人共享 Boss 血条 20Hz 帧同步——**客户端零新增 UI 开发**。

---

## 五、核心风险与对策速查

1. **二进制字段窄化风险（中）**：`DataStreamUtil` 混用 1B/2B/4B，**不要只看 `dump.cs` 字段类型猜长度**，写 `autochess_codec.py` 时必须对照 `GameAssembly.dll` 各 `OnRead`/`OnWrite` RVA 逐字段确认。
2. **版本时间窗检查（中，漏了必炸）**：`AutoChessUtil._GetVersionedActData` 会按当前时间匹配 `act3autochess` `V3_1` 开放时间窗，需在 C++ 中 Hook 固定返回 `"V3_1"` 或校准时间偏移。
3. **`level12` 单例/相机/事件系统兼容（中）**：需在阶段 0 优先实机验证 `UISystemInBattle` 与 `ArkStudioPlayer` 启动流程不冲突、无双 `EventSystem` 或输入吞噬问题。
4. **隐藏数值表校准（低-中）**：抽卡概率曲线、回合金币与漏怪扣血权重先按 PRTS/NGA 实测数据做成独立可调 JSON 表，方便随时微调或支持“自定娱乐规则（如无限刷新/高金模式）”。
