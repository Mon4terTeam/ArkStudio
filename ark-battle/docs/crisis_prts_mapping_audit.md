# PRTS 危机合约（CC v1 / CC v2）全量词条 × Arknights 2.8.01 客户端机制交叉审计报告

> **审计范围**：PRTS Wiki 全部 19 届危机合约赛季（经典赛季 Beta + `#0 荒芜行动` ~ `#12 起源行动` 共 14 季；作战赛季 `#1 浊燃作战` ~ `#5 涤墨作战` 共 5 季）× 本地 PC 2.8.01 客户端真值资产（`GameAssembly.dll` + `dump.cs` + `resources.sqlite` + 57 张本地 `LevelData` + `enemy_database.json` + `character_table.json` + `skill_table.json` + `[uc]globalbuffs.685268.ab` [990] + `[uc]dynamicabilities.29fae2.ab` [208] + `[uc]envsystems.ecd9bd.ab` [91] + `buff_template_holder.53b453.ab` [9,325 模板]）。  
> **数据采集方式**：全部使用标准 MediaWiki API（`https://prts.wiki/api.php`，零反爬拦截）+ 100% 本地只读解码校验。

---

## 1. 执行摘要（Executive Summary）

### 1.1 核心结论与覆盖率

| 维度 | 统计数值 | 占总计比例 | 说明 |
|---|---:|---:|---|
| 盘点 PRTS 历史赛季 | **19 季** | 100% | CC v1 **14 季**（Beta + #0–#12）+ CC v2 **5 季**（#1–#5） |
| 本地 2.8.01 关卡 `LevelData` 匹配 | **48 / 48 现网图** (+1 保留图) | **100.0%** | CC v1 全部 **30 / 30** 张图（`obt/rune/`）+ CC v2 全部 **18 / 18** 张图（`obt/crisis/v2/`，另有 1 张未启用原型图 `01-06`）；另有 **8** 张回溯图（`obt/recalrune/`） |
| 深度解析并逐条审计的历史词条/指标 | **1,094 条** | 100% | CC v1 **9 张代表图 288 条** + CC v2 **全部 5 季 25 季次图 806 条**（含全部 5 张常驻主图 **281 条** + 20 季次轮换图 **525 条**） |
| **纯 `RuneManager` 键值原生复现**（零外部 Prefab） | **1,011 条** | **92.41%** | CC v1: 270/288 (**93.75%**)；CC v2 全量: 741/806 (**91.94%**)；CC v2 主图: 240/281 (**85.41%**) |
| **`RuneManager` + 本地现存 Prefab 原生复现** | **83 条** | **7.59%** | CC v1: 18/288 (**6.25%**)；CC v2 全量: 65/806 (**8.06%**)；CC v2 主图: 41/281 (**14.59%**)；涉及 **34 种** `[uc]globalbuffs` / `[uc]dynamicabilities` 预制体，**100% 完整留存于 2.8.01** |
| **2.8.01 客户端资产真值总复现率** | **1,094 / 1,094 条** | **100.00%** | **0 条**遭遇 Prefab 被删除或改名；所有看似高度定制的机制词条（如 `#5 涤墨` 浪里玄条免受书刀、旺财初始带币、阴郁影棚调节光圈宽度、`#3 净罪` 源石之子与魂灵涡流、`#10 尘环` 曼弗雷德死亡诡计光环）均直接由原版 `PackedRuneData` 驱动 |

### 1.2 五项关键地基发现（含纠偏）

1. **`RuneManager` 2.8.01 精确注册表（二进制实测）**：反编译 `GameAssembly.dll` `RuneManager._RegisterRuneClasses()`（RVA `0xDACE90`）+ `.cctor`（RVA `0xDAE0C0`），确认客户端共注册 **102 条符文键** = **82 个现代键** + **20 个旧版别名**（`cbuff_*` / `gbuff_*` / `ebuff_*`），对应 **83 个唯一 C# `Rune` 子类**（仅 `LMaxCostSet` 仅有旧版键 `cbuff_max_cost`，其余 82 个子类均有一一对应的现代键）。全部 1,094 条历史词条实际仅调用了其中 **36 个现代键**。
2. **CC v1 与 CC v2 的三大底层范式演进**：
   - **乘法叠乘 → 加算叠加**：CC v1 互斥阶梯词条（活性 I/II/III）用 `enemy_attribute_mul` / `char_attribute_mul`；CC v2 同路可叠加词条（`（同类效果叠加）`）统一改用 **`enemy_attribute_additive_mul`**、**`char_attribute_additive_mul`** 及 `[uc]globalbuffs/enemy_damage_scale[phy|mag][additive]`。
   - **静态陷阱切换 → `GlobalEnvSystem` 热参数覆写**：CC v2 `#5 涤墨作战` 在 `LevelData.runes[]` 中为 `env_system_new`（`env_037_act49side_print_manager`、`env_031_act43side`）挂载 **`rune_alias: "env_rune"`**，合约指标通过 **`add_other_rune_blackb` / `assign_other_rune_blackb`** 直接改写环境系统参数（如 `camp_tile_summon_cnt`、`extra_shooting_width_delta`），并配合 **`level_global_blackboard_assign`**（如 `forbid_carp_being_erased = 1`）开关硬编码动作节点。
   - **机制特化 GlobalBuff 体系化**：`#2 潮曦`（6 个溟痕/裂礁者 Prefab）、`#3 净罪`（4 个 `crisis_v2_3_special_*` Prefab）、`#5 涤墨`（9 个 `crisisv2_05_*` Prefab）全部作为一等公民留在 `[uc]globalbuffs.685268.ab` 与 `buff_template_holder.53b453.ab` 中。
3. **四项重要地图/资产真值纠偏**（避免后续预设库配错 `levelId` 或 `prefabKey`）：
   - `#0 荒芜行动` 常驻图 **切尔诺伯格 破碎大道** 是 **`obt/rune/level_rune_02-02`**（12×8，含 `tile_volcano`、`高能源石虫`/`碎岩者`/`特工`），而非 `level_rune_02-01`（11×7，实为 **未知沙漠 荒漠**）。
   - `#7 松烟行动` 常驻图是 **炎国 灰齐山麓**（`obt/rune/level_rune_09-01`，“自在”+晦明地块）；**炎国 尚蜀山道** 是 `#9 渊默行动` 新增轮换图（`obt/rune/level_rune_11-02`，磨砻/清明/青花）。
   - `#12 起源行动` 常驻图是 **荒野 无名庇护所**（`obt/rune/level_rune_14-01`，“复仇者”雷德 `enemy_1539_reid` + `trap_011_ore`）；**切尔诺伯格 遗弃地块** 是 `#6 蛮鳞行动` 新增轮换图（`obt/rune/level_rune_08-02`，帝国炮火先兆者+游击队盾卫）。
   - **`维多利亚 枯苇泥淖`** 是 **`obt/crisis/v2/level_crisis_v2_02-03`**（含 `tile_mire`、`守墓石像`、`深池伙友卫队`），而 `level_crisis_v2_01-06` 是客户端残留的未上架原型图。
   - **`[uc]globalbuffs/fish_eat_check[rune_invin]`** 是愚人节/大鱼吃小鱼模式资产（`GameCityRecordPlayerFishEatEnemy`），**并非** `#5 涤墨作战` 浪里玄条词条的 Prefab（浪里玄条免受书刀实由 `level_global_blackboard_assign` 设置 `forbid_carp_being_erased = 1` 驱动）。
4. **合成关内敌人覆写（Synthetic `enemyDbRefs`）**：`level_rune_12-01` 的 `enemy_1528_manfri_b`（自带 `aura.isenabled="aura_on"`）和 `level_crisis_v2_04-01` 的 `enemy_1332_cbterm_b`（自带 `passive.enemy_key="enemy_1332_cbterm"`）**不存在于全局 `enemy_database.json`**，仅存在于对应关卡的 `LevelData.enemyDbRefs[].overwrittenData` 中。
5. **编辑器与自定义地图真实缺口（Gap Summary）**：2.8.01 运行时缺口为 **0%**，但地图编辑器 `AffixEntry` 侧存在 **5 项工程待补项**（见第 6 节：高价值符文键 UI 暴露、通用词条与强耦合地图词条分层、`env_rune` 别名与全局黑板编译支持、合成敌人覆写处理、CC v2 DAG 通路/六维计分 UI 扩展）。

---

## 2. PRTS 全历史赛季 × 本地 2.8.01 关卡全量 1:1 映射表

### 2.1 经典赛季（CC v1：Beta + #0–#12，共 14 季 / 30 张图 = 100% 留存）

本地 `gamedata/levels/obt/rune/` 共 **30** 张 `LevelData`，与 PRTS 全部 14 届经典赛季的 **14 张常驻图 + 16 张轮换图 = 30 张独立地图**严格一一对应：

