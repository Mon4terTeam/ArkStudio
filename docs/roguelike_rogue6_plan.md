# 集成战略 · 沉沦者的黑流树海（`rogue_6`）局内实现方案与测试清单

> 状态：前置底座（干员模组 / 潜能 / 信赖 / 集成战略干员战斗精通）已完成；黑流树海局内引擎、编译器与独立工作台按本方案推进。
> 目标版本：明日方舟 PC 端 2.8.01（纯本地数据驱动，零硬编码路径，兼容 Windows 便携版与 macOS/Linux 开发环境）。

---

## 一、已完成前置底座（可立即验收）

在推进肉鸽与卫戍前，先补齐了全平台通用的干员构筑缺口：

1. **干员模组（526 个可选模组，覆盖 393 名干员）**
   - 自动从客户端已提取的 `common-catalog.json` 读取每名干员的常规模组（`X / Y / Δ`）与特限模组（`肉鸽α` / `生息α` / `特勤A` / `特勤B`），包含解锁要求（精英阶段与等级）和 Lv1~Lv3 属性与特性/天赋摘要。
   - 正确按 `template_id` 隔离阿米娅升变形态模组（术师 / 近卫 / 医疗互不串模）。
   - 全链路打通：`official_game.py` → `play_launcher.py`（校验模组归属与解锁等级预警）→ `sandbox.py` → `units.py`（AB 资源规划）→ `ArkStudioPlayer.exe`（`AdvancedCharacterInst.uniEquipIds`）→ `PlayPrepView.tsx` 底部栏与编队卡槽。
2. **干员潜能（1~6 潜）与信赖（默认 100% / 可选 0% / 100% / 200%）**
   - `potential` → `potential_rank (0..5)`，`favor_percent` → `favor_battle_phase (0..100，100% 对应 50)`。
3. **集成战略特勤干员战斗精通（`battle_masters`）**
   - 泛化 `arkstudio/materials/catalog/battle_masters.py` 覆盖所有 `masterType == 2`（战斗类）精通，同时支持：
     - **黑流树海 · 机械师（`char_4230_mcnist`）**：`master_mcnist_2`（战斗精通 I，Lv1~3：自身与召唤物生命 +20%/+25%+防/+30%+防+15法抗）与 `master_mcnist_3`（战斗精通 II，Lv1~3：对阻挡敌人每秒造成 25%/35%/50% 攻击力法伤）。
     - **界园志异 · 电弧（`char_4195_radian`）**：`master_radian_6`（战斗精通 II，Lv1~3：自身与召唤物生命/防御/法抗提升）。
   - 注：电弧的 `master_radian_5`（战斗精通 I）属于 `masterType == 1` 的入层奖励链，将在适配 `rogue_5` 时通过 `outerBuffs` 按层数注入。

---

## 二、黑流树海（`rogue_6`）数据盘点与关键风险边界

### 2.1 客户端已 100% 自带的静态数据

`ark-battle setup` 已提取完整的 `topics/rogue_6.json`，涵盖：
- **184 关**（1~6 层 + 险路恶敌 / 鸭爵与雇员 / 狭路相逢决斗 / 追猎 / 流窜居民 / 居民据点 / 坎诺特挑战 / 不期而遇，含普通 / 紧急 / DLC1 变体 / 追猎变体）。
- **284 件藏品**（含 13 组 × 4 档 = **52 个难度升级藏品 `difficultyUpgradeRelicGroups`**，全部自带完整 `buffs`）。
- **27 个分队（`BAND`）**、**15 条新典训（`charBuffData`）**、**6 个支援装置（`ACTIVE_TOOL`）**、**14 个襁褓（`LEGACY`）**、**57 条特性（含奇美拉 3 项削弱、白模鸟/涂装黎博利被动效果）**。
- **44 种载具零件（`SCRAP`）**：16 加工品、19 自然物（仅 `rogue_6_scrap_G_17` 恋心草影响战斗漏怪扣血 +1）、9 概念体（`P_01` 白模鸟攻速 +50、`P_04` 涂装黎博利攻速 +35、`P_03` 白模鱼入场护盾 +3）。
- **67 节点科技树「生命游戏」（`commonDevelopment`）**：
  - 19 个战斗属性节点总计：**攻击 +20%、防御 +20%、生命 +25%、可同时部署人数 +1（`rogue_6_outbuff_50` 信息素）**。
  - 3 个难度门槛节点（`rogue_6_difficulty_1/2/3` 分裂/卵生/胎生，在保密等级 3/6/9 分别强化 指挥 / 后勤 / 矛头 分队）。
  - 其余 45 节点为局外开局资源/事件解锁。

