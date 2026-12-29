# 逆向工程基线、证据分级与多 Agent 协作规范

本文件供参与《明日方舟》核心战斗逆向、校对与文档编写的贡献者及 AI Agent 查阅。若只需查阅游戏机制本身，请直接从 [README.md](README.md) 开始。

---

## 1. 权威基线与版本锁定（强制）

| 资源 | 权威路径 | 版本 / 校验点 | 说明 |
|---|---|---|---|
| **原生二进制** | `GameAssembly.dll`（只读源） | PC 国服 `2.8.01` | ImageBase `0x180000000`；`Torappu.Battle*` 全部 29,736 个非零 RVA 均在 `il2cpp` 节，0 个跳入 `.tvm0` |
| **IDA 数据库** | `analysis/ida/GameAssembly.dll.i64` | 从 `2.8.01` 复制构建 | 已导入 `script.json` 全部符号、字符串与元数据标签；**严禁修改原 `game/` 目录** |
| **IL2CPP 索引** | [analysis/il2cpp/dump.cs](assets/il2cpp/dump.cs) | `2.8.01`（52,271 类型 / 309,050 方法） | **唯一权威 RVA 与偏移索引** |
| **配置表基线** | [analysis/current/client_data/](assets/client_data) | 热更 `26-12-04`（数据 `80.2.0`） | 62 张客户端原生 FlatBuffers 解码 JSON |
| **Buff 模板** | [buff_template_data](assets/client_anon/buff_template_data) | 热更 `26-12-04`（18 MB BSON） | 未加密 BSON，含全量 9,325 条 Buff 的 `eventToActions` / ActionNode 树 |
| **客户端 Lua** | [analysis/current/client_lua/](assets/client_lua) | 热更 `26-12-04`（394 个明文 Lua 5.3） | 含 `BattleMgr.lua` / `BattleActionBase.lua` / `BattleAbilityBehaviourBase.lua` |
| **参考线索（非权威）** | 外部社区资料、计算器与 PRTS Wiki | 仅作术语线索与待证假设 | **严禁直接作为结论来源**；若与客户端冲突，记录差异并以客户端为准 |

> **关键防坑警告（RVA 版本错位）**：
> - 旧版本 `dump.cs`（298,306 方法）与历史实测文档中的旧 RVA 地址来自不同构建版本，不可直接混用。
> - **所有新文档与反编译一律使用 `analysis/il2cpp/dump.cs`（如 `_CalculateAttributeValue = RVA 0x685310`）作为基准**，并在修订旧文档时显式标注版本差异。

---

## 2. 证据分级标签（强制）

每条机制结论必须可溯源至下列证据等级之一：

| 标签 | 含义 | 最低证据要求 |
|---|---|---|
| `[静态代码证实]` | 通过 `GameAssembly.dll` 反编译/反汇编确认 | 类名 + 方法名 + `2.8.01` RVA + `dump.cs` 行号 + 关键伪代码/常量/字段偏移 |
| `[客户端数据证实]` | 通过客户端配置表 / BSON / AB Prefab 确认 | 文件路径 + 键路径 / Asset 名 + 实际值 |
| `[已有运行时实测]` | 已有实机探针记录佐证 | 引用实测记录与对应章节，并注明是否已与 `2.8.01` 静态代码交叉验证 |
| `[需运行时确认]` | 静态证据不足（服务端下发 / 动态 Hotfix / 引擎时序边界） | **必须同步登记到 [RUNTIME_BLOCKERS.md](RUNTIME_BLOCKERS.md)** 并停止猜测 |
| `[线索待核验]` | 来自 PRTS 或外部社区资料的假设 | 明确标注来源与待核验的目标类/方法，**不得写成既成事实** |

---

## 3. 文档目录与写作规范

| 目录 | 定位与内容 | 使用模板 |
|---|---|---|
| `guides/` | 机制词条：平铺直叙说明机制定义、执行流程、计算公式、数值示例与边界规则，源码与 RVA 索引置于文末 | [guides/GUIDE_TEMPLATE.md](guides/GUIDE_TEMPLATE.md) |
| `core/` | 核心模块文档：按引擎子系统划分的 10 篇模块资料，记录完整枚举、字段偏移与 Hex-Rays RVA 索引 | [core/BRIEF_TEMPLATE.md](core/BRIEF_TEMPLATE.md) |
| `catalogs/` | 模板与组件词典：整理高频 `Action.Nodes`、BSON 通用模板、弹道与选择器子类、技能子类 | 按专题结构化表格 |
| `modes/` | 特殊模式覆写：记录肉鸽、生息演算、保全派驻、卫戍协议对核心战斗钩子的修改 | 按模式差异矩阵 |