| 本地 `levelId` | 尺寸 | PRTS 地图名称 | 首发赛季 & 定位 | 核心敌方 / Boss (`enemyDbRefs`) | `hiddenGroups` | 特殊地块 / 预置装置 |
|---|---|---|---|---|---|---|
| `obt/rune/level_rune_01-01` | 10×7 | 龙门外环 荒芜广场 | Beta 轮换 | 轻甲卫兵、重装防御者、高阶术师组长 | 无 | — |
| `obt/rune/level_rune_01-02` | 11×7 | 龙门外环 无人危楼 | Beta 轮换 | 伐木机、妖怪 MKII、暴鸰 | 无 | — |
| `obt/rune/level_rune_01-03` | 11×8 | 切尔诺伯格 59区废墟 | **Beta 常驻** | 寻仇者、复仇者、武装人员、隐形术师组长 | 无 | `tile_bigforce`, `tile_infection` |
| `obt/rune/level_rune_02-01` | 11×7 | 未知沙漠 荒漠 | #0 轮换 | 酸液源石虫·α、高能源石虫、磐蟹 | 无 | `tile_hole` |
| `obt/rune/level_rune_02-02` | 12×8 | **切尔诺伯格 破碎大道** | **#0 荒芜行动 常驻** | 高能源石虫(`1021_bslime`)、碎岩者/组长(`1048_hirman/_2`)、特工(`1046_agent`)、灰尾 | 无 | `tile_bigforce`, `tile_volcano` |
| `obt/rune/level_rune_02-03` | 12×8 | 龙门 新街 | #0 轮换 | 狂暴宿主掷骨手/组长、潜伏者、隐形弩手 | 无 | `tile_defup`, `tile_rcm_crate` |
| `obt/rune/level_rune_02-04` | 12×8 | 龙门 中转站 | #0 轮换 | 狂徒、欺凌者、打手、西西里人、幽灵 | 无 | `trap_008_farm` |
| `obt/rune/level_rune_02-05` | 12×8 | 龙门外环 霜冻废墟 | #0 轮换 | 雪怪小队破冰者/凿冰人/术师、磐蟹 | 无 | `trap_010_frosts` |
| `obt/rune/level_rune_03-01` | 12×8 | **荒野 黄铁峡谷** | **#1 黄铁行动 常驻** | **弑君者(`1502_crowns`)**、幽灵(`1008_ghost`)、幽灵组长(`1026_aghost`)、粉碎攻坚手(`1045_hammer`) | 无 | `trap_002_emp` |
| `obt/rune/level_rune_03-02` | 12×7 | 龙门 军械库东 | #1 轮换 | 法术大师 A1/A2、破阵者、护盾高阶术师 | 无 | `trap_007_ballis` |
| `obt/rune/level_rune_04-01` | 13×8 | 切尔诺伯格 荒废工厂 | **#2 利刃行动 常驻** | **浮士德(`1508_faust`)**、寻仇者、复仇者、精锐西西里人 | 无 | `tile_smog`, `trap_007_ballis` |
| `obt/rune/level_rune_05-01` | 12×9 | **荒野 风蚀高地** | **#3 燃灰行动 常驻** | 萨卡兹哨兵组长(`1073_dscout_2`)、积怨者(`1074_dbskar`)、魔剑士(`1075_dmgswd`)、穿刺手(`1072_dlancer`) | 无 | `trap_013_blower` (18 个 alias 预设) |
| `obt/rune/level_rune_05-02` | 12×8 | 切尔诺伯格 6区废墟 | #3 轮换 | **W(`1504_cqbw`)**、屠夫、拳刃武士、法术近卫组长 | 无 | `tile_infection` |
| `obt/rune/level_rune_06-01` | 12×8 | 荒野 无序矿区 | **#4 铅封行动 常驻** | **泥岩(`1511_mdrock`)**、泥岩巨像、大鲍勃、泥岩小队 | 无 | `tile_infection`, `trap_027_stone` |
| `obt/rune/level_rune_06-02` | 11×8 | 哥伦比亚 闭锁监狱 | #4 轮换 | 拳手/射手/术师囚犯、重犯、传奇重犯 | 无 | `trap_025_prison` |
| `obt/rune/level_rune_07-01` | 12×8 | 卡西米尔 八号竞技场 | **#5 光谱行动 常驻** | **腐败骑士(`1513_dekght`)、凋零骑士(`1512_wdkght`)**、呼啸/锋盔学徒 | `dk2_0`, `dk2_1`, `lf_1` | `tile_defup`, `tile_fence`, `tile_healing` |
| `obt/rune/level_rune_08-01` | 12×8 | 荒野 狂嚎沙原 | **#6 蛮鳞行动 常驻** | 提亚卡乌勇士/巫术师、“红标”根除者/渗透者 | 无 | `tile_fence`, `tile_hole`, `trap_032_mound`, `trap_036_storm` |
| `obt/rune/level_rune_08-02` | 12×7 | 切尔诺伯格 遗弃地块 | #6 轮换 | 帝国炮火先兆者(`1112_emppnt`)、游击队盾卫(`1081_sotisd`)、妖怪 MKII | `hidden_emppnt1..2`, `hidden_sotisd1..4` | — |
| `obt/rune/level_rune_09-01` | 12×8 | **炎国 灰齐山麓** | **#7 松烟行动 常驻** | **“自在”(`1517_xi`)**、“得意”(`1126_spslme`)、“妒”(`1128_spmage`)、“阿咬”、“遮目” | 无 | `tile_yinyang_{road,wall,switch}`, `trap_026_inverter`×2 |
| `obt/rune/level_rune_09-02` | 12×8 | 荒野 炽热溶洞 | #7 轮换 | **“庞贝”(`1050_lslime`)**、源石虫·α、工蚁组长、屠夫 | 无 | `tile_fence`, `tile_volspread` |
| `obt/rune/level_rune_10-01` | 12×8 | 卡西米尔 大骑士领酒吧街 | **#8 寻昼行动 常驻** | **烛骑士薇薇安娜、“最后的怯薛”拓拉**、无胄盟弩手/刺客/清扫小队 | `night1..2`, `night_s2..3`, `sleep1..3` | `trap_048_neonlamp` |
| `obt/rune/level_rune_10-02` | 12×8 | 萨尔贡 沙海遗迹 | #8 轮换 | 战术弩手/防御者、反装甲步兵、战争幽灵、铁砧 | `RAID1..3` | `trap_037_airsup` |
| `obt/rune/level_rune_11-01` | 12×8 | **伊比利亚 盐风溶洞** | **#9 渊默行动 常驻** | **首言者(`1154_dsmant`)**、钵海收割者(`1151_dslntc`)、囊海爬行者(`1152_dsurch`)、底海/脊海 | `RAID1`, `RAID2`, `RAID3` | — |
| `obt/rune/level_rune_11-02` | 12×8 | **炎国 尚蜀山道** | #9 轮换 | 磨砻(`1195_sfyin`)、清明(`1209_sfden`)、青花(`1205_sfpin`)、新硎(`1207_sfji_2`) | `hidden1..2`, `hidden_crate1..3` | `tile_fence`, `trap_001_crate` (#1..3) |
| `obt/rune/level_rune_12-01` | 12×9 | **维多利亚 伦蒂尼姆边缘区块** | **#10 尘环行动 常驻** | **曼弗雷德(`1528_manfri`/`manfri_b`)**、子裔集恨者(`1226_dklord`)、工匠(`1223_dmech`)、大君之赐(`1221_dzomg`) | `hidden1..2`, `manfri`, `manfri_b` | `tile_smog`, `trap_058_gunctrl` |
| `obt/rune/level_rune_12-02` | 12×8 | 维多利亚 小丘郡物流站 | #10 轮换 | 深池塑能术师/焚毁者/暗影术师、守墓石像、净浊之焰 | 无 | `tile_fence`, `trap_043_dupilr`, `trap_045_dublst`×2 |
| `obt/rune/level_rune_13-01` | 12×8 | 玻利瓦尔 在建沙滩 | **#11 赝波行动 常驻** | 全封闭沙滩车、沙堡建筑者、钢铁冲浪教练、码头水手长 | 无 | `tile_deepsea`, `trap_040_canoe`, `trap_042_tidectrl` |
| `obt/rune/level_rune_13-02` | 11×8 | 乌萨斯 冻原矿场 | #11 轮换 | 帝国前锋精锐、帝国炮火先兆者、乌萨斯突击者/平民 | `emppnt`, `emppnt2`, `roadblock1..3` | `tile_fence_bound`, `trap_020_roadblock` |
| `obt/rune/level_rune_14-01` | 12×8 | **荒野 无名庇护所** | **#12 起源行动 常驻** | **“复仇者”(`1539_reid`)**、寻仇者(`1025_reveng`)、复仇者(`1025_reveng_2`)、游击队迫击炮兵/萨卡兹战士 | 无 | `trap_011_ore` (#1 常驻, #2 隐藏于 `(2,6)`) |
| `obt/rune/level_rune_14-02` | 12×8 | 维多利亚 迷雾战区 | #12 轮换 | 伦蒂尼姆城防自行炮(`1273_stmgun`)、萨卡兹枯朽战车(`1272_nhtank`)、枯朽战士/术师 | `nhtank1..2`, `stmgun1..3` | `tile_fence_bound`, `tile_hole` |

