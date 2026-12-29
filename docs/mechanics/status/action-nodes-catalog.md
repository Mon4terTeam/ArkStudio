---
title: 全量 Action.Nodes 节点速查表
description: 明日方舟 Client 2.8.01 全量 1,626 个 Torappu.Battle.Action.Nodes.* 动作节点速查表，含中文摘要、序列化字段、buff_template_data 引用与 Execute RVA 定位
aside: false
---

# 全量 Action.Nodes 节点速查表

<p class="wiki-meta-note">基线：Client 2.8.01 / Hotupdate 26-12-04（Data 80.2.0）</p>

本页收录客户端全部 `1,626` 个继承自 `Torappu.Battle.Action.ActionNode` 的具体动作节点，提供中文摘要、序列化字段、`buff_template_data` 引用模板与 `Execute` 偏移定位。高频核心节点的分支逻辑见 [高频 Action.Nodes 动作节点](./action-nodes.md)。

支持按节点名、摘要、RVA、字段名或 BSON 模板键多关键词筛选（示例：`?q=Svash2`、`?cat=damage&scope=tail`）。

<ActionNodesCatalog />

---

## 索引说明

- **数据来源**：只读提取自 `assets/il2cpp/dump.cs` 与 `assets/client_anon/buff_template_data`（脚本：`assets/scripts/generate_action_nodes_catalog.py`，静态数据：`/data/action-nodes-catalog.json`）。
- **未在 BSON 出现的节点**：标记为 `0 次` 的 `131` 个节点未直接配置于 `buff_template_data`，通常挂载于单位预制体能力、弹道、关卡脚本或玩法专用控制器中。
- **相关文档**：[高频 Action.Nodes 动作节点](./action-nodes.md) · [Buff 生命周期与 ActionNode](./buff-system.md) · [常见 Buff 键名与通用 BSON 模板](./buff-keys-reference.md)
