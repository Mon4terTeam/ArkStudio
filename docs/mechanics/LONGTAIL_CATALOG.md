---
title: 能力组件与环境管理器速查表
description: 明日方舟 Client 2.8.01 全量 295 个 Torappu.Battle.Abilities 能力组件与 80 个 GlobalEnvSystem.EnvManager 环境管理器速查表，含中文摘要、核心字段、关联关卡与 RVA 定位
aside: false
---

# 能力组件与环境管理器速查表

<p class="wiki-meta-note">基线：Client 2.8.01 / Hotupdate 26-12-04（Data 80.2.0）</p>

本页收录 `Torappu.Battle.Abilities` 全部 `295` 个具体能力组件与 `GlobalEnvSystem.EnvManager` 全部 `80` 个环境管理器，提供中文摘要、核心字段、关联关卡与偏移定位。支持按类名、摘要、字段、关卡代号或 RVA 多关键词检索（示例：`?q=Checker`、`?tab=env&q=PV-ST-1`）。

<LongtailCatalog />

---

## 索引说明

- **数据来源**：只读提取自 `assets/il2cpp/dump.cs`、`assets/client_data/stage_table.json` 与 `public/data/id-lookup.json`（提取脚本：`assets/scripts/generate_longtail_catalog.py`，静态数据：`/data/longtail-catalog.json`）。
- **收录口径**：`能力组件 Abilities` 覆盖 `Torappu.Battle.Abilities` 命名空间下全部 `295` 个具体类（排除 `13` 个抽象基类）；`环境管理器 EnvManager` 覆盖全部 `80` 个继承自 `GlobalEnvSystem.EnvManager`（含 `PeriodicTriggerManager`、`EnvSelectorManager` 及其子类）的具体类。
- **相关专题**：[能力组件与通用机制](./unit/ability-components.md) · [全局 Buff 与符文](./stage/global-buff-and-runes.md) · [全量 Action.Nodes 节点速查表](./status/action-nodes-catalog.md)