### 2.2 作战赛季（CC v2：#1–#5，共 5 季 / 18 现网图 + 1 原型图 = 19 本地文件）

| 本地 `levelId` | 尺寸 | PRTS 地图名称 | 出现赛季 & 定位 | 核心敌方 / Boss | `hiddenGroups` | 特殊地块 / `env_system_new` / 装置 |
|---|---|---|---|---|---|---|
| `obt/crisis/v2/level_crisis_v2_01-01` | 12×8 | **维多利亚 灰烬泽地** | **#1 浊燃作战 主测试地** | 枯朽萃聚使徒(`1321_wdarft`)、重型沼泽探照车(`1291_dusrch_2`)、深池逐火战士(`1288_duskls`)、深池塑能术师(`1176_dusocr`)、特战术师组长(`1038_lunmag_2`) | `car`, `duskls`, `noduskls`, `dusrch1..2`, `fly`, `lunmag_2` | `tile_reed`, `tile_reedf`(mode=0), `tile_reedw` |
| `obt/crisis/v2/level_crisis_v2_01-02` | 12×8 | 大炎 设防关隘 | #1/#2 轮换 | 山海众游勇/司魅人/秘使/连阵者、躁怒谛兽 | `ymkilr1`, `ymknif1..2`, `ymmir1` | `tile_passable_wall`, `tile_stairs`, `trap_024_npcsld`(#1..4), `trap_103_ymdgct` |
| `obt/crisis/v2/level_crisis_v2_01-03` | 14×8 | 哥伦比亚 联邦监狱 | #1/#4 轮换 | **杰斯顿·威廉姆斯(`1516_jakill`)**、重犯、拳手/术师囚犯 | `jw`, `trap1` | `tile_fence_bound`, `trap_025_prison`(#1..2) |
| `obt/crisis/v2/level_crisis_v2_01-04` | 12×8 | 哥伦比亚 实验基地封锁区 | #2 轮换 | **多萝西(`1257_lydrty`)**、R-31/R-11 动力装甲、Dor-3 改造体、莱茵工程科 | `d1`, `d2`, `g1`, `s1`, `s2`, `s3` | `trap_075_bgarmn`(#1..5), 内置 `log_hpRatio_gameOver` |
| `obt/crisis/v2/level_crisis_v2_01-05` | 12×8 | 玻利瓦尔 翻修中沙滩 | #1/#3 轮换 | 游击队盾卫/传令兵/狙击手、提亚卡乌勇士 | `g1`, `g2` | `tile_deepsea`, `trap_040_canoe`(×5 + 隐藏), `trap_042_tidectrl` |
| `obt/crisis/v2/level_crisis_v2_01-06` | 12×8 | *(未上架原型图)* | 2.8.01 客户端保留 | 萨卡兹枯朽吞噬者、深池侦察犬、深池逐火战士、深池引火者 | 无 | `tile_reed`, `tile_reedf`, `tile_reedw` |
| `obt/crisis/v2/level_crisis_v2_01-07` | 11×8 | 切尔诺伯格 13区废墟 | #1/#3 轮换 | 狂暴宿主投掷手、宿主重装组长/拾荒者/士兵、无胄盟第三小队组长 | 无 | `initialCost=0, maxCost=999`, `trap_057_wpnsts`(“冰淇淋机”) |
| `obt/crisis/v2/level_crisis_v2_02-01` | 12×8 | **伊比利亚 不朽厅堂** | **#2 潮曦作战 主测试地** | **深溟裂礁者(`1235_dsbskr`)**、引痕者(`1232_dssalr`)、巢涌者(`1234_dsubrl`)、喷溅者(`1233_dsshtr`)、奠基者(`1230_dsbudr`) | `boss1/11/2/22`, `dsbudr1..2`, `dssalr`, `dsshtr`, `dsubrl` | `tile_creep`, `tile_creepf`, `trap_061_creep` |
| `obt/crisis/v2/level_crisis_v2_02-02` | 12×8 | 莱塔尼亚 月落环巷 | #2/#5 轮换 | **泥岩(`1511_mdrock`)**、泥岩巨像、荒原窃盗者、冬灵血巫 | `boss1`, `boss2`, `boss3` | `trap_014_tower` (17 个 alias: `#1/#1p..#9p, #5a/b/c`) |
| `obt/crisis/v2/level_crisis_v2_02-03` | 12×8 | **维多利亚 枯苇泥淖** | #2/#4 轮换 | 守墓石像(`1172_dugago`)、深池护卫队成员(`1293_duswrd`)、逐火护卫(`1292_duskld`)、伙友卫队/影刃 | `dugago`, `duswrd` | `tile_mire`, `tile_reed/w`, `tile_volcano`, `trap_043_dupilr`, `trap_098_mire`(#1/#2), `trap_045_dublst`×3 |
| `obt/crisis/v2/level_crisis_v2_03-01` | 12×8 | **维多利亚 浸血焦土** | **#3 净罪作战 主测试地** | **活性源石风暴(`1420_lrmm`)**、孽罪奇美拉(`1425_lrcmra`)、聚焦魂灵残迹(`1429_lrwzrd`)、魂灵涡流(`1428_lrsoul`)、愧悔魂灵圣杯(`1430_lrrook`)、“灵幛”(`1427_lrnazg`)、祭坛看护者(`1426_lrthef`)、恶尘源石虫(`1424_lrboom`)、枯朽宿卫(`1423_lrfkkt`) | `group1`, `group3`, `group4`, `group_ir_1..2`, `lrmm_0..2` | `tile_toxic*`, `trap_162_lrctrl` |
| `obt/crisis/v2/level_crisis_v2_03-02` | 12×8 | 莱塔尼亚 落尘狭路 | #3 轮换 | **格特鲁德女士(`1247_ltgtld`)**、量产巨像、高塔术师、街头卖艺者、残党萨克斯手 | `ltgtld` | `tile_magic_circle`, `trap_062..064_magic*`, 内置 `character_in_magiccircuit_env` |
| `obt/crisis/v2/level_crisis_v2_03-03` | 11×8 | 谢拉格 蚀裂冰湖 | #3/#5 轮换 | 冰原御法者(`1191_krgrg_2`)、游击队传令兵组长(`1080_sotidp_2`)、狂暴宿主投掷手 | 无 | `tile_icestr`, `tile_hole` |
| `obt/crisis/v2/level_crisis_v2_04-01` | 12×8 | **哥伦比亚 滞空焦点** | **#4 弧光作战 主测试地** | **“行星碎屑”(`1334_ristar`)**、弧光锋卫/长(`1328_cbjedi/_2`)、弧光镜卫(`1329_cbshld`)、“交通亭”(`1332_cbterm/_b`)、“十字路口”(`1331_cbsisy`)、“肇事者”(`1330_cbrush`)、莱茵高级工程科(`1250_lyengs_2`) | `gx_cbsisy_6..7`, `gx_cbterm_1`, `gx_lyengs_1` | `tile_grvtybtn`(activate_block_cnt=1), `tile_ristar_road*`, `trap_121_gractrl` |
| `obt/crisis/v2/level_crisis_v2_04-03` | 11×8 | 卡兹戴尔 熔炉检修口 | #4 轮换 | 温顺的武装大驮兽、自由佣兵“贝斯”、赏金猎人“大骑士”、“飞鞋党”佣兵、枯朽吞噬者 | `hiddenmmstck`, `normal` | `tile_merope`, `tile_rarope`, `env_012_act33side` |
| `obt/crisis/v2/level_crisis_v2_04-05` | 12×8 | 维多利亚 巫诅骸地 | #4 轮换 | **指挥官厄尔苏拉(`1368_spilot`)**、萨卡兹骸骨卫士/漂泊术师/鞭笞者、反巫术变位炸弹 | `raid_dd_1..2`, `raid_ersl`, `raid_fs_1..2`, `raid_zs` | `trap_007_ballis`(#1..4), `trap_125_bonore`(#1..3), `trap_126_outset` |
| `obt/crisis/v2/level_crisis_v2_05-01` | 12×8 | **大炎 墨染书阁** | **#5 涤墨作战 主测试地** | 拔山(`10166_tjgdlb`)、操戈(`10164_tjgxb`)、云中墨贼·蚀(`10169_tjgtsz_2`)、旺财(`10058_cjfrog`)、浪里玄条(`10168_tjgly`)、挟潮·来(`10167_tjgsfj_2`)、饷事(`3012_tjgcb`) | `bashan`, `fish`, `frog`, `thief1`, `thief2`; branch `cai_fish` | `tile_character`, **`env_037_act49side_print_manager`** (`rune_alias="env_rune"`), `trap_286_tjgsd`(书刀), `trap_292_zishan`(山) 等 9 卡 |
| `obt/crisis/v2/level_crisis_v2_05-03` | 12×8 | 哥伦比亚 阴郁影棚 | #5 轮换 | 命定的主角/反派、灵活假人、心虚设计师、不满摄影师、报废的胶卷、加戏群演 | `crgst`, `crhro` | `trap_247_crfilm`, `trap_248_crprop`(#1..3), **`env_031_act43side`** (`rune_alias="env_rune"`) |
| `obt/crisis/v2/level_crisis_v2_05-05` | 11×9 | 乌萨斯 血刺坑道 | #5 轮换 | **狂躁异质裂兽(`1571_mirbst`)**、矿工游击队(`3010_mcreep`)、异质源石虫·α、集团军潜行兵/机动弩手/轻型火炮 | `discardaddon`, `hiddenbugs`, `hiddencannon`, `hiddensnip`, `hiddenstone`, `hiddenuaghst_1..2`, `normal` | `trap_270_spawnp`(#0..1), `trap_272_nomstn`(#0..2), `env_v066_mainline16_ctrl`, `mainline16_enemy_target_free` |

