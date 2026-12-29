# Arknights Custom Map Theme Adapter 分类整理与用户自定义地图架构设计

> **核心架构红线（Non-Negotiable Principles）**：
> 1. **Custom Map 优先（Custom-Map-First）**：这是一套面向自定义地图创作者的实时 PBR 地图引擎；121 套官方原版关卡还原仅作为引擎表达能力与零回归验证基线（最新全量实机结果：`121/121` 主题全部运行于 `ArkCustom/SceneRealtimeLights` + Tier 1&2 实时阴影与高度场 AO，均值 MAE `21.54 -> 17.25` [`Δ = -4.29`]，`103/121` 胜出 [`85.1%`]，`0` C++ 运行时错误）。
> 2. **121 套主题逐一独立提供，严禁合并/折叠（121 Standalone Theme Packs）**：全部 121 套官方主题每一套都作为独立、完整的 `Theme Pack` 提供，各自携带专属 3D 笔刷、贴图、装饰件与独立实机验证的光照/阴影配置；即使同属一个 `actside`、视觉相近或复用底层资源名（如 `act47side` 与 `memory_jcinta_1`），也**绝不合并**。`MOOD_PRESETS` 与 `SHADOW_PROFILES` **仅作为可选的纯光照（L4）辅助起点**，用于创作者新建原创打光，绝不替代或折叠 121 套独立主题包。
> 3. **严格官方命名，零自造名称（Strict Official Naming）**：所有 121 套 Theme Pack 严格按官方客户端场景路径（`scene_rel` / `hist_rel`）与官方游戏数据表命名——1 对 1 系列（54 个）直接采用官方 `actside`/章节 ID（如 `act16side`、`act14side`、`act20side`）；1 对多系列（27 个，共 67 套）严格采用官方代表关卡 ID 消歧（如 `act44side_07` / `act44side_08`、`act18d0_07` / `act18d0_08`），**禁止任何自造中英文别名**。

---

## 0. 现状盘点：两代 Theme Adapter 体系与代码边界

当前仓库 `ark-battle/tools/theme_adapters/` 中并存两代离线适配机制，底层统一消费纯 C++20 渲染引擎（`ark-battle/native/custom_map/`，声明式配置见 `map_config.h`）：

| 代际 | 核心代码模块 | 覆盖规模 | 机制与定位 | 优点 / 局限 |
|---|---|---:|---|---|
| **第一代：结构化程序化主题适配器** | `base.py`, `catalog.py`, `laterano.py`, `water_biome.py`, `cropland_reedfield.py`, `auto_adapter.py` | 4 家族手写模板 | 面向任意新网格，输出坐标无关的 `surfaces`、`tile_key_styles`、`edge_trims`、`under_supports`、`backdrop_ring` | **真正解耦宿主关卡**；但仅覆盖少数主题，缺乏真实百变笔刷与实时多灯 PBR |
| **第二代：通用场景导入 + 声明式光照适配器** | `scene_importer.py`, `light_extractor.py`, `native_scene_loader.py`, `theme_lighting_presets.py`, `presets/{seed_core,shard_1..3}.py` | **121 / 121 主题** (`107` 标准 + `13` 历史原生 + `1` 历史直载) | 从 `.ab` 抽取真实 3D 砖块笔刷（`palette_index.json`）、PBR 贴图、原始灯光，再通过声明式独立 `ADAPTERS`（辅以可选 `MOOD_PRESETS`）生成 canonical v2 `lighting` + Tier 1&2 `shadows` | **100% 视觉覆盖、零启发式、模块化免冲突**；但当前 `scene_packs/*/map_config.json` 仍按具体关卡坐标导出（依赖 `cell_overrides` / `props` / `preserve_backdrop`） |

**架构演进目标**：将第二代已验证的 **121 套独立主题**（资产、PBR 笔刷与独立声明式光照/阴影配置）逐一封装为第一代那种**坐标无关、宿主解耦的 121 套独立便携主题资产包（`theme_pack_v2`）**，按严格官方命名通过 `CustomMapBuilder` 提供给自定义地图创作者。

---

## 1. 121 套 Theme Adapters 实证统计与规律总结

### 1.1 统计分析视角：九大场景特征分布（仅用于工程参数分析，非合并方案）

> **说明**：下表仅用于统计 121 套独立主题在光照、阴影、水体与渲染管线特征上的工程规律，**不构成任何主题合并或分类折叠**；实际交付中全部 121 套均保持独立 Theme Pack（完整清单见第 2 节）。

基于 `ark-battle/state/v2_theme_dossier.json`、`presets/{seed_core,shard_1,shard_2,shard_3}.py` 与 `custom_map_v2/results.json` 全量统计：

| # | 工程特征分组（仅统计维度） | 主题数 | 代表主题（官方 Canonical ID） | `exposure` 中位 | `area_scale` 中位 | `point_scale` 中位 | `sun.shadow` 中位 | `cfb=False` 占比 | 局部灯中位 | MAE（旧版 → v2+阴影） | 胜率 |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|---:|
| 1 | **日光建筑 / 城邦 / 林野** | 11 | `act29side`, `act28side`, `act37side_08`, `act41side`, `main_10`, `main_11-08`, `act37side_07`, `act13d5`, `rogue3_2-3`, `rogue4_b-6`, `memory_chimes_1` | 1.14 | 0.30 | 0.80 | 0.54 | 1/11 | 8.0 | `21.90 -> 16.30` | 11/11 |
| 2 | **封闭室内 / 实验室 / 工厂 / 监狱** | 11 | `act25side`, `act19side`, `main_15-15`, `act15d0`, `main_14-12`, `act42side_09`, `act43side`, `main_17-17`, `main_17-05`, `main_16`, `main_15-09` | 1.16 | 0.36 | 0.95 | 0.38 | **5/11** | 14.0 | `23.62 -> 19.44` | 9/11 |
| 3 | **水体 / 海滩 / 运河 / 水镜** | 21 | `act12side`, `act35side`, `act20side`, `act27side`, `act34side_07`, `act3d0_07`, `act22side`, `act21side`, `act15side_05`, `act18side`, `act12d0`, `campaign`, `rogue5_4-3` | 1.02 | 0.50 | 0.90 | 0.48 | 3/21 | 5.0 | `23.43 -> 18.26` | 19/21 |
| 4 | **冰雪 / 极地 / 冰晶** | 10 | `act14side`, `act18d0_08`, `act30side`, `act46side`, `main_08-11`, `act55side_08`, `main_06`, `rogue3_4-7`, `rogue3_b-4-b`, `rogue6_b-7` | 0.97 | 0.75 | 1.00 | 0.51 | 2/10 | 2.5 | `25.67 -> 20.74` | 8/10 |
| 5 | **沙漠 / 流沙 / 焦土废墟 / 火山** | 13 | `act33side_08`, `act39side`, `act18d0_07`, `act23side`, `act9d0`, `act44side_08`, `main_08-17`, `act3d0_08`, `main_14-08`, `main_01`, `rogue1_b-8`, `rogue4_t-1`, `rogue4_b-3-c` | 0.96 | 0.34 | 0.85 | 0.44 | 1/13 | 14.0 | `20.35 -> 14.82` | 13/13 |
| 6 | **高密度夜战 / 霓虹 / 灯笼庭院** | 22 | `act15side_04` (119L), `act55side_09` (111L), `act44side_07` (48L), `act38side` (45L), `act18d3_09` (36L), `act5d0_10`, `act56side`, `act26side`, `act1museum`, `act17side_06`, `rogue1_ev-5` | 1.17 | 0.51 | 1.10 | 0.34 | **7/22** | **19.0** | `18.00 -> 14.19` | 16/22 |
| 7 | **特殊环境光 / 雾效 / 视野机制** | 6 | `act13side` (night), `act40side` (night), `act45side` (night), `sandbox_1` (fog), `act1autochess` (fog), `act31side` (pollute) | 1.07 | 0.45 | 0.88 | 0.39 | 0/6 | 15.0 | `22.83 -> 17.95` | 6/6 |
| 8 | **天桥 / 浮空 / 透明玻璃天窗** | 8 | `act16side`, `act47side`, `memory_jcinta_1`, `act33side_10`, `lt19`, `main_12`, `hard_14`, `crisis_v2` | 1.07 | 0.45 | 0.93 | 0.51 | **3/8** | 9.5 | `19.26 -> 18.14` | 5/8 |
| 9 | **特殊 / 历史热更 / 水墨 / 肉鸽奇观** | 19 | `act16d5` (Toon无太阳), `rogue6_b-6`, `rogue6_b-5-b`, `rogue6_c-2`, `rogue5_b-10`, `act36side` (standalone), `act53side_ex08`, `act49side`, `act50side_08`, `act54side_03`, `act3break` | 1.02 | 0.38 | 0.80 | 0.42 | 6/19 | 7.0 | `21.31 -> 18.22` | 16/19 |
| **合计** | **全 121 独立主题** | **121** | `seed_core` (18) + `shard_1` (35) + `shard_2` (34) + `shard_3` (34) | **1.08** | **0.42** | **0.90** | **0.44** | **28/121** | **8.0** | **`21.54 -> 17.25`** | **103/121** |

