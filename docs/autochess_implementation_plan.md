# 卫戍协议（`act3autochess` / 规程）全系统并行实施方案

> **基准**：明日方舟 PC 2.8.01 客户端资产（`activity_table` `V3_1`、`battle_misc_table`、100 个 `level_act3autochess_*` FlatBuffers、99 个 `*autochess*` AB 包、`level12` `battle_additive_modules`）与 `GameAssembly.dll` 反汇编实证。
>
> **总架构原则**：
> 1. **零 `home.unity` 直启**：`ArkStudioPlayer.exe` 通过 `ActivityDB` + `level12` + `AutoChessMultiSceneHolder` + `AutoChessService.StartReconnectBattle` 3~5 秒直连本地 Python TCP 服，100% 复用原版战斗内商店/备战席/盟约/分队 UI，**天然兼容单人 + 2~4 人局域网联机**；
> 2. **零猜长度的自动化协议生成**：用离线脚本直接扫描 `GameAssembly.dll` 全部 `OnRead`/`OnWrite` RVA，消灭手抄二进制协议的 1B/2B/4B 窄化坑（原评估 3 天 → 压缩至 < 1 小时）；
> 3. **高并行 Swarm 分工**：将 C++ 宿主、协议编解码、状态机/商店/波次、盟约/卫戍特质、装备/分队技能长尾拆分为严格**零文件冲突**的并行任务流，整套单人可玩闭环从“数周”压缩至 **数小时级 Wall-Clock**。

---

## 一、全局架构与职责切分（客户端 vs 本地 Python 服务端）

```mermaid
flowchart LR
  Web["ArkStudio Web 启动台<br/>选图 m01..m10 / 难度 1..20<br/>选分队 / DIY 卡池 / 娱乐参数"] -->|1. 生成 BattleSpec JSON| Sandbox["arkbattle.sandbox<br/>AB 规划 + 部署 (2.1s)"]
  Sandbox -->|2. 启动本地服| Server["Python asyncio TCP 战斗服<br/>127.0.0.1:&lt;port&gt;"]
  Sandbox -->|3. 启动原生宿主| Player["ArkStudioPlayer.exe<br/>ActivityDB + level12 + MultiSceneHolder"]
  Player <-->|"8B 大端头 + ByteArray 二进制<br/>(~25 核心 MsgId, 零加密)"| Server
  subgraph Client["客户端原生执行 (零重写)"]
    C1["全部战斗内商店/棋盘/盟约 UI"]
    C2["30Hz 普通战/援防战模拟"]
    C3["RandomEnemyGenerater 动态换怪<br/>(303 上报 1~15 回合波次)"]
    C4["18/26 盟约 + 180/335 卫戍特质<br/>+ 148/182 装备战斗效果"]
    C5["20Hz Boss 战帧同步渲染"]
  end
  subgraph PyServer["本地 Python 权威规则引擎"]
    S1["codec.py: 协议编解码 + RRP"]
    S2["shop.py: 卡池/刷新/冻结/三合一/融合"]
    S3["bonds.py: 26 盟约激活 + 叠层 + 奖励"]
    S4["garrisons.py: 7 钩子 + 32 服务端特质"]
    S5["waves.py + bounties.py: 15 回合 + 赏金 + 20Hz Boss"]
    S6["bands.py + effects.py: 61 分队 / 74 技能 / 95 事件"]
  end
  Player --- Client
  Server --- PyServer
```

---

## 二、十大子系统精确设计方案

