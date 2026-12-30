# 卫戍协议 (`act3autochess` V3.1 / V3.1.1 / V3.1.2) 本地单人模式实现、实机验证与自定义魔改指南

本文档记录 ArkStudio 对《明日方舟》2.8.01 卫戍协议（`act3autochess`，支持 **`V3_1_1_102` 12/23 平衡性2 [默认]**、**`V3_1_1` 12/02 平衡性1** 与 **`V3_1` 11/08 初版** 三版本热切换）本地单人全流程的完整实现架构、在真实 `ArkStudioPlayer.exe` 2.8.01 引擎中的实机动态验证数据，以及如何自由修改/魔改盟约、策略、干员特质与难度曲线。

---

## 0. 三版本规则与难度曲线切换（初版 / 平衡性1 / 平衡性2）

2.8.01 客户端 `activity_table.json` 内置了完整两套 `act3autochess` 快照（`V3_1` 与 `V3_1_1`），在此基础上 ArkStudio 完整支持全部三次官方规则/平衡版本（其中 `V3_1_1_102` 复用 `V3_1_1` 棋子/盟约/Boss 表，并叠加 12/23 平衡性2 难度词条曲线与 R3 `aceffect_enemy_1/15` 精确内存热更）：

| 对比维度 | `V3_1`（11/08 初版） | `V3_1_1`（12/02 1.0.1 平衡性1） | `V3_1_1_102`（12/23 1.0.2 平衡性2，**默认**） |
|---|---|---|---|
| **客户端表版本 (`client_version_id`)** | `V3_1`（155 棋子） | `V3_1_1`（156 棋子，含镜匠） | `V3_1_1`（156 棋子，含镜匠） |
| **老鲤 (`char_322_lmlee`) `garrison_40_a`** | `IN_BATTLE`（【炎】【投资人】每 3 层 +1% ATK） | `SERVER_PREP_FIN`（下回合 +1/+2 资金，整备区生效） | 同 `V3_1_1` |
| **策略调整** | `band_bonus` 24 HP；`band_iberia` 4 人解锁；`band_kjerag2` 送不融冰 | `band_bonus` 18 HP；`band_iberia` 开局可用；`band_kjerag2` 送耶拉 | 同 `V3_1_1` |
| **Boss 血量曲线 (`BossInfoDict`)** | 官方 `V3_1`（`boss_1` 规程 20 = `3,940,000`） | 官方 `V3_1_1`（`boss_1` 规程 20 = `4,334,000`） | 官方 `V3_1_1` |
| **终极/规程 20 15 回合累计难度 (`global_battle_effects`)** | R1 `1.20/1.10/+10/0%` → **R15 `15.96× HP / 2.14× ATK / +30 ASPD / +30% MSPD`** | R1 `1.20/1.10/0/0%` → **R15 `11.19× HP / 2.14× ATK / 0 ASPD / 0% MSPD`** | R1 `1.20/1.10/+5/0%` → **R15 `13.34× HP / 2.15× ATK / +15 ASPD / +15% MSPD`** |

> **说明**：
> - `mode_single_20`（规程等级 20）与 `mode_multi_abyss`（终极模拟）的 R1~R15 每一回合均已精确反解为官方 `aceffect_enemy_*` 叠乘序列，全 15 回合与官方三版对比表逐格一致（其中 `V3_1_1_102` R3 自动通过 `default_client_overrides` 热更 `aceffect_enemy_1` 移速为 `+15%`、`aceffect_enemy_15` 生命为 `+5%` 实现精确 `1.05 HP / +5 ASPD / +15% MSPD`）；`mode_single_1..19` / `标准/险境/绝境` 为按难度阶梯平滑插值的逐回合 `aceffect_enemy_*` 序列，可在 `server_balance.json` 中自由微调。
> - 切换方式：Web UI 卫戍协议页「规则版本（更新）」下拉框 / REST `GET /api/autochess/catalog?version_id=V3_1|V3_1_1|V3_1_1_102` & `POST /api/autochess/launch {"version_id": ...}` / Python `AutoChessSession.start(version_id=...)`。

---

## 1. 系统架构总览

ArkStudio 通过 **C++20 原生直启宿主 + Python 本地权威协议服务器 + AB 资源自动规划 + Web UI 一键启动台** 四层协同，实现零账号登录、1ms 本地回环、完整 2.8.01 原生 UI 与 30Hz 战斗的本地单人卫戍协议：

