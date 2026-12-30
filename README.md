# ArkStudio

**ArkStudio** 是一套面向《明日方舟》PC 客户端的确定性 30Hz 战斗沙盒、纯 C++20 原生宿主引擎、自定义地图/干员/Boss 创作工具链、卫戍协议单人与联机玩法平台、战斗机制逆向百科与干员蓝图可视化一体仓库（当前实测基线为 PC 国服 `2.8.01`，初始化时自动校验客户端兼容性）。

> **资产边界声明**：本 Git 仓库仅包含自研源码、文档、AI 技能规范与轻量离线 Schema/索引，**不含任何《明日方舟》官方客户端文件、Unity 运行时二进制、官方美术贴图/Spine/音频或全量解包数据**。运行沙盒、地图编辑器 3D 预览与蓝图编译时，仅需用户本机拥有正版《明日方舟》PC 客户端目录（全程只读）。

---

## 1. AI Agent 快速路由（推荐先读）

本文档与仓库内的 `.agents/skills/` 均面向 AI Agent 自主阅读与执行设计。接到任务后，请直接跳转对应技能或资料入口：

| 任务领域 | 优先阅读入口 | 对应主要目录 |
|---|---|---|
| 理解《明日方舟》底层战斗规则 | [docs/mechanics/FOR_AGENT.md](docs/mechanics/FOR_AGENT.md) · [docs/mechanics/GLOSSARY.md](docs/mechanics/GLOSSARY.md) | `docs/mechanics/` |
| 动态运行 30Hz 战斗、探针取证、录制视频 | [.agents/skills/ark-battle/SKILL.md](.agents/skills/ark-battle/SKILL.md) | `ark-battle/src/arkbattle/` |
| 创建/导入/编辑/校验/预览/导出自定义地图 | [.agents/skills/ark-custom-map/SKILL.md](.agents/skills/ark-custom-map/SKILL.md) | `ark-battle/tools/map_editor/` · `ark-battle/tools/custom_map_kit/` |
| 设计/编译/试炼自定义干员与多阶段 Boss | [.agents/skills/ark-custom-operator/SKILL.md](.agents/skills/ark-custom-operator/SKILL.md) | `ark-battle/src/arkbattle/custom_ops/` · `ark-battle/custom_{units,enemies}/` |
| 新增自定义元素损伤（`elementId >= 100`） | [.agents/skills/ark-custom-element/SKILL.md](.agents/skills/ark-custom-element/SKILL.md) | `ark-battle/native/custom_ep_system.*` |
| 扩展 C++20 MinHook / IL2CPP 绑定 / QuickJS API | [.agents/skills/ark-native-hook/SKILL.md](.agents/skills/ark-native-hook/SKILL.md) | `ark-battle/native/` |
| 浏览或编译干员/Boss 节点蓝图 | [apps/operator-blueprint/SCHEMA.md](apps/operator-blueprint/SCHEMA.md) | `apps/operator-blueprint/` |

---

## 2. 仓库目录结构