### 2.2 通过客户端资产差集静态实锤的 `unKeepBuff` 机制

客户端 C# 代码零硬编码任何 `rogue_6` 难度/实托邦/乌托邦公式（`RoguelikeDataUtil.GetOutBuffs()` 直接透传 `pending[0].content.battle.unKeepBuff`），全客户端共 57 个合法 `BasicRelic` 处理器。通过对 `[uc]globalbuffs`（990）、`[uc]dynamicabilities`（208）、`[uc]envsystems`（91）、`buff_template_data`（9,325 BSON）、113 张 `level_rogue6_*` 与 `enemy_database` 做全量差集，已 100% 锁定所有黑流树海专属载体与精确参数名：

| 机制 | 精确载体 | 静态证实参数名 | 数值来源 |
|---|---|---|---|
| **N13** 未熄之地灼燃 | `global_buff_normal`: `rogue_6_level_13` | `ep_damage_ratio` + `selector.enemy=enemy_2150_shchmr` | PRTS `0.1` |
| **N14** 猎犬进门扣行动力 | `global_buff_normal`: `rogue_6_level_11` | 无参数（硬编码 `STEP_STEAL`）+ `selector.enemy=enemy_2137_shsdgo` | 客户端硬编码 |
| **N14** 源阶方激活全场掉血 | `enemy_talent_blackboard_assign` | `selector.enemy=enemy_2148_shorbb`, `talent_key="Aura"`, `key="value_damage"`, `value` | 敌人休眠 0.0 槽 + PRTS `100` |
| **N15** 猎犬攻击为 Boss 回血 | `global_buff_normal`: `rogue_6_level_15` | `hp_ratio`（同时治疗 `cadejo` 与 `cadesd`）+ `selector.enemy=enemy_2137_shsdgo` | PRTS `0.01` |
| **实托邦 1** 黑流地脉 | `enemy_max_hp_down` / `enemy_atk_down` + `level_hidden_group_enable` | `shsdgo` / `shsdgo2` / `shsdgo3` / `shsdgo4`（113 图孤儿隐藏组） | 文案 `+10/20/30%`；`_a` 已实锤 `shsdgo` |
| **实托邦 2** 倾斜沙丘 | `misc_add_env_system`: `env_047_rogue6_storm` + `enemy_attribute_mul` | `atk`, `level`, (`direction`)；敌移速 `-0.15` | `_b` 已实机捕获，`-0.2/-0.35/-0.5` |
| **实托邦 3** 去温栏 | `char_ability_new`: `rogue_6_frozen[limited][once]` + `global_buff_normal`: `rogue_6_weather_3` | `freeze`；`interval`, `cold_duration` | 文案 `5/10/15s`、`60/45/30s`、`15s` |
| **实托邦 4** 微型胶囊 | `global_buff_normal`: `damage_scale[in][phy]` | `damage_scale` | 文案 `1.25/1.4/1.7`（已本地实测） |
| **实托邦 6** 易碎同盟 | `global_buff_normal`: `rogue_6_char_loss_hp[max]` | `hp_ratio`（`_isNotChangeableValue=true`） | 文案 `0.3/0.5/0.7` |
| **实托邦 7** 停止点 | `level_cost_increase_time_mul` | `scale` | 文案 `1.25 / 1.3333334 / 1.6666667` |
| **实托邦 8** 希望的沃土 | `char_attribute_mul` | `atk`, `max_hp` | 文案 `+10/15/20%`, `+10/20/30%` |
| **实托邦 10** 美丽新大地 | `char_ability_new`: `rogue_3_setspinecolorbalck` | 无参数（客户端唯一友方遮蔽能力） | 静态唯一候选 |
| **乌托邦 1** 巨人摇篮 | `char_attribute_mul` + `char_ability_new`: `rogue_6_wooden_weather_1` | `atk`；`damage_scale`（自动用干员基础范围） | PRTS `0.5` / `0.2` |
| **乌托邦 2** 迪斯科狂热 | `char_skill_cost_mul` + `global_buff_normal`: `rogue_6_wooden_weather_2` | `scale`；`cooldown` | PRTS `0.6` / `3` |
| **乌托邦 3** 已知浩劫 | `global_buff_normal`: `rogue_6_wooden_weather_3` | `ally_damage`, `enemy_damage` | PRTS `0.03` / `0.005` |
| **乌托邦 4** 孤立石林 | `char_ability_new`: `rogue_6_wooden_weather_4` | `rogue_6_wooden_weather_4[real].attack_speed`, `[down].attack_speed` | 文案 `+30` / `-50`（已实测） |
| **乌托邦 7** 源石之城 | `global_buff_normal`: `rogue_6_wooden_weather_7` | `value`, `atk`, `atk_max`, `max_hp`, `max_hp_max`（动态读 `meta.gold`） | PRTS `1 / 0.004 / 0.4 / 0.01 / 1.0` |