### 1. C++ 直启宿主（`ArkStudioPlayer.exe`）+ AB 自动规划
| 改造点 | 目标文件 | 精确机制（已按 2.8.01 实证） |
|---|---|---|
| **1. `ActivityDB` 按需加载** | `native/battle.cpp` | 仅当 `sandbox.autochess.enabled` 时调用 `DBLoader.LoadTable(ActivityDB)`，普通关卡零开销 |
| **2. 时间窗同步 + 版本钩子** | `native/battle_hooks.{h,cpp}` + `battle.cpp` | 调用 `DateTimeUtil.SyncTime(1798588800)`（落在 `V3_1` 窗口 `[1794124800, 4092580799]` 内），并 Hook 唯一无 COMDAT 折叠的 `AutoChessActivityVersionProvider.TryGetCurrentVersionId` 强制返回 `"V3_1"`；同时防御性填充 `PlayerData.instance.data.autochessPerm` |
| **3. 零 Hook 注入玩家 UID** | `native/battle.cpp` | **避坑实锤**：`U8SDKInterface.get_uid()` 与 30+ 处 getter COMDAT 折叠到同一机器码地址，**严禁 MinHook**！改为直接向 `U8SDKInterface.get_Instance().m_authStatus.uid` 写入配置 UID |
| **4. 静音好友 HTTP 请求** | `native/battle_hooks.{h,cpp}` | Hook `AutoChessDataBridgeMultiPlayer._RequestFriendSimpleDatas`（唯一 RVA）直接返回，避免离线环境发 HTTP |
| **5. 独立战斗 UI 场景 `level12`** | `native/battle.cpp` | `SceneManager.LoadSceneAsync("battle_additive_modules", Additive)`，等待 `UIPageController.s_instance` 且 `m_isInited == true`（由原版 `KeepInBattleLoaderRoot` 自动跨场景存活） |
| **6. TCP 直连握手** | `native/battle.cpp` | 构造 `CommonJoinEntry` + `AutoChessServiceParam` 调用 `AutoChessService.StartReconnectBattle`，轮询直到 `AutoChessService.status.battleInfo.started == true`（即收到 `[6]` + `[300]`） |
| **7. 多子场生命周期** | `native/battle.cpp` | 严格复刻 `BattleLoader._DoLoad` 顺序：`AutoChessMultiSceneHolder(levelId, enableMulti)` → `ResourceCollector.GatherMultiLevelData(GetPreloadLevelData(), ...)` → `ProcessMainLevelData(ref level)` → `DoSubSceneLoad()` → 主场景加载完成后调用 `OnMainSceneLoaded(op)` |
| **8. `BattleInOut.InParams` & AB 规划** | `battle.cpp` + `sandbox.py` + `prepare.py` | 填充 `modeType=AUTOCHESS(15)`、`extraData=null`、`gameTag="autochess"`、`actMeta={activityId, meta:{mode_id, is_training:false}}`、空 `BattlePlayerData`；`sandbox.py` 自动打包 `activity_table`、`_sub_01..03`、`[uc]autochessbattle`、`[uc]autochesscommon`、`ac_n_initial`、`sceneeffectprofile`、`[uc]globalbuffs` 与 11 个预载特效 |

---

### 2. 大端二进制 TCP 协议编解码（`autochess/codec.py`）
- **帧格式**：`[uint32_be payload_len][uint32_be msg_id][payload]`（无加密、无压缩、无校验）。
- **RRP 请求-响应对**：仅 `317/354`（买棋）、`359/360`（死亡观战）、`823/824`（大厅名片）在 `payload` 最前加 4 字节 `[int32_be req_id]`。
- **核心 ~28 个战斗 MsgId 覆盖**：
  - 连接与生命周期：`1/2` HeartBeat、`5/6` CommonJoin、`105` QuitUp、`110` PlayerKickDn、`300` AllStateSyncDn、`302` ChangeStatusDn、`303` LoadingReadyUp、`372/374` Pause/Resume
  - 备战与商店：`306` PreparationStatusDn、`307` PrepareReadyUp、`310` PlayerStatusDn、`315` ShopRefreshUp、`317/354` ShopBuyChess (RRP)、`319/320` ShopFrozen、`321` ShopUpgradeUp、`323` UseEquipUp、`325` DestroyChessUp、`327/328` ChangePosition、`351` UseMagicUp、`376` UsePlayerSkillUp
  - 特殊准备与自选：`331/332` SpPreparePick、`333` SelfChoicePickUp
  - 战斗上报与 20Hz Boss：`311` SelfBattleFinishUp、`313` HelpBattleFinishUp、`335` KillEnemyUp、`337` EnemyEscapeUp、`339` AddBondUp、`371` BattleInfoCheckMetaUp（接受忽略）、`341` ActionUp、`343/344` HistoryUp/Dn、`348` StepDn
