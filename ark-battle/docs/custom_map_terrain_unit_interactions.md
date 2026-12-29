# 明日方舟全游戏「地形 × 单位（敌人 / 干员 / 装置）」视觉与物理交互全量调研及自定义地图引擎适配方案

> **文档性质**：纯深度调研与分层适配提案（**严格只读研究，零 C++/HLSL 引擎改动**，供方案讨论与拍板后实施）。  
> **数据溯源（三路独立交叉印证，100% 实机/二进制实测，零猜测）**：
> - **Track A1（IL2CPP + x64 反汇编 + DXBC 着色器反编译）**：[terrain_unit_il2cpp.json](../state/mechanics_audit/terrain_unit_il2cpp.json)（`analysis/il2cpp/dump.cs`、`GameAssembly.dll`、`[uc]shaders.c32628.ab`、`watereffectprofile.05bf5b.ab`、`buff_template_data`、`native/custom_map/*.cpp`）
> - **Track A2（纯原版 11 关 30Hz 实机探针 + 14 张实机截图）**：[terrain_unit_vanilla_probe.json](../state/mechanics_audit/terrain_unit_vanilla_probe.json) 与 [vanilla_refs/](../state/mechanics_audit/vanilla_refs/)（`DH-7`、`DH-1`、`EP-2`、`SL-1`、`AS-4`、`AS-1`、`HS-8`、`IC-6`、`FC-1`、`RI-EX-4`、`2-8`、`MB-EX-7`）
> - **Track A3（全游 57 套着色器 + 9,325 份现网 Buff 模板 + 20 份地块 Prefab + 39 个代表单位全量扫描）**：[terrain_unit_data_shaders.json](../state/mechanics_audit/terrain_unit_data_shaders.json)

---

## 第 1 节：直击核心问题 — 多索雷斯水体遮罩机制精确解剖

### 1.1 先打破最大误区：水面遮罩**不是**硬件深度缓冲（Z-Buffer）遮挡

在明日方舟 3D 战斗坐标系（`Map._anchorTransform`）中，**`-Z` 朝上（指向摄像机），`+Z` 朝下（深入地面/水底）**。所有游戏逻辑中的高度 `height` 均为“向上为正”，在写入 Unity `Transform.localPosition.z` 与 Spine 材质参数 `_BaselineZ` 时统一取反（`VisualObject.SetHeight` RVA `0xB50020`：`localPosition.z = -height`；`SpineAnimatorRenderHelper.ApplyBaselineEffect` RVA `0x640A20`：`_BaselineZ = -baselineHeight = localPosition.z`）。

多索雷斯等水体关卡中，水面本身使用 `ZWrite = Off` 的透明材质，在 `CameraEvent.AfterForwardOpaque (11)` 阶段由 `HGSceneWaterEffect.m_distortCB` 绘制——**绘制时间早于所有透明 Spine 单位（`RenderQueue = 3000`）**。因此水面根本无法靠硬件 Z-Buffer 挡住后画的 Spine。

真正的原版水体遮罩是一套**「场景特效发布全局水位参数 + 运行时动态替换 Spine 着色器 + 玩法 Buff 改写单位世界 Z 标高」**的三段式协作管线：

```mermaid
flowchart TD
    A["1. 场景水体特效初始化<br/>HGSceneWaterEffect / HGSceneTileWaterEffect / SceneSpineIntersect"] --> B["启用全局关键字 HG_WATER_INTERSECT<br/>发布 _HGWaterTintColor / _HGSpineHeightTweak / _HGSpineHeightOffset<br/>每帧 Update 同步 _HGWaterSurfaceZ = _waterSurfaceTransform.position.z"]
    A --> C["2. Map._ProcessSpineShaderReplace (0x8F9B40)<br/>读取 slot 11/12/13 -> SpineShaderManager.SynReplaceShaderInfo (0x64B2B0)"]
    C --> D["单位初始化 SpineAnimator.ReplaceSkeletonAtlasShaders (0x646450)<br/>将静态 Skeleton-AlphaSplit (Z-Distorted)<br/>动态替换为 Skeleton-AlphaSplit-Water (Z-Distorted)"]
    E["3. 玩法 Buff / 平台高程改写单位高度<br/>trap_sea_drown[enemy] -> AddHeightOffsetToSpine (0x126A030)<br/>trap_040_canoe -> _rewriteTileHeight = +0.40 & tile_deepsea Mode 1"] --> F["Enemy.SetHeightDirectly (0xAEEEB0) / UpdateBaseline (0x648480)<br/>写入 localPosition.z 与 MaterialPropertyBlock._BaselineZ"]
    B --> G["4. Spine 片元着色器逐像素判定 (DXBC 实测反编译)<br/>tweakedZ = (worldPos.z - _BaselineZ) * _HGSpineHeightTweak + _BaselineZ<br/>若 tweakedZ > _HGWaterSurfaceZ - _HGSpineHeightOffset:<br/>混合 _HGWaterTintColor + 顶部 0.03*Tweak 亮白水面交界线 (0.7,0.8,0.9)"]
    D --> G
    F --> G
```

**已反编译验证的 `Torappu/Spine/Skeleton-AlphaSplit-Water (Z-Distorted)`（`pid=2256868305096603259`）核心片元公式**（在 `HG_WATER_INTERSECT` 开启时执行）：

```hlsl
// 全部变量均直接反编译自 [uc]shaders.c32628.ab DXBC 二进制
bool   onWater      = (_SpineOnWaterTile > 0.0); // Global 模式下材质默认为 1.0；Tile 模式由 SpineShaderManager 按格写 +1/-1
float  waterLineZ   = _HGWaterSurfaceZ - _HGSpineHeightOffset;
float  foamBandZ    = waterLineZ + 0.03 * _HGSpineHeightTweak;
float  tweakedZ     = (worldPos.z - _BaselineZ) * _HGSpineHeightTweak + _BaselineZ;
bool   isUnderwater = (tweakedZ > waterLineZ); // +Z 更深，表示该像素位于水面以下

float3 tintedRGB    = lerp(col.rgb, _HGWaterTintColor.rgb * col.a, _HGWaterTintColor.a);
bool   inFoamBand   = (tweakedZ < foamBandZ);
float  foamT        = saturate((tweakedZ - foamBandZ) / (waterLineZ - foamBandZ));
float3 foamRGB      = lerp(tintedRGB, float3(0.7, 0.8, 0.9) * col.a, foamT); // 水面交界亮白水痕

o0.rgb = onWater ? (isUnderwater ? (inFoamBand ? foamRGB : tintedRGB) : col.rgb) : col.rgb;
o0.a   = col.a; // 水体模式保留 Alpha 呈半透明水下染色；流沙 WaterClip 在 _HGSpineClipFlag < -0.01 时执行 discard_nz 硬裁切
```