```mermaid
flowchart LR
    UI["Web UI 卫戍协议页<br/>(AutoChessView.tsx + autochess_routes.py)"] -->|POST /api/autochess/launch| Launcher["AutoChessSession<br/>(arkbattle/autochess/launcher.py)"]
    Launcher -->|启动 asyncio TCP 服务器| Server["AutoChessTcpServer<br/>(server.py + codec.py)"]
    Server --> Engine["权威规则引擎<br/>(catalog / shop / bonds / garrisons / bands / choices / effects / waves)"]
    Launcher -->|生成 BattleSpec + 客户端热更 Lua| Sandbox["AB 自动规划与 staging<br/>(sandbox.py + prepare.py)"]
    Sandbox -->|直启 2.8.01 原生客户端| Player["ArkStudioPlayer.exe<br/>(battle.cpp + standard_compat.cpp)"]
    Player <-->|53 种二进制协议帧 TCP 1ms| Server
```

### 核心模块清单

| 层级 | 模块路径 | 职责 |
|---|---|---|
| **C++20 原生直启** | `ark-battle/native/battle.cpp`、`standard_compat.cpp`、`native_bindings.inl` | 调用 `AutoChessService.StartReconnectBattle` 连接本地 TCP，加载 `battle_additive_modules` 叠加 UI 与活动子场景，构造 `BattleInOut` 与 `PlayerData` 自动登录态（`/W4 /WX` 0 警告） |
| **资源自动规划** | `ark-battle/src/arkbattle/sandbox.py`、`prepare.py` | 自动收集 `act3autochess` 全模式波次关卡、179 个动态随机/赏金敌人池（`EnemyInfoDict` + `SpecialEnemyInfoDict`）、商店干员/装备/陷阱 Token、`persist_se_0/1`、职业图标与 Boss BGM，长 `pre_battle_lua` 自动落盘至 `pre_battle_lua_path` |
| **二进制协议编解码** | `ark-battle/src/arkbattle/autochess/codec.py` | 反汇编级对齐 2.8.01 全部 53 条 `MsgId`（含大端序帧头、RRP 同步应答 `[317]/[354]`、字段重排结构体与 2 字节可空计数前缀） |
| **权威规则引擎** | `ark-battle/src/arkbattle/autochess/{catalog,state,shop,bonds,garrisons,bands,choices,effects,waves}.py` | 完整实现 V3.1 26 盟约、61 策略（51 种主动/被动技能指令）、7 类服务端特质钩子、17 种服务端装备/魔法指令、95 种三合一/特殊整备抉择、赏金与漏怪扣血、10Hz/30FPS Boss 锁步 |
| **本地 TCP 服务器** | `ark-battle/src/arkbattle/autochess/server.py` | 独立线程 `asyncio` TCP 服务器，处理完整生命周期、posCode 位打包（`(row << 16) | col` / 负数手牌槽）、审计日志与 10Hz×100ms（`m_stride = 3`，精确 30.0 FPS）Boss 锁步推送 |
| **启动器与客户端热更** | `ark-battle/src/arkbattle/autochess/launcher.py` | 一站式 `AutoChessSession.start(...)` 上下文管理器 + 纯 Lua 无依赖 `AutoChessDataCenter.Start(activityId)` 热更注入 |
| **Web UI 启动台** | `ark-battle/tools/map_editor/routes/autochess_routes.py`、`web/src/components/AutoChessView.tsx` | 提供模式/地图/策略/Boss/种子选择、沙盒开关、双侧魔改 JSON 编辑、实时状态监控与一键启停 |

---

## 2. 真实 2.8.01 引擎实机验证报告

所有关键流程均在真实 `ArkStudioPlayer.exe`（2.8.01 `GameAssembly.dll` + UnityPlayer）中动态实测通过，涵盖 **R1→R8 连续 8 回合完整战斗**、**R9 Boss 锁步击杀直达 `SETTLE`**、**R6 特殊整备 `SP_PREPARE` + 三合一 `SelfChoice`**、**30Hz 数值归因与双侧魔改 A/B 实测**，以及 **真实 GPU 离屏 UI 渲染截图验证**。

### 2.1 全流程与协议实机验证矩阵