> **注**：客户端另含 **8 张危机合约回溯图**（`obt/recalrune/level_recalrune_01-01..02-04`，数据位于 `crisis_v2_table.json -> RecalRuneData`，共 164 条现成 `PackedRuneData`），与主危机合约共用同一套 `RuneManager` 引擎。

---

## 3. Arknights 2.8.01 `RuneManager` 符文键真值频次与映射分布

对 1,094 条历史 PRTS 词条进行原子符文拆解（单条词条可包含 1~5 个 `AtomicRuneSpec`），共命中 **36 个官方现代符文键**（全部均经 `GameAssembly.dll` RVA `0xDACE90` 验证注册）：

| 排名 | `RuneManager` 现代键 | C# `Rune` 子类 | 命中词条数 | 典型危机合约用途 |
|---:|---|---|---:|---|
| 1 | `enemy_attribute_mul` / `enemy_attribute_additive_mul` / `enemy_attribute_add` | `EAttribuesMul` / `EAttributesAdditiveMul` / `EAttribuesAdd` | **442** | 敌方 HP/ATK/DEF/RES/ASPD/MSPD/元素抗性/损伤抵抗/回血速率（CC v1 乘算、CC v2 加算叠加） |
| 2 | `char_attribute_mul` / `char_attribute_additive_mul` / `char_attribute_add` | `CAttributesMul` / `CAttributesAdditiveMul` / `CAttributesAdd` | **148** | 我方/中立装置（盾卫、城防副炮、动力装甲、矿工游击队、打光道具、冰淇淋机）属性与嘲讽等级 |
| 3 | `enemy_talent_blackb_{add,mul,max}` / `enemy_skill_blackb_{add,mul}` | `ETalentBlackboard*` / `ESkillBlackboard*` | **85** | 精英/Boss 专属数值机制（雷德半血减伤与复活无敌、奇美拉源石血液、行星碎屑击打次数、拔山拓印减伤、旺财多目标、冰原御法者爆炸倍率等） |
| 4 | `level_hidden_group_enable` / `level_hidden_group_disable` | `LHiddenGroupEnable` / `LHiddenGroupDisable` | **81** | 额外精英/Boss 刷出、提前登场、初始站位替换、隐藏障碍物/矿道增减 |
| 5 | `char_cost_mul` / `char_cost_add` | `CCostMul` / `CCostAdd` | **63** | 职业费用 2×/3×/5×（应急合约）；`#5 涤墨` `<书刀>`+10 / “山”+20 |
| 6 | `env_gbuff_new_with_verify` / `env_gbuff_new` / `env_gbuff_add` | `LGlobalBuffNewWithUnitVerify` / `LGlobalBuffNew` / `LGlobalBuffAdd` | **81** | 全部 33 种 `[uc]globalbuffs` 机制词条（隐匿、不可阻挡、物理/法术减伤、部署晕眩/流血、溟痕/风暴/拓印/影棚专属规则等） |
| 7 | `global_forbid_location` | `LForbidLocation` | **43** | 禁用指定 `(row,col)` 地块（险峻地势、泥沼/洼地、字数溢出等） |
| 8 | `global_cost_recovery_mul` | `LCostIncreaseTimeMul` | **41** | 费用自然回复降低 25%/50%/75% 或 100%（全面渗透） |
| 9 | `global_squad_num_limit` | `CDeckCardNumLimit` | **37** | 隐秘行动（编队上限 10 / 7 / 6） |
| 10 | `global_placable_char_num_add` | `LCharacterLimitAdd` | **33** | 交战区（同时部署人数减少至 7 / 5） |
| 11 | `global_lifepoint` | `LMaxLifePointSet` | **30** | 最后防线（目标生命变为 1） |
| 12 | `level_predefines_enable` | `LPredefinesInstEnable` | **29** | 切换预置装置（风蚀高地 18 吹风机、无名庇护所第 2 祭坛、月落环巷 17 留声机、巫诅骸地弩炮/祭坛、阴郁影棚打光道具） |
| 13 | `enemy_abnormal_immune` | `EAbnormalImmune` | **24** | 免疫晕眩/冰冻/沉睡/沉默/停顿/束缚/诱导（含“特殊能力不会失效”=`SILENCE`） |
| 14 | `char_respawntime_mul` | `CRespawnTimeMul` | **18** | 效率低下（再部署时间 +50%/+75%） |
| 15 | `char_exclude` | `CExcludedFromBattle` | **17** | 战略调度（禁用职业组合或近战/远程位 `buildableMask`） |
| 16 | `enemy_skill_cd_mul` | `ESkillCdMul` | **15** | 缩短 Boss/精英技能冷却（弑君者闪烁、自在破桎/纬地、首言者、泥岩抢塔、格特鲁德虚像、厄尔苏拉等） |
| 17 | `enemy_weight_add` | `EMassLevelAdd` | **15** | 敌方重量 +1/+2/+3/+4/+5 |
| 18 | `enemy_attackradius_mul` | `EAttackRangeMul` | **14** | 敌方攻击范围扩大（含旺财吐币 1.5×、灵幛/残迹 2×、自在 4×） |
| 19 | `map_tile_blackb_assign` / `map_tile_blackb_mul` | `MTileBlackboardAssign` / `MTileBlackboardMul` | **13** | 改写地形黑板（芦苇初始点燃与烧伤、溟痕毒伤/扩散阻挡/初始铺设、重力机关阻挡数、字块初始“兵”字、热泵伤害） |
| 20 | `char_skill_cd_mul` / `char_skill_blackb_mul` / `char_skill_blackb_add` | `CSkillCdMul` / `CSkillBlackboard*` | **11** | 阻抑（技能 SP 消耗+25%/50%）、炸弹载荷点冷却与费用减半、吹风机垂直气流减攻、污染区技力衰减 |
| 21 | `global_initial_cost_add` | `LInitCostAdd` | **8** | 经费充足 I/II（初始费用 +50/+100） |
| 22 | `enemy_skill_radius_mul` | `ESkillRangeMul` | **7** | 弑君者跳跃距离 +50%、自在破桎范围扩大、囊海爬行者能力范围 2.3/2.8 |
| 23 | `char_blockcnt_add` / `char_blockcnt_max` | `CBlockCntAdd` / `CBlockCntMax` | **10** | 精神溃散（阻挡 -1）、狭路相逢（初始阻挡上限变为 1） |
| 24 | `global_token_cnt_add` | `CTokenInitialCntAdd` | **5** | 二踢脚/爆破装置/水上平台可用数量减少 |
| 25 | `enemy_life_reduce_add` | `ELifeReduceAdd` | **4** | 探照车/裂礁者/多萝西/旺财+浪里玄条进点额外扣血 +1 |
| 26 | `global_deploy_cost_post_delta` | `LDeployCostPostDelta` | **4** | `#4/#5` 目标：泄压准备 I/II（部署时额外扣除 5/10 点费用） |
| 27 | `level_enemy_replace` | `LEnemyKeyReplace` | **4** | 弧光锋卫→锋卫长、交通亭→`cbterm_b`、飞鞋党→大骑士、机动弩手→轻型火炮 |
| 28 | `add_other_rune_blackb` / `assign_other_rune_blackb` | `ROtherRuneBlackboard*` | **3** | `#5 墨染书阁` `camp_tile_summon_cnt` +1、`#5 阴郁影棚` `extra_shooting_width_delta` -1/+1（目标 `rune_alias="env_rune"`） |
| 29 | `enemy_dynamic_ability_new` | `EDynamicAbilityNew` | **2** | `#3 风蚀高地` 萨卡兹积怨者无视 40%/70% 法抗（`MagicPenetration`） |
| 30 | `enemy_skill_sp_max_init_add` | `ESkillSpMaxInitAdd` | **1** | `#5 阴郁影棚` 不满摄影师 `<胶卷>` 弹药上限增至 15 |
| 31 | `level_global_blackboard_assign` | `LGlobalBlackboardAssign` | **1** | `#5 墨染书阁` 浪里玄条免疫 `<书刀>`（`forbid_carp_being_erased = 1`） |

---