```text
.
├── .agents/skills/               # 5 份标准 AI Agent 技能规范
├── ark-battle/                   # 核心引擎、Python SDK/CLI/MCP 与地图编辑器
│   ├── pyproject.toml            # Python 依赖声明与跨平台 `ark-battle` CLI 入口
│   ├── start_windows.bat         # Windows 一键启动器（自动建 venv 并打开 Web 配置/地图编辑器）
│   ├── bin/ark-battle            # Unix 命令行封装
│   ├── native/                   # 纯 C++20 原生宿主（ArkStudioPlayer.exe：MinHook + IL2CPP 动态绑定 + QuickJS-NG + 零借壳 CustomMap）
│   ├── src/
│   │   ├── arkbattle/            # 30Hz 战斗沙盒 SDK、卫戍协议单人/多人联机服务端、扩展包装配器、Windows 原生 / Wine 运行器与 MCP Server
│   │   └── arkstudio/            # 客户端校验、AB 规划部署、FlatBuffers 表解码、Rust LZ4AK 编解码与路径 SSOT
│   ├── packs/                    # 统一扩展包（ark-pack-v1）：共享机制包与卫戍协议扩展包
│   ├── tools/
│   │   ├── fetch_unity_runtime.py# 纯 Python 零依赖提取并校验标准 Unity 2021.3.39f1 运行时 DLL（无需 7-Zip / 不执行 .exe）
│   │   ├── fetch_historical_ab.py# 自动下载并 MD5 校验 43 个历史绝版场景/光照 .ab（供 14 套历史主题、7 个历史机关与历史皮肤使用）
│   │   ├── extract_client_data.py# 直接从本地客户端提取 13 张核心配置表 JSON（含 activity_table.json）与 buff_template_data BSON
│   │   ├── autochess_lan_client.py # 轻量命令行联机客户端（支持直连远程服务端与扩展包风险确认）
│   │   ├── build_theme_packs.py  # 多进程一键从本地客户端 + 历史场景 AB 生成全量 121/121 官方主题包、_common_functional 与全量 829 套 skin_variants（默认按清单定向直提，支持 --rescan-skins 全量重扫）
│   │   ├── build_portable_windows.py # 一键构建零前置依赖 Windows x64 便携 ZIP（内置 Python 3.12.7 嵌入式运行时 + 预装 wheels + 原生二进制 + 前端产物，用户无需装 Python/Node/Rust/MSVC）
│   │   ├── map_editor/           # 交互式关卡编辑器（Python 后端 + React 前端 + Web Setup 配置页 + 13 个 AI 工具）
│   │   ├── custom_map_kit/       # 四层自定义地图构建器与验证套件
│   │   ├── theme_adapters/       # 地图主题材质/光影适配器（128 主题索引）
│   │   ├── shader_lab/           # 自研实时光照 HLSL 着色器与重编脚本
│   │   ├── export_map_assets.py  # 离线导出地图地形贴图与 3D 网格（.arkm）
│   │   ├── export_vanilla_assets.py # 离线导出外部 Spine 素材（仅用于本地测试）
│   │   └── build_release.py      # 发布目录同步构建与安全/隐私/Gitleaks 门禁脚本
│   ├── toolchain/                # 随仓 C/C++ 三方源码（MinHook 1.3.4 / nlohmann::json / quickjs-ng）
│   ├── assets/shaders/           # 预编译的自研实时光照着色器包（ark_scene_realtime_lights.ab）
│   ├── data/                     # ActionNode/Enum Schema、历史危机合约目录、离线查询索引、历史 AB 清单、皮肤审核决策种子（skin_user_decisions.json）、示范地图（demo_projects/leizi2_mirrorlake_arena.json）与测试关卡
│   ├── schemas/                  # 引擎与 CLI JSON Schema 契约
│   ├── docs/                     # 自定义地图机制审计、地形交互与主题适配设计文档
│   ├── examples/                 # 机制演示、回归验证与自定义地图脚本范例
│   ├── custom_units/             # 自定义示范干员与 Boss（含 char_custom_test1 / char_custom_ember_cantor / char_krst / boss_leizi2 完整 Spec、脚本与导出包）
│   └── custom_enemies/           # 自定义示范 Boss（含 enemy_custom_arsenal_arbiter / enemy_custom_cinder_crown 完整 Spec、脚本与导出包）
├── docs/mechanics/               # 《明日方舟》核心战斗机制百科（VitePress 文档源码与 SVG 图）
└── apps/operator-blueprint/      # 干员与 Boss 机制蓝图可视化前端（Vue 3 + Vue Flow + ELK）与编译器
```

---

## 3. 所需资源、获取方式与生成脚本总表