> **核心洞见**：水面交界处并非截断消失，而是**半透明水色染色（`_HGWaterTintColor`）+ 一条 `0.03 * _HGSpineHeightTweak` 宽的冰白色水痕（`0.7, 0.8, 0.9`）**。同时因为所有单位都被替换为同一套 `Skeleton-AlphaSplit-Water (Z-Distorted)` 着色器，**谁被遮罩、遮罩到腰还是脚踝，完全由单位自己的世界坐标 Z（`_BaselineZ`）与全局水位 `_HGWaterSurfaceZ` 的相对高低决定！**

---

### 1.2 精准解答：潜水员为何被遮罩、摩托艇为何不被遮罩、浮台干员为何不被遮罩？

全量扫描 PC 2.8.01 客户端 14 个多索雷斯单位 Prefab（`battle/enm_pfb_*.ab`）与全部 9,325 份现网 `BuffTemplate`（`config/buff_template_holder.53b453.ab`）后确认：

1. **磁盘上的静态材质 100% 相同**：无论潜水员 `enemy_1158_divman`、水手 `enemy_1159_swfmob`、重装水手 `enemy_1160_hvyslr`，还是摩托艇 `enemy_1162_magmot` / `1163_hvymot` / `1164_bmbmot`、干员 `char_136_hsguma`，磁盘 Prefab 上全部使用同一个 `Torappu/Spine/Skeleton-AlphaSplit (Z-Distorted)`（`RQ=3000, sorting=('Default', 0)`），静态材质上**没有任何“是否遮罩”的开关**。
2. **区分“涉水下沉”与“水上漂浮”的唯一开关是 Buff `buff_swim`**：
   深水区地块 `tile_deepsea` 给进入的敌人施加 `under_sea[tile]` -> `trap_sea_drown[enemy]`，后者在 `ON_BUFF_START` / `ON_BUFF_FINISH` 执行分支判定 `CheckContainsBuff("buff_swim")`：
   - **无 `buff_swim`（涉水单位）**：包括 `enemy_1158_divman`（潜水员）、`enemy_1159_swfmob`（游击水手）、`enemy_1160_hvyslr`、`enemy_1161_tidmag` 以及任意普通地面敌人 -> 触发 **`AddHeightOffsetToSpine(_offset = -0.70)`**（经 `Enemy.HeightController.SetEnemyHeightOffset` RVA `0xB10510` 符号翻转），将单位沉至 **`worldPos.z = +0.70, _BaselineZ = +0.70`**（双脚落到 `+0.696` 海底），大半身处于水面以下被水色半透明遮罩！此外 `enemy_1158_divman` 还额外挂载 `enemy_divman_swim` Buff，遇 `buff_sea` 时通过 `SimpleUnitAnimatorHooker` 切换至 `UnitMode.Swim`（`Idle_2/Move_2/Attack_2` 潜水动作 + 隐匿）。
   - **持有 `buff_swim`（水面载具）**：包括 `enemy_1162_magmot`、`enemy_1163_hvymot`、`enemy_1164_bmbmot`、`enemy_1522_captan`、`enemy_3003_alymot`、`trap_041_fcanon` -> 仅触发 **`AddHeightOffsetToSpine(_offset = -0.20)`**，停留在 **`worldPos.z = +0.20, _BaselineZ = +0.20`**——**比潜水员足足高出 `0.50` 单位**，船体完整浮于水面之上（同时 `enemy_*_effect` 生成水花尾迹 `shuibo`/`wenli_02`），因此**完全不被水体遮罩**！
3. **浮台 `trap_040_canoe` 上的干员为何完全不遮罩（双重保险）**：
   - **保险一（高程抬升）**：`trap_040_canoe/Modes/Default`（`btl_pfb_tokens_0.d11d90.ab`）配置 `_rewriteTileHeight = 1, _rewriteHeight = 0.40`，在动态潮汐关卡中将 `Tile.locateHeight` 抬升至 `+0.40`（`localPosition.z = -0.40`），即使涨潮至最高点（`-0.415`）双脚也与水面齐平，干员全身干燥无遮罩。
   - **保险二（地块状态隔离）**：`tile_deepsea.prefab`（`DynamicBuffTileWithExtraOptions`）的 **Mode 0** 挂载 `under_sea[tile]`，**Mode 1** 清空 Buff（`buffs = []`）并生成 `map_S_boat_trap` 浮台视觉。部署 `trap_040_canoe` 时触发 `RewriteTileOptions + SwitchDynamicBuffTileMode(1)` 后立即 `suicide[force]` 自毁，并由 `ResetTileWhenCharacterLeave`（`_excludeKeys = ["trap_040_canoe"]`）锁定 Mode 1 不重置，使站在浮台上的干员永远不会获得 `under_sea[tile]` / `trap_sea_drown[ally]`，自然不会被下沉或水蚀！

#### 实机原版验证对照表（`DH-7` 实机探针 + `DH-1` 动态涨潮动画数学）

在纯原版 `act12side_07`（**DH-7**，[tu_dh7_high_tide.png](../state/mechanics_audit/vanilla_refs/tu_dh7_high_tide.png) / [tu_dh7_low_tide.png](../state/mechanics_audit/vanilla_refs/tu_dh7_low_tide.png)）中，`S_outworld_water`（`MT_Dosshore_water_city`，`StylizedWater`，`RQ=3000, sorting=('Background', -1)`）位于 **`z = +0.2348`**，海底 `S_outworld_underwater` 位于 **`z = +0.696`**，`WE_Static_WEProfiles` 设定 `_HGWaterTintColor = [0.0, 0.5431, 0.7721, 0.547]`、`_HGSpineHeightTweak = 0.8`、`_HGSpineHeightOffset = 0.0`：

| 实机单位（同帧 `DH-7`） | 所处地块 | 是否含 `buff_swim` | 实测 `worldPos.z` | 实测 Spine `boundsZ` | 运行时 Shader | 与水面 `z=+0.2348` 关系 & 画面实景 |
|---|---|---:|---:|---|---|---|
| `enemy_1158_divman`（潜水员） | `tile_deepsea` | 否 | **`+0.7000`** | `[+0.3317, +0.7765]` | `Skeleton-AlphaSplit-Water` | **全身/大半身处于水面以下（`+0.33 > +0.23`）**，呈清晰半透明青蓝水下遮罩 |
| `enemy_1159_swfmob`（水手·水中） | `tile_deepsea` | 否 | **`+0.7000`** | `[+0.2313, +0.7029]` | `Skeleton-AlphaSplit-Water` | 双脚落海底 `+0.696`，下半身及躯干清晰呈半透明青蓝水下遮罩 |
| `enemy_1159_swfmob`（同款·岸上） | `tile_road` | 否 | **`0.0000`** | `[-0.4669, +0.0063]` | `Skeleton-AlphaSplit-Water` | 即使同 Shader，因全部顶点 `z < +0.2348`，**0% 遮罩、100% 不透明** |
| `enemy_1162_magmot` / `1163_hvymot`（摩托艇） | `tile_deepsea` | **是** | **`+0.2000`** | `[-0.4491, +0.2130]` | `Skeleton-AlphaSplit-Water` | 全部主体 `z <= +0.213 < +0.2348`，**完整浮于水面之上（0% 遮罩）** + 白色尾浪 |
| `char_136_hsguma`（星熊·浮台上） | `tile_deepsea`（Mode 1） | 干员 | **`0.0000`** | `[-0.5303, +0.1006]` | `Skeleton-AlphaSplit-Water` | 无 `under_sea[tile]`，**0% 遮罩**，清晰立于 `trap_040_canoe` 浮台之上 |