- **防错保障**：离线脚本 `ark-battle/tools/extract_autochess_wire.py` 直接反汇编 `GameAssembly.dll` 校验每个 DTO 的 `OnRead`/`OnWrite` 字节宽度（防止 C# `int` 窄化为 1B `WriteByte`、`String` 1B vs `String2` 2B、`ByteEnum` 1B 等隐蔽 bug）。

---

### 3. 商店、卡池、三合一精锐与装备融合（`autochess/shop.py`）
- **数据源（全量来自客户端 `V3_1` 表）**：
  - `charShopChessDatas`（155 常规干员棋子 + `charChessDataDict` 310 = 155 普通 + 155 精锐金卡）、`shopCharChessInfoData`（T1~T6 买卖价）、`shopLevelDataDict`（25 种模式各等级升级价与干员/装备栏位数）、`trapShopChessDatas`（70 商店装备）+ `trapChessDataDict`（116 装备，含 `upgradeNum=2` 精锐与 10→5 融合配方 `canFuse`/`fuseWith`/`fuseResult`）、`constData`（`shopRefreshPrice=1`、`maxDeckChessCnt=10`、`maxDeckEquipmentChessCnt=5`、`maxBattleChessCnt=8`）。
- **独立可配平衡表（`server_balance.json`）**：
  - `shop_tier_odds`（1~6 级商店抽卡概率）、`char_pool_copies`（社区实测 T1~T6=`24/28/36/32/16/10`）、`equip_pool_copies`（T1~T6=`8/8/6/6/4/3`）、`round_base_gold`（每回合基础资金，默认无利息且回合末清零，除非 `coin_carry_over`）、以及可选娱乐开关（无限刷新/高金/解锁高阶商店）。
- **关键规则**：
  - 每进入新回合休整期，商店升级费用自动 `-1`（下限 0），刷新未冻结槽位；
  - **三合一精锐**：同名棋子满 `upgradeNum`（常规 3 张，特例 `chess_char_2_18_a` 为 2 张）自动合成金卡，返还多余挂件装备，并触发 `SelfChoice` 晋升三选一礼盒（`tier + 1` 棋子自选）；
  - **装备二合一与融合**：2 件同基础装备自动合精锐金装；满足 `fuseWith` 配对的 5 对高阶装备（10 件）自动融合成目标 T6 融合装备（`fuseResult`）。

---

### 4. 盟约系统（`autochess/bonds.py` — 全量 26/26 盟约）
- **触发条件（全部数据驱动）**：
  - `0 = BOARD`（22 个：炎、萨尔贡、维多利亚、谢拉格、阿戈尔、叙拉古、卡西米尔、乌萨斯、伊比利亚、莱塔尼亚、精准、迅捷、灵巧、坚守、助力、突袭、不屈、调和、协防干员、独行、聚合、奥术）
  - `1 = BOARD_AND_DECK`（3 个：远见 `visiShip`、奇迹 `miraShip`、投资人 `investShip`，整备区即生效）
  - `3 = BOARD_ALL_CHESS`（1 个：绝技 `suntShip`）
- **赋盟约与联动**：支持 48 件 `giveBondId` 装备与 `maniShip`（调和：`other_bond_add_trigger_cnt`），每次 `ChangePosition [327]` / `UseEquip [323]` / 买棋后实时重算所有盟约激活态与层数，在 `328`/`306` 下发 `AutoChessBattleChessBondInfo`。
- **执行分工**：
  - **18 个纯战斗盟约**：仅含 `env_gbuff_new`，客户端 100% 原生执行；
  - **3 个半混合盟约**：`victoriaShip` / `kjeragShip`（服务端补 `bond_layer_added_reward_equip` 叠层发装备）、`deputShip`（服务端补 `bond_activated_add_layer` 激活加层）；
  - **4 个纯服务端盟约**：`visiShip`（`bond_layer_gain_coin` + `bond_goods_disc_tier2`）、`miraShip`（`bond_refresh_shop_next_free` + `bond_layer_shop_same_tier`）、`investShip`（`bond_layer_char_garrison_bonus` 强化特质）、`maniShip`（`other_bond_add_trigger_cnt`）。