### 3.1 仓库已自带（无需下载即可离线使用）
- 全部自研源码、随仓 C/C++ 三方源码（`minhook-1.3.4`、`nlohmann`、`quickjs-ng`）与预编好的自研着色器包 `ark-battle/assets/shaders/ark_scene_realtime_lights.ab`；
- 离线元数据、查询索引与种子工程：`action_nodes_schema.json`、`enums_schema.json`、`crisis_contracts_catalog.json`、`operators_catalog.jsonl`、`enemies_catalog.jsonl`、`test_arena_level.json`、`historical_ab_manifest.json`（27 个历史场景 AB 校验清单）、`skin_user_decisions.json`（多皮肤人工审核决策种子）以及 `demo_projects/leizi2_mirrorlake_arena.json`（双阶段示范地图工程，首次访问编辑器或 AI 工具时自动复制到 `state/editor_projects/`）；
- 战斗机制百科全部 Markdown 与 SVG 架构图（`docs/mechanics/`）；
- 干员蓝图前端源码与编译器（`apps/operator-blueprint/`）。

### 3.2 仅需用户自备的外部大资产（假定用户本机已有）

| 资产 | 获取方式 | 指定方式 |
|---|---|---|
| **正版《明日方舟》PC 客户端目录**（约 25 GB） | 用户本机已安装的正版 PC 客户端目录（内含 `Arknights.exe`、`GameAssembly.dll`、`Arknights_Data/`）；ArkStudio 全程只读，**不修改原游戏文件** | 方式一：打开 Web 配置页填入路径自动持久化；<br>方式二：设置环境变量 `ARKSTUDIO_CLIENT_DIR` 或传入 `--client <路径>` |

> **关于标准 Unity 运行时（`UnityPlayer.dll` / `baselib.dll`）**：官方客户端目录内的 `UnityPlayer.dll` 带有反作弊加壳保护（`.tvmp`），不能直接由无加壳宿主加载。ArkStudio 通过内置脚本 `fetch_unity_runtime.py` 自动从本机 Unity Hub 复制，或从 Unity 官方 CDN 下载同版本 Windows IL2CPP 支持包并用**纯 Python 标准库 `lzma`** 直接无执行提取这两个标准 DLL（**无需 7-Zip、不运行 `.exe`、不写注册表**，严格 SHA-256 校验）。

### 3.3 动态生成的二进制、AB 资源与数据文件（全量提供脚本 / Release 预编包）

| 目标产物 | 普通 Windows 用户（GitHub Release 路线） | 开发者 / AI 从零源码构建（脚本与命令） | 输出路径 |
|---|---|---|---|
| **原生宿主 `ArkStudioPlayer.exe`** | 直接解压 GitHub Release 预编包（免装 Visual Studio） | Windows: `ark-battle\native\build.ps1`<br>Linux/macOS: `ark-battle/native/build_linux.py` | `ark-battle/dependencies/player/ArkStudioPlayer.exe` |
| **原生 LZ4AK 解码动态库** | 直接解压 GitHub Release 预编包（免装 Rust） | `rustc --edition=2021 -O --crate-type cdylib ark-battle/src/arkstudio/materials/formats/lz4ak_native.rs -o ...` | `ark-battle/dependencies/lz4ak-native/` |
| **地图编辑器前端静态产物** | 直接解压 GitHub Release 预编包（免装 Node.js） | `cd ark-battle/tools/map_editor/web && npm install && npm run build` | `ark-battle/tools/map_editor/web/dist/` |
| **标准 Unity `2021.3.39f1` 运行时 DLL** | Web 配置页点击「一键自动配置」自动获取 | `python ark-battle/tools/fetch_unity_runtime.py` | `ark-battle/dependencies/unity-runtime/` |
| **客户端登记、AB 索引与公共战斗环境** | Web 配置页点击「一键自动配置」自动完成 | `ark-battle setup --client "<游戏目录>" --nographics` | `ark-battle/state/`（含 `sources.json`、`game-versions.json`、`runtime/`） |
| **官方配置表 JSON 与 `buff_template_data` BSON** | Web 配置页「一键自动配置」自动提取（13 张核心表 + BSON） | `python ark-battle/tools/extract_client_data.py --client "<游戏目录>"` | `ark-battle/state/client_data/`（路径自动发现，无需手动设环境变量） |
| **地图编辑器官方图标缓存** | 运行时按需自动从客户端 AB 懒提取 | 批量预热：`python ark-battle/tools/map_editor/icon_cache.py --kinds enemies traps operators --workers 4` | `ark-battle/state/editor-cache/icons/` |
| **历史绝版场景 `.ab`（27 个）** | Web 配置页「一键自动配置」中由 `build_theme_packs.py --all` 自动拉取并校验 | `python ark-battle/tools/fetch_historical_ab.py` | `ark-battle/state/historical_ab/` |
| **全量自定义地图主题包、通用机关库与多皮肤图库（121/121 套）** | Web 配置页「一键自动配置」自动执行 4 阶段全量生成（历史场景 AB + 全部 121 套官方主题 + `_common_functional` + 全量 `skin_variants/` 并自动注入 `skin_user_decisions.json`）；导入官方关卡/危机合约无需主题包 | 全量 121 套 + 机关库 + 多皮肤：`python ark-battle/tools/build_theme_packs.py --all --client "<游戏目录>"`<br>按需单套：`python ark-battle/tools/build_theme_packs.py --themes act35side act21side`<br>仅通用机关 / 仅多皮肤扫描：`--functional-only` / `--skins-only` | `ark-battle/state/theme_packs/` |
| **离线干员/敌人查询目录刷新（可选）** | 仓库已自带初始版本 | `ark-battle lookup --rebuild` | `ark-battle/data/{operators,enemies}_catalog.{jsonl,md}` |
| **干员与 Boss 蓝图数据（可选）** | 可直接下载 GitHub Release 前端包后本地编译数据 | `compile_blueprints.py --all` + `compile_bosses.py` | `apps/operator-blueprint/public/data/` |
| **战斗机制百科静态站（可选）** | 可直接解压 GitHub Release 百科静态包浏览 | `cd docs/mechanics && pnpm install && pnpm run docs:build` | `docs/mechanics/.vitepress/dist/` |

