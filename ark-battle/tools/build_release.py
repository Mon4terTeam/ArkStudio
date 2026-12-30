#!/usr/bin/env python3
"""Build and audit a clean, self-contained public release staging tree for ArkStudio.

Stages the 4 publishable pillars into `<repo>/release/` WITHOUT modifying or deleting any
local workspace files, writes a strictly generic `.gitignore` and root `README.md`, and
runs a Gitleaks-equivalent secret/PII/path/binary/size/syntax gate over every staged file.

Usage:
    ark-battle/.venv/bin/python ark-battle/tools/build_release.py --out release
    ark-battle/.venv/bin/python ark-battle/tools/build_release.py --out release --check-only
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"

# ---------------------------------------------------------------------------
# Generic Release .gitignore (contains ZERO private local workspace filenames)
# ---------------------------------------------------------------------------

RELEASE_GITIGNORE = """# OS & editor junk
.DS_Store
Thumbs.db
*.swp
*.swo
.vscode/
.idea/

# Environment & local secrets
.env
.env.*
!.env.example

# Python
__pycache__/
*.py[cod]
*$py.class
.venv/
venv/
*.egg-info/
.pytest_cache/
.mypy_cache/
.ruff_cache/
/dist/
/build/

# Node / Web frontends / VitePress
node_modules/
**/dist/
.vitepress/cache/
.vitepress/dist/
*.tsbuildinfo

# Native C++ / Rust build artifacts
ark-battle/native/build-linux/
ark-battle/native/build/
*.obj
*.o
*.pdb
*.ilk
*.exp
*.lib
*.exe
*.dll
*.so
*.dylib

# Runtime state, Wine prefixes, caches, exports & external SDKs
ark-battle/state/
ark-battle/.state/
ark-battle/dependencies/
ark-battle/exports/
ark-battle/wineprefix/
ark-battle/wineprefixes/
ark-battle/toolchain/xwin/
ark-battle/data/resources.sqlite

# Extracted official game data (bring your own client — never commit)
docs/mechanics/assets/
apps/operator-blueprint/public/data/
*.log
*.lock
"""

# ---------------------------------------------------------------------------
# Gitleaks Config (extends default rules; only allowlists verified Arknights IDs)
# ---------------------------------------------------------------------------

RELEASE_GITLEAKS_TOML = """title = "ArkStudio Release Gitleaks Config"

[extend]
useDefault = true