| 验证项目 | 实机协议/引擎路径 | 实测结果 | Unity / Wine 日志异常 |
|---|---|---|---|
| **冷启动与握手建连** | `Ping [1/2]` → `CommonJoin [5/6]` → `AllStateSyncDn [300]` → `LoadingReadyUp [303]` → `ChangeStatusDn [302]` | 稳定进入 `PREPARE`，1ms 回环，22 合法战斗部署格 | 0 error / 0 stderr |
| **完整商店与整备操作** | `ReqShopFrozen [319]`、`ReqShopRefresh [315]`、`ReqShopUpgrade [321]`、`ReqBuyChess [317/354]`、`PlayerOpManager.DoOperation [327/328]`、`ReqEquipItem [323]`、`ReqSellOrDestroy [325]`、`ReqPrepareReady [307]` | 全部客户端真实发包、服务器权威校验与回包同步通过 | 0 error / 0 stderr |
| **R1 → R8 连续战斗闭环** | `mode_single_funny` 连续 8 回合自动购买、部署、战斗与回环 | 累计 **109 次真实敌人击杀 `[335]`**、**8 次真实回合结算 `[311]`**、漏怪 `[337]` 与回合递进无卡死 | 补全 3 个图标/BGM AB 后 0 error |
| **R9 Boss 锁步 → 击杀 → `SETTLE`** | `StepDn [348]`（0-based `seq`、`100ms` 步长、`m_stride=100//33=3` → **精确 30.0 FPS**）↔ `ActionUp [341]` → `BOSS_STATE_CHANGED (8)` → `BATTLE_STATE_CHANGED (9)` → `ChangeStatusDn [302]` `SETTLE` | `inStepMode=true`，`bc_frame` 平滑推进至 `2332`（`step_seq=814`），收到 **46 次真实 `ActionUp [341]`**，Boss 血量从 `22694` 扣减至 `0`（`boss_dead=true`），零 90 帧血量回滚，客户端顺利进入 `SETTLE` | `unity-player.log`: 164 行 **0 error**；`wine-stderr.log`: **0 行** |
| **特殊整备 `SP_PREPARE` + 三合一 `SelfChoice`** | `mode_single_1` Round 6 进入 `SP_PREPARE` → `ReqSpPrepareSelect(0) [331]` → `PREPARE`；购入 3 张同名棋子触发自动三合一 → `ReqSelfChoiceSelect(0) [333]` | `sp_entered=true`、`msg331_seen=true`、`triple_merge_created_choice=true`、`msg333_seen=true`、棋子数 `1 → 2` | `unity-player.log`: 165 行 **0 error**；`wine-stderr.log`: **0 行** |
| **双版本客户端热切换 (`V3_1` vs `V3_1_1`)** | 分别以 `version_id="V3_1"` 与 `"V3_1_1"` 启动真机 `ArkStudioPlayer.exe`，读取 `AutoChessDataCenter.actData` | `V3_1`：`charShopChessDatas=155`、`garrison_40_a=IN_BATTLE/GAIN_BUFF`、`band_bonus=24HP`、`band_kjerag2=谢拉格不融冰`；`V3_1_1`：`charShopChessDatas=156`（含 `chess_char_1_20_a`）、`garrison_40_a=SERVER_PREP_FIN/SERVER_ONCE_GOLD`（整备区生效）、`band_bonus=18HP`、`band_kjerag2=耶拉`、`band_iberia` 取消解锁条件 | 0 error / 0 stderr |
| **敌人难度词条叠乘实测 (`global_battle_effects`)** | `V3_1_1` `mode_single_1` R1 对比空词条 vs `["aceffect_enemy_37", "aceffect_enemy_38"]`；`V3_1_1_102`（平衡性2）R1~R3 累计 `["aceffect_enemy_6", "aceffect_enemy_7", "aceffect_enemy_15", "aceffect_enemy_1"]` | `V3_1_1`：`HP 550 → 894`、`ATK 130 → 157`、`MSPD=1`、`ASPD=100`；`V3_1_1_102` R3：`HP 550 → 833`（`1.51×`）、`ATK 130 → 157`（`1.21×`）、`ASPD 100 → 110`（`+10`）、`MSPD 1.0 → 1.15`（`+15%`） | 0 error / 0 stderr |
| **主动策略技能** | `band_price`（28 生命值，`aceffect_band_73`）调用 `ReqUsePlayerSkill(PlayerSkillTargetType.NO_TARGET, nil)` | 客户端发出真实 `UsePlayerSkillUp [376]`（3B），服务端正确记录 `used_this_round=1` 与 `next_equip_discount_queue=[1]` | 0 error / 0 stderr |
| **真实 GPU UI 渲染验证** | 离屏 GPU 截图（`1280×720` PNG，备战商店态 + 进战态） | 原生卫戍协议顶栏（极速模拟 / 1ms / 回合 / 生命）、盟约激活徽章、3D 棋盘 Spine 干员模型、阿米娅策略立绘、商店冻结/刷新/升级/装备槽全部正常渲染，无粉红材质 | 0 error / 0 stderr |