---

## 4. 环境变量契约（统一由 `arkstudio.core.runtime_paths` 解析）

| 环境变量 | 说明 | 默认行为 |
|---|---|---|
| `ARKSTUDIO_CLIENT_DIR` | 正版《明日方舟》PC 客户端根目录（兼容 `ARKSTUDIO_PC_CLIENT`、`ARK_CLIENT_DIR`） | 依次回退 `state/settings.json` → `state/sources.json` → Windows 注册表 |
| `ARKSTUDIO_AB_ROOT` | 可选：显式指定 `StreamingAssets/AB/Windows` 目录 | 由 `ARKSTUDIO_CLIENT_DIR` 自动拼接 |
| `ARKSTUDIO_CLIENT_DATA_DIR` | 可选：已提取的官方配置表 JSON 目录 | 默认自动发现 `ark-battle/state/client_data` |
| `ARKSTUDIO_BUFF_BSON` | 可选：`buff_template_data` BSON 文件路径 | 默认查找 `state/client_data/buff_template_data` |
| `ARKSTUDIO_STATE_ROOT` | 可选：状态、缓存与编辑器工程存储目录 | 默认 `ark-battle/state` |
| `ARKSTUDIO_DEPENDENCIES` | 可选：宿主程序与运行时依赖目录 | 默认 `ark-battle/dependencies` |
| `ARK_WINE_BIN` / `ARK_DXMT_DIR` | 仅 Linux / macOS 可选：显式指定 Wine 与 DXMT 路径 | Windows 原生直接运行，完全不需要 Wine |
| `ARK_AUTOCHESS_PUBLIC_BASE_URL` | 可选：卫戍协议联机服务端对外 HTTP(S) 根地址（用于公网/反代） | 默认使用本机局域网 IP 与端口 |
| `ARK_AUTOCHESS_ADVERTISE_HOST` / `ARK_AUTOCHESS_ADVERTISE_TCP_PORT` | 可选：卫戍协议联机对外广播主机名与游戏 TCP 端口 | 默认自动探测局域网 IP 与本地监听端口 |

> **远程扩展包安全提示**：加入他人托管的卫戍协议房间时，若服务端挂载了扩展包，ArkStudio 会在下载和加载前强制弹出安全确认窗口。当前扩展包未做安全沙箱限制，请仅在完全信任服务端或房主时确认加载。

