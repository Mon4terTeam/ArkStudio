# Operator Blueprint DAG Curation Schema & `arkbp` Spec (v1.0)

`arkbp` is an **offline, static-build DAG curation toolset** for Arknights Operator Blueprints.
Unlike linear trajectory curators, Arknights operator mechanics are **multi-root conditional DAGs** (Traits, Talents, Modes, Skills, Modules, Tokens + cross-tree Buff/Mode state couplings).
Curation files live non-destructively at `public/data/curations/<char_id>.json` and never mutate the deterministic raw AST in `public/data/operators/<char_id>.json`.

---

## 1. Canonical Evidence Reference (`ev:`) Format

Every curated macro, glue bypass, kept node, state edge, quirk, or summary item MUST cite deterministic `ev:` anchors verified against `operators/<char_id>.json`:

- **Graph node**: `ev:<char_id>:g/<graph_id>::<node_id>`
- **Buff subgraph (whole)**: `ev:<char_id>:b/<buff_key>`
- **Buff subgraph internal node**: `ev:<char_id>:b/<buff_key>::<node_id>`

---

## 2. Per-Operator Curation Overlay (`public/data/curations/<char_id>.json`)

```json
{
  "schemaVersion": "1.0",
  "charId": "char_1013_chen2",
  "operatorName": "假日威龙陈",
  "curatedAt": "2026-12-17T11:30:00Z",
  "curator": "arkbp/agent",
  "summary": {
    "headline": "近距增伤 + 弹药节弹 + 水地形强化的群攻霰弹狙击",
    "coreLoop": "2–4 sentences summarizing how trait, talents, skills, modes, and modules interlock.",
    "highlights": [
      {
        "label": "近距增伤标记链",
        "detail": "特性与 S1/S3 光环持续对近距敌人挂 chen2_tr[mark]，伤害结算前由 chen2_tr 判定并附加增伤。",
        "refs": ["ev:char_1013_chen2:b/chen2_tr[mark]", "ev:char_1013_chen2:b/chen2_tr"]
      }
    ],
    "quirks": [
      {
        "id": "q_y_mod_water",
        "title": "Y 模 3 级开启技能时临时把地图标记为水地形",
        "detail": "chen2_e_003_t[map_tag] 在技能期间调用 SetRuntimeMapTag(water, true)，使天赋 2 满额触发水地形加成。",
        "severity": "important",
        "scope": "uniequip_003_chen2",
        "refs": ["ev:char_1013_chen2:b/chen2_e_003_t[map_tag]"]
      }
    ],
    "equipNotes": [
      {
        "equipId": "uniequip_002_chen2",
        "typeName": "RPR-X",
        "summary": "Lv2/3 整棵替换天赋 1 预制体，区分狙击与非狙击友军的节弹概率分支。",
        "refs": ["ev:char_1013_chen2:b/spareShot_other"]
      }
    ]
  },
  "macros": [
    {
      "id": "macro_chen2_trait_mark",
      "graphId": "talents",
      "title": "近距增伤光环与标记判定",
      "role": "buff_chain",
      "summary": "对近距目标挂 chen2_tr[mark]，配合 chen2_tr 在伤害结算阶段触发特性增伤",
      "detail": "Optional deeper explanation (supports {{bb:...}} placeholders).",
      "bbHighlights": ["{{bb:trait.atk_scale}}"],
      "sourceRefs": [
        "ev:char_1013_chen2:g/talents::talents_abi_3",
        "ev:char_1013_chen2:g/talents::talents_buf_4",
        "ev:char_1013_chen2:g/talents::talents_buf_5",
        "ev:char_1013_chen2:b/chen2_tr[mark]",
        "ev:char_1013_chen2:b/chen2_tr"
      ]
    }
  ],
  "glue": [
    {
      "ref": "ev:char_1013_chen2:g/mode_2::mode_2_abi_3",
      "reason": "AbilityParallelGroup 并行分发外壳，透传至各子攻击链路"
    }
  ],
  "kept": [
    {
      "ref": "ev:char_1013_chen2:g/talents::talents_eve_1",
      "title": "可选精炼标题",
      "summary": "可选精炼摘要",
      "role": "trigger"
    }
  ],
  "stateEdges": [
    {
      "id": "se_mark_to_dmg",
      "graphId": "talents",
      "source": "macro_chen2_trait_mark",
      "target": "talents_flo_2",
      "kind": "marks",
      "label": "打标 chen2_tr[mark] → 判定增伤",
      "buffKey": "chen2_tr[mark]",
      "refs": ["ev:char_1013_chen2:b/chen2_tr[mark]"]
    }
  ],
  "buffRoles": {
    "chen2_tr[mark]": {
      "title": "近距增伤标记",
      "role": "marker",
      "summary": "纯标记 Buff：由特性/S1/S3 光环施加，供 chen2_tr 结算增伤时判定"
    }
  }
}
```