[[allowlists]]
description = "Arknights 2.8.01 game-data keys (enemy/char/trap/skill/buff/effect IDs) matched only by generic-api-key heuristics"
regexTarget = "match"
regexes = [
    '''(?i)(?:_?effect_?key|override_effect_key|override_key|buff_?key|prefab_?key|_cardKey|characterKey|OverridePrefabKey)["']?\\s*[:=]{1,3}\\s*["'][a-z0-9_]+["']''',
    '''(?i)\\b[a-z0-9_]*key["']?\\s*[:=]{1,3}\\s*["'](?:enemy|char|trap|token|skchr|act\\d+|crisisv2_|hiddenuaghst_|p2_)[a-z0-9_]+["']''',
    '''(?i)\\bcatalog_key["']?\\s*:\\s*["']\\d{2}-\\d{2}-\\d{2}-\\d{2}-\\d{2}-\\d{2}-[0-9a-f]+--[0-9a-f]+["']''',
]
"""

# ---------------------------------------------------------------------------
# Root Release README.md (Pure Chinese, AI-Agent First)
# ---------------------------------------------------------------------------

RELEASE_README = r"""# ArkStudio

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
"""

# ---------------------------------------------------------------------------
# Staging rules
# ---------------------------------------------------------------------------

IGNORED_DIR_NAMES = {
    "__pycache__",
    "node_modules",
    ".git",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

IGNORED_FILE_NAMES = {
    ".DS_Store",
    "Thumbs.db",
    "resources.sqlite",
    "fxc_mini.exe",
}

# Strictly required schema/catalog/seed files under ark-battle/data/
ARK_BATTLE_DATA_FILES = (
    "action_nodes_schema.json",
    "enums_schema.json",
    "crisis_contracts_catalog.json",
    "test_arena_level.json",
    "operators_catalog.jsonl",
    "enemies_catalog.jsonl",
    "skin_user_decisions.json",
    "historical_ab_manifest.json",
)

# Text sanitizations applied ONLY to staged copies in release/docs/mechanics/
# (never mutates the user's original workspace files).
DOC_RELEASE_REPLACEMENTS: dict[str, list[tuple[str, str]]] = {
    "docs/mechanics/CONTRIBUTING.md": [
        (
            "| **参考线索（非权威）** | [reference/arkrogue/](assets/reference/arkrogue)、[reference/BenaProtractor/](assets/reference/BenaProtractor)、[reference/prts/pages/](assets/reference/prts/pages) | 仅作术语线索与待证假设 | **严禁直接作为结论来源**；若与客户端冲突，记录差异并以客户端为准 |",
            "| **参考线索（非权威）** | 外部社区资料、计算器与 PRTS Wiki | 仅作术语线索与待证假设 | **严禁直接作为结论来源**；若与客户端冲突，记录差异并以客户端为准 |",
        ),
        (
            "> - 工作区根目录的旧版 `dump.cs`（298,306 方法）与 [ArkFramework/docs/AttributePanel.md](assets/legacy_docs/AttributePanel.md) 中的旧地址来自不同构建版本。",
            "> - 旧版本 `dump.cs`（298,306 方法）与历史实测文档中的旧 RVA 地址来自不同构建版本，不可直接混用。",
        ),
        (
            "| `[已有运行时实测]` | 已有实机探针记录佐证（如 `ArkFramework/docs/*`） | 引用实测文档路径与对应章节，并注明是否已与 `2.8.01` 静态代码交叉验证 |",
            "| `[已有运行时实测]` | 已有实机探针记录佐证 | 引用实测记录与对应章节，并注明是否已与 `2.8.01` 静态代码交叉验证 |",
        ),
        (
            "| `[线索待核验]` | 来自 PRTS / BenaProtractor / arkrogue 的假设 | 明确标注来源与待核验的目标类/方法，**不得写成既成事实** |",
            "| `[线索待核验]` | 来自 PRTS 或外部社区资料的假设 | 明确标注来源与待核验的目标类/方法，**不得写成既成事实** |",
        ),
    ],
    "docs/mechanics/PROGRESS.md": [
        (
            "- `2026-12-16`：完成工作区摸底、克隆 `arkrogue` 与 `BenaProtractor`、构建限资源 `.i64` 数据库、建立 `docs/mechanics/` 文档框架与 10 大核心战斗模块架构拆解。",
            "- `2026-12-16`：完成逆向基线摸底、建立 `docs/mechanics/` 文档框架与 10 大核心战斗模块架构拆解。",
        ),
    ],
    "docs/mechanics/RUNTIME_BLOCKERS.md": [
        (
            "（参考 [battle-axis.md](assets/reference/arkrogue/docs/development/battle-axis.md)）",
            "（涉及渲染帧与 `FixedUpdate` 帧轴边界时序）",
        ),
    ],
}


def _copy_tree_filtered(
    src: Path,
    dst: Path,
    *,
    exclude_rel_prefixes: tuple[str, ...] = (),
    exclude_predicate: Callable[[Path, str], bool] | None = None,
) -> int:
    """Copy a directory tree while skipping ignored directories, files, and symlinks."""
    if not src.is_dir():
        raise FileNotFoundError(f"Expected source directory does not exist: {src}")
    copied = 0
    for root, dirs, files in os.walk(src, followlinks=False):
        root_path = Path(root)
        rel_root = root_path.relative_to(src).as_posix()
        if rel_root == ".":
            rel_root = ""

        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in IGNORED_DIR_NAMES:
                continue
            child = root_path / d
            if child.is_symlink():
                continue
            rel_child = f"{rel_root}/{d}" if rel_root else d
            if any(rel_child == p or rel_child.startswith(p + "/") for p in exclude_rel_prefixes):
                continue
            if exclude_predicate and exclude_predicate(child, rel_child):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        out_dir = dst / rel_root if rel_root else dst
        out_dir.mkdir(parents=True, exist_ok=True)

        for fname in sorted(files):
            if fname in IGNORED_FILE_NAMES or fname.startswith("._") or fname.endswith((".pyc", ".pyo", ".obj", ".pdb", ".tsbuildinfo")):
                continue
            src_file = root_path / fname
            if src_file.is_symlink():
                continue
            rel_file = f"{rel_root}/{fname}" if rel_root else fname
            if any(rel_file == p or rel_file.startswith(p + "/") for p in exclude_rel_prefixes):
                continue
            if exclude_predicate and exclude_predicate(src_file, rel_file):
                continue
            shutil.copy2(src_file, out_dir / fname)
            copied += 1
    return copied


def _copy_file(src: Path, dst: Path) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.suffix.lower() in {".cmd", ".bat"}:
        raw = src.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"\r\n")
        dst.write_bytes(raw)
    else:
        shutil.copy2(src, dst)
    return 1


def _stage_custom_specs(src_root: Path, dst_root: Path, *, skip_prefix: tuple[str, ...] = ()) -> int:
    """Copy only pure-text specs, compiled JSONs, and JS scripts (zero copyrighted Spine/PNG assets)."""
    if not src_root.is_dir():
        return 0
    copied = 0
    dst_root.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_root.iterdir()):
        if item.is_file() and item.name.endswith((".spec.json", ".compiled.json")):
            if any(item.name.startswith(pref) for pref in skip_prefix):
                continue
            copied += _copy_file(item, dst_root / item.name)
    scripts_src = src_root / "scripts"
    if scripts_src.is_dir():
        copied += _copy_tree_filtered(
            scripts_src,
            dst_root / "scripts",
            exclude_predicate=lambda p, rel: any(p.name.startswith(pref) for pref in skip_prefix),
        )
    return copied


def build_release(out_dir: Path) -> dict[str, int]:
    """Recreate `out_dir` cleanly from the 4 publishable pillars."""
    out_dir = out_dir.resolve()
    if out_dir == REPO_ROOT or REPO_ROOT.is_relative_to(out_dir):
        raise ValueError(f"Refusing to overwrite repository root or parent: {out_dir}")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}

    # 1. Standard AI Skills (.agents/skills/) & Root Windows Portable Launchers
    counts["skills"] = _copy_tree_filtered(
        REPO_ROOT / ".agents" / "skills",
        out_dir / ".agents" / "skills",
    )
    for launcher_name in ("arkstudio.cmd", "arkstudio-ui.cmd"):
        launcher_src = REPO_ROOT / launcher_name
        if launcher_src.is_file():
            _copy_file(launcher_src, out_dir / launcher_name)

    # 2. ArkStudio Core (ark-battle/)
    ab_dst = out_dir / "ark-battle"
    ab_count = 0
    ab_count += _copy_file(ARK_BATTLE_ROOT / "pyproject.toml", ab_dst / "pyproject.toml")
    if (ARK_BATTLE_ROOT / "start_windows.bat").is_file():
        ab_count += _copy_file(ARK_BATTLE_ROOT / "start_windows.bat", ab_dst / "start_windows.bat")
    ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "bin", ab_dst / "bin")
    ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "src", ab_dst / "src")
    ab_count += _copy_tree_filtered(
        ARK_BATTLE_ROOT / "native",
        ab_dst / "native",
        exclude_rel_prefixes=("build-linux", "build"),
    )
    for vendor in ("minhook-1.3.4", "nlohmann", "quickjs-ng"):
        vendor_src = ARK_BATTLE_ROOT / "toolchain" / vendor
        if vendor_src.is_dir():
            ab_count += _copy_tree_filtered(
                vendor_src,
                ab_dst / "toolchain" / vendor,
                exclude_rel_prefixes=("docs", "tests") if vendor == "quickjs-ng" else (),
            )
    ab_count += _copy_tree_filtered(
        ARK_BATTLE_ROOT / "tools",
        ab_dst / "tools",
        exclude_rel_prefixes=("map_editor/web/node_modules", "map_editor/web/dist"),
    )
    ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "schemas", ab_dst / "schemas")
    if (ARK_BATTLE_ROOT / "packs").is_dir():
        ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "packs", ab_dst / "packs")
    ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "docs", ab_dst / "docs")
    ab_count += _copy_tree_filtered(ARK_BATTLE_ROOT / "examples", ab_dst / "examples")

    shader_ab = ARK_BATTLE_ROOT / "assets" / "shaders" / "ark_scene_realtime_lights.ab"
    if shader_ab.is_file():
        ab_count += _copy_file(shader_ab, ab_dst / "assets" / "shaders" / shader_ab.name)

    for data_file in ARK_BATTLE_DATA_FILES:
        src_df = ARK_BATTLE_ROOT / "data" / data_file
        if src_df.is_file():
            ab_count += _copy_file(src_df, ab_dst / "data" / data_file)

    demo_projects_src = ARK_BATTLE_ROOT / "data" / "demo_projects"
    if demo_projects_src.is_dir():
        ab_count += _copy_tree_filtered(
            demo_projects_src,
            ab_dst / "data" / "demo_projects",
        )

    theme_meta_src = ARK_BATTLE_ROOT / "data" / "theme_build_meta"
    if theme_meta_src.is_dir():
        ab_count += _copy_tree_filtered(
            theme_meta_src,
            ab_dst / "data" / "theme_build_meta",
        )

    # Full custom demo operators & bosses (including char_custom_test1, assets/, exports/, scripts/)
    if (ARK_BATTLE_ROOT / "custom_units").is_dir():
        ab_count += _copy_tree_filtered(
            ARK_BATTLE_ROOT / "custom_units",
            ab_dst / "custom_units",
        )
    if (ARK_BATTLE_ROOT / "custom_enemies").is_dir():
        ab_count += _copy_tree_filtered(
            ARK_BATTLE_ROOT / "custom_enemies",
            ab_dst / "custom_enemies",
        )
    counts["ark-battle"] = ab_count

    # 3. Combat Mechanics Wiki (docs/mechanics/)
    counts["wiki"] = _copy_tree_filtered(
        REPO_ROOT / "docs" / "mechanics",
        out_dir / "docs" / "mechanics",
        exclude_rel_prefixes=("assets", ".vitepress/cache", ".vitepress/dist"),
    )
    for rel_doc, reps in DOC_RELEASE_REPLACEMENTS.items():
        doc_path = out_dir / rel_doc
        if doc_path.is_file():
            txt = doc_path.read_text("utf-8")
            for old, new in reps:
                txt = txt.replace(old, new)
            doc_path.write_text(txt, encoding="utf-8")

    # 4. Operator Blueprint App (apps/operator-blueprint/)
    counts["operator-blueprint"] = _copy_tree_filtered(
        REPO_ROOT / "apps" / "operator-blueprint",
        out_dir / "apps" / "operator-blueprint",
        exclude_rel_prefixes=("public/data", "dist"),
    )

    # 5. Root .gitignore, .gitleaks.toml & README.md
    (out_dir / ".gitignore").write_text(RELEASE_GITIGNORE, encoding="utf-8")
    (out_dir / ".gitleaks.toml").write_text(RELEASE_GITLEAKS_TOML, encoding="utf-8")
    (out_dir / "README.md").write_text(RELEASE_README, encoding="utf-8")
    counts["root"] = 3

    return counts


# ---------------------------------------------------------------------------
# Strict Gitleaks-Equivalent Security, PII, Path, Binary & Syntax Audit Gate
# ---------------------------------------------------------------------------

SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS Access Key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub Token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("OpenAI/Anthropic Key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,}\b")),
    ("Google API Key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("Slack Token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b")),
    ("Private Key Block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    (
        "Hardcoded Secret Assignment",
        re.compile(
            r"""(?i)\b(?:api_key|apikey|secret_key|access_token|private_key|client_secret|db_password)\s*[:=]\s*["'][A-Za-z0-9/+=._-]{16,}["']"""
        ),
    ),
    (
        "Private LAN IP",
        re.compile(r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"),
    ),
)