---

## 5. 快速开始

### 路线 A：Windows 用户零依赖便携包（推荐，免装 Python / MSVC / Rust / Node.js）

前提：**只需本机已有正版《明日方舟》PC 客户端目录**（无需安装 Python、Node.js、Rust 或 Visual Studio；如系统未装 VC++ 运行库请安装 Microsoft Visual C++ x64 Redistributable）。

1. 从 GitHub Release 下载 **`arkstudio-<version>-windows-x86_64.zip`** 并解压到任意目录（包内已自带嵌入式 `python/python.exe`、全部 Windows 预编 Python 依赖、`ArkStudioPlayer.exe`、`lz4ak_native.dll` 与地图编辑器前端 `dist/`）；
2. 直接双击根目录的 **`arkstudio-ui.cmd`**，浏览器会自动打开 **Web 环境配置页（`http://127.0.0.1:8766/?setup=1`）**（命令行可使用根目录 `arkstudio.cmd`）；
3. 在页面输入框填入你的《明日方舟》客户端目录（例如 `E:\Games\Arknights`），点击 **「一键自动配置缺失项」**，等待标准 Unity 运行时拉取、客户端初始化、配置表提取与全量 121 套主题/多皮肤极速生成全部变绿即可开始使用。

> 开发者可用 `python ark-battle/tools/build_portable_windows.py --version 0.1.0 --smoke` 一键组装并烟测上述零依赖便携包。

> **Windows 图形渲染说明**：3D 实时预览与交互试玩使用原生 Direct3D 11 渲染，请在本地 Windows 桌面环境运行；若通过 Windows SSH（Session 0 无显示器会话）自动化测试，可使用无渲染 30Hz 战斗模式（`headless=True` / `--nographics`）。

---

### 路线 B：开发者 / AI Agent 从纯源码完整搭建

#### B1. 安装 Python 环境与 `ark-battle` CLI（Python ≥ 3.11）

```powershell
# Windows PowerShell
python -m venv ark-battle\.venv
ark-battle\.venv\Scripts\python.exe -m pip install --upgrade pip
ark-battle\.venv\Scripts\python.exe -m pip install -e ./ark-battle
```

```bash
# Linux / macOS
python3 -m venv ark-battle/.venv
ark-battle/.venv/bin/python -m pip install --upgrade pip
ark-battle/.venv/bin/python -m pip install -e ./ark-battle
```

#### B2. 编译原生 LZ4AK 解码库（需要 Rust `rustc`）

```powershell
# Windows PowerShell
New-Item -ItemType Directory -Force ark-battle\dependencies\lz4ak-native | Out-Null
rustc --edition=2021 -O --crate-type cdylib ark-battle\src\arkstudio\materials\formats\lz4ak_native.rs `
  -o ark-battle\dependencies\lz4ak-native\lz4ak_native.dll
```

```bash
# macOS / Linux（输出后缀分别为 .dylib / .so）
mkdir -p ark-battle/dependencies/lz4ak-native
rustc --edition=2021 -O --crate-type cdylib ark-battle/src/arkstudio/materials/formats/lz4ak_native.rs \
  -o ark-battle/dependencies/lz4ak-native/liblz4ak_native.dylib