而在 **DH-1**（`act12side_01`，[tu_dh1_high_tide.png](../state/mechanics_audit/vanilla_refs/tu_dh1_high_tide.png)）中，`WE_Dynamic_WEProfiles` 启用了 **`dynamicEnable = true`**（`_HGSpineHeightTweak = 4.0`, `_HGWaterTintColor = [0.1912, 0.7323, 1.0, 0.509]`），由 `Act12SideTideCtrlAnimator._InitSceneAnimation`（RVA `0x6369E0`）播放 `S_Dosshore_water` 的三个潮位动画：
- **退潮 (`static0`)**：`local_y = -0.270` -> `_HGWaterSurfaceZ = +0.290`（位于地面之下，干燥）
- **低潮 (`static1`)**：`local_y = +0.140` -> `_HGWaterSurfaceZ = -0.120`（涉水单位 `_BaselineZ = +0.70` 时 `worldPos.z > +0.495` 即下方 ~40% 被染色，摩托艇 `_BaselineZ = +0.20` 仅船底 `0.08u` 轻触水面）
- **高潮 (`static2`)**：`local_y = +0.435` -> `_HGWaterSurfaceZ = -0.415`（涉水单位下方 ~55% 被染色；浮台干员 `_BaselineZ = -0.40` 依然双脚贴水免遮罩）

---

### 1.3 基准 `#6`（[mech_06_tide_live.png](../exports/video_preview/custom_map_preview/custom_map_v2/images/mech_06_tide_live.png)）与原版 `DH-7`/`DH-1` 差距的 4 个精确 C++ 根因

对照现网 C++ 源码（[special_surfaces.cpp](../native/custom_map/special_surfaces.cpp)、[scene_harvester.cpp](../native/custom_map/scene_harvester.cpp)、[custom_map_system.cpp](../native/custom_map/custom_map_system.cpp)），当前基准 `#6` 出现「所有敌人完全浮在水上」以及「水色不如原版通透折射」由以下 **4 个精确根因** 共同导致：