PII_AND_LEAK_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Personal Username", re.compile(r"cs\.yang|yangchengshuo|biasmoe", re.IGNORECASE)),
    ("macOS Absolute User Path", re.compile(r"/Users/[A-Za-z0-9._-]+")),
    ("Windows Absolute User Path", re.compile(r"C:\\\\?Users\\\\?[A-Za-z0-9._-]+", re.IGNORECASE)),
    ("Personal Client Channel", re.compile(r"china-bilibili", re.IGNORECASE)),
    ("Private Reference Repo", re.compile(r"\barkrogue\b|\bArkFramework\b", re.IGNORECASE)),
    (
        "Private Workspace Filename",
        re.compile(r"MIGRATION_HANDOFF|pack_agy_session|DYNAMIC_ANALYSIS_NEEDS|CUSTOM_OPERATOR_DRAFT"),
    ),
)

FORBIDDEN_EXTENSIONS = {
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".pdb",
    ".obj",
    ".o",
    ".lib",
    ".a",
    ".mp4",
    ".mov",
    ".i64",
    ".idb",
    ".sqlite",
    ".db",
    ".skel",
    ".atlas",
    ".ab",
}

ALLOWLISTED_BINARY_RELPATHS = {
    "ark-battle/assets/shaders/ark_scene_realtime_lights.ab",
}

