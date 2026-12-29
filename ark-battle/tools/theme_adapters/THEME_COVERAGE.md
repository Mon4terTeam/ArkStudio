# Arknights 2.8.01 全量 128 地图主题覆盖对照表 (`THEME_COVERAGE.md`)

> 本表由 `ark-battle/tools/theme_adapters/catalog.py` 直接扫描游戏二进制 AB、`stage_table.json`（53 条 `mapThemes`）及全局渲染 Profile AB 自动生成，**零手抄、零猜测**。

## 1. 总览统计

- **主题总数**：**128**（`arts/maps/map_*`，0 解析错误）
- **资产总量**：289 个 `.ab`（675.8 MB）| 850 材质 | 1445 Texture2D | 5726 Mesh
- **全局 Profile 库**：154 `AE_*` 氛围 | 104 `PP_*` 后处理 | 7 LUT | 17 水体/流沙 | 16 阴影 | 15 高光 | 53 `stage_table.mapThemes`

| 分级 | 数量 | 占比 | 定位说明 |
|---|---:|---:|---|
| **Tier A** | 67 | 52.3% | 标准 PBR / 常规水体与风动，由 `BaseThemeAdapter` + `AutoThemeAdapter` / 轻量声明式配方直接覆盖 |
| **Tier B** | 53 | 41.4% | 家族专用 Adapter（合体外立面 / `ReflectHighlightWater` / 多水体多生态 / 冰镜折射 / 溶解混合 / 非标准 AB 布局） |
| **Tier C** | 8 | 6.2% | 重度特化/宿主托管异类（壳层草 397k 顶点 / 64³ 体积云 / 8 贴图 Splat / 663k 烘焙大场景 / 无 `_MainTex` 卡通雪噪），显式声明专用槽位或保留宿主组件，不强行抽象 |

| 状态 | 数量 |
|---|---:|
| `verified_live` | 10 |
| `implemented` | 16 |
| `auto_ready` | 62 |
| `planned` | 32 |
| `specialized` | 8 |

## 2. 128 主题全量明细表

