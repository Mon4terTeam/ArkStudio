# 明日方舟核心战斗机制进度看板

> 更新时间：2026-12-16
> 基线版本：Client `2.8.01` / Hotupdate `26-12-04`（Data `80.2.0`）
> 状态流转：`planned` → `in_progress` → `draft` → `verified`（或 `blocked_runtime`）

---

## 1. 知识库基础设施状态

| 组件 | 路径 / 产物 | 状态 | 备注 |
|---|---|---|---|
| 本地 Wiki 站点 | [index.md](index.md)、[README.md](README.md)、`.vitepress/config.mts` | `ready` | VitePress 1.6.4 + 16 张自绘 SVG 流程图 + MathJax + 本地全文检索 |
| 协作规范与基线锁 | [CONTRIBUTING.md](CONTRIBUTING.md) | `ready` | 证据分级、`2.8.01` 权威路径、工具 CLI、`.i64` 独占锁与多 Agent 协议 |
| 术语表 | [GLOSSARY.md](GLOSSARY.md) | `ready` | 核心概念、C# 标识符、常用属性槽、5 种元素敌我双表、官方 `ba.*` 映射与引擎缩写 |
| PRTS 对照总报告 | [PRTS_COVERAGE.md](PRTS_COVERAGE.md)（本地 47 篇 [reference/prts/pages/](assets/reference/prts/pages)） | `ready` | 10 模块全量 544 条有效核心机制逐条比对、158 函数深度补全与 13 项 PRTS 错漏纠偏 |
| 运行时阻塞台账 | [RUNTIME_BLOCKERS.md](RUNTIME_BLOCKERS.md) | `ready` | 登记 `RB-001`（肉鸽服务端）、`RB-002`（线上 Hotfix）、`RB-003`（Unity 帧边界） |
| 逆向底座资产 | [dump.cs](assets/il2cpp/dump.cs)、`GameAssembly.dll.i64`、[client_data/](assets/client_data) | `ready` | 309,050 方法 / 370,509 IDA 函数 / 62 表 + 394 Lua + 18 MB BSON；已 Hex-Rays 实证 **370+** 核心函数 |

---

## 2. 机制词条（`guides/`）

| 机制词条 | 文档路径 | 关联模块 | 状态 | 备注 |
|---|---|---|---|---|
| 单帧执行序、攻速帧取整与普攻打断 | [frame-timing-and-attack-rhythm.md](guides/frame-timing-and-attack-rhythm.md) | [01](core/01-frame-loop-and-math.md) · [04](core/04-buff-and-action-nodes.md) · [06](core/06-entity-skill-and-sp.md) | **`verified`** | 2 路 `flash` 静态取证 + 主控 81 函数 Hex-Rays 实证完成 |
| 伤害、治疗、护盾屏障与元素损伤全管线 | [damage-heal-and-element-pipeline.md](guides/damage-heal-and-element-pipeline.md) | [02](core/02-attributes-and-panel.md) · [03](core/03-damage-heal-and-element.md) | `planned` | 含算例与敌我元素爆发实证 |
| Buff 生命周期、事件总线与覆盖仲裁 | [buff-events-and-override-rules.md](guides/buff-events-and-override-rules.md) | [04](core/04-buff-and-action-nodes.md) | `planned` | 含常见同名状态 BSON 实证 |
| 异常状态、抵抗免疫与状态机打断 | [abnormal-states-and-resistance.md](guides/abnormal-states-and-resistance.md) | [05](core/05-abnormal-and-resistance.md) · [06](core/06-entity-skill-and-sp.md) · [BSON 模板](catalogs/bson-common-templates.md) | **`verified`** | 17/17 纯异常修饰器全量掩码、`DOZE>STUN>FROZEN`、累积免疫与自解控制闭环 |
| 可选性、索敌仇恨、盲区视野与弹道 | [targeting-range-and-projectiles.md](guides/targeting-range-and-projectiles.md) | [07](core/07-selector-range-projectile.md) | `planned` | 含高阶选择器 Tie-Breaker 与弹道子类 |
| 地图、SPFA、移动、阻挡与推拉物理 | [movement-block-and-shift-physics.md](guides/movement-block-and-shift-physics.md) | [08](core/08-map-spfa-move-and-block.md) | `planned` | 含防穿角、阻挡重平衡与掉坑算例 |
| 待部署区、费用、波次与代理重放 | [cost-respawn-wave-and-replay.md](guides/cost-respawn-wave-and-replay.md) | [09](core/09-deck-cost-wave-replay.md) | `planned` | 含再部署加费算例与代理自愈机制 |

---

## 3. 核心模块文档（`core/`，10/10 `verified`）