ALLOWLISTED_CUSTOM_ASSET_PREFIXES = (
    "ark-battle/custom_units/",
    "ark-battle/custom_enemies/",
)
ALLOWLISTED_CUSTOM_ASSET_EXTS = {".skel", ".atlas"}

# Skip self-matching patterns inside this audit script itself
SELF_AUDIT_ALLOWLIST_RELPATHS = {
    "ark-battle/tools/build_release.py",
}

MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB


def _is_probably_text(data: bytes) -> bool:
    if not data:
        return True
    return b"\x00" not in data[:8192]


def verify_release(out_dir: Path) -> list[str]:
    """Audit every file in `out_dir`; returns list of violation messages (empty == PASS)."""
    out_dir = out_dir.resolve()
    violations: list[str] = []
    py_files_to_compile: list[Path] = []

    for root, dirs, files in os.walk(out_dir, followlinks=False):
        root_path = Path(root)
        rel_root = root_path.relative_to(out_dir).as_posix()
        if rel_root == ".":
            rel_root = ""

        for d in list(dirs):
            if d == ".git" and rel_root == "":
                dirs.remove(d)
                continue
            if d in {".git", "node_modules", ".venv", "__pycache__"}:
                rel_d = f"{rel_root}/{d}" if rel_root else d
                violations.append(f"[FORBIDDEN_DIR] {rel_d}")

        for fname in files:
            fpath = root_path / fname
            rel_path = f"{rel_root}/{fname}" if rel_root else fname

            if fpath.is_symlink():
                violations.append(f"[SYMLINK] {rel_path}")
                continue
            if fname in {".DS_Store", "Thumbs.db"} or (fname.startswith(".env") and fname != ".env.example"):
                violations.append(f"[FORBIDDEN_FILE] {rel_path}")
                continue

            ext = fpath.suffix.lower()
            is_allowed_custom_asset = (
                ext in ALLOWLISTED_CUSTOM_ASSET_EXTS
                and rel_path.startswith(ALLOWLISTED_CUSTOM_ASSET_PREFIXES)
            )
            if (
                ext in FORBIDDEN_EXTENSIONS
                and rel_path not in ALLOWLISTED_BINARY_RELPATHS
                and not is_allowed_custom_asset
            ):
                violations.append(f"[FORBIDDEN_BINARY] {rel_path} (ext={ext})")
                continue

            size = fpath.stat().st_size
            if size > MAX_FILE_BYTES:
                violations.append(f"[OVERSIZED] {rel_path} ({size / (1024 * 1024):.2f} MB > 5 MB)")

            # Collect ark-battle Python files for syntax validation
            if ext == ".py" and rel_path.startswith(("ark-battle/src/", "ark-battle/tools/", "apps/operator-blueprint/compiler/")):
                py_files_to_compile.append(fpath)

            raw = fpath.read_bytes()
            if not _is_probably_text(raw):
                continue
            if rel_path in SELF_AUDIT_ALLOWLIST_RELPATHS:
                continue

            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", errors="ignore")

            is_vendored = rel_path.startswith("ark-battle/toolchain/")

            for rule_name, pattern in SECRET_RULES:
                m = pattern.search(text)
                if m:
                    # Ignore RFC 5737 / documentation placeholder examples in vendor tests
                    if is_vendored and rule_name == "Private LAN IP":
                        continue
                    line_no = text.count("\n", 0, m.start()) + 1
                    violations.append(f"[SECRET:{rule_name}] {rel_path}:{line_no} -> {m.group(0)[:60]!r}")

            if not is_vendored:
                for rule_name, pattern in PII_AND_LEAK_RULES:
                    m = pattern.search(text)
                    if m:
                        line_no = text.count("\n", 0, m.start()) + 1
                        violations.append(f"[LEAK:{rule_name}] {rel_path}:{line_no} -> {m.group(0)[:60]!r}")

    # Syntax-check all staged Python files (writes bytecode nowhere: doraise=True with temp? Use compile())
    for pyf in py_files_to_compile:
        try:
            source = pyf.read_text("utf-8")
            compile(source, str(pyf), "exec")
        except SyntaxError as exc:
            rel_path = pyf.relative_to(out_dir).as_posix()
            violations.append(f"[PY_SYNTAX] {rel_path}:{exc.lineno}: {exc.msg}")

    # Run real `gitleaks` CLI if installed on PATH
    gitleaks_bin = shutil.which("gitleaks")
    if gitleaks_bin:
        gl_cmd = [gitleaks_bin, "detect", "--no-git", "--source", str(out_dir), "--redact"]
        cfg_file = out_dir / ".gitleaks.toml"
        if cfg_file.is_file():
            gl_cmd.extend(["--config", str(cfg_file)])
        proc = subprocess.run(gl_cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            summary = (proc.stderr or proc.stdout or "").strip().splitlines()
            tail = " | ".join(summary[-5:]) if summary else f"exit={proc.returncode}"
            violations.append(f"[GITLEAKS] gitleaks detect failed: {tail}")

    return violations


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            total += (Path(root) / f).stat().st_size
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build & audit a clean public ArkStudio release directory.")
    parser.add_argument("--out", default="release", help="Output release staging directory (default: ./release)")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Run the security/PII/binary/syntax audit gate on --out without rebuilding it.",
    )
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = (REPO_ROOT / out_dir).resolve()

    if not args.check_only:
        counts = build_release(out_dir)
        total_files = sum(counts.values())
        total_mb = _dir_size_bytes(out_dir) / (1024 * 1024)
        print(f"[release] Staged {total_files} files ({total_mb:.2f} MB) into {out_dir}")
        for k, v in counts.items():
            print(f"  - {k}: {v} files")

    violations = verify_release(out_dir)
    if violations:
        print(f"[release] GATE FAILED with {len(violations)} violation(s):", file=sys.stderr)
        for v in violations[:80]:
            print(f"  ! {v}", file=sys.stderr)
        if len(violations) > 80:
            print(f"  ... and {len(violations) - 80} more.", file=sys.stderr)
        return 1

    print(f"[release] GATE PASSED: 0 secrets, 0 PII/path leaks, 0 forbidden binaries, 0 Python syntax errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