### 2.3 必须防住的 4 个“结果不一致”风险点

1. **高难隐形 `selector.enemy_exclude` 名单**：此前实机样本最高只到 N7（当时未见 `enemy_exclude`），N8~N16（尤其 DLC1 新增机制怪如赤金条 `enemy_2142_shsggd`、火种 `enemy_2154_shdfb`、烟雾弹 `enemy_2156_shsmok`、坎诺特 `enemy_2153_shcan`）是否存在 `enemy_exclude` 必须通过 1 场 N15/N16 实机抓包确认。
2. **独立累乘（`FINAL_SCALER`）vs 加算（`MULTIPLIER`）乘区**：难度成长统一采用服务器原样 `global_buff_normal` 的 `enemy_max_hp_down` / `enemy_atk_down`（独立累乘且 `targetSide=ENEMY` 不误伤中立平民），**严禁**误写成加算的 `enemy_attribute_mul`。
3. **N11 领袖承伤 -20% 的 `overrideKey` 冲突**：`enemy_damage_resistance[inf]` 带 `overrideKey="damage_resistance[bonus]"` 会与 Boss 自带减伤互相覆盖；`enemy_damage_scale[except_element]` 无 `overrideKey` 为独立乘区。最终以 N15/N16 实机捕获为准。
4. **N13~N15 特定敌人加防/加血载体**：需核对是走 `enemy_def_down` / `enemy_max_hp_down`（独立累乘）还是 `enemy_attribute_mul`（加算）。

---

## 三、具体工程落地方案（4 个支柱）

### 支柱 1：原生 C++ 引擎（`ArkStudioPlayer.exe`）
- **`ark-battle/native/configuration.cpp`**：扩展 `ParseSandboxConfiguration` 对 `roguelike` 字段的解析，完整复用已验证的解析逻辑，支持：
  - `node_type`（含普通/精英/Boss/狭路相逢决斗 `262144`）、`mode`
  - `generated_effects` / `topic_entry.outer_buffs` / `topic_entry.scrap_inventory`（`count/limit/value`）/ `topic_entry.wind_direction` / `topic_entry.enemy_hp_ratios` / `topic_entry.temporary_operators`
  - `entry.char_buffs`（新典训干员槽位绑定）/ `entry.emergency_operators` / `entry.initial_cost` / `entry.box_layout` / `entry.special_enemies` / `entry.random_targets`
- **`ark-battle/native/battle.cpp`**：
  - `PopulateGameMode` 根据 `node_type == 262144` 自动切换 `ROGUELIKE_DUEL`。
  - `ArchiveSession()` 补齐战后结算统计导出（`left_hp`、`shield`、`enemy_kills`、`enemy_leaks`、`special_enemy_kills`、`extra_battle_info`、`duel_result`），为后续局外循环服务器预留标准契约。