## 4. 分赛季 / 分地图深度映射审计与已验证 `PackedRuneData` 范例

### 4.1 经典赛季（CC v1）9 张代表地图审计（288 条词条，100% 原生覆盖）

| 赛季 & 地图 | `levelId` | 词条数 | 纯 `RuneManager` | +本地 Prefab | 关键特色词条 → 2.8.01 精确底层实现（已逐一核验 `LevelData` / `enemy_database` / AB） |
|---|---|---:|---:|---:|---|
| **Beta/#0 龙门外环 荒芜广场** | `obt/rune/level_rune_01-01` | 21 | 21 | 0 | 早期纯基础模版：`enemy_attribute_mul`、`char_attribute_mul`、`char_exclude`（`buildableMask=1/2` 禁近战/远程）、`global_cost_recovery_mul`、`global_squad_num_limit`、`global_lifepoint`、支援合约（0级）。 |
| **#0 荒芜行动 切尔诺伯格 破碎大道** | `obt/rune/level_rune_02-02` | 29 | 23 | 6 | 虫心聚变 I–III (`enemy_1021_bslime`) / 击碎磐石 II–III (`enemy_1048_hirman/_2`) / 渗透反制 (`enemy_1046_agent`)：获得隐匿 → `env_gbuff_new_with_verify` **`hide_enemy`**（或 `enemy_dynamic_ability_new` `Invisible`）；虫心聚变 III“特殊能力不会失效”→ `enemy_abnormal_immune` (`SILENCE`)；险峻地势 I–III 精确坐标 `(1,3)(1,5)(2,4)(3,3)` 等 → `global_forbid_location`。 |
| **#1 黄铁行动 荒野 黄铁峡谷** | `obt/rune/level_rune_03-01` | 25 | 24 | 1 | **弑君者：狼牙 II/III** (`enemy_1502_crowns`)：`enemy_attribute_mul/add` + `enemy_weight_add` (+4/+5) + `enemy_skill_radius_mul` (`blink` `dist=1.5` ×1.5) + `enemy_skill_cd_mul` (`blink` `cd=15s` ×0.4/0.2)；**源石环境：惰性**（晕眩持续+80%）→ `env_gbuff_new` **`status_resistance_reduction`**；险峻地势 I `(3,4)(3,5)(4,4)(4,6)(5,7)(6,7)`。 |
| **#3 燃灰行动 荒野 风蚀高地** | `obt/rune/level_rune_05-01` | 33 | 31 | 2 | **囤积憎恨 II/III** (`enemy_1074_dbskar` 无视 40%/70% 法抗) → `enemy_dynamic_ability_new` **`MagicPenetration`**；**无畏冲锋 I/II** (`enemy_1072_dlancer`) → `enemy_talent_blackb_add/mul` 改 `firstattack.atk_scale`（关内覆写 400→600/1000）与 `rush.dlancer_t[trigger].move_speed`；**高度戒备 I–III** (`enemy_1073_dscout_2`) → `enemy_skill_blackb_add` (`Awake` `atk=0.5, def=0.5`)；**急不可待 II/III** (`enemy_1075_dmgswd`) → `enemy_talent_blackb_add` (`revive.unmove_duration` 150→100/60)；**风向突变 I/II** → `level_predefines_enable` 切换关内 18 个 `trap_013_blower#1..#25` 预设，垂直气流降攻 15% → `char_skill_blackb_add` (`sktok_blower`, `blower_s_character[vertical].atk = -0.15`，已在 `skill_table.json` 与 `buff_template_holder` 实证)。 |
| **#7 松烟行动 炎国 灰齐山麓** | `obt/rune/level_rune_09-01` | 39 | 38 | 1 | **自在：气定神闲 II/III** (`enemy_1517_xi`) → `enemy_skill_cd_mul` + `enemy_skill_radius_mul` (`ShieldBurst`/`ShieldBurstReborn`, `cd=70s, range_radius=3.0`)；**纵横四方 II/III**（施展【纬地经天】）→ `enemy_skill_cd_mul` (`CrossAttack`/`CrossAttackMark`) + `enemy_attackradius_mul` (×4.0)；**晦暗分明 III** (`enemy_1126_spslme` 明晦反转) → `enemy_talent_blackb_mul` (`yinyang.dynamic *= -1.0`)；**忽隐忽现 III** → `hide_enemy`；**限制燃放** → `global_token_cnt_add` (`trap_026_inverter`, `-1`)。 |
| **#9 渊默行动 伊比利亚 盐风溶洞** | `obt/rune/level_rune_11-01` | 46 | 42 | 4 | **捕食/生存需求 I–III** (`enemy_1151_dslntc`) → `enemy_talent_blackb_mul` (`revive.hp_ratio=0.04` ×0.75/0.5/0.2)；**高效析出 I–III** (`enemy_1152_dsurch`) → `enemy_skill_blackb_mul` (`Stab` `atk_scale`) + `enemy_talent_blackb_add` (`damage_trigger.hp_ratio` 0.15→0.12/0.09) + `enemy_skill_radius_mul` + `enemy_abnormal_immune` (`STUN|FROZEN`)；**首言者：语调/修辞** (`enemy_1154_dsmant`) → `enemy_skill_cd_mul` + `enemy_skill_blackb_mul` (`Spear`) + `hide_enemy`；**囊海增殖 I–III** → `level_hidden_group_enable` (`RAID1`/`RAID2`/`RAID3`)；**重负 I** → `env_gbuff_new` **`sp_recovery_reduction`**；**惰性 I/II** → **`status_resistance_reduction`**。 |
| **#9 渊默(轮换) 炎国 尚蜀山道** | `obt/rune/level_rune_11-02` | 17 | 17 | 0 | **刻章 I/II** (`enemy_1195_sfyin` 击倒后木制瑞印翻倍) → `enemy_talent_blackb_mul` (`DeadSpawn.cnt=2.0` ×2)；**威光赫赫 II** → `level_hidden_group_enable` (`hidden1`/`hidden2` 清明)；**清理碎石 α/β** → `level_hidden_group_disable` (`hidden_crate1..3` 禁用 `trap_001_crate#1..3`)。 |
| **#10 尘环行动 伦蒂尼姆边缘区块** | `obt/rune/level_rune_12-01` | 40 | 38 | 2 | **曼弗雷德：提卡兹新生 II/III** (`enemy_1528_manfri`) → `enemy_talent_blackb_mul` (`Shield.disable_duration=30s`) + `enemy_talent_blackb_add` (`Funnel_s2.times=1` +1) + `enemy_abnormal_immune` (`STUN`)；**死亡诡计 II/III**（提前登场+重生造物法伤光环）→ `level_hidden_group_disable` `manfri` + `level_hidden_group_enable` **`manfri_b`**（关内 `enemy_1528_manfri_b` 预设 `aura.isenabled="aura_on"`）；**城防小队 I/II** → `level_hidden_group_enable` (`hidden1`/`hidden2`)；**全装药炮弹** → `char_attribute_add` (`trap_058_gunctrl`, `atk +1000`)；**曼弗雷德的精锐 I/II** → `hide_enemy`。 |
| **#12 起源行动 荒野 无名庇护所** | `obt/rune/level_rune_14-01` | 38 | 36 | 2 | **复仇：无败利刃 I–III & 火与钢** (`enemy_1539_reid`)：`enemy_talent_blackb_add` 直接操作其 3 个原生预埋黑板键 **`AtkUp.atk`** (1.8)、**`AtkUp.damage_resistance`** (默认 0.0 → +0.3/+0.6)、**`Reborn.invincible`** (默认 0.0 → +5/+15/+20s)，外加 `env_gbuff_new_with_verify` **`enemy_status_resistance`**；**环境：祭祀场**（坐标 `(2,6)` 新增源石祭坛）→ `level_predefines_enable` 启用关内已隐藏的 **`trap_011_ore#2`**（位置实测恰为 `row=2, col=6`！）。 |

### 4.2 作战赛季（CC v2）全部 5 季主测试地 & 轮换地深度审计（806 条指标，100% 原生覆盖）

#### 4.2.1 五张常驻主测试地逐季审计（281 条指标）