> **跨特征统计（121 主题全集）**：
> - 含水体/折射：`36/121`（其中引擎自动 `water_effect_rebound=16`、显式 `water_layers=3` [`act12side`, `act3d0_07`, `sandbox_1`]、`water_cells>0` 为 `4`）
> - 含透明材质（`blend_mode=transparent`，玻璃/冰面/光环）：`32/121`（726 实例）；含镂空植被/栅栏（`blend_mode=cutout`）：`115/121`（4,399 实例）
> - 完整 PBR 贴图使用率：`normal_path` **`118/121`**、`metallic_path` **`115/121`**、`emission_path` **`110/121`**、`tint` **`58/121`**
> - 局部灯密度分层：`0` 灯 `13` 个、`1–10` 灯 `51` 个、`11–30` 灯 `45` 个、`>30` 灯 `12` 个（最高 `act15side_04=119`、`act55side_09=111`、`act44side_07=48`、`act38side=45`、`act44side_08=41`、`act34side_07=38`）
> - 历史热更场景：`14` 个（`13` 个 `native_hist` + `1` 个 Android `standalone` `act36side`）；肉鸽主题：`23` 个（`ro1`–`ro6`）

### 1.2 全 121 适配器参数分布与五大实证规律

| 参数 | Min | P25 | Median | P75 | Max | 核心集中区间覆盖率 |
|---|---:|---:|---:|---:|---:|---|
| `exposure` | 0.54 | 0.94 | **1.08** | 1.24 | 2.80 | `[0.80, 1.35]` 覆盖 **79.3% (96/121)** |
| `area_scale` | 0.06 | 0.28 | **0.42** | 0.60 | 1.75 | `[0.20, 0.75]` 覆盖 **80.2% (97/121)** |
| `point_scale` | 0.30 | 0.80 | **0.90** | 1.00 | 2.10 | `[0.70, 1.20]` 覆盖 **>75%** |
| `dir_scale` | 0.85 | 0.92 | **0.95** | 1.00 | 1.15 | `[0.85, 1.08]` 覆盖 **94.2% (114/121)** |
| `spec_scale` | 0.18 | 0.26 | **0.28** | 0.32 | 0.38 | `[0.22, 0.36]` 覆盖 **97.5% (118/121)** |
| `tonemap_knee` | 1.05 | 1.21 | **1.26** | 1.32 | 1.48 | `[1.10, 1.40]` 覆盖 **87.6% (106/121)** |
| `sun.shadow_strength` | 0.24 | 0.36 | **0.44** | 0.54 | 0.72 | 强日光 `0.50–0.72` / 夜景室内 `0.28–0.44` |
| `shadows.shadow_ambient` | 0.22 | 0.32 | **0.36** | 0.46 | 0.64 | 室内/冰面 `0.22–0.36` / 室外 `0.36–0.46` |
| `shadows.contact_ao` | 0.22 | 0.32 | **0.36** | 0.40 | 0.42 | 极稳定，几乎均在 `0.28–0.40` |
| `shadows.macro_ao` | 0.12 | 0.18 | **0.22** | 0.26 | 0.28 | 极稳定，几乎均在 `0.16–0.26` |

**121 主题实战暴露出的 5 条核心规律（固化进引擎默认值与 Lint 校验）**：
1. **`sun_policy` 高度收敛**：`114/121 (94.2%)` 使用 `override_keep_angle`（保留真实场景阴影方向，重写线性空间合理的太阳色温与强度，规避 Unity Gamma `pow(2.2)` 偏橙）；仅 `5` 个暗夜主题用 `use_raw`，仅 `2` 个特殊边缘案例用 `override`：`act16d5`（`StandardToon` 无主太阳 `raw_sun=None`）和 `act44side_08`（原始太阳仰角仅 `3.4°`, `fwd_z=0.060` 导致 4 级联阴影视锥掠射压暗全图）。
2. **`cast_from_backdrop=False` 是封闭室内/窄街/天窗的必备开关**：`28/121 (23.1%)` 主题需要关闭背景建筑投射阴影（如 `main_15-15`、`act42side_09`、`act15d0`、`act47side`、`act44side_08`），否则高耸围墙/屋顶会把整个战场罩在纯黑阴影里。
3. **超大范围 / 高重叠 Area 灯必须显式缩放并做 Schema 限幅**：多面光重叠（如 `act15side_04` 94 盏灯笼、`act15d0`/`main_17-17` 大面积顶灯、`act50side_08` 极暗基底叠加 `intensity=25` 面光）若不控制 `area_scale`（通常 `0.06–0.45`）会立刻过曝或冲平层次；`rogue4_t-1` (`786u`)、`rogue4_b-8` (`564u`)、`act3break` (`835u`) 的 Unity 原始灯距超过 C++ 上限 `500u`，已由 `theme_lighting_presets.py` 统一投影限幅。
4. **特殊原版 Shader 不可盲目覆盖**：121 主题横跨 11 种主 Shader（`StandardDirectional` 34、`StandardRealtimeShadow` 28、`StandardBloom` 20、`Standard` 24、`StandardDirectionalDissolve` 6、`StandardBloomAndWaving` 3、`StandardHighlight` 2、`Standard-Blend` 2、`StandardToon` 1、`Standard-Ice` 1），任何自带特殊 Alpha/溶解/水体反射/冰面折射/顶色混合的材质都必须有明确的材质类别声明，不能被统一当作不透明漫反射砖块接管。
5. **高自由度 ≠ 高复杂度**：创作者若在某个独立 Theme Pack 基础上仅想微调画面明暗，绝大多数变化集中在 `exposure`、`ambient.sky` 色相、`area_scale` 和 `cast_from_backdrop` 4 个旋钮上，其余参数（`dir_scale`、`spec_scale`、`tonemap_knee`、`contact_ao`、`macro_ao`）高度收敛。

