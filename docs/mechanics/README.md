# 明日方舟wiki

> 基线版本：PC 国服 `2.8.01`（`GameAssembly.dll`）+ 热更 `26-12-04`（数据 `80.2.0`）
> 所有机制结论均以客户端反编译代码与原生配置数据为准，不修改游戏客户端。

---

## 快速索引

| 检索目标 | 入口文档 |
|---|---|
| 术语表与官方 `ba.*` 词条对照 | [GLOSSARY.md](GLOSSARY.md) |
| 常见 Buff 与内部键名对照表（`buff_table` 全量 115 条） | [catalogs/buff-keys-reference.md](catalogs/buff-keys-reference.md) |
| 核心战斗机制百科词条（规则、公式与算例） | [guides/README.md](guides/README.md) |
| 通用战斗 BSON 模板与引擎节点词典 | [catalogs/README.md](catalogs/README.md) |
| 10 大战斗模块逆向简报、枚举全表与 RVA 索引 | [core/README.md](core/README.md) |
| 核心战斗架构依赖图 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| PRTS 百科词条覆盖度与差异纠偏记录 | [PRTS_COVERAGE.md](PRTS_COVERAGE.md) |
| 需运行时或服务端确认的阻塞项台账 | [RUNTIME_BLOCKERS.md](RUNTIME_BLOCKERS.md) |
| 随库打包的静态证据资产（`dump.cs`、配置表、BSON、Lua） | [assets/README.md](assets/README.md) |
| 整体进度看板与逆向协作规范 | [PROGRESS.md](PROGRESS.md) · [CONTRIBUTING.md](CONTRIBUTING.md) |

---

## 本地浏览 Wiki（VitePress）

本目录自带独立的 VitePress 站点配置（含中文全文检索、自绘 SVG 架构流程图与 MathJax 公式渲染），不包含外部路径依赖：

```bash
# 在 docs/mechanics/ 目录下执行（推荐 pnpm 或 npm）
pnpm install
pnpm run docs:dev     # 本地开发预览
pnpm run docs:build   # 构建静态站点至 .vitepress/dist/
```

---

## 目录结构

```text
docs/mechanics/
├── README.md                  # 总入口与目录索引
├── GLOSSARY.md                # 术语表与官方 ba.* 词条对照
├── ARCHITECTURE.md            # 核心战斗 10 模块架构图与类地图
├── PROGRESS.md                # 文档与逆向进度看板
├── PRTS_COVERAGE.md           # PRTS 47 篇战斗词条对照与纠偏汇总
├── RUNTIME_BLOCKERS.md        # 运行时/服务端/引擎层阻塞项台账
├── CONTRIBUTING.md            # 版本基线、证据分级、查询工具与协作规范
│
├── guides/                    # 机制词条（规则、公式与算例）
│   ├── README.md
│   ├── GUIDE_TEMPLATE.md
│   ├── frame-timing-and-attack-rhythm.md
│   └── abnormal-states-and-resistance.md
│
├── catalogs/                  # 通用 BSON 模板与引擎积木词典
│   ├── README.md
│   ├── buff-keys-reference.md
│   └── bson-common-templates.md
│
├── core/                      # 10 大核心模块逆向简报、枚举与 RVA 底座
│   ├── README.md
│   ├── BRIEF_TEMPLATE.md
│   └── 01..10-*.md
│
├── modes/                     # 特殊玩法模式覆写（集成战略/生息演算/保全派驻等）
│   └── README.md
│
├── diagrams/                  # 16 张自绘 SVG 架构与流程图
│
└── assets/                    # 随库静态证据资产（约 183 MB，零外链依赖）
    └── README.md
```