---

### 5. 干员卫戍特质（`autochess/garrisons.py` — 335 条）
- **180 条 `IN_BATTLE`（53.7%）**：客户端原生执行，服务端零代码。
- **155 条 `SERVER_*`（46.3%）**：统一走 **7 个生命周期钩子** + **黑板驱动的 32 个 `effectType` 处理器**：
  1. `SERVER_PREP_FIN`（60 条）：休整结束结算叠层/发装/位置判定（`SERVER_ADD_BOND`、`SERVER_ADD_BOND_POSITION`、`SERVER_ADD_BOND_ACTIVATED_MOST_LAYER`、`SERVER_ADD_BOND_BOARD_EQUIP_CHAR` 等）；
  2. `SERVER_GAIN`（56 条）：买进/获得时即刻触发（`SERVER_GAIN_EQUIP`、`SERVER_POOL_EQUIP`、`SERVER_ONCE_GOLD`、`SERVER_ADD_BOND` 等）；
  3. `SERVER_PREP_START`（19 条）：休整开始发放免费刷新/特质叠加/金币/装备；
  4. `SERVER_BATTLE_FIN`（8 条）：单回合战后按存活/胜负叠层（`SERVER_ADD_ACTIVATED_BOND_BY_ALIVE_CHAR` 等）；
  5. `SERVER_CHESS_SOLD`（6 条）：出售时改价或触发特殊商品（`SERVER_SELF_SELL_PRICE_*`、`SERVER_SELL_CHESS_GAIN_SPECIAL_GOODS`）；
  6. `SERVER_PRICE`（4 条）：动态购买折价（`SERVER_CHESS_PRICE`）；
  7. `SERVER_REFRESH_SHOP`（2 条）：主动刷新叠层（`SERVER_GAIN_BOND_LAYER_BY_REFRESH_CNT`）。
- 前 **12 个高频处理器即覆盖 >81%**，全部 32 个处理器合计仅约 400 行 Python，可一次做全。

---

### 6. 怪物组、15 回合波次与 20Hz Boss 战（`autochess/waves.py`）
- **动态换怪零重写**：服务端只需在 `AllStateSyncDn [300]` 下发 `stageSeed` 与 `enemyTypes`；客户端 `AutoChessLevelEnemyManager.RandomEnemyGenerater` 会在本地按 `specialEnemyRandomTypeDict`(9) + `specialEnemyInfoDict`(93) + `enemyInfoDict`(9 池) + `randomEnemyAttributeDict`(456) 自动替换 6 类占位怪并生成全部 1~15 回合波次，再通过 **`LoadingReadyUp [303]`** 回传给服务端！
- **服务端波次管理**：
  - 接收 `[303]` 中的 `roundEnemies`，为每波每个敌怪分配单调 `instId`，构造 `SelfBattleData` 随 `ChangeStatusDn [302] (BATTLE)` 下发；
  - 结合 `battleDataDict`（R1~R7 `01..07`、R8~R13 `h01..h06`、R14 10 Boss `h07_*`、R15 6 隐藏 Boss `h08_*`、`escaped_single`）、`bossInfoDict.bloodDataDict` 与 `server_balance.json` 里的 20 阶单人难度倍率/敌方强化词条（`enemy_attribute_mul`/`add`）排期；
  - 漏怪扣血：监听 `337 EnemyEscapeUp` 与 `311 SelfBattleFinishUp`，按 `leak_hp_weights` 扣减目标生命（单回合上限 `costPlayerHpLimit=10`）。