### 1.3 可选纯光照辅助工具：8 氛围预设 × 4 阴影档位（仅供原创打光，绝不替代 121 套独立主题包）

> **边界声明（Strict Separation）**：
> - 以下 **8 个 `MOOD_PRESETS`** 与 **4 个 `SHADOW_PROFILES`** **仅作用于纯光照与阴影层（L4）**，是专门提供给**从零原创打光**或**对某套主题跨时段换天（如把 `act16side` 改成黄昏/雪夜）**的**可选快捷辅助工具**；
> - 它们**绝不用于合并、折叠或替代 121 套官方主题包**——每一套官方主题依然独立提供自己专属的 `Theme Pack`（包含该主题独有的 3D 笔刷、贴图、装饰件与逐图实机调优的独立 `lighting_preset.json`）。

| 纯光照辅助维度 | 预设名 | 适用原创打光场景（与 121 套主题的参考光照分布） | 开箱即用纯光照默认值（仅 L4） |
|---|---|---|---|
| **可选 Mood (8)** | `daylight_crisp` | 晴朗日光 / 明亮户外（参考 35 套主题基线） | `exp=1.05`, 冷白晴空 Trilight, 暖白主阳, `area=0.45` |
| | `twilight_blue` | 蓝调黄昏 / 雨夜 / 室内冷光（参考 22 套主题基线） | `exp=1.08`, 靛蓝暮色 Trilight, 柔冷主阳, `area=0.55` |
| | `crimson_ruin` | 焦土 / 废墟 / 火山 / 荒漠（参考 15 套主题基线） | `exp=1.12`, 暗赭暖灰 Trilight, 强斜射暖阳, `area=0.35` |
| | `sci_fi_lab` | 实验室 / 工厂 / 舰船 / 密室（参考 13 套主题基线） | `exp=1.10`, 中性冷白顶光 Trilight, 柔和主阳, `area=0.40` |
| | `golden_sunset` | 晚霞 / 秋林 / 暖光黄昏（参考 11 套主题基线） | `exp=0.98`, 暖琥珀暮光 Trilight, 金橘低阳, `area=0.38` |
| | `arctic_snow` | 雪原 / 冰湖 / 高反照率冰面（参考 9 套主题基线） | `exp=0.98`, 冰青冷白 Trilight, 高膝盖 `knee=1.32` 防雪过曝 |
| | `neon_night` | 霓虹夜市 / 强点光源夜景（参考 9 套主题基线） | `exp=1.12`, 深蓝夜空 Trilight, 高 `area=0.80`/`point=1.20` |
| | `lantern_courtyard` | 密集灯笼 / 古院夜景（参考 7 套主题基线） | `exp=1.08`, 暖石夜幕 Trilight, 低 `area=0.25` 防多灯重叠 |
| **可选 Shadow Profile (4)** | `outdoor_crisp` | 露天开阔场地（参考 ~63 套主题） | `cast_from_backdrop=True`, `shadow_strength=0.58`, `shadow_ambient=0.40`, `contact_ao=0.38`, `macro_ao=0.24`, `local_occlusion=0.55` |
| | `enclosed_interior` | 室内 / 密室 / 窄街 / 天窗（参考 28 套主题） | `cast_from_backdrop=False`, `shadow_strength=0.36`, `shadow_ambient=0.26`, `contact_ao=0.28`, `macro_ao=0.16`, `local_occlusion=0.38` |
| | `night_lantern` | 多灯夜战 / 夜市 / 溶洞（参考 ~20 套主题） | `cast_from_backdrop=True`, `shadow_strength=0.34`, `shadow_ambient=0.34`, `contact_ao=0.30`, `macro_ao=0.18`, `local_occlusion=0.34` |
| | `arctic_glacial` | 雪原 / 冰面 / 高反照率地表（参考 ~9 套主题） | `cast_from_backdrop=True`, `shadow_strength=0.48`, `shadow_ambient=0.34`, `shadow_tint=[0.70,0.82,1.00]`, `contact_ao=0.34`, `macro_ao=0.22` |

### 1.4 关键结构缺口：121 套 `scene_packs` 现状 vs C++20 引擎已有能力

审计全部 121 个 `ark-battle/state/scene_packs/*/map_config.json`（总占用 **782.2 MB**，单包中位 **6.1 MB**，中位 **21 个笔刷 / 54 个 `cell_overrides` / 152 个 `props` / 8 张贴图**）发现一个核心不对称：

| C++20 引擎原生能力 (`map_config.h`) | 当前 121 套 `scene_packs` 实际使用数 | 结论 |
|---|---:|---|
| `cell_overrides` + `props` + `void_policy="all_forbidden"` | **121 / 121** | 当前导出物本质是“固定坐标快照”，绑定原关卡网格 |
| `preserve_backdrop` / `enable_water_system` / `preserve_animated_props` | **120 / 121** | 强依赖原宿主 `.unity` 场景的外围背景与原生水面对象 |
| `surfaces` (7 槽程序化地形贴图) | **0 / 121** | C++ 已支持但未从 121 包中自动提炼给自由画图用 |
| `tile_key_styles` (按 `tileKey` 自动分配多变体 3D 砖块) | **0 / 121** | C++ 已支持 `mesh_variants` / `surface_variants`，亟待填充 |
| `edge_trims` / `under_supports` / `backdrop_ring` | **0 / 121** | 坐标无关建筑文法已就绪，但 121 包尚未分类提取护栏/桥墩/远景 |
| `water_layers` (多水体 / 平面镜面反射) | **3 / 121** (`act12side`, `act3d0_07`, `sandbox_1`) | 其余 33 个水体主题仍依赖宿主场景保留，跨宿主换皮会丢水 |
| `decals` (战术贴花/裂纹/标记) | **0 / 121** | 引擎就绪，用户自定义地图尚未提供预设贴花库 |

---

## 2. 121 套独立主题严格官方命名规范与全量对照表（零自造命名）

### 2.1 两级官方规范命名规则（Deterministic Official Naming Spec）

所有 121 套独立 Theme Pack 的规范名称（`Canonical Theme ID`）严格从官方客户端 `.ab` 场景路径（`scene_rel` / `hist_rel`）与官方游戏数据表（`stage_table.json`、`activity_table.json`、`zone_table.json`、`roguelike_topic_table.json`、`climb_tower_table.json`、`sandbox_perm_table.json`、`handbook_info_table.json`）机械推导，**严禁发明任何中英文景观名或简称**：

1. **提取官方系列 ID（`series_id`）**：
   - 活动关卡 `scenes/activities/<act_id>/level_<level_id>/...` → `series_id = <act_id>`（如 `act16side`、`act44side`、`act3d0`、`act18d0`、`act1autochess`、`act1museum`、`act3break`）
   - 主线 / 绝境 `scenes/obt/{main,hard}/level_{main,hard}_<ch>-<num>/...` → `series_id = {main,hard}_<ch>`（如 `main_01`、`main_17`、`hard_14`）
   - 集成战略 `scenes/obt/roguelike/<roN>/level_<level_id>/...` → `series_id = <roN>`（`ro1`–`ro6`）
   - 其他常驻模式：`sandbox_1`（生息演算）、`lt19`（保全派驻）、`crisis_v2`（危机合约）、`campaign`（剿灭作战）、`memory`（悖论模拟）