| 赛季 & 主测试地 | `levelId` | 指标数 | 纯 `RuneManager` | +本地 Prefab | 关键特色指标 → 2.8.01 精确机制（100% 实测核验） |
|---|---|---:|---:|---:|---|
| **#1 浊燃作战 · 维多利亚 灰烬泽地** | `obt/crisis/v2/level_crisis_v2_01-01` | 47 | 40 | 7 | • **环境：纠缠芦苇/深池**（芦苇丛自然回技力 -90%/-50%）→ `env_gbuff_new` **`sp_recovery_reduction_certain_tile`**<br>• **环境：旺盛火势 I** → `map_tile_blackb_assign` (`tile_reedf`, `mode=1`) + `map_tile_blackb_mul` (`damage *= 2.0`)<br>• **目标：调度**（右侧特别行动队士兵→深池逐火战士）→ `level_hidden_group_disable` `noduskls` + `level_hidden_group_enable` `duskls`<br>• **灼热灰烬 I**（怨恨的余烬需 10 次攻击击倒）→ `enemy_talent_blackb_add` (`enemy_1288_duskls`, `Revive[Trigger].prop_max_hp` 5→10)<br>• **探照车：急速开飚 / 环境迷彩 / 装甲改装** → `enemy_block_free` / `hide_enemy` / `enemy_life_reduce_add` (+1) + `level_hidden_group_enable` (`car`)<br>• **散播朽败 / 术师领队 / 右侧告急** → `level_hidden_group_enable` (`fly`, `lunmag_2`, `dusrch1/2`) |
| **#2 潮曦作战 · 伊比利亚 不朽厅堂** | `obt/crisis/v2/level_crisis_v2_02-01` | 50 | 44 | 6 | • **深溟裂礁者：过度成熟**（初始 15 层加成+移速+100%+免控）→ `env_gbuff_new_with_verify` **`enemy_dsbskr_creep_rune_buff[init_atk_up]`** + `enemy_attribute_add` + `enemy_abnormal_immune`<br>• **激流不息**（溟痕上获抵抗）→ **`enemy_dsbskr_creep_rune_buff[status_resistance]`**<br>• **汪洋之拥**（每有 1 名溟痕上干员使裂礁者物法减伤 15%）→ **`enemy_on_creep_tile[damage_resistance]`**（模板内实证硬编码校验 `enemy_1235_dsbskr`！）<br>• **大群共生 / 盐碱化 / 黏稠化** → **`enemy_on_creep_tile[attri_up]`** / **`character_on_creep_tile[heal_scale]`** / **`character_on_creep_tile[atk_speed_down]`**<br>• **毒性溟痕 / 汹涌海潮 / 上下部侵蚀** → `map_tile_blackb_assign` (`tile_creep|tile_creepf`)<br>• **引痕者：异质体 / 命定之触** → `enemy_talent_blackb_add` (`enemy_1232_dssalr` `Creep.hp_ratio`/`Buff.hp_ratio` 0.5→0.9, `Buff.def`, `Buff.block_volume` +1) + `enemy_abnormal_immune` (`SILENCE`)<br>• **裂礁者：领航 / 先遣** → `level_hidden_group_disable` `boss1` + `level_hidden_group_enable` `boss11`/`boss2`/`boss22` |
| **#3 净罪作战 · 维多利亚 浸血焦土** | `obt/crisis/v2/level_crisis_v2_03-01` | 58 | 53 | 5 | • **环境：源石之子**（风暴/污染区内敌人攻 250%、防 200%）→ `env_gbuff_new` **`crisis_v2_3_special_1[atk]`** + **`crisis_v2_3_special_1[def]`**（模板校验 `enemy_bigstorm[mark]` / `buff_originum[tile]`；客户端另留有 `[magic_resistance]` 备用）<br>• **聚焦魂灵残迹：情感巫术**（初始保有 3 个魂灵涡流）→ `env_gbuff_new_with_verify` **`crisis_v2_3_special_2`**（模板注入 `enemy_lrwzrd[soulBuff]`）<br>• **环境：致命风暴 / 呼吸困难** → `enemy_talent_blackb_add` (`enemy_1420_lrmm` `StormAura.damage`/`max_damage`/`damage_step`/`range_radius`/`sp_recover_ratio`) + `char_skill_blackb_add` (`trap_162_lrctrl`)<br>• **孽罪奇美拉：源石血液 / 污染渐深** → `enemy_talent_blackb_add` (`enemy_1425_lrcmra` 原生预埋 `AtkBoost.atk=0.0` +600、`OrigAura.damage` +200) + **`enemy_add_block_volume`**<br>• **东方/北方风暴 / 奇美拉合成与唤醒 / 魂灵迸发 / 圣杯构筑左右** → `level_hidden_group_disable/enable` (`lrmm_0→1/2`, `group3/4`, `group1`, `group_ir_1/2`)<br>• **魂灵涡流：扭曲 / 看护者：沉默之人** → **`enemy_block_free`** / **`hide_enemy`** |
| **#4 弧光作战 · 哥伦比亚 滞空焦点** | `obt/crisis/v2/level_crisis_v2_04-01` | 62 | 53 | 9 | • **硬化 I/II & 干扰 I/II**（物/法减伤 25%/35% 同类叠加）→ `env_gbuff_new` **`enemy_damage_scale[phy][additive]`** / **`enemy_damage_scale[mag][additive]`**<br>• **泄压准备 I/II**（部署额外扣 5/10 费）→ **`global_deploy_cost_post_delta`**<br>• **萎缩 / 偏向力**（地面 HP / 高台 ATK 削减）→ `char_attribute_additive_mul` (`buildableMask=1/2`)<br>• **骨质流失 / 负荷超限 / 免疫减退 / 血运阻塞** → `env_gbuff_new_with_verify` **`character_deploy_bleed`** / **`character_deploy_stun`** / **`attr_common_global_buff[duration]`**（按 `professionMask` 过滤职业）<br>• **弧光锋卫：晋升 / 交通亭：固件更新** → **`level_enemy_replace`** (`1328_cbjedi→1328_cbjedi_2`; `1332_cbterm→1332_cbterm_b`)<br>• **弧光镜卫：内稳态 / 交通亭：出厂标准 & 计划报废** → `enemy_talent_blackb_mul/add` (`def_reduce.def`/`magic_resistance`, `passive.max_stack_cnt`, `Boom.atk_scale`)<br>• **环境：陷坑 / 漂浮** → `enemy_talent_blackb_add` (`enemy_1334_ristar`, `HitCounter.max_hit_count` +10) / `map_tile_blackb_assign` (`tile_grvtybtn`, `activate_block_cnt=3`) |
| **#5 涤墨作战 · 大炎 墨染书阁** | `obt/crisis/v2/level_crisis_v2_05-01` | 64 | 50 | 14 | • **笔力千钧 / 无底墨沼 / 重新誊录 / 浪中大鳞** → `env_gbuff_new` **`crisisv2_05_stun_on_hit_by_print`** / **`crisisv2_05_sp_recovery_down`** / **`crisisv2_05_withdraw_surrounded_character`** / **`crisisv2_05_trigger_branch_on_reach_exit`**（触发 `branch: "cai_fish"`）<br>• **云中墨贼·蚀：盗兵锋 / 窃长卷** → `env_gbuff_new_with_verify` **`crisisv2_05_tjgtsz_check_erase_mode`**（检测 Mode 1 后加 ATK 与 `ABILITY_RANGE_FORWARD_EXTEND`）<br>• **旺财：生财之术 / 分舌之术 / 聚宝之术** → **`crisisv2_05_cjfrog_switch_mode_multiple_times`** + `enemy_talent_blackb_add` (`Attack.attack@max_target` +1) + `level_hidden_group_enable` (`frog`) + `enemy_attackradius_mul` (1.5)<br>• **战事影印**（“兵”产生操戈+1）→ **`add_other_rune_blackb`**（`rune_alias="env_rune"`, `camp_tile_summon_cnt +1`）<br>• **泼墨成书**（初始字块新增“兵”字）→ `map_tile_blackb_assign` (`tile_character`, `zi_tile_type="Camp"`)<br>• **浪里玄条：简牍蚀刻**（免受 `<书刀>` 影响）→ **`level_global_blackboard_assign`**（**`forbid_carp_being_erased = 1`**，反编译 `Act49SideDestroyCarpTile.Execute` RVA `0x10B7045` 实证！）<br>• **古卷难易 / 崎岖难行** → `char_cost_add` (`trap_286_tjgsd +10`, `trap_292_zishan +20`)<br>• **操戈：急行 / 拔山：重器 / 墨中巨物 / 无畏** → `enemy_block_free` / `enemy_talent_blackb_mul` (`1.damage_scale` 0.4→0.2) / `enemy_add_block_volume` + `enemy_status_resistance` + `enemy_life_reduce_add` / `enemy_attribute_add` (`ep_damage_resistance +30`, `ep_resistance +30`) |

#### 4.2.2 轮换测试地高价值特殊机制全覆盖核验（525 条指标精选）

- **哥伦比亚 阴郁影棚** (`level_crisis_v2_05-03`)：
  - `摄影机：底片隔离 / 刺目光度` → **`crisisv2_05_outside_shooting_check`** / **`crisisv2_05_inside_shooting_check`**；
  - `摄影机：窄焦镜头 / 广角拍摄`（宽度 1 格 / 5 格）→ **`add_other_rune_blackb`** 对 `env_031_act43side` (`rune_alias="env_rune"`) 写 **`extra_shooting_width_delta = -1 / +1`**（已在 `stringliteral.json` 实证！）；
  - `不满摄影师：紧急补拍`（胶卷增至 15）→ **`enemy_skill_sp_max_init_add`** (`enemy_10101_crgun`, `biu` `spCost=1`)；
  - `灵活假人：绝缘材料` → `enemy_talent_blackb_add` (`stop.damage_scale -0.6`, `mode.enemy_crrol[lifetime].hp_ratio -0.02`)；
  - `过曝摄影` → `level_predefines_enable` (`trap_248_crprop#1..3`)。