- **20Hz Boss 帧同步器（单人/多人共用）**：
  - 进入 `BOSS_BATTLE (6)` 时启动 50ms（20.00Hz）步进循环，广播 `StepDn [348]`（含递增 `seq` 与 `duration=50`）；
  - 收到客户端 `ActionUp [341]` 中的 `COST_BOSS_HP` 后立刻扣减权威 Boss 血量，并在下一帧 `StepDn [348]` 打包 `BOSS_STATE_CHANGED` 确认（远快于客户端 90 帧回滚窗口），同步写入环形历史缓存支持 `343/344` 断线追帧；Boss 血量归零或超时即转 `SETTLE (7)`。

---

### 7. 赏金怪与悬赏决策（`autochess/bounties.py`）
- **117 种赏金怪（`enemyRewardTypeDict`：116 `enemy_kill` + 1 `enemy_alive`）+ 136 条 `ENEMY_GAIN` 效果**；
- 全部仅需 **3 个极简 Opcode**（< 80 行代码）：
  - `add_enemy_kill_gain_coin`（115 条）：监听 `SelfBattleKillEnemyUp [335]`，命中目标敌怪 ID 即时加金并记录战后收益；
  - `add_enemy_selfbattle_win_gain_coin`（20 条）与 `next_battle_add_enemy_win_gain_coin`（1 条）：监听 `SelfBattleFinishUp [311]`，未漏怪/获胜即发放悬赏金；
- 悬赏抽取：`effectChoiceInfoDict` 中 62 条 `BOUNTY_HUNT`（`choiceType=2`）在 `SP_PREPARE` / `SelfChoice` 推送 3 选 1，玩家选完 `[331]/[333]` 后挂载对应 `ENEMY_GAIN` 效果。

---

### 8. 策略分队、主动/被动技能与装备/自选事件（`autochess/bands.py` + `autochess/effects.py`）
- **61 个策略分队（`bandDataListDict`）+ 74 条技能（`skillInfoDataDict`）**：
  - 开局按所选 `bandId` 设定初始生命 `totalHp`（25~40）并加载 `effectId`；
  - 32 个被动技能接入生命周期事件总线；36 个主动技能通过 `UsePlayerSkillUp [376]` 校验冷却/回合可用次数/费用（`skillCost`/`skillAvailType`/`skillAvailCount`）与 4 类目标（`COMMON_CHESS` / `NO_TARGET` / `MAP_TILE` / `SHOP_SLOT`）；
  - **51 个分队 Opcode 分片策略**：前 9 个高频 Opcode（`preparation_start_gain_chess_from_round`、`env_gbuff_new_with_verify`、`auto_chess_effect_replace`、`skill_mark_char_inst_tag`、`prep_start_random_equip_in_round`、`skill_gain_bond_char`、`skill_mark_pos_grow_use_cnt`、`give_coin_in_round`、`prep_finish_char_bond_add_layer`）直接进核心引擎；剩余 ~42 个单分队专属 Opcode（每个 10~25 行）拆成 3~4 个互不冲突的模块文件由 Swarm 并行补齐。
- **116 件装备/法术（`323 UseEquipUp` / `351 UseMagicUp`）**：
  - 148/182 条效果为纯客户端战斗效果（`env_gbuff_new_with_verify` + `char_dynamic_ability_new`），服务端仅需补齐 **17 个服务端装备 Opcode**（如 `equip_destory_gain_random_coin`、`use_equip_reward_same_tier`、`equip_tier_recr_gift`、`use_equip_take_shop` 等）。
- **95 个特殊准备/自选事件（`effectChoiceInfoDict`）**：
  - 统一由 Choice 框架驱动：62 悬赏 + 18 免费装备补给 + 12 全局特殊事件（14 个 `global_special_choice_*` / `single_special_choice_*` Opcode，均为加层/发棋/发装/发金/升金）+ 2 策略自选 + 1 特殊赏金。

---

