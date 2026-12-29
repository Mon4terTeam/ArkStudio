---
title: 全量 ID 与名称速查表
description: 明日方舟全量干员、召唤物、装置、敌人、技能、天赋、模组与全局 Buff 的双向 ID 与名称速查索引
aside: false
---

# 全量 ID 与名称速查表

<p class="wiki-meta-note">更新时间：2026-12-16 · 基线：Client 2.8.01 / Data 80.2.0 · 收录总量：7,475 条（干员 473 · 召唤物与装置 975 · 敌人 2,254 · 技能 1,919 · 天赋 807 · 模组 932 · 全局 Buff 115）</p>

本页提供客户端内部标识符与中文名称的**双向实时检索**（支持 `ID → 名称` 与 `名称 / 英文代号 / 归属 → ID`），适用于机制核查、解包脚本对照与跨表关联查询：

- **多关键词 AND 过滤**：输入空格分隔的多个关键词同时命中（例如 `银灰 技能`、`领袖 萨卡兹`、`凯尔希 召唤物`）。
- **分类与精确匹配**：按 7 大对象类别实时查看命中数量；勾选**精确匹配**可按完整客户端 ID 或完整名称精确定位。
- **URL 参数直达**：支持通过查询参数初始化筛选，例如 `?q=svash2&cat=skill`、`?q=enemy_1506_patrt&exact=1`（`cat` 可选 `char` / `token` / `enemy` / `skill` / `talent` / `equip` / `buff`）。

<IdLookupTable />

---

## 数据源与索引说明

- **静态数据文件**：`public/data/id-lookup.json`（构建后位于站点 `/data/id-lookup.json`，页面挂载后异步加载，不增加首屏 HTML 体积）。
- **提取脚本**：`assets/scripts/generate_id_lookup.py`（只读解析 `character_table.json`、`char_patch_table`、`token_table`、`skill_table.json`、`enemy_database.json`、`enemy_handbook_table`、`uniequip_table`、`battle_equip_table` 与 `buff_table.json`）。
- **相关索引**：战斗机制概念与 `ba.*` 词条详见 [术语表](GLOSSARY.md)，全局 Buff 内部模板参数详见 [常见 Buff 与键名对照](status/buff-keys-reference.md)。