### 支柱 2：数据驱动的规则表 + Python 编译器 + AB 资源规划
- **规则数据表 `ark-battle/data/roguelike/rogue_6_rules.json`**：
  - 规则与引擎代码完全解耦，每条规则显式标记置信度 `source: "captured" | "static_verified" | "reconstructed"`。
  - 提供一键导入脚本 `tools/import_rogue_capture.py`：输入实机抓取的 `capture-*.json` + `global-buffs-*.json`，自动基线 Diff 剔除藏品与科技树，生成/覆盖 `captured` 条目，零代码改写。
- **编译器 `ark-battle/src/arkbattle/roguelike/rogue_6.py`**：
  - 直接读取用户客户端已提取的 `topics/rogue_6.json`（零硬编码路径）。
  - 输入用户选择的：`stage_id`（含紧急/追猎/DLC1/狭路相逢）、`difficulty_grade (0..16)`、`normal_zone_visits`、`zone_into_visits`、`main_weather_id`、`in_weather`、`wind_direction`、`variations`、`developments`（生命游戏节点，含前置校验与分队升级）、`squad`、`relics`（含叠层 `layer` 与难度升级藏品自动映射）、`char_buffs`（新典训绑定干员）、`scraps`（零件箱计数/容量/估值 + 白模鸟/涂装黎博利/白模鱼/恋心草触发）、`hp/max_hp/shield/gold/remain_population/seed`。
  - 输出标准 `roguelike` 载荷 + 可读的效果预览摘要与警告列表。
- **资源规划 `ark-battle/src/arkbattle/sandbox.py`**：
  - 当 `roguelike.topic_id` 存在时：自动加入肉鸽 UI 根资源（`rogue_battle_topic_holder`、`ui/rogueliketopic/topics/rogue_6/rogue_plugin`、决斗插件）并调用 `planner.battle_features()` + `planner.features(...)`，确保藏品/气象/乌托邦引用的动态特效、环境系统与召唤物 AB 零缺失。

### 支柱 3：30Hz 沙盒自动化验证套件
- 新增 `ark-battle/tests/test_rogue6_mechanics_30hz.py`，在 30Hz 无头沙盒中逐条跑真实战斗断言：
  - 难度 N5 / N6 / N8 / N10 / N11 / N13 / N14 / N15（敌方 HP/ATK/DEF、部署位、Boss 承伤、源阶方全场掉血、猎犬回血）；
  - 实托邦（黑流地脉隐藏猎犬、倾斜沙丘风向与逆风减攻/挡风、去温栏部署冻结与周期寒冷、微型胶囊物理易伤、易碎同盟扣血、停止点回费）；
  - 乌托邦（源石之城随 `gold` 线性增幅与 100 层封顶、孤立石林有/无友方攻速切换、巨人摇篮、迪斯科狂热、已知浩劫）；
  - 叠层藏品（悲伤的红 × 零件数、佣兵的饰物）+ 概念体（白模鸟/涂装黎博利）+ 生命游戏科技树 + 新典训绑定 + 狭路相逢决斗。

### 支柱 4：Web 独立工作台 + 温热复玩
- **独立入口**：在 ArkStudio 顶栏新增一级页面 **「集成战略 · 黑流树海」**（与地图编辑器的「出战整备」和词条层完全隔离，复用统一干员编队/模组/特勤精通组件）。
- **页面分区**：
  1. **关卡与变体**（按 1~6 层与作战类型筛选，一键切普通/紧急/追猎/DLC1/狭路相逢）
  2. **难度与科技树**（保密等级 N0~N16 + 区域进入次数 + 生命游戏 67 节点：支持「战斗节点一键点满 / 清空 / 逐节点点选」）
  3. **实托邦 & 乌托邦**（按难度自动联动早/中/晚三档、风向选择、乌托邦多选）
  4. **分队 / 藏品 / 新典训 / 零件箱**（带图标检索、叠层滑块、概念体触发、零件库存）
  5. **编队与出战**（复用干员模组/潜能/信赖/机械师战斗精通 + 实时生效词条预览）
- **温热常驻复玩（`play_launcher.py`）**：复用常驻 `ArkStudioPlayer.exe` 进程（`switch_battle`），调完藏品/实托邦重进图控制在 **1~2 秒**。

---

## 四、你需要帮我测试 & 协助确认的清单

### P0：只需要抓 1 把（不看脸、10 秒搞定）— 彻底消灭高难结果偏差