| 编号 | 模块简报 | 文档路径 | 波次 | 状态 | 负责人 / 模型 | 静态证实度 | 关联旧文档 |
|---:|---|---|---|---|---|---|---|
| `01` | 帧循环、定点数与 RNG | [01-frame-loop-and-math.md](core/01-frame-loop-and-math.md) | Wave 1 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | — |
| `02` | 属性系统与面板四乘区 | [02-attributes-and-panel.md](core/02-attributes-and-panel.md) | Wave 1 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | [AttributePanel.md](assets/legacy_docs/AttributePanel.md) |
| `03` | 伤害、治疗与元素损伤 | [03-damage-heal-and-element.md](core/03-damage-heal-and-element.md) | Wave 1 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | — |
| `04` | Buff 容器与 ActionNode | [04-buff-and-action-nodes.md](core/04-buff-and-action-nodes.md) | Wave 2 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | [BuffSystem.md](assets/legacy_docs/BuffSystem.md) |
| `05` | 异常状态与抵抗免疫 | [05-abnormal-and-resistance.md](core/05-abnormal-and-resistance.md) | Wave 2 | `verified` | flash + Neon | 100%（Hex-Rays + metadata 证实） | — |
| `06` | 实体、能力、技能与 SP | [06-entity-skill-and-sp.md](core/06-entity-skill-and-sp.md) | Wave 2 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | — |
| `07` | 可选性、选择器、范围与弹道 | [07-selector-range-projectile.md](core/07-selector-range-projectile.md) | Wave 2 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | — |
| `08` | 地图、SPFA、移动、阻挡与位移 | [08-map-spfa-move-and-block.md](core/08-map-spfa-move-and-block.md) | Wave 3 | `verified` | flash + Neon | 100%（Hex-Rays + `.rdata` 证实） | — |
| `09` | 待部署区、费用、波次与代理 | [09-deck-cost-wave-replay.md](core/09-deck-cost-wave-replay.md) | Wave 3 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | — |
| `10` | 全局 Buff、环境系统与符文 | [10-global-buff-and-runes.md](core/10-global-buff-and-runes.md) | Wave 3 | `verified` | flash + Neon | 100%（Hex-Rays 证实） | [RogueBattleBuffPipeline.md](assets/legacy_docs/RogueBattleBuffPipeline.md) |

---

## 4. 模板词典与模式差异（`catalogs/`、`modes/`）

- **模板与组件词典（[catalogs/README.md](catalogs/README.md)）**：[buff-keys-reference.md](catalogs/buff-keys-reference.md)（**`verified`**，`buff_table.json` 全量 115 条 + 命名差异速查）、[bson-common-templates.md](catalogs/bson-common-templates.md)（**`verified`**，18 MB BSON + `ep_breakbuff_table` + 16 个核心 ActionNode 实证）；[action-nodes-top.md](catalogs/action-nodes-top.md)、[projectiles-and-selectors.md](catalogs/projectiles-and-selectors.md)、[skill-subclasses.md](catalogs/skill-subclasses.md)（`planned`）。
- **特殊模式覆写（[modes/README.md](modes/README.md)）**：[roguelike.md](modes/roguelike.md)、[sandbox-v3.md](modes/sandbox-v3.md)、[legion.md](modes/legion.md)、[autochess.md](modes/autochess.md)（均 `planned`）。

---

## 5. 交接与变更日志

- `2026-12-16`：完成逆向基线摸底、建立 `docs/mechanics/` 文档框架与 10 大核心战斗模块架构拆解。
- `2026-12-16`：**Wave 1–3（模块 01–10 逆向简报）全部完成并升级至 `verified`**：累计 10 个 `flash` 子代理并行静态提取 + 主控（Neon）分批完成 214+ 函数 Hex-Rays 核实。
- `2026-12-16`：**全量 10 模块 PRTS 深度对照与缺口反编译补全完成**：归档 47 篇战斗词条、拆解 544 条原子机制、主控串行补全 **158 个**新增缺口函数（全库累计 **370+** Hex-Rays 函数），纠偏 13 项 PRTS 错漏与 2 处我方初版缺陷，产出 [PRTS_COVERAGE.md](PRTS_COVERAGE.md)。
- `2026-12-16`：**建立权威术语与易混淆辨析表 [GLOSSARY.md](GLOSSARY.md)**：梳理 17 组高频易混术语、易错属性槽、5 种元素敌我双表及 67 条官方 `ba.*` 映射。
- `2026-12-16`：**调整文档库目录结构并完成首篇专题词条 [frame-timing-and-attack-rhythm.md](guides/frame-timing-and-attack-rhythm.md)**：将旧 `README.md` 拆分为主页 [README.md](README.md) 与协作规范 [CONTRIBUTING.md](CONTRIBUTING.md)；保留既有 10 篇模块文档于 [core/](core/README.md)；新建 `guides/`、`catalogs/`、`modes/` 目录；通过 2 路 `flash` 静态取证 + 81 个核心函数 Hex-Rays 反编译，补全单帧 16 步执行序、`PriorityQueue<BObject>` 有序列表实证、`IsOnFirstCastFrame` +1 帧与满帧动画接力双轨公式、Spine 逻辑帧推进与 `isAdditionalFrame` 合并跳帧、打断/形态切换冷却规则及暂停同步部署，并清理 `core/01` 残留的 4 处旧注释。
- `2026-12-16`：**完成可分享资产自包含打包与 BSON 模板 / 异常状态机两项专题实证**：将 183 MB 可分享静态证据资产（`dump.cs`、10 张核心 JSON 表、`buff_template_data` BSON、明文 Lua、工具与 48 篇 PRTS 归档）拷贝至 `docs/mechanics/assets/` 并全量改写 251 条内部链接实现零外链自包含；通过 2 路 `flash` 静态取证 + 主控 73 个核心函数 Hex-Rays 反编译，完成 [bson-common-templates.md](catalogs/bson-common-templates.md) 与 [abnormal-states-and-resistance.md](guides/abnormal-states-and-resistance.md)，同步补全 [core/05](core/05-abnormal-and-resistance.md) 全部遗留 `[线索待核验]` 项，并将文档正文统一整理为平铺直叙的 Wiki 文风。
- `2026-12-16`：**完成 VitePress Wiki 站点搭建与常见 Buff ↔ 内部键名对照表**：新增 [buff-keys-reference.md](catalogs/buff-keys-reference.md)（全量 115 条 `buff_table.json` + 反直觉键名速查 + 常用 BSON 模板索引），配置 VitePress 1.6.4（中文全文检索、Mermaid、MathJax、宽表样式、排除 `assets/` 打包）并通过全量静态构建验证。