```

#### B3. 编译原生宿主 `ArkStudioPlayer.exe`

```powershell
# Windows（原生 MSVC x64 Build Tools，支持 /W4 /WX 零警告编译）
powershell -NoProfile -ExecutionPolicy Bypass -File ark-battle\native\build.ps1 -Python ark-battle\.venv\Scripts\python.exe
```

```bash
# Linux / macOS（clang-cl + lld-link + xwin 交叉编译）
xwin --accept-license splat --output ark-battle/toolchain/xwin
python3 ark-battle/native/build_linux.py
```

#### B4. 获取标准 Unity 运行时、初始化客户端并提取配置表

```powershell
# Windows PowerShell（仅需指向你的正版客户端目录）
$env:ARKSTUDIO_CLIENT_DIR = "E:\Games\Arknights"
$env:PYTHONUTF8 = "1"
ark-battle\.venv\Scripts\python.exe ark-battle\tools\fetch_unity_runtime.py
ark-battle\.venv\Scripts\ark-battle.exe setup --client $env:ARKSTUDIO_CLIENT_DIR --nographics
ark-battle\.venv\Scripts\python.exe ark-battle\tools\extract_client_data.py --client $env:ARKSTUDIO_CLIENT_DIR
ark-battle\.venv\Scripts\python.exe ark-battle\tools\build_theme_packs.py --all --client $env:ARKSTUDIO_CLIENT_DIR
```

#### B5. 构建并启动 Web 平台（地图工坊 / 卫戍协议 / 图鉴 / Wiki，Node.js ≥ 20）

```powershell
cd ark-battle\tools\map_editor\web
npm install
npm run build
cd ..\..\..

$env:PYTHONPATH = "$PWD\ark-battle\tools;$PWD\ark-battle\src"
ark-battle\.venv\Scripts\python.exe -m map_editor.server --host 127.0.0.1 --port 8766
```

如需独立运行无界面卫戍协议联机服务端（支持局域网或公网/反代部署）：

```bash
PYTHONPATH=ark-battle/src ark-battle/.venv/bin/python -m arkbattle.autochess.lan_server \
  --host 0.0.0.0 --port 19100 --http-port 19101 --mode mode_multi_abyss --players 2
```

#### B6. CLI / MCP Server（供 AI Agent 调用）

```bash
ark-battle lookup "爱国者"
ark-battle map list
ark-battle map search-assets --kind enemy --query "源石虫"
ark-battle mcp
```

#### B7. 浏览机制百科（Wiki）与干员蓝图（Operator Blueprint）

```bash
# 战斗机制百科（docs/mechanics）
cd docs/mechanics && npm install && npm run docs:dev

# 干员与 Boss 机制蓝图（apps/operator-blueprint）
# 可先用客户端数据编译 public/data/：
python ark-battle/tools/extract_client_data.py --client "$ARKSTUDIO_CLIENT_DIR"
python apps/operator-blueprint/compiler/compile_blueprints.py --all
python apps/operator-blueprint/compiler/compile_bosses.py
cd apps/operator-blueprint && npm install && npm run dev
```

> **高级可选（仅修改 HLSL 源码重编着色器包时）**：仓库已自带编译好的 `ark-battle/assets/shaders/ark_scene_realtime_lights.ab`，默认无需重编；如需修改 `ark_scene_realtime_lights.hlsl`，可编译 `ark-battle/tools/shader_lab/fxc_mini.cpp` 并运行 `build_shader_ab.py`（自动使用系统/客户端中的 `d3dcompiler_47.dll`，或通过 `ARK_D3DCOMPILER_DLL` 指定）。

---

## 6. 离线自检与安全门禁

```bash
# 地图编辑器 AI 工具集测试
PYTHONPATH=ark-battle/tools:ark-battle/src ark-battle/.venv/bin/python ark-battle/tools/map_editor/test_ai_tools.py

# 地图编辑器后端离线回归测试
PYTHONPATH=ark-battle/tools:ark-battle/src ark-battle/.venv/bin/python ark-battle/tools/map_editor/test_map_editor.py --skip-live

# 发布目录安全/隐私/硬编码路径/禁用二进制/语法全检（自动联动 gitleaks）
ark-battle/.venv/bin/python ark-battle/tools/build_release.py --out . --check-only

# 单独运行 gitleaks 密钥扫描
gitleaks detect --no-git --source . --config .gitleaks.toml
```

---

## 7. 第三方源码许可

- `ark-battle/toolchain/minhook-1.3.4/`：BSD-2-Clause（见 `ark-battle/native/licenses/minhook.txt`）
- `ark-battle/toolchain/nlohmann/`：MIT License
- `ark-battle/toolchain/quickjs-ng/`：MIT License
- `ark-battle/src/arkstudio/materials/formats/lz4ak_native.rs`：LZ4AK 块变换算法改编自 BSD-3-Clause 社区实现