**操作**：用官服客户端选 **黑流树海 · 保密等级 15（或 16）**，开局任意分队进 **第 1 层第 1 关普通战斗**（不需要打完，刚进入备战或开战第一帧即可），导出以下成对文件：
1. `pending[0].content.battle.unKeepBuff` 原始 JSON（`capture-*.json`）
2. `RoguelikeBattleManager.PreprocessGlobalBuff()` 返回值（`global-buffs-*.json`）

**这 1 份样本可以一次性钉死 6 项核心真值**：
- [ ] **核对 1**：黑流树海高难每层成长（`enemy_atk_down` / `enemy_max_hp_down`）和 N5 `+30%` 血量在 DLC1/N15 下到底有没有 `selector.enemy_exclude`？如果有，拿到完整精确名单。
- [ ] **核对 2**：N8（精英/领袖攻击 +15%）具体走的载体是 `enemy_atk_down` 还是 `enemy_attribute_mul`，`selector.enemy_level_type` 是分两条还是合并 `ELITE|BOSS`。
- [ ] **核对 3**：N10（部署人数 -1）是否是 `level_char_limit_add(value=-1)`。
- [ ] **核对 4**：N11（领袖承伤 -20%）的真实载体究竟是 `enemy_damage_scale[except_element]`、`enemy_damage_resistance[inf]` 还是 `damage_scale[input]`，以及有没有排除 `enemy_2153_shcan`（坎诺特）。
- [ ] **核对 5**：N13（玻利瓦尔防 +50% + `rogue_6_level_13`）、N14（源阶方血 +100% + `Aura.value_damage` + `rogue_6_level_11`）、N15（猎犬血 +50% + `rogue_6_level_15`）的精确 `unKeepBuff` 原始结构与乘区载体。
- [ ] **核对 6**：若该局同时开启了完整「生命游戏」科技树，还能顺便核对科技树 `+20% 攻 / +20% 防 / +25% 血 / +1 部署` 在 `unKeepBuff` 里是合并成 1 条 `char_attribute_mul` 还是分多条。

### P1：完全不急，以后日常游玩随缘遇到再顺手留存即可

- [ ] **实托邦 1「黑流地脉」中期 `_b` / 晚期 `_c`**（尤其在只有 2 组隐藏组的地图如 `2-6` 上）：确认 `level_hidden_group_enable` 实际启用的 `shsdgo2 / shsdgo3 / shsdgo4` 规则。
- [ ] **实托邦 2「倾斜沙丘」早期 `_a` / 晚期 `_c`**：确认沙尘特效档位 `level`（`0/1/2` 还是 `1/2/2`）。
- [ ] **实托邦 10「美丽新大地」**：确认服务器实际发的载体是否是 `rogue_3_setspinecolorbalck`。
- [ ] **黑潭乌托邦 1/2/3/7**：核对源石之城封顶值（`atk_max=0.4 / max_hp_max=1.0`）及巨人摇篮/迪斯科/已知浩劫的精确常数。

### P2：端到端交互试玩验收清单

**现在即可在 Windows / 本地 Web 验收（已完成部分）**：
- [ ] 打开「出战整备」编入 **凯尔希**，确认底部栏显示 3 个模组（`X` Mon2tr / `Y` 医者 / `肉鸽α` 凯尔希特限证章）+ Lv1~3 + 潜能 1~6 + 信赖 0/100/200%，悬停/选中可见属性与特性说明；等级低于 E2 Lv60 时出现一键提升提示。
- [ ] 编入 **机械师** 或 **电弧**，确认底部栏自动显示「集成战略精通」档位（`关 / Lv1 / Lv2 / Lv3`），且进图实测生命/防御/法抗与模组属性真实生效。

**黑流树海工作台上线后验收**：
- [ ] 选关、切紧急/追猎/狭路相逢决斗，确认地图与决斗 UI 正常加载无缺包。
- [ ] 开启倾斜沙丘并指定风向，实机确认逆风减攻与干员挡风正常。
- [ ] 开启去温栏 / 易碎同盟 / 微型胶囊 / 源石之城 / 孤立石林，实机核对核心效果触发。
- [ ] 修改藏品/实托邦后二次点击「进入战斗」，确认温热复用切换在 1~2 秒内完成。