> **关键底层对齐发现（已固化至代码）**：
> 1. `AutoChessBattleServer._DoRev`（`0x1829E3113`）严格校验 `step.seq == m_receivedStep`（从 `0` 开始并在切换状态时清零），因此服务端 `StepDn` 的 `seq` 必须从 **`0`** 递增（`0, 1, 2, ...`），且 `HistoryUp` 补帧按 `seq >= from_seq` 返回。
> 2. `ServerStepModeHelper._ApplyStepSetting`（`0x182BC01C0`）以 `m_stride = duration / (int)(Time.fixedDeltaTime * 1000)`（分母 `33`）计算每步推进帧数；若以 20Hz 发送 `50ms`，`50 // 33 = 1` 仅能以 20 FPS 慢放；改为 **10Hz × `100ms`** 后 `100 // 33 = 3`，恰好驱动 `BattleController.ManualFrameTick` 以 **精确 30.0 FPS** 运行。

### 2.2 盟约 / 策略 / 干员特质与双侧魔改 30Hz 定量实测（`attr_breakdown()` 精确至小数点后 6 位）

在 `live_autochess_mechanics_and_modding.py`（显式 `version_id="V3_1"` 以同时验证老鲤 `V3_1` 局内攻加特质）中，部署 7 名干员（4 炎：黍/余/望/老鲤 + 3 萨尔贡含 2 坚守：森蚺/艾丝黛尔/泡泡，携策略 `band_amiya` 激活 3 盟约），在真实 30Hz 战斗第 107 帧采样 4-bucket 属性明细：

| 指标 / 干员机制 | 原版基线（Suite 1） | 双侧魔改（Suite 2：`yanShip` 3x 层数 + `bondeffect_yan_2` 热更） | 公式校验 |
|---|---|---|---|
| **黍 `SERVER_GAIN` (`garrison_202_a`)** | 购入后 `yanShip.layer = 8` | `yanShip.layer = 24`（`8 × 3.0`） | 服务端特质 + 规则倍率精确生效 |
| **望 `SERVER_PREP_FIN` (`garrison_36_a`)** | 进战总层数 `8 + 7×2 = 22` | 进战总层数 `24 + 7×2×3 = 66` | 服务端备战结束钩子 + 倍率精确生效 |
| **阿米娅策略被动 (`band_amiya` / `act1autochess_band2_buff`)** | 全员 `+20.0%` ATK / `+20.0%` MaxHP (`mul=0.200000003`) | 全员 `+20.0%` ATK / `+20.0%` MaxHP | 3 盟约阈值精确触发 |
| **坚守盟约 (`steadShip` / `act1autochess_bond_eff_stead`)** | 全员 `+25.0%` MaxHP (`mul=0.25`) | 全员 `+25.0%` MaxHP | 客户端盟约全局 Buff 精确生效 |
| **炎盟约 (`yanShip` / `act3autochess_bond_eff_yan`)** | `+42.8%` ATK (`0.23 + 22×0.009 = 0.428`) | **`+480.0%` ATK** (`1.50 + 66×0.05 = 4.80`) | 客户端 `ActAutoChessData` 热更精确生效 |
| **望 (`char_4222_taraxa`，raw ATK `368`) 最终攻击力** | **`599.104004`**（`Dt = 1.628`） | **`2208`**（`Dt = 6.000`） | `368 × 1.628 = 599.104`；`368 × 6.000 = 2208` |
| **老鲤局内特质 `IN_BATTLE` (`garrison_40_a`)** | `+7.0%` ATK (`floor(22 / 3) = 7%`) | **`+22.0%` ATK** (`floor(66 / 3) = 22%`) | 局内特质随服务端叠层动态联动 |
| **森蚺局内特质 `IN_BATTLE` (`garrison_162_a`)** | 部署即发真实 `SelfBattleAddBondUp [339]`，`sargonShip.layer: 0 → 4` | 同样触发真实 `[339]` 上报 | 客户端→服务端战中叠层闭环正常 |