2. **Rule A — 1 对 1 官方系列（54 个系列 → 54 套独立 Theme Pack）**：
   - 当某个 `series_id` 仅对应 **1 套**主题时，`Canonical Theme ID = series_id`（例如 `act16side`、`act14side`、`act20side`、`act27side`、`act19side`、`main_01`、`ro2`）。
3. **Rule B — 1 对多官方系列（27 个系列 → 67 套独立 Theme Pack）**：
   - 当同一个 `series_id` 下包含 **≥2 套**不同主题时，**严禁合并，也严禁自造后缀**，严格取官方场景目录中的代表关卡 ID（`level_<level_id>.ab` 去掉 `level_` 前缀）作为 `Canonical Theme ID` 进行消歧（例如 `act44side` → `act44side_07` [`AT-7` 冷月] / `act44side_08` [`AT-8` 逝川]；`act18d0` → `act18d0_07` [`WD-7` 家园] / `act18d0_08` [`WD-8` 大雪将至]；`act15side` → `act15side_04` [`IW-4` 秉烛] / `act15side_05` [`IW-5` 货与人]；`act34side` → `act34side_06` [`BP-6` 阿戈尔失格] / `act34side_07` [`BP-7` 从历史中来]；`act50side` → `act50side_05` [`TD-5` 只能成功，不能失败] / `act50side_08` [`TD-8` 宿命流转，苍霆激荡]；`main_17` → `main_17-05` / `main_17-09` / `main_17-17`；`ro4` → `rogue4_b-3-c`..`rogue4_t-1`；`memory` → `memory_chimes_1` / `memory_jcinta_1`）。
4. **独立性与兼容约定**：
   - **总数校验**：`54`（1 对 1）+ `67`（1 对多，27 个系列）= **`121` 个唯一 `Canonical Theme ID`**（覆盖 `81` 个官方系列），与 121 套独立 Theme Pack 严格一一对应；
   - **不合并原则**：即便 `act47side`（`UR-8` 栖脚地）与 `memory_jcinta_1`（`mem_jcinta_1` 淑女的实力）共用官方资源标签 `map_nasiti`，仍严格各自独立提供；
   - **前向演进**：若未来任一 1 对 1 系列新增第 2 套不同主题，则按 Rule B 统一采用官方代表关卡 ID 消歧（原 1 对 1 ID 保留只读兼容别名）；
   - **历史索引分离**：现行校验管线中的短 `tag`（如 `ga2`、`at7`、`hist_bamboo`）仅保存在 `pack_manifest.json` 的 `legacy_tag` 字段中作兼容映射，对外规范名称与目录名一律使用下表 `Canonical Theme ID`。

### 2.2 表 A：1 对 1 官方系列（54 个系列 → 54 套独立 Theme Pack）

| # | Canonical Theme ID | 官方代表关卡 ID (`level_<id>`) | 官方关卡代号与名称 | 官方活动 / 章节名 | 现行内部 `tag` | 官方资源标签 (`theme_label`) |
|---:|---|---|---|---|---|---|
| 1 | `act1autochess` | `act1autochess_m06` | `AC1-M6` | 卫戍协议:盟约 | `hist_chesssand` | `map_autochesssand` |
| 2 | `act1museum` | `act1museum_m2_03` | `PM-6` 硬壳游行 | 视相博物馆：演化 | `pm6` | `map_cave` |
| 3 | `act3break` | `act3break_08` | `VEC-08` 磷脂层破坏 | 矢量突破#3 拟生态 | `hist_autochess` | `map_autochess` |
| 4 | `act9d0` | `act9d0_08` | `DM-8` 离散 | 生于黑夜 | `dm8` | `map_wild` |
| 5 | `act11d0` | `act11d0_ex08` | `TW-EX-8` 守望远方 | 沃伦姆德的薄暮 | `tw_ex8` | `map_mgcity` |
| 6 | `act12d0` | `act12d0_09` | `RI-9` 走出密林 | 密林悍将归来 | `ri9` | `map_jungle` |
| 7 | `act12side` | `act12side_01` | `DH-1` 意外入选 | 多索雷斯假日 | `dh1` | `map_doss_shore` |
| 8 | `act13d5` | `act13d5_08` | `MN-8` 商业联合 | 玛莉娅·临光 | `mn8` | `map_kxmr` |
| 9 | `act13side` | `act13side_01` | `NL-1` 金盏花 | 长夜临光 | `nl1` | `map_kxml2` |
| 10 | `act14side` | `act14side_01` | `BI-1` 不欢而聚 | 风雪过境 | `bi1` | `map_kjerag` |
| 11 | `act15d0` | `act15d0_08` | `MB-8` 激战之末 | 孤岛风云 | `mb8` | `map_prison` |
| 12 | `act16d5` | `act16d5_10` | `WR-10` 夕 | 画中人 | `wr10` | `map_year` |
| 13 | `act16side` | `act16side_02` | `GA-2` 散步时光 | 吾导先路 | `ga2` | `map_latelan` |
| 14 | `act18side` | `act18side_07` | `LE-7` 升华之夜 | 尘影余音 | `le7` | `map_musicstreet` |
| 15 | `act19side` | `act19side_08` | `DV-8` 连接内心 | 绿野幻梦 | `dv8` | `map_fatory` |
| 16 | `act20side` | `act20side_06` | `IC-6` 战逃反应 | 理想城：长夏狂欢季 | `ic6` | `map_lakegarden` |
| 17 | `act21side` | `act21side_08` | `IS-8` 危如累卵 | 叙拉古人 | `is8` | `map_syacuse` |
| 18 | `act22side` | `act22side_01` | `FC-1` 逃离与追逐 | 照我以火 | `fc1` | `map_reedfield` |
| 19 | `act23side` | `act23side_08` | `WB-8` 旷古之晤 | 登临意 | `wb8` | `map_yumen` |
| 20 | `act25side` | `act25side_08` | `CW-8` 过去与现在的交会 | 孤星 | `cw8` | `map_lab` |
| 21 | `act26side` | `act26side_08` | `HE-8` 愿跟随主 | 空想花庭 | `he8` | `map_church` |
| 22 | `act27side` | `act27side_06` | `SL-6` 林中小木屋 | 火山旅梦 | `sl6` | `map_pool` |
| 23 | `act28side` | `act28side_07` | `CV-7` 白热 | 不义之财 | `cv7` | `map_blacksteel` |
| 24 | `act29side` | `act29side_01` | `ZT-1` 清唱“晴空之歌” | 崔林特尔梅之金 | `zt1` | `map_ltny2` |
| 25 | `act30side` | `act30side_08` | `RS-8` 极限时速 | 银心湖列车 | `rs8` | `map_snowvillage` |
| 26 | `act31side` | `act31side_08` | `HS-8` 种因 | 怀黍离 | `hs8` | `map_cropland` |
| 27 | `act35side` | `act35side_04` | `AS-4` 家传金拖鞋 | 太阳甩在身后 | `as4` | `map_sargon` |
| 28 | `act36side` | `act36side_08` | `DT-8` 罗德岛大食堂 | 泰拉饭 | `hist_mazerelic` | `map_mazerelic` |
| 29 | `act38side` | `act38side_07` | `PV-7` 揭幕时刻 | 揭幕者们 | `pv7` | `map_syracuse_metro` |
| 30 | `act39side` | `act39side_06` | `EP-6` 若退路在燃烧 | 出苍白海 | `ep6` | `map_hamada` |
| 31 | `act40side` | `act40side_09` | `OR-9` 长寿面 | 相见欢 | `or9` | `map_courtyard` |
| 32 | `act41side` | `act41side_08` | `EA-8` 夜尽之时 | 挽歌燃烧殆尽 | `ea8` | `map_relicsettlement` |
| 33 | `act43side` | `act43side_06` | `AD-6` 倒带独白 | 红丝绒 | `ad6` | `map_film` |
| 34 | `act45side` | `act45side_08` | `SS-8` 童话的开场 | 无忧梦呓 | `hist_mujika` | `map_mujika` |
| 35 | `act46side` | `act46side_10` | `OS-10` 耶拉冈德在上 | 雪山降临1101 | `os10` | `map_kjerag2` |
| 36 | `act47side` | `act47side_08` | `UR-8` 栖脚地 | 未许之地 | `ur8` | `map_nasiti` |
| 37 | `act49side` | `act49side_05` | `TA-5` 双飞燕 | 辞岁行 | `hist_suiling` | `map_suilingcave` |
| 38 | `act51side` | `act51side_08` | `PA-8` 一千年后 | 人们，我们 | `hist_construct` | `map_constructionarea` |
| 39 | `act52side` | `act52side_08` | `YW-8` 鳞的记忆 | 昨日海 | `hist_klms` | `map_klms` |
| 40 | `act56side` | `act56side_08` | `DS-8` 奇妙夜 | 星星不愿入睡 | `ds8` | `map_morpheus` |
| 41 | `main_01` | `main_01-12` | `1-12` 代价 | 黑暗时代·下 | `m01_12` | `map_chernobog_b` |
| 42 | `main_06` | `main_06-09` | `6-10` 解开铃铛 | 局部坏死 | `m06_09` | `map_lungmen_ice` |
| 43 | `main_07` | `main_07-08` | `7-10` 暗淡者之火 | 苦难摇篮 | `m07_08` | `map_qcity_core` |
| 44 | `main_09` | `main_09-08` | `9-10` 雷声轰鸣 | 风暴瞭望 | `m09_08` | `map_hillock` |
| 45 | `main_10` | `main_10-09` | `10-10` 旧日之影 | 第十章 破碎日冕 | `m10_09` | `map_vta` |
| 46 | `main_12` | `main_12-09` | `12-10` 广播热线正繁忙 | 第十二章 惊霆无声 | `m12_09` | `map_warzone` |
| 47 | `main_13` | `main_13-08` | `13-10` 幻境迁流 | 第十三章 恶兆湍流 | `m13_08` | `map_spine` |
| 48 | `main_16` | `main_16-11` | `16-12` 深埋地底 | 反常光谱 | `m16_11` | `map_ursusmine` |
| 49 | `hard_14` | `hard_14-04` | `H14-4` 灯塔行动-4 | 慈悲灯塔 | `h14_4` | `map_insideoriginium` |
| 50 | `ro2` | `rogue2_b-7` | `ISW-DF` 人之光辉 | 水月与深蓝之树 | `ro2_b7` | `map_deepsea` |
| 51 | `campaign` | `camp_r_34` | `米诺斯` 灰石剧场 | 剿灭作战 | `camp_r_34` | `map_minosgarden` |
| 52 | `crisis_v2` | `crisis_v2_05-01` | `CC-V2-05` | 危机合约 | `cc_v2_05` | `map_skymirror` |
| 53 | `lt19` | `lt19_06` | `LT-6` 特别顾客 | 艺术馆旧址 | `lt6` | `map_museum` |
| 54 | `sandbox_1` | `sandbox1_105` | `RA-NO` 蔽日密林 | 沙洲遗闻 | `ra1_105` | `map_survivaloasis_city` |