### Enumerations
- `macros[].role` / `kept[].role`: `"trigger" | "condition" | "effect" | "state" | "buff_chain" | "module" | "summon"`
- `stateEdges[].kind`: `"marks" | "consumes" | "triggers" | "enhances" | "switches_mode" | "dataflow"`
- `buffRoles[*].role`: `"marker" | "trigger_shell" | "stat_buff" | "dot_or_cc" | "module_override" | "ui_guard"`
- `quirks[].severity`: `"info" | "important" | "edge_case"`

---

## 3. Deterministic Graph-Rewriting & Accounting Invariants

1. **Zero Dangling Refs**: Every `ev:` string anywhere in `summary`, `macros`, `glue`, `kept`, `stateEdges`, and `buffRoles` keys MUST resolve in `operators/<char_id>.json`.
2. **Disjoint Partition**: Every non-presentation graph node `ev:<char_id>:g/<graph_id>::<node_id>` may appear in **at most one** of `macros[].sourceRefs`, `glue[].ref`, or `kept[].ref`.
3. **100% Graph Accounting**: Every non-presentation graph node across all graphs in `operators/<char_id>.json` MUST be accounted for in exactly one of `macros`, `glue`, or `kept` (`coverage === 100%`).
4. **100% Buff Classification**: Every `buffKey` in `buffSubgraphs` MUST be present in `buffRoles`.
5. **Module-Scope Homogeneity**: All `g/...` graph-node refs inside a single Macro MUST belong to `macro.graphId` and share an identical `equipScope` signature (`unscoped`, same `base_only`, or same `equip_only` `(equipId, minStage, maxStage)`), guaranteeing lossless dynamic module switching inside Curated DAG mode!
6. **Post-Rewrite `stateEdges` Validity**: Both `source` and `target` of every `stateEdge` MUST resolve to a surviving node ID in `graphId` (either a `macro.id` in that graph or a `kept` raw `nodeId` in that graph).
7. **Deterministic Rewrite Order** (identical in validator & frontend `curationRewriter.ts`):
   1. Filter raw graph by `(equipId, equipStage)` (`equipScope`) and `showPresentation`;
   2. Transparently bypass `glue` nodes (transitive bridge `in-neighbors → out-neighbors`, deduplicating edges and preventing self-loops);
   3. Collapse each active `macro` (any macro with ≥1 surviving member node) into 1 Macro-Node inheriting all external incoming/outgoing edges;
   4. Apply `kept` title/summary/role overrides;
   5. Inject `stateEdges` whose `source` and `target` both survived in the current active view!

---

## 4. `arkbp` CLI Commands (`apps/operator-blueprint/compiler/arkbp.py`)

```bash
# Discovery & L0/L1/L2 Layered Readers
arkbp.py list
arkbp.py digest <char_id>
arkbp.py graph <char_id> <graph_id> [--include-presentation]
arkbp.py buff <char_id> <buff_key>
arkbp.py node <char_id> <ev_ref>
arkbp.py accounting <char_id>

# Curation Lifecycle & Strict Invariant Verification
arkbp.py init <char_id>
arkbp.py apply <char_id> --file <curation.json> [--merge]
arkbp.py verify <char_id> | --all
arkbp.py build-index
arkbp.py reset <char_id>
```
