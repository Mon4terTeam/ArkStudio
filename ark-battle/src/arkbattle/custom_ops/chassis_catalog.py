"""Curated operator chassis, pure native BasicSkill subclasses, and fast offline lookup of official 2.8.01 data."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[4]
OPS_CATALOG_JSONL = WORKSPACE / "ark-battle/data/operators_catalog.jsonl"
BLUEPRINT_DIR = WORKSPACE / "apps/operator-blueprint/public/data/operators"
ACTION_SCHEMA_JSON = WORKSPACE / "ark-battle/data/action_nodes_schema.json"
ENUMS_SCHEMA_JSON = WORKSPACE / "ark-battle/data/enums_schema.json"
BUFF_TABLE_JSON = WORKSPACE / "docs/mechanics/assets/client_data/buff_table.json"

CURATED_CHASSIS: list[dict[str, Any]] = [
    {
        "key": "primguard_phys",
        "base_operator": "char_4187_graceb",
        "name": "本源近卫 · 物理普攻底模 (聆音)",
        "profession": "WARRIOR",
        "sub_profession_id": "primguard",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_SINGLE",
        "default_range_id": "1-1",
        "default_attack_time": 1.2,
        "recommended_for": "物理近战本源近卫（阻挡2、元素损伤/元素伤害转化）",
    },
    {
        "key": "primguard_clemnt",
        "base_operator": "char_4231_clemnt",
        "name": "本源近卫 · 物理近战底模 (克莱门莎)",
        "profession": "WARRIOR",
        "sub_profession_id": "primguard",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_SINGLE",
        "default_range_id": "1-1",
        "default_attack_time": 1.2,
        "recommended_for": "本源近卫物理近战模型（技能由纯原生 BasicSkill 子类直接合成，无需借用技能载体）",
    },
    {
        "key": "lord_guard",
        "base_operator": "char_172_svrash",
        "name": "领主远卫底模 (银灰)",
        "profession": "WARRIOR",
        "sub_profession_id": "lord",
        "position": "MELEE",
        "attack_type": "MELEE_AND_RANGED_PHYSICAL",
        "default_range_id": "3-12",
        "default_attack_time": 1.3,
        "recommended_for": "可远程攻击的地面近卫/决战技模板",
    },
    {
        "key": "centurion_aoe_guard",
        "base_operator": "char_017_huang",
        "name": "强攻手群攻近卫底模 (煌)",
        "profession": "WARRIOR",
        "sub_profession_id": "centurion",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_BLOCKED_ALL",
        "default_range_id": "1-1",
        "default_attack_time": 1.2,
        "recommended_for": "同时攻击阻挡所有敌人的地面物理近卫",
    },
    {
        "key": "swordmaster_dual",
        "base_operator": "char_010_chen",
        "name": "剑豪二连击近卫底模 (陈)",
        "profession": "WARRIOR",
        "sub_profession_id": "sword",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_DUAL_HIT",
        "default_range_id": "1-1",
        "default_attack_time": 1.3,
        "recommended_for": "普攻二连击近卫",
    },
    {
        "key": "arts_guard",
        "base_operator": "char_350_surtr",
        "name": "术战者法伤近卫底模 (史尔特尔)",
        "profession": "WARRIOR",
        "sub_profession_id": "artsfghter",
        "position": "MELEE",
        "attack_type": "MELEE_MAGICAL_SINGLE",
        "default_range_id": "1-1",
        "default_attack_time": 1.25,
        "recommended_for": "法术普攻近卫",
    },
    {
        "key": "protector_defender",
        "base_operator": "char_136_hsguma",
        "name": "铁卫重装底模 (星熊)",
        "profession": "TANK",
        "sub_profession_id": "protector",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_SINGLE",
        "default_range_id": "0-1",
        "default_attack_time": 1.2,
        "recommended_for": "高防阻3重装/反伤盾",
    },
    {
        "key": "juggernaut_defender",
        "base_operator": "char_311_mudrok",
        "name": "不屈者绝食重装底模 (泥岩)",
        "profession": "TANK",
        "sub_profession_id": "unyield",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_SINGLE",
        "default_range_id": "1-1",
        "default_attack_time": 1.6,
        "recommended_for": "绝食/护盾重装",
    },
    {
        "key": "fastshot_sniper",
        "base_operator": "char_103_angel",
        "name": "速射手单体狙击底模 (能天使)",
        "profession": "SNIPER",
        "sub_profession_id": "fastshot",
        "position": "RANGED",
        "attack_type": "RANGED_PHYSICAL_SINGLE",
        "default_range_id": "3-3",
        "default_attack_time": 1.0,
        "recommended_for": "高速物理单体远程输出",
    },
    {
        "key": "spreadshooter_sniper",
        "base_operator": "char_1013_chen2",
        "name": "散射手群体狙击底模 (假日威龙陈)",
        "profession": "SNIPER",
        "sub_profession_id": "reaperrange",
        "position": "RANGED",
        "attack_type": "RANGED_PHYSICAL_AOE",
        "default_range_id": "2-5",
        "default_attack_time": 2.3,
        "recommended_for": "范围内群体物理远程",
    },
    {
        "key": "core_caster",
        "base_operator": "char_180_amgoat",
        "name": "中坚术师底模 (艾雅法拉)",
        "profession": "CASTER",
        "sub_profession_id": "corecaster",
        "position": "RANGED",
        "attack_type": "RANGED_MAGICAL_SINGLE",
        "default_range_id": "3-1",
        "default_attack_time": 1.6,
        "recommended_for": "单体法术远程输出",
    },
    {
        "key": "ritualist_supporter",
        "base_operator": "char_245_cello",
        "name": "巫役元素辅助底模 (塑心)",
        "profession": "SUPPORT",
        "sub_profession_id": "ritualist",
        "position": "RANGED",
        "attack_type": "RANGED_MAGICAL_ELEMENT",
        "default_range_id": "y-2",
        "default_attack_time": 1.6,
        "recommended_for": "元素损伤/光环辅助",
    },
    {
        "key": "ring_medic",
        "base_operator": "char_179_cgbird",
        "name": "群愈师医疗底模 (夜莺)",
        "profession": "MEDIC",
        "sub_profession_id": "ringhealer",
        "position": "RANGED",
        "attack_type": "RANGED_HEAL_MULTI",
        "default_range_id": "y-2",
        "default_attack_time": 2.85,
        "recommended_for": "多目标治疗医疗",
    },
    {
        "key": "vanguard_pioneer",
        "base_operator": "char_151_myrtle",
        "name": "执旗手先锋底模 (桃金娘)",
        "profession": "PIONEER",
        "sub_profession_id": "bearer",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_SINGLE",
        "default_range_id": "1-1",
        "default_attack_time": 1.3,
        "recommended_for": "回费先锋",
    },
    {
        "key": "pusher_specialist",
        "base_operator": "char_400_weedy",
        "name": "推击手特种底模 (温蒂)",
        "profession": "SPECIAL",
        "sub_profession_id": "pusher",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_PUSH",
        "default_range_id": "1-1",
        "default_attack_time": 1.2,
        "recommended_for": "位移/推击特种",
    },
    {
        "key": "hookmaster_specialist",
        "base_operator": "char_474_glady",
        "name": "钩索师特种底模 (歌蕾蒂娅)",
        "profession": "SPECIAL",
        "sub_profession_id": "hookmaster",
        "position": "MELEE",
        "attack_type": "MELEE_PHYSICAL_PULL",
        "default_range_id": "3-2",
        "default_attack_time": 1.8,
        "recommended_for": "拉拽特种",
    },
]

NATIVE_SKILL_CLASSES: list[dict[str, Any]] = [
    {
        "skill_class": "CastSkill",
        "csharp_type": "Torappu.Battle.CastSkill",
        "duration_type": "NONE",
        "description": "原版标准施放技能（持续时间或瞬发）：支持 buff_keys / passive_buff_keys / during_buff_keys / after_buff_keys / begin_effects / range / auras / attack_override，零技能载体依赖。",
    },
    {
        "skill_class": "CastSkillWithLimitTimes",
        "csharp_type": "Torappu.Battle.CastSkillWithLimitTimes",
        "duration_type": "AMMO",
        "description": "原版弹药/次数限制技能（SkillDurationType.AMMO，duration=-1.0，ammo_count>0）：原生绑定主攻击 AbilityEventCounter，支持手动提前关闭（can_discard_remaining）。",
    },
    {
        "skill_class": "CastSkillWithSuspendable",
        "csharp_type": "Torappu.Battle.CastSkillWithSuspendable",
        "duration_type": "NONE",
        "description": "原版可主动关闭的持续技能：支持持续期间再次点击提前结束技能（discard_buff_keys）及 check_buff_early_finish。",
    },
    {
        "skill_class": "ToggleSkill",
        "csharp_type": "Torappu.Battle.ToggleSkill",
        "duration_type": "NONE",
        "description": "原版开关切换技能：手动开/关切换技能态，完整派发 OnSkillStart / OnSkillEnd 生命周期与技能 Buff。",
    },
    {
        "skill_class": "ReplacementSkill",
        "csharp_type": "Torappu.Battle.ReplacementSkillFixed",
        "duration_type": "NONE",
        "description": "原版强力击/下次普攻替换技能：满技力后将下一次普攻替换为原生 MeleeAttack / MultiMeleeAttack / RangedAttack / MultiRangedAttack（由 replacement_attack 配置）。",
    },
    {
        "skill_class": "PassiveSkill",
        "csharp_type": "Torappu.Battle.PassiveSkill",
        "duration_type": "NONE",
        "description": "原版常驻被动技能（SkillType.PASSIVE=0）：落地即挂载 passive_buff_keys / buff_keys，无主动施放按钮。",
    },
]

_OPS_CACHE: list[dict[str, Any]] | None = None
_ACTION_SCHEMA_CACHE: dict[str, Any] | None = None
_ENUMS_SCHEMA_CACHE: dict[str, Any] | None = None
_OFFICIAL_BUFF_TABLE_CACHE: dict[str, Any] | None = None
_OFFICIAL_BUFF_KEYS_CACHE: frozenset[str] | None = None


def load_ops_catalog() -> list[dict[str, Any]]:
    global _OPS_CACHE
    if _OPS_CACHE is None:
        _OPS_CACHE = [
            json.loads(ln)
            for ln in OPS_CATALOG_JSONL.read_text("utf-8").splitlines()
            if ln.strip()
        ]
    return _OPS_CACHE


def load_action_schemas() -> dict[str, Any]:
    global _ACTION_SCHEMA_CACHE
    if _ACTION_SCHEMA_CACHE is None:
        _ACTION_SCHEMA_CACHE = json.loads(ACTION_SCHEMA_JSON.read_bytes())["nodes"]
    return _ACTION_SCHEMA_CACHE


def load_enum_schemas() -> dict[str, Any]:
    global _ENUMS_SCHEMA_CACHE
    if _ENUMS_SCHEMA_CACHE is None:
        _ENUMS_SCHEMA_CACHE = json.loads(ENUMS_SCHEMA_JSON.read_bytes())["enums"]
    return _ENUMS_SCHEMA_CACHE


def load_official_buff_table() -> dict[str, Any]:
    global _OFFICIAL_BUFF_TABLE_CACHE
    if _OFFICIAL_BUFF_TABLE_CACHE is None:
        if BUFF_TABLE_JSON.is_file():
            raw = json.loads(BUFF_TABLE_JSON.read_bytes())
            buffs = raw.get("Buffs") if isinstance(raw, dict) else None
            _OFFICIAL_BUFF_TABLE_CACHE = buffs if isinstance(buffs, dict) else (raw if isinstance(raw, dict) else {})
        else:
            _OFFICIAL_BUFF_TABLE_CACHE = {}
    return _OFFICIAL_BUFF_TABLE_CACHE


def load_official_buff_keys() -> frozenset[str]:
    global _OFFICIAL_BUFF_KEYS_CACHE
    if _OFFICIAL_BUFF_KEYS_CACHE is None:
        _OFFICIAL_BUFF_KEYS_CACHE = frozenset(load_official_buff_table().keys())
    return _OFFICIAL_BUFF_KEYS_CACHE


def search_official_units(
    query: str = "",
    *,
    profession: str | None = None,
    sub_profession_id: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    prof_f = (profession or "").strip().upper()
    sub_f = (sub_profession_id or "").strip().lower()
    ops = load_ops_catalog()
    scored: list[tuple[int, dict[str, Any]]] = []
    for r in ops:
        if prof_f and str(r.get("profession") or "").upper() != prof_f:
            continue
        if sub_f and sub_f != str(r.get("sub_profession") or "").lower():
            continue
        hay = " ".join([
            str(r.get("id") or ""),
            str(r.get("name") or ""),
            str(r.get("appellation") or ""),
            str(r.get("profession") or ""),
            str(r.get("sub_profession") or ""),
            str(r.get("trait") or ""),
            " ".join(f"{t.get('name','')} {t.get('description','')}" for t in (r.get("talents") or [])),
            " ".join(f"{s.get('skill_id','')} {s.get('name','')} {s.get('description','')}" for s in (r.get("skills") or [])),
        ]).lower()
        if not q or q in hay:
            score = 0
            if q and (q == str(r.get("id") or "").lower() or q == str(r.get("name") or "").lower()):
                score = 100
            elif q and (q in str(r.get("name") or "").lower() or q in str(r.get("sub_profession") or "").lower()):
                score = 50
            else:
                score = 10
            scored.append((score, r))

    def _rarity_num(v: Any) -> int:
        if isinstance(v, int):
            return v
        s = str(v or "0").replace("TIER_", "")
        return int(s) if s.isdigit() else 0

    scored.sort(key=lambda x: (-x[0], -_rarity_num(x[1].get("rarity")), x[1]["id"]))
    out = []
    for _, r in scored[:limit]:
        out.append({
            "id": r["id"],
            "name": r["name"],
            "rarity": r.get("rarity"),
            "profession": r.get("profession"),
            "sub_profession_id": r.get("sub_profession"),
            "position": r.get("position"),
            "range_id": r.get("range_id"),
            "stats_max": r.get("stats_max"),
            "trait": r.get("trait"),
            "talents": [{"name": t.get("name"), "description": t.get("description")} for t in (r.get("talents") or [])],
            "skills": [
                {
                    "skill_id": s.get("skill_id"),
                    "name": s.get("name"),
                    "sp_type": s.get("sp_type"),
                    "skill_type": s.get("skill_type"),
                    "init_sp": s.get("init_sp"),
                    "sp_cost": s.get("sp_cost"),
                    "duration": s.get("duration"),
                    "description": s.get("description"),
                }
                for s in (r.get("skills") or [])
            ],
        })
    return out


def inspect_official_blueprint(char_id: str, buff_key: str | None = None) -> dict[str, Any]:
    p = BLUEPRINT_DIR / f"{char_id}.json"
    if not p.is_file():
        return {"error": f"No extracted blueprint JSON found for {char_id}"}
    d = json.loads(p.read_bytes())
    bsubs = d.get("buffSubgraphs") or {}
    if buff_key:
        sub = bsubs.get(buff_key)
        if not sub:
            matches = [k for k in bsubs if buff_key.lower() in k.lower()]
            return {"char_id": char_id, "error": f"buff_key '{buff_key}' not found", "available_matches": matches[:20]}
        return {"char_id": char_id, "buff_key": buff_key, "subgraph": sub}
    return {
        "char_id": char_id,
        "meta": d.get("meta"),
        "ranges": d.get("ranges"),
        "graphs": [
            {
                "id": g.get("id"),
                "title": g.get("title"),
                "nodes": [
                    {"id": n.get("id"), "kind": n.get("kind"), "title": n.get("title") or n.get("label"), "subtitle": n.get("subtitle")}
                    for n in (g.get("nodes") or [])[:40]
                ],
            }
            for g in (d.get("graphs") or [])
        ],
        "buff_subgraph_keys": sorted(bsubs.keys()),
    }


def search_action_nodes(query: str = "", category: str | None = "", limit: int = 15) -> list[dict[str, Any]]:
    q = (query or "").strip().lower()
    cat = (category or "").strip().lower()
    schemas = load_action_schemas()
    scored = []
    for name, nd in schemas.items():
        if cat and nd.get("category", "").lower() != cat:
            continue
        hay = " ".join([
            name,
            nd.get("summary") or "",
            nd.get("action_info") or "",
            nd.get("category") or "",
            " ".join(f["name"] for f in nd.get("fields") or []),
            " ".join(nd.get("refs") or []),
        ]).lower()
        if not q or q in hay:
            score = (100 if q and q == name.lower() else 50 if q and q in name.lower() else 10)
            scored.append((score, nd.get("bson_count", 0), nd))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["name"]))
    return [
        {
            "name": nd["name"],
            "category": nd["category"],
            "summary": nd["summary"] or nd["action_info"],
            "bson_count": nd["bson_count"],
            "refs": nd["refs"][:5],
            "fields": [f"{f['name']}:{f['type']}" for f in nd["fields"][:10]],
        }
        for _, _, nd in scored[:limit]
    ]


def get_action_node_schema(node_name: str) -> dict[str, Any]:
    schemas = load_action_schemas()
    enums = load_enum_schemas()
    nd = schemas.get(node_name)
    if not nd:
        low = node_name.lower()
        for k, v in schemas.items():
            if k.lower() == low:
                nd = v
                break
    if not nd:
        return {"error": f"Unknown ActionNode '{node_name}'", "suggestions": [x["name"] for x in search_action_nodes(node_name, limit=8)]}
    enriched = []
    for f in nd["fields"]:
        row = dict(f)
        if f.get("enum") and f["enum"] in enums:
            row["enum_values"] = enums[f["enum"]]["values"]
        enriched.append(row)
    return {**nd, "fields": enriched}