---

## 3. 如何修改与自定义卫戍协议效果（三层魔改指南）

卫戍协议的规则天然分为 **服务端决定（经济、刷新概率、叠层、触发阈值、商店/装备/主动技能逻辑、Boss 血量）** 与 **客户端决定（战中 Buff 数值公式、局内特质 Blackboard、全局 Buff 参数）**。ArkStudio 提供了三层零侵入修改接口，既可在 Python `AutoChessSession.start(...)` 中传参，也可直接在 Web UI 卫戍协议页的“高级自定义 / 魔改覆盖”中填写 JSON。

### 第 1 层：经济、概率与沙盒配置（`balance_overrides` / `server_balance.json`）

默认配置位于 `ark-battle/src/arkbattle/autochess/server_balance.json`。可通过 `balance_overrides` 在启动时深度合并覆盖任意字段：

```python
from arkbattle.autochess import AutoChessSession

with AutoChessSession.start(
    mode_id="mode_single_funny",
    band_id="band_amiya",
    balance_overrides={
        "sandbox_overrides": {
            "enabled": True,
            "bonus_gold": 50,            # 每回合额外资金
            "start_shop_level": 4,       # 初始商店等级 (1~6)
            "infinite_refresh": True,    # 无限免费刷新
            "free_upgrade": True,        # 免费升级商店
            "coin_carry_over": True,     # 资金跨回合保留不归零
            "god_mode_no_hp_loss": True, # 漏怪不扣生命值
            "boss_hp_scale": 0.5,        # Boss 血量倍率（默认 1.0）
        },
        "shop_tier_odds": {
            "char": {
                "1": {"1": 0.2, "2": 0.2, "3": 0.2, "4": 0.2, "5": 0.1, "6": 0.1}
            }
        },
    },
    headless=False,
) as sess:
    ...
```

### 第 2 层：服务端规则魔改（`EffectRuleOverride` / Web UI `rule_overrides`）

用于修改**服务端逻辑**：盟约激活人数阈值、盟约叠层倍率、服务端特质收益倍率、策略服务端参数、额外注入全局战中 Buff，以及 Python 自定义事件钩子：

```python
from arkbattle.autochess.effects import EffectRuleOverride

my_rule = EffectRuleOverride(
    name="super_yan_mod",
    # 盟约激活人数偏移（例如炎盟约所需人数 -1，2 人即可激活）
    bond_threshold_deltas={"yanShip": -1, "sargonShip": -1},
    # 盟约叠层倍率（服务端所有加层事件均乘以此系数）
    bond_layer_multipliers={"yanShip": 3.0, "preciShip": 2.0},
    # 服务端干员特质收益倍率（针对 SERVER_GAIN / SERVER_PREP_FIN 等）
    garrison_value_multipliers={"garrison_202_a": 2.0},
    # 策略服务端参数覆写（按 effect_id -> blackboard key）
    band_param_overrides={"aceffect_band_73": {"discount": 2.0}},
    # 额外注入到全局战斗效果列表中的 effect_id（对全体生效）
    injected_global_buffs=["bondeffect_solo"],
    # 可选 Python 回调钩子: (match, player, event_name, ctx) -> None
    custom_hook=None,
)
```

在 Web UI 或 REST API（`POST /api/autochess/launch`）中直接传 JSON 数组即可（不含 `custom_hook`）：

```json
{
  "rule_overrides": [
    {
      "name": "super_yan_mod",
      "bond_threshold_deltas": { "yanShip": -1 },
      "bond_layer_multipliers": { "yanShip": 3.0 },
      "garrison_value_multipliers": { "garrison_202_a": 2.0 },
      "injected_global_buffs": []
    }
  ]
}
```

### 第 3 层：客户端战中数值热更（`client_overrides`）

由于盟约战中 Buff 数值、策略被动数值和局内特质数值由 2.8.01 客户端在战斗加载时读取 `AutoChessDataCenter.actData`，ArkStudio 通过 `launcher.py` 的 `build_client_override_lua()` 在 `AutoChessDataCenter.Start(activityId)` 执行后立即原地修改内存中的 `ActAutoChessData`（无需解包/重打包任何 `.ab` 或 `activity_table.json`）：