**文风与术语约束**：
- 正文采用客观、克制、平铺直叙的 Wiki 百科文风；不使用营销号/科普号修辞（如“打破直觉”“彻底破案”“之谜”“必读”），避免不必要的夸张口语与自称文档结构的元话语。
- 所有术语严格遵循 [GLOSSARY.md](GLOSSARY.md) 的译名口径（如 `EP_DAMAGE_RESISTANCE` = 元素抗性 vs `EP_RESISTANCE` = 损伤抵抗；`m_es` = 屏障 vs `BlockDamage` = 护盾；`HP_RECOVERY_PER_SEC` = 生命回复/缓回 vs `ApplyModifier` 治疗）。

---

## 4. 共享逆向工具速查

所有 Agent 优先复用统一 CLI，避免重复造脚本或污染 `.i64`：

```bash
# 1) 快速检索 dump.cs 类字段 / 方法 RVA
python3 tools/dump_lookup.py class BattleFormula --methods
python3 tools/dump_lookup.py method "CalculateDamage" --ns Torappu.Battle
python3 tools/dump_lookup.py rva 0x685310

# 2) 使用 IDA 9.5 + Hex-Rays 无头反编译 / 查交叉引用（只读不回写 .i64）
# 注意：同一时刻仅允许单个进程打开 .i64，严禁多 Agent 并发调用！
${VENV_PYTHON:-python3} -I tools/ida_query.py decompile 0x685310
${VENV_PYTHON:-python3} -I tools/ida_query.py xrefs 0x685310
${VENV_PYTHON:-python3} -I tools/ida_query.py find "BattleFormula"

# 3) 按需解包 battle AB Prefab（TypeTree）
PYTHONPATH=${ARK_UNPACKER_DIR} \
  ${VENV_PYTHON:-python3} \
  ${ARK_UNPACKER_DIR}/Main.py -m ab -i <ab_path> -o <out_dir> --text --typetree -g
```

---

## 5. 多 Agent / 多模型协作协议

1. **一主题一主责文件，避免写冲突**：
   - 并行 Worker 各自负责独立的 `guides/*.md`、`core/*.md` 或静态提取报告；
   - 主控（Coordinator）统一汇总更新 [PROGRESS.md](PROGRESS.md)、[GLOSSARY.md](GLOSSARY.md) 与 [RUNTIME_BLOCKERS.md](RUNTIME_BLOCKERS.md)。
2. **`.i64` 独占锁与动态模型配比**：
   - IDA 数据库打开时会持有锁文件；**严禁多个 Agent 同时执行 `ida_query.py`**。
   - **轻量模型（`flash`）**：并行只读 `analysis/il2cpp/dump.cs`、`client_data/*.json`、`buff_template_data`、本地 `reference/prts/pages/`，完成类布局、字段偏移与待反编译 RVA 清单提取；
   - **强推理主控（`Neon`）**：串行批量调用 `ida_query.py` 反编译、分析复杂分支/浮点常量、交叉复核并撰写机制词条。
3. **两阶段验收（Author → Verifier）**：
   - **Draft** → **Verified**：抽检关键 RVA 伪代码、数值常量、字段偏移与边界分支，确认无“照搬 PRTS 猜测”后在 `PROGRESS.md` 升级状态。
4. **遇运行时阻塞立即停下上报**：
   - 若机制关键环节明确依赖服务端下发参数、线上 xLua Hotfix 或 Unity 原生 C++ 帧边界，立即登记至 [RUNTIME_BLOCKERS.md](RUNTIME_BLOCKERS.md) 并停止猜测。
5. **路径可移植性规范（严禁绝对路径）**：
   - 文档内所有 Markdown 链接、代码命令与路径引用**一律使用相对路径**（如 `../PROGRESS.md`、`assets/il2cpp/dump.cs`）或环境变量占位符，**禁止写入 `file:///` 或本机绝对路径**。