### 2.3 表 B：1 对多官方系列（27 个系列 → 67 套独立 Theme Pack，按官方代表关卡 ID 消歧）

| # | 官方系列 ID | Canonical Theme ID（官方代表关卡 ID） | 官方关卡代号与名称 | 官方活动 / 章节名 | 现行内部 `tag` | 官方资源标签 (`theme_label`) |
|---:|---|---|---|---|---|---|
| 1 | `act3d0` | `act3d0_07` | `OF-7` 一锤定音 | 火蓝之心 | `of7` | `map_seashore` |
| 2 | `act3d0` | `act3d0_08` | `OF-8` 汐斯塔狂想曲 | 火蓝之心 | `of8` | `map_volcano` |
| 3 | `act5d0` | `act5d0_10` | `CB-10` 1:11A.M. | 喧闹法则 | `cb10` | `map_lm_center` |
| 4 | `act5d0` | `act5d0_ex08` | `CB-EX8` 日常 | 喧闹法则 | `cb_ex8` | `map_chernobog_a` |
| 5 | `act15side` | `act15side_04` | `IW-4` 秉烛 | 将进酒 | `iw4` | `map_shangshu` |
| 6 | `act15side` | `act15side_05` | `IW-5` 货与人 | 将进酒 | `iw5` | `map_shangshumountain` |
| 7 | `act17side` | `act17side_05` | `SN-5` 灯塔控制室 | 愚人号 | `sn5` | `map_lhouse` |
| 8 | `act17side` | `act17side_06` | `SN-6` 中央通道 | 愚人号 | `sn6` | `map_goldboat` |
| 9 | `act18d0` | `act18d0_07` | `WD-7` 家园 | 遗尘漫步 | `wd7` | `map_desert_city` |
| 10 | `act18d0` | `act18d0_08` | `WD-8` 大雪将至 | 遗尘漫步 | `wd8` | `map_chernobog_ice` |
| 11 | `act18d3` | `act18d3_09` | `SV-9` 笃信者 | 覆潮之下 | `sv9` | `map_caven` |
| 12 | `act18d3` | `act18d3_ex04` | `SV-EX-4` 崩溃边缘 | 覆潮之下 | `sv_ex4` | `map_salviento` |
| 13 | `act33side` | `act33side_08` | `BB-8` 终局倒计时 | 巴别塔 | `bb8` | `map_kzde` |
| 14 | `act33side` | `act33side_10` | `BB-10` 再见，再见 | 巴别塔 | `bb10` | `map_theresa` |
| 15 | `act34side` | `act34side_06` | `BP-6` 阿戈尔失格 | 生路 | `bp6` | `map_seanest` |
| 16 | `act34side` | `act34side_07` | `BP-7` 从历史中来 | 生路 | `bp7` | `map_ageaegir` |
| 17 | `act37side` | `act37side_07` | `GO-7` 锈王冠 | 追迹日落以西 | `go7` | `map_ldnmstreetdusk` |
| 18 | `act37side` | `act37side_08` | `GO-8` 战火重铸之剑 | 追迹日落以西 | `go8` | `map_holykinghall` |
| 19 | `act42side` | `act42side_09` | `MT-9` 解经 | 众生行记 | `mt9` | `map_babyroom` |
| 20 | `act42side` | `act42side_10` | `MT-10` 降生 | 众生行记 | `mt10` | `map_unrealshapes` |
| 21 | `act44side` | `act44side_07` | `AT-7` 冷月 | 墟 | `at7` | `map_daodunjue` |
| 22 | `act44side` | `act44side_08` | `AT-8` 逝川 | 墟 | `at8` | `map_showa` |
| 23 | `act50side` | `act50side_05` | `TD-5` 只能成功，不能失败 | 泡影苍霆 | `hist_bamboo` | `map_bambooforest` |
| 24 | `act50side` | `act50side_08` | `TD-8` 宿命流转，苍霆激荡 | 泡影苍霆 | `hist_caveruins` | `map_caveruins` |
| 25 | `act53side` | `act53side_08` | `TO-8` 以决心做邮戳 | 直到大地变成一颗酸橙 | `hist_rabbit` | `map_rabbithole` |
| 26 | `act53side` | `act53side_ex08` | `TO-EX-8` 有袋鼷兽奇遇 | 直到大地变成一颗酸橙 | `hist_mirrorsky` | `map_mirrorsky` |
| 27 | `act54side` | `act54side_03` | `SR-3` 月晕 | 月行水上 | `hist_latstreet` | `map_latelanstreet` |
| 28 | `act54side` | `act54side_08` | `SR-8` 月满 | 月行水上 | `hist_latfuneral` | `map_latelanfuneral` |
| 29 | `act55side` | `act55side_08` | `TL-8` 潮湿的火焰 | 时间啊，向前！ | `tl8` | `map_tundra` |
| 30 | `act55side` | `act55side_09` | `TL-9` 自由的黄昏 | 时间啊，向前！ | `tl9` | `map_gardenplaza` |
| 31 | `main_02` | `main_02-03` | `2-3` 无罪推定 | 异卵同生 | `m02_03` | `map_lungmen` |
| 32 | `main_02` | `main_02-06` | `2-6` 握紧扶手 | 异卵同生 | `m02_06` | `map_roof` |
| 33 | `main_08` | `main_08-11` | `R8-10` 沉默的屠夫 | 怒号光明 | `r8_10` | `map_icewild` |
| 34 | `main_08` | `main_08-17` | `JT8-3` 昂首，足践烈焰 | 怒号光明 | `jt8_3` | `map_bridge` |
| 35 | `main_11` | `main_11-08` | `11-9` 以命换命 | 第十一章 淬火尘霾 | `m11_08` | `map_ldnmstreet` |
| 36 | `main_11` | `main_11-11` | `11-13` 无法停止 | 第十一章 淬火尘霾 | `m11_11` | `map_grave` |
| 37 | `main_14` | `main_14-08` | `14-9` 应对饱和打击 | 第十四章 慈悲灯塔 | `m14_08` | `map_battleground` |
| 38 | `main_14` | `main_14-12` | `14-14` 高空拒阻行动 | 第十四章 慈悲灯塔 | `m14_12` | `map_airship` |
| 39 | `main_15` | `main_15-09` | `15-10` 隔离净空 | 离解复合 | `m15_09` | `map_corridor` |
| 40 | `main_15` | `main_15-15` | `15-17` “她” | 离解复合 | `m15_15` | `map_secretroom` |
| 41 | `main_17` | `main_17-05` | `17-6` 风波暗涌 | 相变临界 | `m17_05` | `map_satellite` |
| 42 | `main_17` | `main_17-09` | `17-10` 爱的尺度 | 相变临界 | `m17_09` | `map_reactor` |
| 43 | `main_17` | `main_17-17` | `17-18` 灵魂悄然 | 相变临界 | `m17_17` | `map_protocolnetwork` |
| 44 | `ro1` | `rogue1_1-5` | `ISW-NO` 死斗 | 傀影与猩红孤钻 | `ro1_1_5` | `map_rlgarden` |
| 45 | `ro1` | `rogue1_b-8` | `ISW-DF` 诸事不顺 | 傀影与猩红孤钻 | `ro1_b8` | `map_rlhall` |
| 46 | `ro1` | `rogue1_ev-5` | `ISW-SP` 观察 | 傀影与猩红孤钻 | `ro1_ev5` | `map_rlcemetery` |
| 47 | `ro3` | `rogue3_2-3` | `ISW-NO` 幽影与鬼魅 | 探索者的银凇止境 | `ro3_2_3` | `map_blackforest` |
| 48 | `ro3` | `rogue3_4-7` | `ISW-NO` 禁区 | 探索者的银凇止境 | `ro3_4_7` | `map_icewild2` |
| 49 | `ro3` | `rogue3_b-4-b` | `ISW-DF` 深寒造像 | 探索者的银凇止境 | `ro3_b4b` | `map_rsicegarden` |
| 50 | `ro4` | `rogue4_b-3-c` | `ISW-NO` 王冠之下 | 萨卡兹的无终奇语 | `ro4_b3c` | `map_kzde_past` |
| 51 | `ro4` | `rogue4_b-4-b` | `ISW-DF` 思维矫正 | 萨卡兹的无终奇语 | `ro4_b4b` | `map_kzde_abst` |
| 52 | `ro4` | `rogue4_b-6` | `ISW-DF` 圣城 | 萨卡兹的无终奇语 | `ro4_b6` | `map_katzdaleholy` |
| 53 | `ro4` | `rogue4_b-7` | `ISW-DF` 授法 | 萨卡兹的无终奇语 | `ro4_b7` | `map_temple` |
| 54 | `ro4` | `rogue4_b-8` | `ISW-DF` 不容拒绝 | 萨卡兹的无终奇语 | `ro4_b8` | `map_kzde_death` |
| 55 | `ro4` | `rogue4_t-1` | `ISW-SP` 失败的试胆 | 萨卡兹的无终奇语 | `ro4_t1` | `map_smelter` |
| 56 | `ro5` | `rogue5_2-2` | `ISW-NO` 飞来横祸 | 岁的界园志异 | `ro5_2_2` | `map_templerevition` |
| 57 | `ro5` | `rogue5_4-3` | `ISW-NO` 识文 | 岁的界园志异 | `ro5_4_3` | `map_rlmirrorlake` |
| 58 | `ro5` | `rogue5_b-10` | `ISW-DF` 定乾坤 | 岁的界园志异 | `ro5_b10` | `map_heaven` |
| 59 | `ro5` | `rogue5_t-4` | `ISW-SP` 易易鸭鸭 | 岁的界园志异 | `ro5_t4` | `map_suijin` |
| 60 | `ro6` | `rogue6_3-6` | `ISW-NO` 黑色逆流 | 沉沦者的黑流树海 | `ro6_3_6` | `map_goldnforest` |
| 61 | `ro6` | `rogue6_4-5` | `ISW-NO` 暴力押运 | 沉沦者的黑流树海 | `ro6_4_5` | `map_gostforest` |
| 62 | `ro6` | `rogue6_b-5-b` | `ISW-DF` 失恒常量 | 沉沦者的黑流树海 | `ro6_b5b` | `map_flowersea` |
| 63 | `ro6` | `rogue6_b-6` | `ISW-DF` 畸症 | 沉沦者的黑流树海 | `ro6_b6` | `map_universesea` |
| 64 | `ro6` | `rogue6_b-7` | `ISW-DF` 熄日 | 沉沦者的黑流树海 | `ro6_b7` | `map_mountaintop` |
| 65 | `ro6` | `rogue6_c-2` | `ISW-NO` 咩的朋友 | 沉沦者的黑流树海 | `ro6_c2` | `map_treesea` |
| 66 | `memory` | `memory_chimes_1` | `mem_chimes_1` 山间小径 | 悖论模拟 | `mem_mh` | `map_mh` |
| 67 | `memory` | `memory_jcinta_1` | `mem_jcinta_1` 淑女的实力 | 悖论模拟 | `mem_nasiti` | `map_nasiti` |