| 根因编号 | 源码位置 | 现状问题 | 直接视觉后果 |
|---|---|---|---|
| **RC-1** | [special_surfaces.cpp:906](../native/custom_map/special_surfaces.cpp#L895-L915) | `AttachDynamicWaterEffect()` 硬编码 **`profile.spineIntersect = false`**，未赋值 `spineReplaceShader`、`spineTintColor`、`spineHeightTeak`、`spineHeightOffset` | 全局关键字 `HG_WATER_INTERSECT` 从未启用，Spine 保持静态 `Skeleton-AlphaSplit`，**所有潜水员/水手 0% 水下遮罩** |
| **RC-2** | [special_surfaces.cpp:897](../native/custom_map/special_surfaces.cpp#L895-L906) | `AttachDynamicWaterEffect()` 硬编码 **`profile.distortEnable = false`**；同时水底仅用单色程序噪声 `MakeRiverbedTexture()`（L282）且平底等深 | `m_distortCB` 未挂载于 `AfterForwardOpaque (11)`，既未抓帧 `_HGUnderWaterTex` 也未启用 `HG_WATER_DISTORT`，导致 `MT_Dosshore_water_01`（`_DistortStrength=0.025`）丢失水下折射与深浅岸边层次，观感偏暗偏平 |
| **RC-3** | [special_surfaces.cpp:464, 904](../native/custom_map/special_surfaces.cpp#L464-L470) & [scene_harvester.cpp:186](../native/custom_map/scene_harvester.cpp#L186-L212) | 零宿主模式硬编码 `profile.dynamicEnable = false`，未绑定 `_waterAnimationTrap`，且新建的 `HGSceneWaterEffect` **未注册进 `Map.m_sceneEffects (0x108)`**；宿主模式 `RebindNativeWaterEffect` 又把 `_waterSurfaceTransform` 改绑到静态 `__Water_SurfacePlaneAnchor` | `Act12SideTideCtrlAnimator._InitSceneAnimation` 查找不到带动画的水体特效，`trap_042_tidectrl` 涨潮时水面标高与 `_HGWaterSurfaceZ` 纹丝不动 |
| **RC-4** | [custom_map_system.cpp:641](../native/custom_map/custom_map_system.cpp#L640-L650) | 自定义地图在 `Map.Init` **之后** 才动态创建 `HGSceneWaterEffect`，此时原版 `Map._InitSceneEffects` -> `Map._ProcessSpineShaderReplace (0x8F9B40)` 早已执行完毕 | 即使单改 RC-1 开启 `spineIntersect=true`，也必须主动调用 `BattleController.instance.spineShaderManager.SynReplaceShaderInfo(...)` 并对已生成单位执行 `ReplaceShader()`，否则 Spine 材质不会被切换 |

---

## 第 2 节：全游戏「地形 × 单位（敌人 / 干员 / 装置）」视觉与物理交互全景一览

全量扫描客户端 57 套着色器、全部现网场景 `.ab` 组件与关卡数据后，明日方舟所有“地形 × 单位”视觉与物理交互可完整归类为 **12 大底层系统**，下表为全游总览：

| # | 交互系统 | 代表活动 & 现网覆盖规模 | 核心地块 / 装置 / Buff | 核心控制 / 渲染组件 | 核心 Shader & Uniform / Keyword | 本质机制 |
|---:|---|---|---|---|---|---|
| 1 | **全图水体半身遮罩与动态潮汐** | `act12side` 等（`HGSceneWaterEffect` 528 场景，`tile_deepsea` 38 关） | `tile_deepsea`/`deepwater`、`trap_042_tidectrl`、`trap_040_canoe`、`buff_swim` | `HGSceneWaterEffect`、`Act12SideTideCtrlAnimator`、`SpineShaderManager` | `Skeleton-AlphaSplit-Water`；`HG_WATER_INTERSECT`、`_HGWaterSurfaceZ`、`_HGWaterTintColor`、`_HGSpineHeightTweak` | Global 替换 Spine 着色器 + `AddHeightOffsetToSpine(-0.7/-0.2)` 标高分流 |
| 2 | **分格水洼 / 池沼局部涉水遮罩** | `act27side`/`29side`/`35side`/`sandbox_1`（`HGSceneTileWaterEffect` 71 场景，`tile_xbdpsea` 126 关） | `tile_puddle`、`tile_xbdpsea`、`tile_xbwater[swim]`（`-0.31`） | `HGSceneTileWaterEffect`、`SceneWaterTrigger`、`SpineShaderManager` | 同上 + **`_SpineOnWaterTile`**（按格写 `+1/-1`）+ `_CustomWaterAlpha` | 仅对踩在 `_waterIntersectTiles` 或 `BoxCollider` 触发器内的单位开启染色，干地零误伤 |
| 3 | **水面涟漪与船只尾浪** | 热带海滩 / 划船机制关卡 | 船只 / 涉水单位 / 障碍地块 | `WaterRippleEffect`、`CooperateBoatEffectController` | `Torappu/Scene/TropicalWater`；`_RippleMask`、`_RippleVP`、`_RippleDir` | `maskCam` 渲染单位遮罩经膨胀/模糊生成 `_RippleMask`，水面着色器采样产生动态波纹 |
| 4 | **流沙 / 盐漠渐进下陷与硬裁切** | `act35side`/`act39side`（`DynamicBuffQuickSandTile` 19 场景，`tile_quicksand` 19 关） | `tile_quicksand`、`tile_quicksand[init_delta]`（`-0.41`）、`[trigger_falldown]` | `DynamicBuffQuickSandTile`、`SceneSpineIntersect`（`SE_Static_Sand`） | **`Skeleton-AlphaSplit-WaterClip`**；`_HGSpineClipFlag = -1.0`、`discard_nz` | 逐次 `AddHeightOffsetToSpine` 下沉 + 片元着色器硬丢弃沙面以下像素 + 隐藏阴影并触发摔落 |
| 5 | **坑洞 / 地穴坠落与边沿裁切** | 全章节通用（`tile_hole` **580 关**） | `tile_hole` | `HoleTile`、`Enemy.States.FallDownState` | **零 Clip Shader**；依赖周围地面/竖井壁 `RQ=2450, ZWrite=On` | 纯 DOTween（`0.75s`、`+1.0` 下坠、`scale 1.0->0.2`、变黑淡出）+ 硬件不透明竖井壁 Z-Buffer 遮挡 |
| 6 | **泥沼减速 & 怀黍离反射病害水田** | `act22side`（`tile_mire` 25 关）、`act31side`（`tile_pollution_road*` 10 关） | `tile_mire`、`tile_pollution_road*` | `BuffTile`、`HighlightPolluteTile`、`HGSceneWaterEffect`（`WE_cropland_WEProfiles`） | `ReflectHighlightWater`（`_HGHighlightMap`、`_PolluteMask`）+ `Skeleton-AlphaSplit-Water` | `tile_mire` 纯减速/泥潭特效无下沉；`act31side` 叠合反射水面 + 病害遮罩 + 浅水脚踝染色 |
| 7 | **3D 植被前后穿插 & GPU 壳草** | `act12d0`（`tile_grass` 82 关）、`act22side`（`tile_reed*` 25 关）、`act56side` | `tile_grass`、`tile_reed`/`reedf`/`reedw` | `ReedTile`、`SceneShellGrass`（8~14 层 GPU 壳） | `StandardRealtimeShadowAndWaving`/`StandardGrass`/`StandardShellGrass`（**`RQ=2450, ZWrite=On`** / `DepthOnly`） | **纯硬件深度缓冲前后穿插**：前景叶片在 Spine 前写入深度遮挡脚部，背景叶片留在身后 |
| 8 | **交互式 2D 流体尾迹模拟** | `act42side` / `act54side`（`SceneFluidSimulation` 4 场景） | 单位 / 装置发射器 `emitterList` | `SceneFluidSimulation` | `RealisticWater`/`MirrorWater`；`_FluidColorRT`、`_FluidVelocityRT`、`_FluidFlowMap`、`FLUIDFLOWMAP` | Ping-Pong Navier-Stokes 速度/颜色平流 RT，单位走过在水面/地面拖出实时流动尾迹 |
| 9 | **平面水/镜面 Spine 倒影 & 实时 Spine 阴影/深度** | `act30/31/33/39/40/42/46/54side`、`ro5`（`ShadowCamera` 392 场景） | 全局反射层 / `SpineLightManager` | `HGSceneWaterEffect.m_reflCamera`、`ReflectCamera`、`SceneCustom/MultiReflection`、`ShadowCamera`、`SceneSpineDepth`、`SpineDepthOnlyGhost` | `_HGWaterReflTex`、`HGReflectionShaderProfile`、`Skeleton-AlphaSplit-Lit`（`SpineCastShadow`、`SpineDepthOnly`、`_ReverseMode`） | 反射相机 `Default` 层直接包含 Spine 生成实时倒影；`ShadowCamera` 渲染 Spine 实时投影 `_HGSpineShadowMap` |
| 10 | **冰面滑行 & 谢拉格雪崩** | `act14side`（`tile_icestr` 37 关）、`act46side` | `tile_icestr`/`icetur_*`、`avalanche_index/state` | `IceTile`（`FRICTION_FACTOR=0.5`）、`IceCornerTile`、`Act46SideBattleManager` | 无 Spine 遮罩着色器（纯物理滑行/推力 + 粒子特效） | 物理动量与角速度重定向 + 区域雪崩推力/特效 |
| 11 | **动态高程 / 浮空岛 / 战壕 / 台阶 / 可通行高台** | `act19mini`/`act23side`/`act47side`/`act55side`（`UpdateTileHeight` 51 场景） | `tile_balloon*`、`tile_trench`、`tile_stairs`、`tile_passable_wall`、`trap_040_canoe` | `TileDynamicPositionController`、`UpdateTileHeight`、`Enemy.HeightController`、`ShadowController` | `VisualObject.SetHeight` -> `_BaselineZ` 联动 | 统一经 `Tile.locateHeight` / `AddHeightOffsetToSpine` 联动单位 Z、对空判定、`ShadowController` 与水位线 |
| 12 | **入梦/睡眠高度渐变滤镜 & 地块 RT 裁切 / Dither 透视** | `act48side`/`act56side`（`tile_sleep_*` 23 关）、遮挡物透视 | `tile_sleep_road/wall`、高大前景掩体 | `Act42SideBattleManager`、`SleepTileSpineAnimatorEffect`、`SceneTileEffectHandler`、`SceneDitherTrigger` | `Skeleton-AlphaSplit-Filter`（`_SpineOnSleepTile`、`_FadeHeight`、`_FadeColor`）；`_UseDither`、`_HG_RENDER_TEXTURE_CLIP` | 梦境地块从脚底向上柔和渐变染色；前景大掩体触发 4×4 Bayer 抖动半透明透视；256² 正交 RT 裁切地块特效 |

---

### 2.1 分专题深度解析（结合纯原版实机探针实证）

#### (1) 水体遮罩三形态：全图水体 vs 分格水洼 vs 触发器，以及动态涟漪
- **全图水体 (`HGSceneWaterEffect`)**：如 `DH-7`/`DH-1`/`HS-8`，`GetReplaceSpineShader()` 返回非空 Shader，向 `SpineShaderManager` 注册 `type = 0 (Global)`，全场 Spine 均替换为 `Skeleton-AlphaSplit-Water (Z-Distorted)`，由单位各自的世界 Z 与 `_HGWaterSurfaceZ` 决定是否染色。
- **分格水洼 (`HGSceneTileWaterEffect`，71 场景)**：如实机验证的 `SL-1`（`act27side_01`，[tu_sl1_tile_water.png](../state/mechanics_audit/vanilla_refs/tu_sl1_tile_water.png)），拥有 7 格 `_waterIntersectTiles`（`z=-0.23`，水板 `z=-0.2487`）。其 `GetReplaceSpineShader()` 故意返回 `null`，改走 `TryGetTileReplaceSpineShader()`（RVA `0x613620`）+ `GetSpineOnTileFlagName()`（返回 `"_SpineOnWaterTile"`）注册 `type = 1 (Tile)` 模式：`SpineShaderManager._CheckSpineInTilePos` 按帧比对单位坐标，仅对位于水格内的单位写入 `_SpineOnWaterTile = +1.0`（干地单位保持 `-1.0` 或原 Shader，彻底避免干地低洼格被误染色）。生息演算 `tile_xbwater[swim]` 还配套 `AddHeightOffsetToSpine(-0.31)`。
- **碰撞体触发器 (`SceneWaterTrigger`)**：较新关卡直接用 `BoxCollider` 的 `OnTriggerEnter/Exit` 调 `WriteWaterParams`（RVA `0x5F92F0`），按 `MaterialPropertyBlock` 逐单位独立写入 `_SpineOnWaterTile=1.0`、`_HGWaterSurfaceZ`、`_HGWaterTintColor` 与 `_CustomWaterAlpha`，支持同图多片不同水位/颜色的水池！
- **装饰性水池（如 `IC-6`、`AS-4`/`AS-1`）**：实机探针证实 `IC-6`（`MT_LakeGarden_water`, `z=+0.61`）无 `spineIntersect`、`AS-4`/`AS-1` 的 `waterIntersectTilesCount = 0`，因此所有作战单位保留原 `Skeleton-AlphaSplit`，**并非所有水体都开启单位遮罩**。
- **动态涟漪 (`WaterRippleEffect`)**：独立于水体遮罩，通过 `maskCam` 渲染注册的船只/单位遮罩并经膨胀与模糊生成 `_RippleMask`，供 `Torappu/Scene/TropicalWater` 采样。

#### (2) 坑洞坠落与边沿裁切（`tile_hole` · 580 关）
- **原版实机验证（`MB-EX-7` [tu_mb_ex7_hole.png](../state/mechanics_audit/vanilla_refs/tu_mb_ex7_hole.png) & `2-8`）**：`HoleTile`（`dump.cs L425377`）触发 `Enemy.States.FallDownState._PlayAnimation`（RVA `0xB0B5C0`），执行纯 DOTween 动画（`0.75s` 内向坑心 `+1.0` 下坠、缩放 `1.0 -> 0.2`、RGB 变黑后 Alpha 归零），**完全不使用任何裁切 Shader**。
- 敌人落入坑口时“被边缘切掉”的真实视觉完全来自硬件深度测试：周围地面砖（`RQ=2450, _ZWrite=1.0, z=+0.02`）与凹陷 3D 竖井（如 `S_outworld_xianjing4`，`RQ=2450, _ZWrite=1.0, boundsZ=[-0.0057, +2.0617]`）先写入深度缓冲，当 Spine（`RQ=3000, ZTest=LEqual`）向 `+Z` 沉降穿过坑沿下方时，自然被坑壁硬件遮挡。

#### (3) 流沙 / 盐漠硬裁切、泥沼与怀黍离反射水田
- **流沙硬裁切 (`EP-2` [tu_ep2_quicksand.png](../state/mechanics_audit/vanilla_refs/tu_ep2_quicksand.png))**：原版通过 `SceneSpineIntersect`（配置 `SE_Static_Sand`，`intersectHeight = 0.4, spineClip = true`）发布 **`_HGWaterSurfaceZ = 0.4`、`_HGSpineClipFlag = -1.0`** 并替换 Spine 为 **`Torappu/Spine/Skeleton-AlphaSplit-WaterClip (Z-Distorted)`**。`DynamicBuffQuickSandTile` 叠加 `tile_quicksand[init_delta]`（`-0.41`）与 `tile_quicksand[trigger_falldown]`（逐层下陷 + `DynamicChangeUnitShadow(_enableShadow=False)` 关闭脚底阴影）。实机探针证实 `enemy_10044_wintun` 在流沙格中沉至 `worldPos.z = +0.432`，沙面以下像素直接被 `discard_nz` 像刀切般利落裁掉，而右侧木板干地上的 `enemy_10043_sailor`（`z = 0.0`）毫发无损。
- **泥沼 (`tile_mire`)**：纯静态 `BuffTile`（`mapeff_mud_ground_01` + `buff_mire` 攻速/移速衰减），零 Spine 高度偏移、零遮罩。
- **怀黍离水田 (`HS-8` [tu_hs8_paddy_wade.png](../state/mechanics_audit/vanilla_refs/tu_hs8_paddy_wade.png))**：`HGSceneWaterEffect`（`WE_cropland_WEProfiles`：`reflectionEnable=true, spineIntersect=true, spineTintColor=[0.7426, 0.7426, 0.7426, 0.502], spineHeightTeak=1.0, spineHeightOffset=0.04`）叠加 `HighlightPolluteTile` -> `_HGHighlightMap` / `_PolluteMask` 喂给 `ReflectHighlightWater`（`layer=4, z=+0.0104, RQ=3000, sorting=('Background', -1)`），浅水对涉水单位脚踝施加轻度灰白水痕染色，同时呈现蓝天与病害暗红水色。

#### (4) 3D 植被前后穿插遮挡（`tile_reed*` / `tile_grass` / `SceneShellGrass`）
- **原版实机验证（`FC-1` 芦苇 [tu_fc1_reeds.png](../state/mechanics_audit/vanilla_refs/tu_fc1_reeds.png) & `RI-EX-4` 草丛 [tu_ri_ex4_grass.png](../state/mechanics_audit/vanilla_refs/tu_ri_ex4_grass.png)）**：
  - `FC-1` 摇曳芦苇（`S_Outworld_reeds*`）使用 `Torappu/Scene/StandardRealtimeShadowAndWaving` + `_ALPHATEST_ON`，**`RQ = 2450, _ZWrite = 1.0`**，`boundsZ = [-0.97, +0.39]`；`RI-EX-4` 草丛（`S_Grass_14_*`）使用 `Torappu/Scene/Standard` + `_ALPHATEST_ON`，同样 **`RQ = 2450, _ZWrite = 1.0`**。
  - 因为透明 Spine 位于 `RQ = 3000, ZWrite = Off, ZTest = LEqual` 且带 `Z-Distorted` 斜投影深度，**位于单位前侧（偏屏幕下方）的 3D 叶片深度更近、先写入 Z-Buffer，天然遮住桃金娘/敌人的双脚与小腿；而位于单位后侧的叶片深度更远，天然留在人物身后**——零额外 Shader 开关，全靠 `AlphaTest (RQ=2450) + ZWrite=On`！
  - `act56side` 的 `SceneShellGrass`（8~14 层 GPU Instanced 壳草）在 `AfterForwardOpaque (11)` 提交，其 `StandardShellGrass` 内置专门的 `LIGHTMODE=DepthOnly`（`ZWrite=On`）Pass，同样以此实现细腻的草叶穿插。

#### (5) 交互式流体尾迹（`SceneFluidSimulation`）
- 出现于 `act42side` / `act54side`（4 个场景），通过 Ping-Pong 渲染目标执行 Navier-Stokes 速度/颜色平流（`_FluidColorRT`, `_FluidVelocityRT`, `_FluidFlowMap`），响应 `emitterList` 中的移动单位，在 `RealisticWater` / `MirrorWater` 表面产生持久消散的流动拖尾。

#### (6) 平面镜/水面 Spine 倒影 & 实时 Spine 阴影/深度注入
- **水面 Spine 倒影**：`HGSceneWaterEffect._CreateReflCamera`（RVA `0x614A30`）设置 `cullingMask = LayerMask.GetMask("Default")`（Layer 0）——而敌人与干员的 Spine 渲染器正位于 `Default` 层！因此开启 `reflectionEnable = true` 且存在 `ReflectReplacement` 时，水面平面反射天然包含单位与地形。较新活动还引入了独立 `ReflectCamera` + `HGReflectionShaderProfile`（显式将 `Skeleton-AlphaSplit` 映射至镜像专用替代 Shader）以及 `SceneCustomReflection` / `SceneMultiReflection`。
- **实时 Spine 阴影与深度**：392 个场景搭载 `ShadowCamera`（`InitSpineShadowCam` RVA `0x5FAA00`），遍历 `SpineLightManager.SpineDict` 执行 `Skeleton-AlphaSplit-Lit` 的 `Pass[1] SpineCastShadow` 绘入 `_HGSpineShadowMap`（支持级联 `_HGSpineCascade`）；`SceneSpineDepth` 在 `AfterForwardAlpha (17)` 补写 `SpineDepthOnly` 进 `_CameraDepthTexture`；特殊需要实体深度缓冲的单位可挂载 `SpineDepthOnlyGhost`（`RQ = AlphaTest+1, ZWrite = On`）。

#### (7) 动态高程、全游 13 份 `AddHeightOffsetToSpine` 模板与梦境滤镜
全游戏所有改写 Spine 垂直偏移的 `BuffTemplate` 已由 Track A3 全量抽出（共 **13 份**）：

| Buff 模板键 | 偏移量 (`+`向上 / `-`下沉) | 条件 / 所属机制 |
|---|---:|---|
| `trap_sea_drown[enemy]` | **`-0.20`（有 `buff_swim`） / `-0.70`（无 `buff_swim`）** | 多索雷斯深水摩托艇 vs 涉水敌人/潜水员 |
| `tile_xbwater[swim]` | **`-0.31`** | 生息演算浅水区涉水下沉 |
| `tile_quicksand[init_delta]` / `[trigger_falldown]` | **`-0.41`** + 逐层 `height_delta_each` | `act35side`/`act39side` 流沙/盐漠下沉并摔落 |
| `under_check_trench[tile]` / `above_trench[tile]` | **`+0.40`**（配合 `UpdateTileHeight -0.40`） | 战壕高低差切换 |
| `trap_ymdgct_highland` / `_stairs` / `_block_condition` | **`+0.40`** / **`+0.20`** / **`+0.40`** | 玉门 `act23side` 可通行高台与楼梯升降 |
| `trap_dhtl_add_height` | **`+0.20`** | 怀黍离 `act31side` 泵站/地块抬升 |
| `enemy_cnvlap[m0mark]` / `[m1mark]` | **`+1.10`** / **`-1.10`** | 狂欢之主 Boss 形态升降 |
| `shrknt_m1_a[manage_buffs]` | `recover_height_delta` | 特殊 Boss 高度恢复 |

配合 `TileDynamicPositionController`（如 `act47side` 浮空岛 `delta > 0.1` 自动切换近战对空 `FLY`）与 `ShadowController._AttachToGround`（RVA `0xB80220`，将脚底圆影吸附在 `min(unit.height, tile.locateHeight) + 0.1`），所有高程变化自动同步更新 `_BaselineZ`、阴影贴地高度与水/沙遮罩判定。此外 `act48side`/`act56side` 的梦境地块使用 `Skeleton-AlphaSplit-Filter`（`_SpineOnSleepTile` + `_FadeHeight`）实现自脚底向上的柔和梦境滤镜渐变。

---

## 第 3 节：与现有 `CustomMapSystem` 的精确差距 & 分层适配思路（纯提案，待拍板）

> **核心原则**：坚持**通用自定义地图引擎优先**——所有新增能力均以**声明式、数据驱动的 `WaterLayerSpec` / 场景特效配置字段**暴露给创作者与 121 套 Theme Pack，**零按关卡/活动硬编码**！

### 3.1 现状盘点：我们的 C++ 引擎已做对了什么 vs 精确缺口在哪？

| 交互维度 | 当前 `CustomMapSystem` 已做对的部分 | 精确缺口与问题定位 |
|---|---|---|
| **坑洞坠落 (`tile_hole`)** | **已 100% 闭环！** `map_geometry.cpp` `BuildPitCell` + `tile_styling.cpp` 3D 竖井（`_common_functional` 与 13 套主题包专属竖井）均为 `Opaque` + `ZWrite=On`，天然硬件 Z-Buffer 裁切下坠单位 | 无明显短板（已通过基准 `#1`/`#7` 实机验证） |
| **动态高程 / 浮空岛 / 浮台 (`tile_balloon`, `trap_040_canoe`)** | **已 95% 闭环！** GAP-1/GAP-2 逐格地面 + `RefreshDynamicTransformAnchors` 完整支持 1× 同步升空、近战对空与 `trap_040_canoe` 浮台高程 | 当与动态水体遮罩组合时，需确保浮台干员的 `_BaselineZ` 正确高于 `_HGWaterSurfaceZ`（逻辑已原生具备，开启水体遮罩后自动生效） |
| **3D 植被前后穿插 (`tile_grass`, `tile_reed*`)** | `map_assets.cpp:371-377` 已为 `BlendMode::Cutout` 正确设置 `_ZWrite = 1.0` + `_ALPHATEST_ON`；`_common_functional` 的 `tile_grass` 已为 `(cutout, RQ=2450)`，原生支持硬件前后穿插！ | **发现一处隐蔽小缺口**：`_common_functional/functional_catalog.json` 中 **`tile_reed`/`tile_reedf`/`tile_reedw` 的 `overlay_mesh` 虽改成了 `cutout`，但 `render_queue` 仍沿用原材质的 `3000`**（与 Spine 同队列，存在绘制顺序不确定风险），改为 `2450` 即可 100% 对齐原版 `MT_Reedfield_Common`！ |
| **平面镜 / 水田反射 (`ReflectHighlightWater`)** | `special_surfaces.cpp` 已实现动态挂载 `HGSceneWaterEffect` + `ReflectReplacement` + `24-bit Depth RT`（基准 `#4B` 已清晰倒映柳树与天空，并完美融合 `GAP-5` 病害红水） | `AttachDynamicWaterEffect` 未开放 `spine_intersect` 参数，因此 `#4B` 浅水田暂未呈现 `WE_cropland_WEProfiles` 对干员脚踝的轻微水痕染色；另需确认自定义反射相机层掩码是否稳定包含 Spine `Default` 层（原生 `_CreateReflCamera` 已设 `Default`） |
| **水体半身遮罩 (`HG_WATER_INTERSECT`)** | 已有 `AttachDynamicWaterEffect` 与 `RebindNativeWaterEffect` 基础框架 | **核心缺口（RC-1 + RC-4）**：`spineIntersect` 硬编码为 `false`，未绑定 `Skeleton-AlphaSplit-Water`、未暴露 tint/tweak/offset，且未在构建后同步 `SpineShaderManager.SynReplaceShaderInfo` 与刷新已生成单位 |
| **水下折射 (`HG_WATER_DISTORT`) 与真实海底** | 已实现 `UpgradeDynamicWaterDepthRt`（修复 WineD3D `Shadowmap` 深度采样漂白），焦散已能正常显示 | **核心缺口（RC-2）**：`distortEnable` 硬编码为 `false` 丢失水下折射；且 `WaterLayerSpec` 缺少深浅坡度/真实海底贴图默认绑定（基准 `#6` 仍用程序单色 `MakeRiverbedTexture`） |
| **动态潮汐水位动画 (`trap_042_tidectrl`)** | `RebindCompanionWaterEffects` 预留了伴随特效框架 | **核心缺口（RC-3）**：零宿主模式下 `dynamicEnable=false` 且动态 `HGSceneWaterEffect` 未注册到 `Map.m_sceneEffects`，`_waterAnimationTrap` 未接通，导致涨潮时水面网格与 `_HGWaterSurfaceZ` 静止不动 |
| **分格局部水洼 & 流沙硬裁切** | `special_surfaces.cpp` 已有 `FlowSand` 基础表面兜底 | **中优缺口**：尚未支持 `HGSceneTileWaterEffect` / `Tile` 模式 `_SpineOnWaterTile` 局部水洼遮罩，以及 `SceneSpineIntersect`（`spineClip=true` -> `Skeleton-AlphaSplit-WaterClip`）流沙硬裁切 |
| **涟漪 / 壳草 / 流体尾迹 / 实时 Spine 阴影** | 仅宿主保留模式下有部分伴随组件重绑（`WaterRippleEffect`） | 低频/高复杂度高级特性（`WaterRippleEffect` 仅热带划船、`SceneFluidSimulation` 全游仅 4 关），适合作为 P2/P3 按需扩展 |

---

### 3.2 分层适配方案建议（按收益/风险排序，零硬编码）

#### 第一优先级（P0）：彻底打通通用「水体半身遮罩 + 水下折射 + 动态潮汐」—— 一次根治基准 `#6` 及全部水体主题

1. **在 `WaterLayerSpec`（`map_config.h/.cpp` & Python `builder.py`）新增通用声明式参数**（默认向后兼容，不破坏已有 121 主题与 11 套便携包）：
   - `distort_enable: optional<bool>`（默认对 `StylizedWater` / `StandardWater` 自动开启 `true`，使 `m_distortCB` 在 `AfterForwardOpaque (11)` 抓取 `_HGUnderWaterTex` 并开启 `HG_WATER_DISTORT`，即刻恢复原版通透折射！）
   - `spine_intersect: bool`（默认 `false` 或由水体材质族/创作者显式开启）
   - `spine_clip: bool`（`false` -> 加载 `Torappu/Spine/Skeleton-AlphaSplit-Water (Z-Distorted)` 半透明染色+水痕；`true` -> 加载 `Skeleton-AlphaSplit-WaterClip (Z-Distorted)` + `_HGSpineClipFlag = -1.0` 硬裁切）
   - `spine_tint_color: [r, g, b, a]`（例如多索雷斯默认 `[0.0, 0.543, 0.772, 0.547]` 或 `[0.191, 0.732, 1.0, 0.509]`，稻田默认 `[0.743, 0.743, 0.743, 0.502]`）
   - `spine_height_tweak: float`（例如 `0.8` 静态水体 / `4.0` 动态潮汐）、`spine_height_offset: float`（默认 `0.0`）
   - `dynamic_tide_animation: bool` / `tide_surface_z_states: [ebb_z, low_z, high_z]`（或直接从官方 `s_dosshore_water.ab` 绑定原版 `AnimationClip` 驱动 `_waterSurfaceTransform` + 水面网格 Transform 同步升降，同时将动态 `HGSceneWaterEffect` 注册回 `Map.m_sceneEffects` 使 `Act12SideTideCtrlAnimator` 零改造即可控制水位！）
2. **修复 `SpineShaderManager` 生命周期时序（RC-4）**：
   - 在 `AttachDynamicWaterEffect` 完成 `OnInit()` 后，若 `spine_intersect == true`，立即读取 `BattleController.instance.spineShaderManager`，调用 `SynReplaceShaderInfo(ReplaceOptions)`（Global 模式 `type = 0` 或 Tile 模式 `type = 1`），并遍历当前已存在的友方/敌方 `SpineAnimator` 补调一次 `ReplaceShader()`。
   - 这样**零改动任何游戏玩法逻辑**：潜水员进入 `tile_deepsea` 自动下沉至 `+0.70` 被水体半透明遮罩并画出亮白水痕，摩托艇因 `buff_swim` 停在 `+0.20` 完整浮于水面，浮台 `trap_040_canoe` 干员停在 `0.00/-0.40` 完全不被遮罩！
3. **顺手提升水底质感（无需 C++ 改写）**：
   - 在 `act12side` Theme Pack 的 `water_preset.basin` 中直接引用 `act12side` 现网自带的沙底贴图（而非单色 `MakeRiverbedTexture`），结合 `HG_WATER_DISTORT` 折射与 `24-bit Depth RT`，让基准 `#6` 水面质感直逼原版 `DH-1`/`DH-7`。
4. **复杂度与风险评估**：
   - **工作量**：中等（C++ ~180–260 行集中在 `map_config.{h,cpp}`、`special_surfaces.cpp`、`custom_map_system.cpp`，Python `builder.py` / `export_theme_packs_v2.py` ~60 行；零 HLSL 改动）。
   - **主要注意点**：须在 WineD3D/Lavapipe 下实测 `distortEnable = true`（`CameraEvent.AfterForwardOpaque` `Blit(CurrentActive, _HGUnderWaterSample0)` + `forceIntoRenderTexture = true`）是否与我们的 `ArkCustom/SceneRealtimeLights` 实时阴影兼容、是否影响 `X11FrameGrabber` 截屏（若 `forceIntoRenderTexture` 在 Lavapipe 上存在任何边界问题，可设独立开关降级且不影响 `spine_intersect`！）。

#### 第二优先级（P1）：分格局部水洼遮罩 + 通用流沙硬裁切 + 3D 芦苇渲染队列修齐

1. **分格局部水洼（`Tile` 模式 `_SpineOnWaterTile`）**：
   - 当 `WaterLayerSpec` 指定了 `intersect_tiles`（或自动取 `region_bounds` / `tile_keys` 覆盖的格子列表）时，通过 `HGSceneTileWaterEffect` 或直接向 `SpineShaderManager.SynReplaceShaderInfo` 传入 `ReplaceOptions{type = 1, tilePosList, flagPropertyName = "_SpineOnWaterTile"}`。这样**局部小水池/运河/生息演算浅水洼只遮罩池内单位，池外任何低洼地面零误染**！
2. **通用 `SceneSpineIntersect`（流沙/深雪硬裁切）**：
   - 复用同一套 `SpineShaderManager` 同步通道，允许任意地表层声明 `spine_intersect = true, spine_clip = true`（加载 `Skeleton-AlphaSplit-WaterClip` + `_HGSpineClipFlag = -1.0`），瞬间让所有 `tile_quicksand` 自定义地图复刻原版 `EP-2` 沙面利落裁腿效果！
3. **3D 芦苇 `render_queue = 2450` 一行修复**：
   - 在 [export_functional_pack.py](../tools/custom_map_kit/export_functional_pack.py) 的 `reed_tuft_{normal,fire,wet}` 补充 `render_queue_override = 2450`，与 `tile_grass` 一并锁定在 `RQ=2450, ZWrite=On`，100% 保证前景芦苇/草叶硬件遮挡单位双脚、背景叶片留在身后。
4. **复杂度与风险评估**：低–中（在 P0 基础设施上仅增加 ~100 行，风险极低）。

#### 第三优先级（P2，按需扩展，不阻塞主线）

- **水面/镜面 Spine 倒影校验与增强**：验证现有 `AttachDynamicWaterEffect`（`reflectionEnable = true`）在基准 `#4B` 怀黍离水田与 `IS6` 镜湖中是否已正确倒映 `Default` 层干员/敌人（检查 `ReflectReplacement` 替代着色器对透明 Spine 的处理，必要时接入 `HGReflectionShaderProfile`）。
- **梦境/睡眠滤镜 (`Skeleton-AlphaSplit-Filter`)**：`act48side`/`act56side` 专属，复用 `Tile` 模式 `_SpineOnSleepTile` 即可支持。
- **`WaterRippleEffect` / `SceneShellGrass` / `SceneFluidSimulation` / `ShadowCamera` 实时 Spine 投影**：分别仅覆盖极少数活动或高开销渲染管线，建议作为后续专项视觉升级，而非当前 P0 阻塞项。

---

### 3.3 给用户的决策选项（待拍板后立即开工）

| 选项 | 包含范围 | 预期直接效果 | 预估工作量与风险 |
|---|---|---|---|
| **方案 A（精准聚焦 P0）** | `WaterLayerSpec` 水体遮罩（`spine_intersect` + `SpineShaderManager` 同步）+ 水下折射（`distort_enable`）+ 动态潮汐水位联动 + `act12side` 真实沙底 + `tile_reed*` `RQ=2450` 修复 + 重跑基准 `#6`（及 `#4B` 浅水脚踝染色对比） | 基准 `#6` 立刻实现**潜水员半身水体染色与亮白水痕、摩托艇与浮台干员 0 遮罩、涨潮水位真实上升、通透折射海面**，并同步惠及全部 40 套真水主题包 | 中等工作量、风险可控（重点 30Hz 实测 `distortEnable` 与 Lavapipe 兼容性） |
| **方案 B（P0 + P1 一步到位）** | 方案 A 全部内容 + **局部 `Tile` 模式水洼遮罩（`_SpineOnWaterTile`）** + **通用流沙硬裁切（`Skeleton-AlphaSplit-WaterClip`）** + 顺带补一组流沙/芦苇前后穿插实机验证 | 一次性打通全游 **90%+ 常见地形×单位视觉交互**（全图水体、动态潮汐、局部水洼、流沙裁切、3D 芦苇/草丛穿插、坑洞坠落、浮空高程） | 比方案 A 多 ~30% 工作量，架构最统一、无二次返工 |
| **方案 C（先做纯遮罩极简版）** | 仅落地 `spine_intersect` + `SpineShaderManager` 同步 + `tile_reed*` `RQ=2450`（暂不动 `distortEnable` 和动态潮汐动画） | 风险最低，立即解决“潜水员没被遮罩”核心问题，但基准 `#6` 涨潮时水面高度仍静态且折射偏平 | 最小工作量、最低风险 |

> **工程推荐**：推荐 **方案 B（P0 + P1 一步到位）**——因为 Global 水体遮罩、Tile 局部水洼遮罩与流沙 `WaterClip` 硬裁切在底层共用**同一套 `SpineShaderManager.SynReplaceShaderInfo` + `HG_WATER_INTERSECT` 机制**，合并设计一次落地接口最干净，后续无需再重构 `WaterLayerSpec` Schema。