### 9. Web 启动台与联机预留（`tools/map_editor/`）
- 在 ArkStudio Web 平台新增 **「卫戍协议」** 模块页（与 Wiki / 干员 / 地图并列）：
  - 选择地图（`m01..m10` 10 张活跃图）、模式与难度（`mode_single_funny` / `mode_single_1..20`）、策略分队（61 选 1）、自定义 DIY 高阶卡池（含模组/潜能/技能设置）与可选娱乐参数（无限刷新/初始金币/起始商店等级）；
  - 点击一键启动 → 后端拉起本地 `AutoChessTcpServer` → 生成 `BattleSpec` → 拉起 `ArkStudioPlayer.exe` 3~5 秒直进第 1 回合备战界面。
- 联机预留：同一 `AutoChessTcpServer` 按 `uidIndex = 0..3` 多玩家数组建模，后续开放局域网 IP 即可让 2~4 台机器同时直连合作，客户端零新增 UI。

---

## 三、并行 / Swarm 加速排期（压缩至小时级，而非 3~5 天）

通过严格的文件所有权隔离（Zero Merge Conflict），全部开发分为 **3 个并行波次**：

| 波次 | 并行 Worker 与严格文件所有权 | 目标产出 | 预估 Wall-Clock | 当前进度 |
|---|---|---|---|---|
| **Wave 1：并行底座与核心引擎**（5 路并发） | • **W1-cpp-host**：`native/{battle,battle_hooks,configuration,native_bindings}.*` + `sandbox.py` / `prepare.py`<br>• **W2-wire-codec**：`tools/extract_autochess_wire.py` + `autochess/codec.py` + `test_codec.py`<br>• **W3-engine-core**：`autochess/{catalog,state,shop,bonds,garrisons,waves}.py` + `server_balance.json` + `test_engine.py`<br>• **W4-tcp-server**：`autochess/server.py`（组装 `codec` + `engine` + 20Hz Boss 步进 + E2E 闭环测试） | C++ `/W4 /WX` 编译通过、AB 2.1s 部署、全协议反汇编验真通过、纯 Python R1~R15 引擎单测全绿、**首次实机直启进 `m01` 第 1 回合备战** | **~2~3 小时** | **W1 已完成编译 & AB 部署；W2/W3 正在收尾；马上实机直启测试** |
| **Wave 2：全内容分片并行补全**（4 路并发） | • **W5-bands-a**：分队 1~30 专属技能 Opcode（`autochess/handlers/bands_a.py`）<br>• **W6-bands-b**：分队 31~61 专属技能 Opcode（`autochess/handlers/bands_b.py`）<br>• **W7-equips-choices**：17 个服务端装备 Opcode + 95 特殊准备/自选事件 + 32 卫戍特质尾项（`autochess/handlers/{equips,choices}.py`）<br>• **W8-web-ui**：Web 启动台页面（选图/难度/分队/DIY 卡池/娱乐参数）+ API 路由 | 61 分队 + 74 技能 + 26 盟约 + 335 卫戍特质 + 116 装备 + 95 事件 + Web 启动台全覆盖 | **~2~3 小时** | 待 Wave 1 实机闭环验收后即开跑 |
| **Wave 3：全流程实机验收 & 联机扩展**（2 路并发） | • **W9-e2e-qa**：R1~R15 完整单人实机试玩（含三合一/装备融合/赏金怪/R14-R15 20Hz Boss 战/暂停恢复/结算）+ Windows 便携包验真<br>• **W10-coop-lan**（可选）：多客户端状态屏障 + `HELP_BATTLE` 援防 + 观战 `355/357` + 4P 共享 Boss 血条 | 全流程零报错可玩 + 局域网 2~4 人联机 | **~1~2 小时** | 待 Wave 2 完成后 |

> **为什么不需要 3~5 天？**
> 过去估计慢在两点：(1) 手工逆向 ~30 个二进制 DTO 字段宽度容易踩 1B/2B 坑；(2) 单线程串行写 51 个分队技能 + 32 个卫戍特质。用 **自动化 `GameAssembly.dll` 反汇编提取协议 + 4~5 路 Swarm 零冲突并行分片**，Wave 1 + Wave 2 合计只需 **半天到一天** 即可达到高保真全量可玩！