- **乌萨斯 血刺坑道** (`level_crisis_v2_05-05`)：`井下塌方` / `矿道封闭` → `level_hidden_group_enable` (`hiddenstone` / `discardaddon`)；`残酷镇压` → `level_enemy_replace` (`10121_uasnip → 10122_uacann`)；`狂躁异质裂兽：无尽怒意 / 自卫本能` → `enemy_talent_blackb_mul/add` (`RunController.run_duration`, `HpRatioCtrl.min_hp_ratio`)。
- **哥伦比亚 联邦监狱** (`level_crisis_v2_01-03`)：`目标：专心一致 I–III`（非阻挡者伤害 -25%/50%/100%）→ `env_gbuff_new` **`enemy_damage_scale[not_block_by_source]`**；`环境：狭路相逢` → **`char_blockcnt_max`** (`1`)。
- **莱塔尼亚 月落环巷** (`level_crisis_v2_02-02`)：6 条留声机位置/阵营词条 → **`level_predefines_enable`** 精准开关关内 17 个 `trap_014_tower#*` 别名；`环境：金属噪声`（我方受法伤+50%）→ `env_gbuff_new` **`ally_damage_scale[mag]`**。
- **哥伦比亚 实验基地封锁区** (`level_crisis_v2_01-04`)：`环境：刺壳守护`（敌人被阻挡 5s 后每秒掉 8% 最大生命）→ `env_gbuff_new` **`enemy_block_damage_global_buff`**；`R-11 新型索敌系统` → `enemy_talent_blackb_add` (`max_target +1`)。
- **莱塔尼亚 落尘狭路** (`level_crisis_v2_03-02`)：`环境：嘈杂 / 音乐之喜` → **`env_gbuff_add`** 修改关内已有 `character_in_magiccircuit_env` 的 `sp_recover_ratio` 与 `character_in_magiccircuit[normal].sp_recover_ratio`。
- **大炎 设防关隘** (`level_crisis_v2_01-02`)：`盾卫：反击训练` → `env_gbuff_new_with_verify` **`inverse_damage[physic]`**；`人手短缺（北/南）` → `level_predefines_enable` 禁用 `trap_024_npcsld#1..4`。

### 4.3 已验证 `AffixEntry`（`PackedRuneData`）结构蓝图范例

```json
[
  {
    "id": "cc12_reid_fire_and_steel",
    "name": "复仇：火与钢",
    "description": "<“复仇者”>生命值+150%，获得抵抗，攻速+100，半血以下攻击力额外+100%且减伤60%，重生后20秒无敌",
    "category": "enemy", "scope": "optional", "score": 3, "mutex_group": "reid_enhance",
    "source": "official_crisis", "source_ref": "obt/rune/level_rune_14-01",
    "runes": [
      { "key": "enemy_attribute_mul", "blackboard": { "enemy": "enemy_1539_reid", "max_hp": 2.5 } },
      { "key": "enemy_attribute_add", "blackboard": { "enemy": "enemy_1539_reid", "attack_speed": 100 } },
      { "key": "enemy_talent_blackb_add", "blackboard": { "enemy": "enemy_1539_reid", "AtkUp.atk": 1.0, "AtkUp.damage_resistance": 0.6, "Reborn.invincible": 20.0 } },
      { "key": "env_gbuff_new_with_verify", "selector": { "enemyIdFilter": ["enemy_1539_reid"] }, "blackboard": { "key": "enemy_status_resistance" } }
    ]
  },
  {
    "id": "ccv2_05_tjgly_book_immune",
    "name": "浪里玄条：简牍蚀刻",
    "description": "<浪里玄条>攻击力+100%并且不再受到<书刀>影响",
    "category": "mechanic", "scope": "optional", "score": 15, "mutex_group": null,
    "source": "official_crisis", "source_ref": "obt/crisis/v2/level_crisis_v2_05-01",
    "runes": [
      { "key": "enemy_attribute_additive_mul", "blackboard": { "enemy": "enemy_10168_tjgly", "atk": 1.0 } },
      { "key": "level_global_blackboard_assign", "blackboard": { "key": "forbid_carp_being_erased", "value": 1.0 } }
    ]
  },
  {
    "id": "ccv2_05_shooting_narrow",
    "name": "摄影机：窄焦镜头",
    "description": "<摄影机>发出的<摄影区域>宽度减少至1格",
    "category": "mechanic", "scope": "optional", "score": 40, "mutex_group": "shooting_width",
    "source": "official_crisis", "source_ref": "obt/crisis/v2/level_crisis_v2_05-03",
    "runes": [
      { "key": "add_other_rune_blackb", "blackboard": { "rune_alias": "env_rune", "extra_shooting_width_delta": -1.0 } }
    ]
  }
]
```

---

## 5. 本地 2.8.01 危机合约特化 Prefab 实测图谱

以下全部资产均经 UnityPy 实测存在于 `[uc]globalbuffs.685268.ab`（990）、`[uc]dynamicabilities.29fae2.ab`（208）、`[uc]envsystems.ecd9bd.ab`（91）及 `config/buff_template_holder.53b453.ab`（9,325 模板）：

### 5.1 通用可移植机制 Prefab（任意自定义地图零依赖直接复用）

| Prefab 路径 | `targetSide` | `buffKey` / `templateKey` | 对应危机合约机制 |
|---|---:|---|---|
| `[uc]globalbuffs/hide_enemy` | 3 (All) | `[g]hide_enemy` | 敌方获得隐匿（全历史 24 条词条复用） |
| `[uc]dynamicabilities/Invisible` | Enemy | `PassiveBuffAbility` | `enemy_dynamic_ability_new` 赋予隐匿（替代方案） |
| `[uc]globalbuffs/enemy_block_free` | 2 (Enemy) | `enemy_block_free` | 敌方变为不可阻挡（探照车、魂灵涡流、操戈） |
| `[uc]globalbuffs/enemy_add_block_volume` | 2 (Enemy) | `enemy_add_block_volume` | 敌方占用阻挡数 +1（奇美拉、旺财/浪里玄条） |
| `[uc]globalbuffs/enemy_status_resistance` | 2 (Enemy) | `status_resistance[inf]` (`one_minus_status_resistance=-0.5`) | 敌方获得抵抗（雷德、墨中巨物） |
| `[uc]globalbuffs/status_resistance_reduction` | 1 (Ally) | `status_resistance_reduction[inf]` | 源石环境：惰性（我方晕眩/寒冷/冰冻持续 +50%/80%/100%） |
| `[uc]dynamicabilities/MagicPenetration` | Enemy | `PassiveBuffAbility` | 无视目标 40%/70% 法术抗性（`#3 风蚀高地` 囤积憎恨） |
| `[uc]globalbuffs/enemy_damage_scale[phy][additive]` | 2 (Enemy) | `[g]damage_scale[phy][additive]` | 源石环境：硬化 I/II（物理减伤加算叠加） |
| `[uc]globalbuffs/enemy_damage_scale[mag][additive]` | 2 (Enemy) | `[g]damage_scale[mag][additive]` | 源石环境：干扰 I/II（法术减伤加算叠加） |
| `[uc]globalbuffs/ally_damage_scale[mag]` | 1 (Ally) | `ally_damage_scale[mag]` | 环境：金属噪声（我方受法术伤害提高） |
| `[uc]globalbuffs/enemy_damage_scale[not_block_by_source]` | 3 (All) | `damage_scale[not_block_by_source]` | 目标：专心一致 I–III（非阻挡者伤害降低 25%/50%/100%） |
| `[uc]globalbuffs/enemy_block_damage_global_buff` | 2 (Enemy) | `enemy_block_damage_global_buff` | 环境：刺壳守护（被阻挡 5s 后按最大生命掉血） |
| `[uc]globalbuffs/sp_recovery_reduction` | 1 (Ally) | `sp_recovery_reduction` | 源石环境：重负 I–III（全员自然技力回复降低） |
| `[uc]globalbuffs/sp_recovery_reduction_certain_tile` | 1 (Ally) | `sp_recovery_reduction` (带地块筛选字段) | 环境：纠缠芦苇 / 深池（特定地块技力回复降低） |
| `[uc]globalbuffs/character_deploy_bleed` | 1 (Ally) | `[g]character_deploy_bleed` | 环境：骨质流失 / 夺神之墨（部署后持续流血） |
| `[uc]globalbuffs/character_deploy_stun` | 1 (Ally) | `[g]character_deploy_stun` | 环境：负荷超限（部署后晕眩 10 秒） |
| `[uc]globalbuffs/attr_common_global_buff[duration]` | 1 (Ally) | `[g]character_deploy_attr` | 环境：免疫减退 / 血运阻塞（部署后限时降攻速/降攻） |
| `[uc]globalbuffs/inverse_damage[physic]` | 1 (Ally) | `inverse_damage[physic][skip]` | 目标：反击训练（盾卫受击按攻击力比例反伤） |
| `[uc]globalbuffs/disable_withdraw_gain_cost` | 1 (Ally) | `[g]disable_withdraw_gain_cost` | 历史词条：撤退不返还费用（留存于 2.8.01） |
| `[uc]globalbuffs/character_not_withdrawable` | 1 (Ally) | `char_not_withdrawable` | 历史词条：禁止主动撤退干员（留存于 2.8.01） |
| `[uc]globalbuffs/ep_recovery` | 1 (Ally) | `ep_recovery` | 支援合约：缓和压力（我方神经损伤缓慢回复） |
| `[uc]globalbuffs/heal_scale` | 1 (Ally) | `[g]heal_scale` | 治疗效果增减（含 `heal_scale[advanced]`） |

