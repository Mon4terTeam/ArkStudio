# Operator Blueprint IR Schema (v1)

## 1. Index File: `public/data/index.json`
```json
{
  "version": "2.8.01 / Data 80.2.0",
  "operators": [
    {
      "id": "char_1013_chen2",
      "name": "假日威龙陈",
      "appellation": "Ch'en the Holungday",
      "profession": "SNIPER",
      "subProfessionId": "reaperrange",
      "rarity": 6,
      "skills": [{ "id": "skchr_chen2_1", "name": "高压冲击" }],
      "equips": [{ "id": "uniequip_002_chen2", "name": "...", "typeName": "CHA-X" }],
      "tokens": ["token_..."],
      "nodeCount": 42,
      "buffCount": 9
    }
  ]
}
```

## 2. Per-Operator File: `public/data/operators/<char_id>.json`
```json
{
  "meta": {
    "id": "char_1013_chen2",
    "name": "假日威龙陈",
    "appellation": "Ch'en the Holungday",
    "profession": "SNIPER",
    "subProfessionId": "reaperrange",
    "rarity": 6,
    "description": "攻击造成群体物理伤害，对前方一排敌人特性...",
    "traitBlackboards": [
      { "phase": 0, "level": 1, "bb": { "atk_scale": 1.0 } }
    ],
    "talents": [
      {
        "index": 0,
        "name": "节约用水",
        "candidates": [
          { "phase": 2, "potential": 0, "description": "...", "bb": { "prob": 0.2 } }
        ]
      }
    ],
    "skills": [
      {
        "index": 0,
        "id": "skchr_chen2_3",
        "name": "假日风暴",
        "iconId": "skchr_chen2_3",
        "spType": "自动回复",
        "skillType": "手动触发",
        "levels": [
          {
            "level": 10,
            "spCost": 55,
            "initSp": 40,
            "duration": -1,
            "rangeId": "3-14",
            "description": "...",
            "bb": { "atk_scale": 2.2, "trigger_time": 32 }
          }
        ]
      }
    ],
    "equips": [
      {
        "id": "uniequip_002_chen2",
        "name": "...",
        "typeName": "SHO-X",
        "stages": [
          {
            "stage": 1,
            "traitOverride": "...",
            "talentOverrides": [{ "talentIndex": 0, "description": "...", "bb": {} }],
            "bb": {}
          }
        ]
      }
    ],
    "tokens": [
      { "id": "token_10002_kalts_mon3tr", "name": "Mon3tr" }
    ]
  },
  "ranges": {
    "3-1": [{ "row": 0, "col": 0 }, { "row": 0, "col": 1 }]
  },
  "graphs": [
    {
      "id": "overview",
      "category": "overview",
      "label": "干员总览",
      "sublabel": "全部入口与形态拓扑",
      "skillIndex": null,
      "nodes": [
        {
          "id": "n_root",
          "kind": "event",
          "title": "技能 3：假日风暴",
          "className": "CastSkillWithLimitTimes",
          "isPresentation": false,
          "summary": "手动触发 · 切形态 Mode 4 · 弹药 {{bb:skill.trigger_time}} 发",
          "pins": [
            { "label": "SP 消耗", "value": "{{skill.spCost}}", "bbKey": "spCost", "scope": "skill" },
            { "label": "攻击倍率", "value": "{{bb:skill.atk_scale}}", "bbKey": "atk_scale", "scope": "skill" }
          ],
          "rangeId": "3-14",
          "buffKey": null,
          "targetGraphId": "skill_2",
          "wikiPath": "/unit/skill/lifecycle-and-subclasses.html",
          "raw": {}
        }
      ],
      "edges": [
        {
          "id": "e1",
          "source": "n_root",
          "target": "n_ab1",
          "edgeType": "exec",
          "label": "OnSkillStart"
        }
      ]
    }
  ],
  "buffSubgraphs": {
    "chen2_s_3[atk]": {
      "buffKey": "chen2_s_3[atk]",
      "templateKey": "chen2_s_3[atk]",
      "title": "Buff：chen2_s_3[atk]",
      "lifeTime": -1,
      "durationKey": "duration",
      "overrideType": "UNIQUE",
      "attributes": ["ATK +{{bb:skill.atk}}"],
      "abnormalFlags": [],
      "abnormalImmunes": [],
      "blackboard": {},
      "eventCount": 2,
      "nodes": [],
      "edges": [],
      "raw": {}
    }
  }
}
```

## 3. Enumerations
- `node.kind`: `"event" | "flow" | "ability" | "projectile" | "buff" | "action" | "selector" | "presentation"`
- `edge.edgeType`: `"exec" | "data" | "scope" | "modifier"`
- `graph.category`: `"overview" | "mode" | "talent" | "skill" | "token"`
- Blackboard placeholder syntax in `summary` / `pins[].value` / `attributes[]`:
  - `{{bb:skill.<key>}}` -> resolves from active skill level's `bb[<key>]` (or raw fallback if absent)
  - `{{bb:talent0.<key>}}` / `{{bb:talent1.<key>}}` -> resolves from active talent candidate (with active module override merged on top!)
  - `{{bb:trait.<key>}}` -> resolves from trait blackboard (with active module override merged!)
  - `{{bb:any.<key>}}` -> searches active skill -> equip -> talent -> trait -> buff default blackboard
  - `{{skill.spCost}}` / `{{skill.initSp}}` / `{{skill.duration}}` -> resolves from active skill level metadata

## 4. Module Structural Override & Buff Reverse-Lookup Extensions (v1.1)

### 4.1 Per-Node Optional `equipScope`
Nodes in `talents` (or `overview`) that differ by module carry:
```json
"equipScope": {
  "mode": "base_only" | "equip_only",
  "talentIndex": 0,
  "equipId": "uniequip_002_chen2",
  "minStage": 2,
  "maxStage": 3,
  "replacedByEquipStages": [
    { "equipId": "uniequip_002_chen2", "minStage": 2, "maxStage": 3 }
  ]
}
```
- When `mode === "base_only"`: shown ONLY when current selected `(equipId, equipStage)` does NOT match any entry in `replacedByEquipStages`.
- When `mode === "equip_only"`: shown ONLY when current selected `equipId === equipScope.equipId && equipStage >= minStage && equipStage <= maxStage` (and rendered with a golden `模组替换` / `模组新增` badge!).
- When `equipScope` is omitted/`null`: always shown regardless of selected module.

### 4.2 Top-Level `buffXrefs` Dictionary (Per-Operator Buff Reverse Lookup)
```json
"buffXrefs": {
  "chen2_tr[mark]": [
    {
      "role": "apply" | "check" | "remove",
      "locationType": "graph" | "buff",
      "locationId": "skill_2",
      "locationLabel": "技能 3：假日风暴",
      "nodeId": "n_12",
      "nodeTitle": "条件分支",
      "nodeClassName": "Nodes.IfElse",
      "detail": "判定目标持有 chen2_tr[mark]"
    }
  ]
}
```
- Each `buffSubgraphs[buffKey]` also carries optional `"isMarker": true` (when `eventCount === 0 && attributes.length === 0 && abnormalFlags.length === 0 && abnormalImmunes.length === 0`) and `"xrefCount": number`.