---

## 3. 用户自定义地图到底包含什么（6 层资产与数据清单）

一张完整、可玩、可分发的明日方舟自定义地图由 **6 个正交数据层** 构成（对应 `custom_level.json` + `CustomMapConfig` v2）：

| 层级 | 名称 | 核心数据内容 | 对应引擎结构 (`map_config.h` / 运行时) | 当前宿主耦合度 |
|---|---|---|---|---|
| **L0** | **网格与玩法拓扑** | 地图宽高 `W×H`、每格 `tileKey` / `heightType` / `buildableType`、蓝门/红门/路径/刷怪波次、虚空挖孔（`void_policy`, `void_tiles`, `solid_tiles`）、动态移动地块（`dynamic_tiles`） | `custom_level.json` + `CustomMapConfig` 拓扑字段 | **完全解耦**（纯 JSON） |
| **L1** | **基础地形与 3D 砖块笔刷** | 7 类程序化表面（高台顶/禁部署/崖壁/路面/低地/外裙/坑洞）、按 `tileKey` 自动映射的多变体 3D 砖块规则、单格精细刷写（`cell_overrides`）、完整 PBR 材质（Albedo + Normal + MetallicGloss + Emission + Cutout/Opaque） | `surfaces`, `tile_meshes`, `tile_key_styles`, `cell_overrides`, `SurfaceSpec` + `.arkm`/`.png` | **完全解耦**（本地相对路径） |
| **L2** | **特殊地形原语** | 水面与水底河床（折射/波纹/多水位/平面镜 `is_planar_mirror`）、半透明冰湖/玻璃天窗（`blend_mode=transparent`, `skip_outer_skirt=True`）、风动植被（`wave_scale>0`）、流沙/溶解地板（`dissolve_path`, `dissolve`）、水墨 Toon 表面 | `water_layers[]`, `SurfaceSpec` (`shader_name`, `blend_mode`, `render_queue`, `wave_scale`, `dissolve`), `enable_special_surfaces` | **部分耦合**（多数水体/特殊 Shader 仍依赖 `rebind_host_water_effect` 借用宿主材质） |
| **L3** | **外围世界框景与背景** | 沿高台/悬崖/空洞自动生成的护栏/栏杆/转角柱、桥下支撑立柱、环绕战场的远景建筑/山体天际线、天空盒/云海/底色、动态背景装饰（瀑布/飞鸟/灯光雾） | `edge_trims[]`, `under_supports[]`, `backdrop_ring[]`, `fallback_bg_color`, `preserve_backdrop`, `preserve_animated_props` | **强耦合**（120/121 包开启 `preserve_backdrop`，离开原宿主场景会丢失外围世界） |
| **L4** | **实时光照、氛围、局部灯与阴影** | `lighting` v2 块：渲染器 `realtime_pbr`、曝光 `exposure`、Trilight 半球环境光（Sky/Equator/Ground）、方向主阳 + 补光/轮廓光、距离雾 `fog`、Tier 1+2 阴影（4 级联 PCF + 128×128 高度场 Contact/Macro AO + 5 步挡墙 Raymarch）、最多 127 盏实时 Area(LTC)/Point/Spot 局部灯；外加夜战/迷雾/污染环境桥接 | `MapLightingSpec`, `MapShadowsSpec`, `LocalLightSpec[]`, `enable_env_lighting_bridge` | **完全解耦**（`ark_scene_realtime_lights.ab` C++ 自动发现；仅 `env_lighting` 视野/迷雾依赖宿主管线） |
| **L5** | **装饰物、地标与贴花** | 建筑/雕像/路灯/树木/箱子/机械装置（支持 `BaseOnSurface` / `TopBelowSurface` / `RawOrigin` 对齐及 `fit_xy`）、地面战术标记/警示框/涂鸦贴花 | `props[]`, `decals[]` | **完全解耦**（静态 `.arkm`）；动画特效类 prop 仍需宿主 prefab 或独立 `.ab` |