```json
{
  "effect_buffs": {
    "bondeffect_yan_2": {
      "0:atk_base": 1.50,
      "0:atk_per_stack": 0.05
    },
    "aceffect_band_22": {
      "0:atk_1": 0.50,
      "0:max_hp_1": 0.50
    }
  },
  "garrison_blackboards": {
    "garrison_40_a": {
      "atk": 0.03
    }
  },
  "bond_overrides": {
    "yanShip": {
      "activeCount": 2
    }
  },
  "band_overrides": {
    "band_amiya": {
      "totalHp": 40
    }
  }
}
```

> **提示**：`effect_buffs` 的 key 支持两种写法：
> - `"0:atk_base"`：仅修改该 `effect_id` 下第 `0` 条 Buff 的 `atk_base` 黑板键（推荐，避免误伤同效果下的其他子 Buff）；
> - `"atk_base"`：对该 `effect_id` 下所有 Buff 条目统一赋值。
> - **若修改盟约激活人数（如 `yanShip` 改为 2 人激活），建议同时在服务端 `rule_overrides.bond_threshold_deltas` 与客户端 `client_overrides.bond_overrides` 两侧同步修改，确保商店 UI 徽章与服务端判定完全一致。**

---

## 4. V3.1 全 26 种盟约客户端 `effect_buffs` 速查表

以下键名均直接提取自 2.8.01 `act3autochess` `V3_1` 配置表，可直接填入 `client_overrides.effect_buffs`：

| 盟约 ID | 中文名 | `effect_id` | 常用可改 Blackboard 键（默认值） |
|---|---|---|---|
| `yanShip` | 炎 | `bondeffect_yan_2` | `0:atk_base` (`0.23`), `0:atk_per_stack` (`0.009`), `0:ex_atk_scale_base` (`0.06`) |
| `preciShip` | 精准 | `bondeffect_preci` | `0:base_atk` (`0.1`), `0:atk_per_stack` (`0.012`), `0:power_def_penetrate` (`0.3`), `0:power_magic_resist_penetrate` (`0.3`) |
| `steadShip` | 坚守 | `bondeffect_stead` | `0:base_max_hp` (`0.25`), `0:max_hp_per_stack` (`0.012`), `0:damage_resistance` (`0.4`) |
| `soloShip` | 独行 | `bondeffect_solo` | `0:atk` (`0.6`), `0:max_hp` (`0.6`), `0:sp` (`15.0`) |
| `swiftShip` | 迅捷 | `bondeffect_swift` | `0:base_prob` (`0.2`), `0:prob_per_stack` (`0.0035`), `0:normal_sp` (`12.0`) |
| `deputShip` | 助力 | `bondeffect_deput` | `0:base_def` (`0.15`), `0:def_per_stack` (`0.012`), `0:respawn_time` (`-0.3`) |
| `raidShip` | 突袭 | `bondeffect_raid` | `0:base_atk` (`0.25`), `0:atk_per_stack` (`0.01`), `0:base_attack_speed` (`0.0`) |
| `skillfulShip` | 灵巧 | `bondeffect_skillful` | `0:base_attack_speed` (`10.0`), `0:attack_speed_per_stack` (`1.0`) |
| `indomShip` | 不屈 | `bondeffect_indom` | `0:base_prob` (`0.18`), `0:prob_per_stack` (`0.004`), `0:sp` (`5.0`) |
| `arcaneShip` | 奥术 | `bondeffect_arcane` | `0:atk_base` (`0.2`), `0:atk_per_stack` (`0.004`) |
| `docShip` | 聚合 | `bondeffect_doc` | `0:heal_base` (`0.16`), `0:heal_per_stack` (`0.0012`), `0:damage_res_per_stack` (`0.0008`) |
| `suntShip` | 绝技 | `bondeffect_sunt` | `0:power_atk` (`0.3`), `0:sp_ratio` (`0.7`) |
| `sargonShip` | 萨尔贡 | `bondeffect_sargon_2` | `0:base_time` (`5.0`), `0:time_per_stack` (`0.22`), `0:base_attack_speed` (`12.0`) |
| `siracusaShip` | 叙拉古 | `bondeffect_siracusa_2` | `0:base_duration` (`32.0`), `0:base_attack_speed` (`25.0`), `0:attack_speed_per_stack` (`0.8`) |
| `egirShip` | 阿戈尔 | `bondeffect_egir` | `0:base_max_hp` (`0.35`), `0:max_hp_per_stack` (`0.01`) |
| `iberiaShip` | 伊比利亚 | `bondeffect_iberia` | `0:dot_duration` (`10.0`), `0:dot_atk_scale_base` (`0.11`), `0:dot_atk_scale_per_stack` (`0.0006`) |
| `kazimierzShip` | 卡西米尔 | `bondeffect_kazimierz_2` | `0:atk_when_born` (`0.2`), `0:base_max_atk_when_born` (`0.5`), `0:max_atk_when_born_per_stack` (`0.01`) |
| `kjeragShip` | 谢拉格 | `bondeffect_kjerag_2` | `0:base_damage_scale` (`1.25`), `0:base_ex_damage_scale` (`1.35`), `0:ex_damage_scale_per_stack` (`0.01`) |
| `lethaniaShip` | 莱塔尼亚 | `bondeffect_lethania` | `0:atk_base` (`0.3`), `0:atk_per_stack` (`0.01`), `0:summon_cnt_max_1` (`10.0`) |
| `ursusShip` | 乌萨斯 | `bondeffect_ursus` | `0:atk_base` (`0.35`), `0:atk_per_stack` (`0.0075`), `0:hp_base` (`0.1`), `0:hp_per_stack` (`0.003`) |
| `victoriaShip` | 维多利亚 | `bondeffect_victoria` | `0:base_damage_scale` (`1.25`), `0:damage_scale_per_stack` (`0.008`), `0:atk_normal_equip` (`0.4`) |
| `emptyShip` | 协防干员 | `bondeffect_empty` | `0:damage_resistance` (`0.2`), `0:damage_scale_normal` (`1.2`), `0:damage_scale_extra` (`1.4`) |
| `investShip` | 投资人 | `bondeffect_invest` | 服务端钩子主导（通过 `rule_overrides` 修改） |
| `maniShip` | 调和 | `bondeffect_mani` | 服务端钩子主导（`0:count=1.0`） |
| `miraShip` | 奇迹 | `bondeffect_mira` | 服务端钩子主导（`0:baseprob=0.18`, `0:prob=0.0025`） |
| `visiShip` | 远见 | `bondeffect_visi` | 服务端钩子主导（`0:layer=10.0`, `0:count=2.0`） |