| # | Theme ID | Tier | Adapter 归属 | 状态 | AB 布局 | 大小(MB) | 材质/贴图/网格 | ≥1K图集 | 关键特征 Flags | 已验证关卡 / 备注 |
|---:|---|---|---|---|---|---:|---:|---:|---|---|
| 1 | `map_ageaegir` | **Tier B** | `water_biome` | `implemented` | `bkg_mesh,res` | 1.53 | 5/7/1 | 3 | WATER | - |
| 2 | `map_airship` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 3.39 | 3/7/1 | 3 | ANIM(0c/1a) | - |
| 3 | `map_arkdex` | **Tier C** | `specialized` | `specialized` | `mesh,res` | 44.11 | 9/14/2074 | 8 | WAVING | 2,074 baked scene meshes (663k verts, 827 vertex-color, 2,057 UV1) |
| 4 | `map_arkhub` | **Tier C** | `specialized` | `specialized` | `mesh,res` | 33.44 | 11/21/1 | 9 | MULTI_WATER(2), WAVING, RQ:2999,3100 | Heavy baked hub (33MB) + Waving + RQ=3100 water |
| 5 | `map_arkodc` | **Tier C** | `specialized` | `specialized` | `backgroundmesh,mesh,res` | 25.64 | 16/22/10 | 11 | WATER, WAVING, ANIM(4c/0a), RQ:2999 | 25.6MB baked hub + 4 animated windmill/waterwheel clips + Waving |
| 6 | `map_autochess` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 6.05 | 5/11/2 | 4 | NULL_MAINTEX, ANIM(0c/2a) | - |
| 7 | `map_autochesssand` | **Tier B** | `highlight_blend` | `planned` | `res` | 6.66 | 8/12/0 | 5 | WATER, VCOLOR_BLEND | - |
| 8 | `map_babyroom` | **Tier A** | `auto_declarative` | `auto_ready` | `mesh,res` | 2.71 | 3/5/266 | 3 | - | - |
| 9 | `map_bambooforest` | **Tier B** | `cropland_reedfield` | `implemented` | `bkg_mesh,res` | 3.39 | 6/11/1 | 4 | WATER | - |
| 10 | `map_battleground` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 4.40 | 4/11/2 | 4 | WAVING | - |
| 11 | `map_blackforest` | **Tier B** | `family_pending` | `planned` | `res` | 7.93 | 8/13/3 | 6 | WAVING, VCOLOR_BLEND | - |
| 12 | `map_blacksteel` | **Tier B** | `highlight_blend` | `planned` | `mesh,res` | 3.61 | 5/9/2 | 3 | BLEND_2L | - |
| 13 | `map_bridge` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.51 | 5/10/0 | 4 | - | - |
| 14 | `map_cave` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 3.52 | 3/7/2 | 3 | - | mapTheme=`CAVE`(unit=#bbcce6) |
| 15 | `map_caven` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 7.52 | 8/12/5 | 3 | WATER, NULL_MAINTEX | mapTheme=`CAVE`(unit=#bbcce6) |
| 16 | `map_caveruins` | **Tier A** | `auto_declarative` | `auto_ready` | `backgroundmesh,res` | 4.93 | 4/10/2 | 4 | - | mapTheme=`CAVE`(unit=#bbcce6) |
| 17 | `map_chernobog_a` | **Tier A** | `auto_declarative` | `verified_live` | `background_mesh,mesh,res` | 3.77 | 5/10/223 | 4 | - | 实机: 1-7 (main_01-07) ; mapTheme=`CHERNOBOG_A`(unit=#f2ddcf) |
| 18 | `map_chernobog_b` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 5.95 | 6/13/1 | 4 | - | mapTheme=`CHERNOBOG_B`(unit=#f3dfbd) |
| 19 | `map_chernobog_ice` | **Tier B** | `ice_mirror` | `planned` | `res` | 7.31 | 10/21/0 | 7 | - | mapTheme=`CHERNOBOG_ICE`(unit=#d6f6ff) |
| 20 | `map_church` | **Tier B** | `laterano` | `planned` | `background_mesh,res` | 9.54 | 8/14/1 | 5 | - | - |
| 21 | `map_constructionarea` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 4.03 | 3/9/0 | 3 | - | - |
| 22 | `map_corridor` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 3.32 | 5/12/0 | 4 | - | - |
| 23 | `map_courtyard` | **Tier B** | `cropland_reedfield` | `implemented` | `res` | 1.57 | 8/10/0 | 5 | WATER, WAVING | - |
| 24 | `map_cropland` | **Tier B** | `cropland_reedfield` | `verified_live` | `mesh,res` | 5.38 | 8/11/437 | 4 | WATER, WAVING | 实机: HS-8 (act31side_08) |
| 25 | `map_daodunjue` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 3.06 | 4/13/0 | 4 | - | - |
| 26 | `map_deepsea` | **Tier B** | `water_biome` | `implemented` | `background_mesh,res` | 5.93 | 9/14/1 | 7 | WATER | - |
| 27 | `map_desert_city` | **Tier B** | `highlight_blend` | `planned` | `res` | 2.49 | 15/10/0 | 3 | BLEND_2L, NULL_MAINTEX | - |
| 28 | `map_doss_shore` | **Tier B** | `water_biome` | `verified_live` | `res` | 6.92 | 18/21/32 | 8 | MULTI_WATER(3), NULL_MAINTEX, ANIM(2c/2a), CUBEMAP(1) | 实机: DH-1 (act12side_01) |
| 29 | `map_fatory` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.46 | 3/6/0 | 2 | - | - |
| 30 | `map_film` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 4.99 | 9/17/0 | 7 | - | - |
| 31 | `map_flowersea` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 7.28 | 4/11/3 | 4 | - | mapTheme=`FLOWERSEA`(unit=#ffffff build=#ffe900) |
| 32 | `map_gardenplaza` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 8.59 | 6/17/0 | 6 | ANIM(2c/0a) | - |
| 33 | `map_gobi` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 0.68 | 3/3/4 | 1 | ANIM(1c/0a) | - |
| 34 | `map_goldboat` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.65 | 4/8/0 | 4 | - | mapTheme=`GOLDBOAT`(unit=#f6f2d8) |
| 35 | `map_goldnforest` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,res` | 6.61 | 5/14/1 | 5 | WATER, ANIM(0c/1a), RQ:2999 | - |
| 36 | `map_gostforest` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,res` | 6.67 | 5/14/1 | 5 | WATER, ANIM(0c/1a), RQ:2999 | - |
| 37 | `map_grave` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.24 | 6/10/0 | 3 | WATER, NULL_MAINTEX | mapTheme=`GRAVE`(unit=#d5e9e3) |
| 38 | `map_hamada` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,mesh,res` | 6.27 | 10/13/10 | 6 | WAVING, FLOWSAND, NULL_MAINTEX, ANIM(7c/0a) | - |
| 39 | `map_heaven` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,res` | 4.90 | 5/14/2 | 5 | WATER | - |
| 40 | `map_hillock` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.47 | 5/8/0 | 1 | - | mapTheme=`HILLOCK_DAY`(unit=#fef9f5) |
| 41 | `map_holykinghall` | **Tier B** | `laterano` | `planned` | `bkg_mesh,res` | 3.11 | 4/10/1 | 4 | - | - |
| 42 | `map_icewild` | **Tier B** | `ice_mirror` | `planned` | `background_mesh,res` | 4.86 | 4/7/1 | 2 | ICE | mapTheme=`WILD`(unit=#ffffe5) |
| 43 | `map_icewild2` | **Tier B** | `ice_mirror` | `planned` | `background_mesh,res` | 4.96 | 4/12/2 | 4 | - | mapTheme=`WILD`(unit=#ffffe5) |
| 44 | `map_idlesandbox` | **Tier C** | `specialized` | `specialized` | `level_idlesandbox_test1,res` | 3.74 | 9/11/0 | 3 | WATER, VOL_CLOUD_3D, CUBEMAP(1) | VolumetricFog_Screen + 64^3 Texture3D raymarched clouds + ReflectionProbe-0 |
| 45 | `map_insideoriginium` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 4.36 | 5/8/1 | 3 | - | - |
| 46 | `map_jungle` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 5.02 | 7/9/1 | 4 | - | mapTheme=`JUNGLE`(unit=#fbffef build=#ae4400) |
| 47 | `map_katzdaleholy` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 2.02 | 4/6/1 | 2 | - | - |
| 48 | `map_kjerag` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.80 | 8/8/0 | 3 | - | - |
| 49 | `map_kjerag2` | **Tier B** | `ice_mirror` | `planned` | `bkg_mesh,res` | 3.92 | 4/8/2 | 3 | ICE, ANIM(0c/1a), RQ:2999 | - |
| 50 | `map_klms` | **Tier B** | `water_biome` | `implemented` | `res` | 6.32 | 8/12/0 | 4 | MULTI_WATER(2) | - |
| 51 | `map_kxml2` | **Tier A** | `auto_declarative` | `verified_live` | `mesh,res` | 4.92 | 7/14/1 | 5 | - | 实机: NL-1 (act13side_01) |
| 52 | `map_kxmr` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,mesh,res` | 2.92 | 10/4/1 | 1 | - | - |
| 53 | `map_kzde` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 2.46 | 4/10/1 | 4 | - | - |
| 54 | `map_kzde_abst` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 2.53 | 4/8/1 | 4 | - | - |
| 55 | `map_kzde_death` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,res` | 2.03 | 6/8/1 | 3 | WATER, NULL_MAINTEX | - |
| 56 | `map_kzde_past` | **Tier B** | `highlight_blend` | `planned` | `background_mesh,materials` | 3.91 | 6/12/3 | 5 | NO_RES_AB | - |
| 57 | `map_lab` | **Tier B** | `ice_mirror` | `planned` | `mesh,res` | 7.21 | 7/12/804 | 4 | ICE, ANIM(0c/2a) | - |
| 58 | `map_lakegarden` | **Tier B** | `water_biome` | `implemented` | `background_mesh,res` | 3.35 | 5/9/4 | 4 | WATER | mapTheme=`LAKEGARDEN`(unit=#edf4f7) |
| 59 | `map_latelan` | **Tier B** | `laterano` | `verified_live` | `background_mesh,mesh,res` | 2.03 | 4/9/3 | 3 | - | 实机: GA-2 (act16side_02) ; mapTheme=`LATELANSTREET`(unit=#ffffff build=#ffff37) |
| 60 | `map_latelanfuneral` | **Tier B** | `laterano` | `implemented` | `bkg_mesh,res` | 2.12 | 6/10/1 | 4 | DISSOLVE | mapTheme=`LATELANFUNERAL`(unit=#ffffff build=#ffff37) |
| 61 | `map_latelanstreet` | **Tier B** | `laterano` | `implemented` | `bkg_mesh,res` | 2.73 | 4/8/1 | 3 | WATER, NULL_MAINTEX | mapTheme=`LATELANSTREET`(unit=#ffffff build=#ffff37) |
| 62 | `map_ldnmstreet` | **Tier A** | `auto_declarative` | `verified_live` | `res` | 1.24 | 5/11/0 | 2 | - | 实机: 9-2 (main_09-02) ; mapTheme=`LDNMSTREET`(unit=#f6edda) |
| 63 | `map_ldnmstreetdusk` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.52 | 4/10/0 | 2 | - | mapTheme=`LDNMSTREET`(unit=#f6edda) |
| 64 | `map_lhouse` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 4.11 | 5/11/0 | 4 | WATER | - |
| 65 | `map_lm_center` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res,trap` | 6.92 | 19/21/2 | 7 | NULL_MAINTEX | - |
| 66 | `map_ltny2` | **Tier B** | `water_biome` | `implemented` | `background_mesh,res` | 5.62 | 11/18/1 | 7 | WATER, RQ:3100 | - |
| 67 | `map_lungmen` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 6.83 | 8/12/2 | 2 | ANIM(0c/2a) | mapTheme=`LUNGMEN_N`(unit=#bbcce6) |
| 68 | `map_lungmen_ice` | **Tier B** | `ice_mirror` | `planned` | `background_mesh,res` | 4.01 | 6/12/1 | 2 | - | mapTheme=`LUNGMEN_ICE`(unit=#d6f6ff) |
| 69 | `map_mazerelic` | **Tier B** | `cropland_reedfield` | `planned` | `bkg_mesh,res` | 1.63 | 6/6/1 | 4 | WATER, WAVING, NULL_MAINTEX | mapTheme=`MAZERELIC`(unit=#ffffff) |
| 70 | `map_mgcity` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 3.94 | 5/8/1 | 2 | - | mapTheme=`MGCITY_DAY`(unit=#e5dacf) |
| 71 | `map_mh` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,mesh,res` | 4.06 | 9/9/245 | 5 | WAVING, ANIM(0c/2a) | - |
| 72 | `map_minosgarden` | **Tier B** | `water_biome` | `implemented` | `res` | 1.84 | 7/7/0 | 2 | MULTI_WATER(2) | - |
| 73 | `map_mirrorsky` | **Tier B** | `ice_mirror` | `planned` | `res` | 6.00 | 5/12/0 | 3 | WATER, MIRROR, ICE, RQ:2001 | - |
| 74 | `map_morpheus` | **Tier C** | `specialized` | `specialized` | `bkg_mesh,grass_mesh,res` | 22.60 | 17/13/31 | 9 | MIRROR, WAVING, NULL_MAINTEX, VARIANTS:day/night | 397k verts grass_mesh + StandardGrass(78f) + StandardShellGrass(14L) + Unlit Mirror ; mapTheme=`MORPHEUS`(unit=#ffffff build=#ffe900) |
| 75 | `map_mountaintop` | **Tier C** | `specialized` | `specialized` | `res` | 16.85 | 9/24/0 | 12 | WAVING, ROCKMIX_8T, DISSOLVE | 7x >=1024 atlases + StandardRockMix 8-tex 4-layer splat + Dissolve |
| 76 | `map_mujika` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.61 | 6/14/0 | 3 | - | - |
| 77 | `map_museum` | **Tier B** | `ice_mirror` | `planned` | `bkg_mesh,res` | 3.19 | 7/8/2 | 4 | ICE | - |
| 78 | `map_musicstreet` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.72 | 5/8/0 | 3 | WATER, NULL_MAINTEX | - |
| 79 | `map_nasiti` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,mesh,res` | 4.46 | 7/12/190 | 4 | DISSOLVE | - |
| 80 | `map_pool` | **Tier B** | `water_biome` | `implemented` | `background,res` | 5.19 | 12/11/1 | 5 | WATER, RQ:3100 | - |
| 81 | `map_prison` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.74 | 3/9/0 | 3 | - | - |
| 82 | `map_protocolnetwork` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 2.97 | 5/11/3 | 4 | WATER, ANIM(1c/0a) | - |
| 83 | `map_qcity_core` | **Tier A** | `auto_declarative` | `verified_live` | `background_mesh,res` | 2.82 | 3/9/1 | 4 | - | 实机: 14-2 (main_14-02) |
| 84 | `map_rabbithole` | **Tier B** | `water_biome` | `implemented` | `backgroundmesh,res` | 13.42 | 9/16/1 | 4 | MULTI_WATER(2), WAVING, RQ:2999 | - |
| 85 | `map_reactor` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.38 | 4/7/0 | 3 | - | - |
| 86 | `map_reedfield` | **Tier B** | `cropland_reedfield` | `verified_live` | `background_mesh,res` | 2.90 | 7/9/3 | 3 | WATER, WAVING, NULL_MAINTEX | 实机: FC-1 (act22side_01) ; mapTheme=`REEDFIELD`(unit=#dfd5c8) |
| 87 | `map_relicsettlement` | **Tier B** | `water_biome` | `implemented` | `bkg_mesh,mesh,res` | 7.54 | 10/15/2 | 5 | WATER, VCOLOR_BLEND, NULL_MAINTEX | - |
| 88 | `map_rlcemetery` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,mesh,res` | 5.09 | 6/9/186 | 4 | - | - |
| 89 | `map_rlgarden` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 4.42 | 4/8/0 | 4 | - | mapTheme=`RLGARDEN_DAY`(unit=#efded1) |
| 90 | `map_rlhall` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,mesh,res` | 13.04 | 15/24/2 | 9 | VARIANTS:night/red | mapTheme=`RLHALL_DAY`(unit=#d1e3ef) |
| 91 | `map_rlmirrorlake` | **Tier C** | `specialized` | `specialized` | `mesh,res` | 5.54 | 13/13/626 | 5 | WATER, WAVING, CUBEMAP(2) | 626 meshes (374 vertex-color) + ReflectHighlightWater day/red + 2 Cubemaps |
| 92 | `map_roof` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 3.74 | 6/11/1 | 3 | - | mapTheme=`ROOF_N`(unit=#bcd6e1) |
| 93 | `map_rsicegarden` | **Tier B** | `cropland_reedfield` | `planned` | `res` | 4.06 | 7/12/0 | 4 | WAVING | mapTheme=`ICEGARDEN`(unit=#ffffff build=#00ff56) |
| 94 | `map_salviento` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 6.28 | 12/18/0 | 5 | WATER, NULL_MAINTEX | mapTheme=`SALVIENTO`(unit=#dfe3f3) |
| 95 | `map_sargon` | **Tier B** | `water_biome` | `verified_live` | `mesh,res` | 2.36 | 6/5/1 | 1 | WATER | 实机: AS-4 (act35side_04) ; mapTheme=`SARGON`(unit=#fbffef build=#ae4400) |
| 96 | `map_satellite` | **Tier A** | `auto_declarative` | `auto_ready` | `mesh,res` | 3.54 | 4/10/198 | 5 | - | - |
| 97 | `map_seanest` | **Tier B** | `highlight_blend` | `planned` | `materials` | 3.94 | 5/7/0 | 2 | NO_RES_AB | - |
| 98 | `map_seashore` | **Tier B** | `water_biome` | `implemented` | `res` | 5.52 | 6/12/1 | 6 | ANIM(5c/0a) | mapTheme=`SEASHORE`(unit=#ffffff) |
| 99 | `map_secretroom` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.56 | 3/7/0 | 3 | - | - |
| 100 | `map_shangshu` | **Tier B** | `family_pending` | `planned` | `background_mesh,res` | 2.27 | 7/8/3 | 4 | MULTI_WATER(2), NULL_MAINTEX, ANIM(0c/3a) | - |
| 101 | `map_shangshumountain` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 0.99 | 4/5/1 | 3 | WATER | - |
| 102 | `map_showa` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 1.56 | 6/9/0 | 3 | - | - |
| 103 | `map_skymirror` | **Tier B** | `ice_mirror` | `planned` | `bkg_mesh,mesh,res` | 3.46 | 5/11/241 | 4 | - | - |
| 104 | `map_smelter` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 3.29 | 5/11/2 | 4 | NULL_MAINTEX, ANIM(0c/2a) | - |
| 105 | `map_snowvillage` | **Tier A** | `auto_declarative` | `auto_ready` | `mesh,res` | 3.61 | 6/11/2 | 4 | - | - |
| 106 | `map_spine` | **Tier B** | `highlight_blend` | `planned` | `background_mesh,res` | 6.67 | 10/17/3 | 7 | - | - |
| 107 | `map_suijin` | **Tier B** | `highlight_blend` | `planned` | `res` | 4.17 | 5/12/0 | 5 | DISSOLVE | - |
| 108 | `map_suilingcave` | **Tier B** | `ice_mirror` | `planned` | `bkg_mesh,res` | 4.32 | 9/15/4 | 5 | ICE, NULL_MAINTEX, RQ:2999 | mapTheme=`CAVE`(unit=#bbcce6) |
| 109 | `map_survivaloasis2` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 3.21 | 4/12/0 | 4 | - | - |
| 110 | `map_survivaloasis3` | **Tier B** | `water_biome` | `implemented` | `bkg_mesh,res` | 5.75 | 10/18/2 | 13 | WATER | - |
| 111 | `map_survivaloasis_city` | **Tier B** | `water_biome` | `implemented` | `background_mesh,res` | 11.68 | 21/37/2 | 16 | MULTI_WATER(2), VCOLOR_BLEND, NULL_MAINTEX, VARIANTS:cave/oasis/volcano | - |
| 112 | `map_syacuse` | **Tier A** | `auto_declarative` | `verified_live` | `background_mesh,res` | 5.21 | 5/9/2 | 2 | WATER, NULL_MAINTEX | 实机: IS-1 (act21side_01) ; mapTheme=`SYACUSE`(unit=#c4cbdc) |
| 113 | `map_syracuse_metro` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 8.57 | 9/16/0 | 5 | WATER, NULL_MAINTEX | - |
| 114 | `map_temple` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 4.14 | 5/9/2 | 3 | WATER | - |
| 115 | `map_templerevition` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 3.00 | 6/9/0 | 3 | WATER | - |
| 116 | `map_theresa` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 0.61 | 3/7/0 | 3 | - | - |
| 117 | `map_training` | **Tier A** | `auto_declarative` | `auto_ready` | `background_mesh,res` | 1.43 | 3/7/1 | 2 | NULL_MAINTEX | mapTheme=`TRAINING`(unit=#ffffff) |
| 118 | `map_treesea` | **Tier B** | `cropland_reedfield` | `planned` | `bkg_mesh,res` | 6.36 | 8/8/1 | 5 | WAVING | - |
| 119 | `map_tundra` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 5.80 | 5/10/1 | 4 | - | - |
| 120 | `map_universesea` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 6.39 | 6/11/1 | 4 | - | - |
| 121 | `map_unrealshapes` | **Tier B** | `highlight_blend` | `planned` | `bkg_mesh,res` | 7.25 | 5/13/2 | 4 | MULTI_WATER(2), DISSOLVE, NULL_MAINTEX | - |
| 122 | `map_ursusmine` | **Tier A** | `auto_declarative` | `auto_ready` | `bkg_mesh,res` | 5.89 | 3/9/1 | 3 | - | - |
| 123 | `map_volcano` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 4.07 | 4/11/0 | 4 | - | mapTheme=`VOLCANO`(unit=#ffdbbc) |
| 124 | `map_vta` | **Tier B** | `family_pending` | `planned` | `res` | 1.91 | 3/9/0 | 2 | BLEND_2L | - |
| 125 | `map_warzone` | **Tier A** | `auto_declarative` | `auto_ready` | `res,s_warzone_supplypod` | 3.31 | 5/10/1 | 2 | - | - |
| 126 | `map_wild` | **Tier A** | `auto_declarative` | `auto_ready` | `mesh,res` | 5.57 | 9/11/33 | 3 | NULL_MAINTEX, ANIM(4c/0a) | mapTheme=`WILD`(unit=#ffffe5) |
| 127 | `map_year` | **Tier C** | `specialized` | `specialized` | `background_mesh,res` | 3.74 | 6/9/1 | 2 | TOON, NULL_MAINTEX | StandardToon 4-pass outline+snow + nullable _MainTex (MT_year_roof_noise) + LUT |
| 128 | `map_yumen` | **Tier A** | `auto_declarative` | `auto_ready` | `res` | 3.60 | 5/12/0 | 4 | - | - |