---

## 4. 我们需要向用户提供什么（交付物与工具链分层）

### 4.1 121 套独立便携主题资产包（`Theme Pack v2` 标准）

严格遵循**“121 套主题逐一独立提供、绝不合并、严格官方命名”**原则，把现有 `state/scene_packs/<tag>/` 逐一升级提炼为 **121 套坐标无关、宿主解耦的便携主题包（`theme_pack_v2`）**，目录名严格采用第 2 节定义的 `Canonical Theme ID`（例如 `theme_packs/act16side/`、`theme_packs/act44side_07/`、`theme_packs/act44side_08/`、`theme_packs/main_17-05/`、`theme_packs/rogue4_t-1/`）：

```text
theme_packs/<canonical_theme_id>/   # 共 121 个独立目录（54 个 1:1 官方系列 + 67 个 1:N 官方代表关卡）
├── pack_manifest.json              # 官方元数据（canonical_id, series_id, stage_id, official_code, official_name, legacy_tag, theme_label）
├── defaults.json                   # 坐标无关模板：surfaces + tile_key_styles + edge_trims + under_supports + backdrop_ring + water_preset
├── lighting_preset.json            # 该主题专属、逐图实机验证的声明式 v2 lighting + shadows（不与他人合并）
├── catalogs/
│   ├── brushes.json                # 按用途索引的 3D 砖块笔刷（road / floor / highland / wall / glass / ice / water / foliage）+ 尺寸/推荐 z_offset
│   ├── props.json                  # 装饰件目录 + 包围盒/默认 align
│   └── decals.json                 # 地面贴花与警示标记
├── thumbnails/                     # 主题总览图 + 笔刷/装饰件缩略图（供编辑器与浏览工具使用）
├── tiles/*.arkm                    # 去重后的 3D 砖块网格
├── props/*.arkm                    # 去重后的 3D 装饰网格
└── textures/*.png                  # Albedo / Normal / MetallicGloss / Emission 贴图
```

**从现有 121 套 `scene_packs` 批量生成 121 套独立 `Theme Pack v2` 的低成本路径**：
- 每个 `state/scene_packs/<tag>/` 已有 `palette_index.json`（含去重 `tile_brushes` 中位 21 个与 `prop_assets`）和 `textures/`（单包仅 ~6 MB）。
- 只需编写一个离线打包器，严格按第 2 节映射表为全部 121 个主题逐一生成 `theme_packs/<canonical_theme_id>/`：自动将 `tile_brushes` 按 `uses`/高度/`blend_mode` 映射为坐标无关的 `default_tile_key_styles`（`tile_road` / `tile_floor` / `tile_wall` / `tile_forbidden` / `tile_hole`），自动提取周边高大 `props` 作为 `backdrop_ring` 候选，并内嵌该主题专属的 `theme_lighting_presets.py` 适配器，即可零人工重制得到 **121 套完全独立、跨关卡可复用、支持跨包自由混搭的官方主题资产包**。