---

## 5. 快速启动与复现命令

### 5.1 通过 Web UI 启动（推荐）

启动 ArkStudio 后端与前端后，点击顶部导航栏 **「卫戍协议」** 页签：
- 选择模式（默认 `mode_single_funny` 9 回合极速模拟，或 `mode_single_1`~`mode_single_20` 14/15 回合完整模式）、地图、策略与 Boss；
- 按需开启沙盒开关（额外金币、初始 6 级店、无限刷新、免费升级、Boss 血量倍率等）或填入双侧魔改 JSON；
- 点击 **「启动卫戍协议」** 即可拉起原生 2.8.01 客户端直连本地服务器游玩。

### 5.2 通过 Python SDK 启动与自动化测试

```bash
# 运行全部 55 项卫戍协议单元测试（编解码 / 双版本规则引擎 / 策略与装备 / 本地 TCP E2E）
PYTHONPATH=ark-battle/src ark-battle/.venv/bin/python -m unittest discover -s ark-battle/src/arkbattle/autochess -p "test_*.py" -v

# 运行 Web UI 卫戍协议接口单元测试
PYTHONPATH=ark-battle/src:ark-battle/tools ark-battle/.venv/bin/python -m unittest ark-battle/tools/map_editor/test_autochess_routes.py -v
```

```python
from arkbattle.autochess import AutoChessSession
from arkbattle.autochess.effects import EffectRuleOverride

with AutoChessSession.start(
    version_id="V3_1_1_102",  # 默认最新 1.0.2（平衡性2）；可切 "V3_1_1"（平衡性1）或 "V3_1"（初版）
    mode_id="mode_single_funny",
    band_id="band_amiya",
    seed=42,
    headless=False,
    rule_overrides=[
        EffectRuleOverride(name="yan_x3", bond_layer_multipliers={"yanShip": 3.0}),
    ],
    client_overrides={
        "effect_buffs": {
            "bondeffect_yan_2": {"0:atk_base": 1.50, "0:atk_per_stack": 0.05},
        }
    },
) as sess:
    input("卫戍协议已启动，按回车退出...")
```