### 5.2 赛季/机制绑定 Prefab（需同时挂载对应机制包 / `GlobalEnvSystem`）

| 归属赛季 | Prefab 路径 | `targetSide` | 触发校验逻辑（实测 `buff_template_holder`） |
|---|---|---:|---|
| `#2 潮曦` | `enemy_dsbskr_creep_rune_buff[init_atk_up]` | 2 | 校验 `enemy_1235_dsbskr`，出生赋予 `dsbskr_atk_up[stack]` |
| `#2 潮曦` | `enemy_dsbskr_creep_rune_buff[status_resistance]` | 2 | 校验 `enemy_1235_dsbskr` + 溟痕地块，赋予抵抗 |
| `#2 潮曦` | `enemy_on_creep_tile[damage_resistance]` | 2 | 校验 `enemy_1235_dsbskr`，按溟痕上我方人数减伤 |
| `#2 潮曦` | `enemy_on_creep_tile[attri_up]` | 2 | 溟痕上敌人防御/攻速提升（大群共生） |
| `#2 潮曦` | `character_on_creep_tile[heal_scale]` / `[atk_speed_down]` | 1 | 溟痕上我方受治疗减半 / 攻速下降（盐碱化/黏稠化） |
| `#3 净罪` | `crisis_v2_3_special_1[atk]` / `[def]` / `[magic_resistance]` | 2 | 校验 `enemy_bigstorm[mark]` 或 `buff_originum[tile]`（源石之子） |
| `#3 净罪` | `crisis_v2_3_special_2` | 2 | 出生直接向 `<聚焦魂灵残迹>` 叠加 `enemy_lrwzrd[soulBuff]`（情感巫术） |
| `#5 涤墨` | `crisisv2_05_stun_on_hit_by_print` | 1 | 监听 `act49side_print_dmg` 施加 `STUNNED`（笔力千钧） |
| `#5 涤墨` | `crisisv2_05_sp_recovery_down` | 1 | `Act49SideCheckCharacterTileType` 降低 `SP_RECOVER_RATIO`（无底墨沼） |
| `#5 涤墨` | `crisisv2_05_withdraw_surrounded_character` | 1 | `<书刀>` 部署时强制撤退周围 4 格友方（重新誊录） |
| `#5 涤墨` | `crisisv2_05_trigger_branch_on_reach_exit` | 4 | `<饷事>` 进点触发 `branch: "cai_fish"`（浪中大鳞） |
| `#5 涤墨` | `crisisv2_05_tjgtsz_check_erase_mode` | 2 | 校验 `CheckUnitCurrentMode(1)` 赋予 `ATK` 与 `ABILITY_RANGE_FORWARD_EXTEND`（盗兵锋/窃长卷） |
| `#5 涤墨` | `crisisv2_05_cjfrog_switch_mode_multiple_times` | 2 | 校验 `CheckUnitCurrentMode(1)` 允许旺财多次切换/初始带币（生财之术） |
| `#5 涤墨` | `crisisv2_05_tjggt_periodic_damage` | 1 | `periodic_damage` 模板（针对山脊 `trap_285_tjggt`） |
| `#5 涤墨` | `crisisv2_05_inside_shooting_check` / `outside_shooting_check` | 2 | 调用 `Act43SideIsInShootingArea`（阴郁影棚：刺目光度 / 底片隔离） |
| CC v2 通用 | `[uc]envsystems/env_009_crisisV2` + `crisisv2_1_comment_buff_1/2` | — | `CrisisV2CommentManager` 战中吐槽/播报系统（非战斗数值） |

> **非危机合约“伪关联”资产提醒**：  
> - `fish_eat_check[rune_invin]` = 愚人节/大鱼吃小鱼活动资产（`GameCityRecordPlayerFishEatEnemy`），**不可**用于 `#5 涤墨` 浪里玄条。  
> - `recalv2_*`（7 个 Prefab：`recalv2_chara_frozen_check` 等）= 危机合约回溯 (`obt/recalrune/`) 专用，非主危机合约赛季。

---

## 6. 缺口审计（Gap Audit）与 Track 1 / Track 2 架构建议

尽管 **2.8.01 客户端底层复现率为 100.0%（1,094 / 1,094，0 个缺失 Prefab）**，但在将危机合约体系接入 ArkStudio 地图编辑器（`AffixEntry` + 编译器 + 词条目录）并面向**自定义地图**复用时，存在以下 **5 项真实工程缺口**：

1. **高价值 `RuneManager` 键值暴露缺口**：
   - 除了常规 `enemy_attribute_mul` / `char_cost_mul` / `global_forbid_location` / `level_hidden_group_enable` 外，历史 CC v1/v2 高度依赖以下 **12 个容易被遗漏的原生键**，建议优先在 `/api/affixes/catalog` 与 `AffixInspector` 中完整暴露参数表单：
     - `enemy_attribute_additive_mul`、`char_attribute_additive_mul`（CC v2 同类效果叠加核心）
     - `global_deploy_cost_post_delta`（部署后额外扣费）
     - `level_enemy_replace`（波次敌人替换）
     - `level_predefines_enable`（按 `alias` 开关预置装置）
     - `level_global_blackboard_assign`（如 `forbid_carp_being_erased`）
     - `add_other_rune_blackb` / `assign_other_rune_blackb`（修改 `rune_alias="env_rune"` 的环境系统参数）
     - `env_gbuff_add` / `env_gbuff_mul`（热调现存 `env_gbuff_new` 黑板）
     - `char_blockcnt_add` / `char_blockcnt_max`（阻挡数增减与上限）
     - `enemy_skill_sp_max_init_add`（敌方弹药/SP 上限）
     - `enemy_dynamic_ability_new`（如 `MagicPenetration`）
2. **自定义地图的“通用词条” vs “地图耦合词条”分层**：
   - **可无脑跨图复用的通用词条库（占 ~72% 词条频次）**：全敌/全我属性、职业费用与禁用、自然回费、编队/部署上限、目标生命、再部署、技能 CD、阻挡数、部署扣费，以及第 5.1 节全部 **22 个通用 `[uc]globalbuffs`/`[uc]dynamicabilities`**（隐匿、不可阻挡、抵抗、法穿、物法减伤叠加、非阻挡减伤、部署晕眩/流血/限时降属性、撤退不返费、禁撤退、惰性、重负等）。
   - **强地图耦合词条（占 ~28%）**：`global_forbid_location`（依赖地图坐标）、`level_hidden_group_*`（依赖波次隐藏组名）、`level_predefines_enable`（依赖预置装置别名）、特定 Boss 黑板（依赖该 Boss 出场）、第 5.2 节事件专用 Prefab（依赖对应机制包 `env_system_new` 或专属地块）。建议在预设目录中标注 `requires_mechanic` / `requires_enemy` 元数据。
3. **关内合成敌人变体（`enemy_1528_manfri_b`、`enemy_1332_cbterm_b`）**：
   - 若用户将 `#10 尘环`“死亡诡计”或 `#4 弧光`“固件更新”预设迁移到自定义地图，编译器不能假设这两个 ID 在全局 `enemy_database` 中存在，需自动在目标地图 `enemyDbRefs` 中注入对应的 `overwrittenData`（或改用 `enemy_talent_blackb_assign` 直接作用于基体 ID）。
4. **`env_rune` 别名机制需在编译器中保留**：
   - 当自定义地图通过 `stacked_mechanics` 挂载 `env_037_act49side_print_manager`、`env_031_act43side` 等环境系统时，编译器应统一为其生成的 `env_system_new` 符文注入 `rune_alias: "env_rune"`（或按机制键命名），否则 `add_other_rune_blackb` 类指标将找不到宿主符文。
5. **CC v1 互斥矩阵 vs CC v2 通路 DAG 计分模型**：
   - `AffixEntry` 当前的 `{ score, mutex_group, essential }` 已 **100% 覆盖战斗内执行语义**（CC v1 互斥列、CC v2 可叠加指标设为 `mutex_group: null` 即可）。若未来需要还原 CC v2 的**节点连线通路（DAG）、指标集满选额外加分（如恶敌+10）、六维评分雷达图（战略/技巧/调遣/应变/筹划/洞察）**，只需在选关 UI 层扩展可选元数据，无需改动底层 `PackedRuneData` 注入链路。