### 4.2 创作者 SDK 与声明式 Schema（`CustomMapBuilder` v2+ 分层设计）

`ark-battle/tools/custom_map_kit/builder.py` 已经奠定了干净的链式 API 基础，下一步应按**“80% 场景 10 行代码搞定，20% 专业调优按需展开”**的原则分两层暴露能力：

- **Tier 1 — 面向普通创作者的一等高层接口（默认推荐）**：
  - 独立主题加载：`CustomMapBuilder.from_theme_pack("act16side")` / `CustomMapBuilder.from_theme_pack("act44side_07")` / `apply_theme_defaults("act14side")`（一键加载该主题专属的坐标无关 `surfaces` + `tile_key_styles` + `edge_trims` + 专属 `lighting_preset.json`；也允许加载多个主题包进行笔刷混搭）
  - 可选纯光照覆盖（仅原创打光/换时段时使用）：`apply_mood_preset("golden_sunset")` + **`apply_shadow_profile("enclosed_interior")`** + `set_exposure(1.1)`
  - 地形与笔刷：`brush_cell(r, c, brush_id=...)`、**`paint_rect(r0, c0, r1, c1, brush_id=...)`**、**`fill_tile_key("tile_road", brush_id=...)`**、`add_void_tiles(...)`
  - 灯光摆放：**`add_lamp_at_tile(row, col, color=..., height=2.2, ...)`** / **`add_overhead_panel(r0, c0, r1, c1, ...)`**（自动换算 `tile_to_world` 与正交基，无需用户手算 `-Z` 向上坐标与 `right/up/forward`）
  - 水体/装饰/校验：**`add_water_region(r0, c0, r1, c1, preset=...)`**、`add_prop(...)`、`add_decal(...)`、`validate()`
- **Tier 2 — 面向高级美工的底层精细参数（隐藏于合理默认值之后）**：
  - `set_lighting_scales(area_scale, point_scale, dir_scale, spec_scale, tonemap_knee)`、`set_shadows(pcf_radius, shadow_ambient, shadow_tint, contact_ao, macro_ao, local_occlusion)`、`SurfaceSpec` 底层 `render_queue` / `shader_name` / `uv_scale` / `dissolve` / `wave_scale`、手写 `LocalLightSpec` 世界坐标与欧拉角。

**121 主题实战暴露出的 7 项待补齐 SDK / 引擎能力**：
1. **官方 Canonical Theme ID 解析 + 可选 `SHADOW_PROFILES`**：在 `theme_lighting_presets.py` 与 `CustomMapBuilder` 中将第 2 节全部 121 个官方 `Canonical Theme ID` 设为首选主键（同时兼容历史 `legacy_tag` 别名），并增补可选纯光照辅助 `SHADOW_PROFILES`（`outdoor_crisp` / `enclosed_interior` / `night_lantern` / `arctic_glacial`）。
2. **彻底宿主解耦的“便携水体 + 天空盒/远景包”**：将 36 个水体主题的常见水面材质抽成独立内置材质预设（不再依赖 `rebind_host_water_effect` 借用宿主水体），并支持自定义天空盒/渐变背景（替代纯色 `fallback_bg_color`）。
3. **索引化笔刷/装饰检索 API**：让 `CustomMapBuilder` 直接挂载 `palette_index.json` / `brushes.json`，支持 `builder.list_brushes(theme="act16side", kind="highland")`、`builder.brush_cell(r, c, brush_id=...)`，避免要求用户手抄 `.arkm` 哈希文件名与完整 `material` 字典。
4. **特殊材质与 Shader 保护契约**：明确区分“普通 PBR 漫反射/金属砖块（升级为 `ArkCustom/SceneRealtimeLights`）”与“特殊材质（溶解 `Dissolve`、水体 `Water`/反射水、冰晶 `StylizedIce`、夜战 `Highlight`、水墨 `Toon`）”，避免通用 PBR 接管破坏透明天窗、水底染色或特殊着色器效果。
5. **网格坐标驱动的灯光与批量笔刷语法糖**：提供 `paint_rect`、`paint_cells`、`add_lamp_at_tile`、`add_area_over_tiles`、`add_water_tiles`，消除自定义地图作者最常见的 `-Z` 坐标系与 `row/col <-> world XY` 换算错误。
6. **更强的静态 Lint 校验（`builder.validate()` 升级）**：在现有数值范围与正交基校验基础上，增加**实战级警告**：
   - 方向光掠射角警告（`forward.z < 0.15` 如 `act44side_08` 易触发阴影视锥伪影）；
   - 局部灯重叠过曝风险预警（大量大范围 Area 灯 + `area_scale > 0.8`）；
   - 缺失 PBR 贴图文件存在性检查（验证 `asset_root` 下 `.arkm`/`.png` 路径真实存在）；
   - 透明玻璃砖未设 `skip_outer_skirt=True` 或 `cast_shadows=False` 预警。
7. **无宿主独立启动模板（Zero-Donor Standalone Mode）**：提供统一空白基准场景 + `custom_level.json` 生成器，让用户从零新建任意尺寸（如 `8×6` 到 `21×19`）原创地图时完全不必指定原版 `stage_id`。

### 4.3 交互式创作与预览工具链路线图

| 阶段 | 定位与形态 | 核心交付物 | 用户体验闭环 |
|---|---|---|---|
| **Phase A（当前立即可落地）** | **Python / JSON 声明式 SDK + 121 套独立 `Theme Pack v2`** | 1. 121 套 `scene_packs` 按第 2 节官方命名逐一导出为独立坐标无关 `theme_pack_v2`；2. `CustomMapBuilder` 支持全部 121 官方 Canonical ID、`SHADOW_PROFILES`、`brush_id`、`paint_rect`、`add_lamp_at_tile`、增强 `validate()`；3. 单命令 CLI `render_custom_map.py --config my_map.json` 出图 | 创作者 20 行 Python 任选 121 套独立主题或跨包混搭笔刷 + 可选原创打光，一键生成可玩关卡与高清预览图 |
| **Phase B（短期 · 1–2 周）** | **实时热重载预览守护进程（Hot-Reload Previewer）** | 复用单常驻 Warm `ArkStudioPlayer` + 文件监听（watchdog），保存 `map_config.json` 后 `<1s` 自动下发 `custom_map_rebuild` 刷新画面；附带轻量本地 Web 面板实时拖动 `exposure` / `ambient` / `sun` / `shadow_profile` / 开关拖卡绿光高亮并回写 JSON | 所见即所得调光、即时验证部署高亮与寻路碰撞，无需反复重启游戏进程 |
| **Phase C（中期 · 3–4 周）** | **Web / 引擎内可视化地图编辑器** | 2D 网格拓扑画布 + 实时 3D 渲染视口联动；左侧 121 套独立主题包（按官方 `actside`/章节索引）与笔刷缩略图库（支持跨主题混搭）、右侧可选 Mood/Shadow/局部灯 Gizmo 拖拽编辑器、一键导出独立可分享的 `custom_map_bundle.zip`（含 `custom_level.json` + `map_config.json` + 精简资产） | 零代码可视化创作，完整打通“选官方主题包 → 刷地形 → 放水体/装饰 → 沿用主题光或原创打光 → 实机试玩 → 打包分享” |
