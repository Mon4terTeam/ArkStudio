"""Official Operator & Enemy Text/Stat Catalog Generator and Fast Lookup CLI.

Builds self-contained, human- and AI-readable catalogs from official Arknights 2.8.01 gamedata:
  - ark-battle/data/operators_catalog.jsonl & operators_catalog.md
  - ark-battle/data/enemies_catalog.jsonl & enemies_catalog.md

Interpolates all blackboard placeholders (`{atk_scale:0%}`, `{-def:0}`, etc.) and strips rich-text
`<@ba.*>` / `<$ba.*>` tags so every trait, talent, skill, module, and enemy ability reads cleanly.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from arkbattle._runtime_bridge import default_client_data_dir

WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
CLIENT_DATA_DIR = default_client_data_dir()
DATA_DIR = Path(__file__).resolve().parents[2] / "data"

TAG_RE = re.compile(r"</?[@$][^>]*>|</>")
PLACEHOLDER_RE = re.compile(r"\{(-?)([A-Za-z0-9_.\-@\[\]]+)(?::([^}]+))?\}")

PROFESSION_CN = {
    1: "近卫",
    2: "狙击",
    4: "重装",
    8: "医疗",
    16: "辅助",
    32: "术师",
    64: "特种",
    128: "召唤物",
    256: "装置",
    512: "先锋",
    "PIONEER": "先锋",
    "WARRIOR": "近卫",
    "TANK": "重装",
    "SNIPER": "狙击",
    "CASTER": "术师",
    "MEDIC": "医疗",
    "SUPPORT": "辅助",
    "SPECIAL": "特种",
    "TOKEN": "召唤物",
    "TRAP": "装置",
}

POSITION_CN = {
    0: "不可部署",
    1: "近战位",
    2: "远程位",
    3: "近战/远程位",
    "MELEE": "近战位",
    "RANGED": "远程位",
    "ALL": "近战/远程位",
    "NONE": "不可部署",
}

SP_TYPE_CN = {
    1: "自动回复",
    2: "攻击回复",
    4: "受击回复",
    8: "被动",
    "INCREASE_WITH_TIME": "自动回复",
    "INCREASE_WHEN_ATTACK": "攻击回复",
    "INCREASE_WHEN_TAKEN_DAMAGE": "受击回复",
    "8": "被动",
}

SKILL_TYPE_CN = {
    0: "被动",
    1: "手动触发",
    2: "自动触发",
    "PASSIVE": "被动",
    "MANUAL": "手动触发",
    "AUTO": "自动触发",
}

ENEMY_LEVEL_CN = {
    0: "普通",
    1: "精英",
    2: "领袖",
    "NORMAL": "普通",
    "ELITE": "精英",
    "BOSS": "领袖",
}

MOTION_CN = {
    0: "地面",
    1: "飞行",
    "WALK": "地面",
    "FLY": "飞行",
}

IMMUNITY_KEYS = [
    ("StunImmune", "晕眩免疫"),
    ("SilenceImmune", "沉默免疫"),
    ("SleepImmune", "沉睡免疫"),
    ("FrozenImmune", "冻结免疫"),
    ("LevitateImmune", "浮空免疫"),
    ("DisarmedCombatImmune", "战栗免疫"),
    ("FearedImmune", "恐惧免疫"),
    ("PalsyImmune", "麻痹免疫"),
    ("AttractImmune", "诱导免疫"),
]


def _bb_to_dict(bb: Any) -> dict[str, Any]:
    if not bb:
        return {}
    if isinstance(bb, dict):
        return {str(k).lower(): v for k, v in bb.items()}
    if isinstance(bb, list):
        out: dict[str, Any] = {}
        for item in bb:
            if not isinstance(item, dict):
                continue
            k = item.get("Key") or item.get("key")
            if k is None:
                continue
            v = item.get("ValueStr") or item.get("valueStr")
            if v is None or v == "":
                v = item.get("Value") if "Value" in item else item.get("value")
            out[str(k).lower()] = v
        return out
    return {}


def _fmt_num(val: float, fmt: str | None) -> str:
    if not fmt:
        if abs(val - round(val)) < 1e-6:
            return str(int(round(val)))
        return f"{val:.2f}".rstrip("0").rstrip(".")
    if "%" in fmt:
        pct = val * 100.0
        dec = 0
        if "." in fmt:
            after = fmt.split(".", 1)[1].replace("%", "")
            dec = len(after)
        if dec == 0 and abs(pct - round(pct)) < 1e-5:
            return f"{int(round(pct))}%"
        return f"{pct:.{max(dec, 1)}f}".rstrip("0").rstrip(".") + "%"
    if "." in fmt:
        dec = len(fmt.split(".", 1)[1])
        return f"{val:.{dec}f}".rstrip("0").rstrip(".")
    if abs(val - round(val)) < 1e-6:
        return str(int(round(val)))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def clean_desc(text: str | None, blackboard: Any = None) -> str:
    if not text:
        return ""
    s = TAG_RE.sub("", str(text))
    s = s.replace("\\n", "\n")
    bb = _bb_to_dict(blackboard)

    def _sub(m: re.Match[str]) -> str:
        sign, key, fmt = m.group(1), m.group(2), m.group(3)
        lk = key.lower()
        if lk not in bb:
            return m.group(0)
        raw = bb[lk]
        if isinstance(raw, (int, float)):
            v = -float(raw) if sign == "-" else float(raw)
            return _fmt_num(v, fmt)
        return str(raw)

    s = PLACEHOLDER_RE.sub(_sub, s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _format_range_grids(range_table: dict[str, Any], range_id: str | None) -> str:
    if not range_id:
        return ""
    rd = range_table.get(range_id)
    if not isinstance(rd, dict):
        return str(range_id)
    grids = rd.get("grids") or rd.get("Grids") or []
    coords = []
    for g in grids:
        r = g.get("row", g.get("Row", 0))
        c = g.get("col", g.get("Col", 0))
        coords.append(f"({r},{c})")
    return f"{range_id} [{len(coords)}格: " + " ".join(coords) + "]"


def _extract_attr_val(d: dict[str, Any], key: str, default: Any = None) -> Any:
    entry = d.get(key)
    if isinstance(entry, dict) and "MValue" in entry:
        return entry["MValue"] if entry.get("MDefined", True) else default
    return entry if entry is not None else default


def build_catalogs(
    *,
    client_data_dir: Path = CLIENT_DATA_DIR,
    out_dir: Path = DATA_DIR,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ct = json.loads((client_data_dir / "character_table.json").read_text("utf-8"))
    chars_raw: dict[str, Any] = ct.get("Characters") or ct
    st = json.loads((client_data_dir / "skill_table.json").read_text("utf-8"))
    skills_raw: dict[str, Any] = st.get("Skills") or st
    range_table: dict[str, Any] = json.loads((client_data_dir / "range_table.json").read_text("utf-8"))

    char_equip: dict[str, list[str]] = {}
    equip_dict: dict[str, Any] = {}
    battle_equips: dict[str, Any] = {}
    if (client_data_dir / "uniequip_table.json").is_file():
        ue = json.loads((client_data_dir / "uniequip_table.json").read_text("utf-8"))
        char_equip = ue.get("CharEquip") or ue.get("charEquip") or {}
        equip_dict = ue.get("EquipDict") or ue.get("equipDict") or {}
    if (client_data_dir / "battle_equip_table.json").is_file():
        be = json.loads((client_data_dir / "battle_equip_table.json").read_text("utf-8"))
        battle_equips = be.get("Equips") or be

    # --- 1. Operators & Tokens ---
    op_records: list[dict[str, Any]] = []
    for cid, c in sorted(chars_raw.items()):
        if not isinstance(c, dict):
            continue
        prof = c.get("Profession")
        # Include all playable operators (char_*) and combat tokens (token_*)
        if not (cid.startswith("char_") or cid.startswith("token_")):
            continue
        name = str(c.get("Name") or "")
        if not name:
            continue
        phases = c.get("Phases") or []
        max_phase = phases[-1] if phases else {}
        attr_kfs = max_phase.get("AttributesKeyFrames") or []
        max_stats_raw = attr_kfs[-1].get("Data", {}) if attr_kfs else {}
        favor_kfs = c.get("FavorKeyFrames") or []
        favor_raw = favor_kfs[-1].get("Data", {}) if favor_kfs else {}

        def _stat(k: str) -> Any:
            v = max_stats_raw.get(k)
            if v is None:
                return None
            fv = favor_raw.get(k)
            if isinstance(v, (int, float)) and isinstance(fv, (int, float)) and k in ("MaxHp", "Atk", "Def", "MagicResistance"):
                return v + fv
            return v

        trait_bb = None
        trait_obj = c.get("Trait")
        if isinstance(trait_obj, dict) and trait_obj.get("Candidates"):
            best_t = trait_obj["Candidates"][-1]
            trait_bb = best_t.get("Blackboard")
            trait_desc = clean_desc(best_t.get("OverrideDescripton") or c.get("Description"), trait_bb)
        else:
            trait_desc = clean_desc(c.get("Description"))

        talents_out: list[dict[str, str]] = []
        for t in c.get("Talents") or []:
            cands = (t or {}).get("Candidates") or []
            if not cands:
                continue
            # Pick highest phase candidate (prefer non-pot-max base at highest phase, or last candidate)
            best = cands[-1]
            tname = str(best.get("Name") or "")
            tdesc = clean_desc(best.get("Description"), best.get("Blackboard"))
            if tname or tdesc:
                talents_out.append({"name": tname, "desc": tdesc})

        skills_out: list[dict[str, Any]] = []
        for idx, sk_ref in enumerate(c.get("Skills") or []):
            sid = (sk_ref or {}).get("SkillId")
            if not sid or sid not in skills_raw:
                continue
            sk_data = skills_raw[sid]
            lvls = sk_data.get("Levels") or []
            if not lvls:
                continue
            best_lvl = lvls[-1]
            spd = best_lvl.get("SpData") or {}
            skills_out.append(
                {
                    "index": idx + 1,
                    "skill_id": sid,
                    "name": str(best_lvl.get("Name") or ""),
                    "sp_type": SP_TYPE_CN.get(spd.get("SpType"), str(spd.get("SpType"))),
                    "skill_type": SKILL_TYPE_CN.get(best_lvl.get("SkillType"), str(best_lvl.get("SkillType"))),
                    "sp_cost": spd.get("SpCost"),
                    "init_sp": spd.get("InitSp"),
                    "max_charge": spd.get("MaxChargeTime"),
                    "duration": best_lvl.get("Duration"),
                    "range_id": best_lvl.get("RangeId"),
                    "range_str": _format_range_grids(range_table, best_lvl.get("RangeId")),
                    "desc": clean_desc(best_lvl.get("Description"), best_lvl.get("Blackboard")),
                }
            )

        modules_out: list[dict[str, Any]] = []
        for eid in char_equip.get(cid) or []:
            emeta = equip_dict.get(eid) or {}
            bdata = battle_equips.get(eid)
            if not bdata:
                continue  # skip base uniequip_001 with no battle effect
            phases_e = bdata.get("Phases") or []
            if not phases_e:
                continue
            st3 = phases_e[-1]
            parts_txt: list[str] = []
            for part in st3.get("Parts") or []:
                ot = (part.get("OverrideTraitDataBundle") or {}).get("Candidates") or []
                if ot:
                    cand = ot[-1]
                    txt = clean_desc(cand.get("OverrideDescripton") or cand.get("AdditionalDescription"), cand.get("Blackboard"))
                    if txt:
                        parts_txt.append(f"[特性] {txt}")
                at = (part.get("AddOrOverrideTalentDataBundle") or {}).get("Candidates") or []
                if at:
                    cand = at[-1]
                    tname = cand.get("Name") or ""
                    txt = clean_desc(cand.get("UpgradeDescription") or cand.get("Description"), cand.get("Blackboard"))
                    if txt:
                        parts_txt.append(f"[天赋·{tname}] {txt}" if tname else f"[天赋] {txt}")
            modules_out.append(
                {
                    "equip_id": eid,
                    "type_name": f"{emeta.get('TypeName1', '')}-{emeta.get('TypeName2', '')}".strip("-"),
                    "name": str(emeta.get("UniEquipName") or eid),
                    "attrs": st3.get("AttributeBlackboard") or {},
                    "effects": parts_txt,
                }
            )

        base_range_id = max_phase.get("RangeId")
        rec = {
            "id": cid,
            "name": name,
            "appellation": str(c.get("Appellation") or ""),
            "rarity": str(c.get("Rarity") or ""),
            "profession": PROFESSION_CN.get(prof, str(prof)),
            "sub_profession": str(c.get("SubProfessionId") or ""),
            "position": POSITION_CN.get(c.get("Position"), str(c.get("Position") or "")),
            "stats_max": {
                "max_hp": _stat("MaxHp"),
                "atk": _stat("Atk"),
                "def": _stat("Def"),
                "magic_resistance": _stat("MagicResistance"),
                "cost": max_stats_raw.get("Cost"),
                "block_cnt": max_stats_raw.get("BlockCnt"),
                "base_attack_time": max_stats_raw.get("BaseAttackTime"),
                "respawn_time": max_stats_raw.get("RespawnTime"),
            },
            "range_id": base_range_id,
            "range_str": _format_range_grids(range_table, base_range_id),
            "trait": trait_desc,
            "talents": talents_out,
            "skills": skills_out,
            "modules": modules_out,
        }
        op_records.append(rec)

    # --- 2. Enemies ---
    eh = json.loads((client_data_dir / "enemy_handbook_table.json").read_text("utf-8"))
    eh_data: dict[str, Any] = eh.get("EnemyData") or eh
    ed = json.loads((client_data_dir / "enemy_database.json").read_text("utf-8"))
    ed_data: dict[str, Any] = ed.get("Enemies") or ed

    all_enemy_ids = sorted(set(eh_data.keys()) | set(ed_data.keys()))
    enemy_records: list[dict[str, Any]] = []
    for eid in all_enemy_ids:
        h = eh_data.get(eid) or {}
        levels = ed_data.get(eid) or []
        lvl0 = (levels[0].get("EnemyData") or {}) if (levels and isinstance(levels[0], dict)) else {}
        name = str(h.get("Name") or _extract_attr_val(lvl0, "Name") or eid)
        attrs0 = lvl0.get("Attributes") or {}
        immunities = [cn for key, cn in IMMUNITY_KEYS if _extract_attr_val(attrs0, key, False)]

        abilities: list[str] = []
        for ab in h.get("AbilityList") or []:
            if isinstance(ab, dict):
                txt = clean_desc(ab.get("Text"))
                if txt:
                    abilities.append(txt)
        if not abilities and h.get("Ability"):
            abilities.append(clean_desc(h.get("Ability")))

        lvl_raw = h.get("EnemyLevel")
        if lvl_raw is None:
            lvl_raw = _extract_attr_val(lvl0, "LevelType", 0)
        motion_raw = _extract_attr_val(lvl0, "Motion", 0)
        ep_res = _extract_attr_val(attrs0, "EpResistance", 0)
        ep_dmg_res = _extract_attr_val(attrs0, "EpDamageResistance", 0)

        enemy_records.append(
            {
                "id": eid,
                "index": str(h.get("EnemyIndex") or ""),
                "name": name,
                "level_type": ENEMY_LEVEL_CN.get(lvl_raw, str(lvl_raw)),
                "motion": MOTION_CN.get(motion_raw, str(motion_raw)),
                "levels_count": len(levels),
                "stats_lvl0": {
                    "max_hp": _extract_attr_val(attrs0, "MaxHp"),
                    "atk": _extract_attr_val(attrs0, "Atk"),
                    "def": _extract_attr_val(attrs0, "Def"),
                    "magic_resistance": _extract_attr_val(attrs0, "MagicResistance"),
                    "move_speed": _extract_attr_val(attrs0, "MoveSpeed"),
                    "base_attack_time": _extract_attr_val(attrs0, "BaseAttackTime"),
                    "mass_level": _extract_attr_val(attrs0, "MassLevel"),
                    "range_radius": _extract_attr_val(lvl0, "RangeRadius"),
                    "life_point_reduce": _extract_attr_val(lvl0, "LifePointReduce"),
                    "ep_damage_resistance": ep_dmg_res,
                    "ep_resistance": ep_res,
                },
                "immunities": immunities,
                "description": clean_desc(h.get("Description") or _extract_attr_val(lvl0, "Description")),
                "abilities": abilities,
            }
        )

    # Write JSONL (fast line-by-line lookup) + Markdown (human/AI direct readable catalog)
    op_jsonl = out_dir / "operators_catalog.jsonl"
    op_jsonl.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in op_records) + "\n", encoding="utf-8")

    en_jsonl = out_dir / "enemies_catalog.jsonl"
    en_jsonl.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in enemy_records) + "\n", encoding="utf-8")

    op_md_lines = [
        "# 明日方舟干员与召唤物官方机制描述大全（PC 国服 2.8.01 / Data 80.2.0）",
        "",
        f"> 共收录 `{len(op_records)}` 条干员/召唤物（含插值后的满级特性、天赋、技能与三阶模组文本及原始攻击范围格）。建议使用 `ark-battle lookup <名称或ID>` 秒查。",
        "",
    ]
    for r in op_records:
        st_m = r["stats_max"]
        op_md_lines.append(
            f"## {r['name']} (`{r['id']}` · {r['appellation']}) | {r['profession']}/{r['sub_profession']} · {r['position']}"
        )
        op_md_lines.append(
            f"- 满级含信赖面板：HP `{st_m['max_hp']}` / ATK `{st_m['atk']}` / DEF `{st_m['def']}` / 法抗 `{st_m['magic_resistance']}` / 费用 `{st_m['cost']}` / 阻挡 `{st_m['block_cnt']}` / 攻间隔 `{st_m['base_attack_time']}s` / 再部署 `{st_m['respawn_time']}s`"
        )
        if r["range_str"]:
            op_md_lines.append(f"- 基础攻击范围：`{r['range_str']}`")
        if r["trait"]:
            op_md_lines.append(f"- **特性**：{r['trait']}")
        for idx, t in enumerate(r["talents"], 1):
            op_md_lines.append(f"- **天赋 {idx}（{t['name']}）**：{t['desc']}")
        for sk in r["skills"]:
            dur_s = f"持续 {sk['duration']}s" if (sk["duration"] or 0) > 0 else "瞬发/永续"
            rng_s = f"；范围 `{sk['range_str']}`" if sk["range_str"] else ""
            op_md_lines.append(
                f"- **S{sk['index']} {sk['name']}** (`{sk['skill_id']}` | {sk['sp_type']}/{sk['skill_type']} | 消耗 `{sk['sp_cost']}` 初始 `{sk['init_sp']}` | {dur_s}{rng_s})：{sk['desc']}"
            )
        for mod in r["modules"]:
            eff = " ； ".join(mod["effects"])
            op_md_lines.append(f"- **模组 {mod['type_name']} {mod['name']}** (`{mod['equip_id']}`, 面板 `{mod['attrs']}`)：{eff}")
        op_md_lines.append("")
    (out_dir / "operators_catalog.md").write_text("\n".join(op_md_lines), encoding="utf-8")

    en_md_lines = [
        "# 明日方舟敌方单位官方图鉴与机制描述大全（PC 国服 2.8.01 / Data 80.2.0）",
        "",
        f"> 共收录 `{len(enemy_records)}` 条敌方单位（含图鉴描述、全部能力词条、0 级基础面板与异常免疫）。建议使用 `ark-battle lookup <名称或ID>` 秒查。",
        "",
    ]
    for r in enemy_records:
        st0 = r["stats_lvl0"]
        imm = "、".join(r["immunities"]) if r["immunities"] else "无"
        en_md_lines.append(f"## {r['name']} (`{r['id']}` · {r['index']}) | {r['level_type']} · {r['motion']} · 共 {r['levels_count']} 档")
        en_md_lines.append(
            f"- 0 级面板：HP `{st0['max_hp']}` / ATK `{st0['atk']}` / DEF `{st0['def']}` / 法抗 `{st0['magic_resistance']}` / 移速 `{st0['move_speed']}` / 攻间隔 `{st0['base_attack_time']}s` / 重量 `{st0['mass_level']}` / 射程 `{st0['range_radius']}` / 进点扣血 `{st0['life_point_reduce']}` / 元素抗性 `{st0['ep_damage_resistance']}` / 损伤抵抗 `{st0['ep_resistance']}`"
        )
        en_md_lines.append(f"- 异常免疫：{imm}")
        if r["description"]:
            en_md_lines.append(f"- **图鉴描述**：{r['description']}")
        for ab in r["abilities"]:
            en_md_lines.append(f"- **能力**：{ab}")
        en_md_lines.append("")
    (out_dir / "enemies_catalog.md").write_text("\n".join(en_md_lines), encoding="utf-8")

    return {
        "operators_count": len(op_records),
        "enemies_count": len(enemy_records),
        "operators_md": str(out_dir / "operators_catalog.md"),
        "operators_jsonl": str(op_jsonl),
        "enemies_md": str(out_dir / "enemies_catalog.md"),
        "enemies_jsonl": str(en_jsonl),
    }


def lookup_entries(
    query: str,
    *,
    kind: str = "all",
    limit: int = 8,
    data_dir: Path = DATA_DIR,
) -> list[dict[str, Any]]:
    q = query.strip().lower()
    if not q:
        return []
    files: list[tuple[str, Path]] = []
    if kind in ("all", "operator", "op"):
        files.append(("operator", data_dir / "operators_catalog.jsonl"))
    if kind in ("all", "enemy"):
        files.append(("enemy", data_dir / "enemies_catalog.jsonl"))

    exact: list[dict[str, Any]] = []
    partial: list[dict[str, Any]] = []
    for k, fp in files:
        if not fp.is_file():
            continue
        for line in fp.read_text("utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            rid = str(rec.get("id") or "").lower()
            name = str(rec.get("name") or "").lower()
            app = str(rec.get("appellation") or "").lower()
            idx = str(rec.get("index") or "").lower()
            if q in (rid, name, app, idx):
                exact.append({"catalog": k, **rec})
            elif q in rid or q in name or q in app or (k == "operator" and any(q in str(s.get("skill_id", "")).lower() or q in str(s.get("name", "")).lower() for s in rec.get("skills", []))):
                partial.append({"catalog": k, **rec})
    return (exact + partial)[:limit]


def format_lookup_entry(rec: dict[str, Any]) -> str:
    if rec.get("catalog") == "operator":
        st_m = rec["stats_max"]
        lines = [
            f"=== [干员/召唤物] {rec['name']} ({rec['id']} / {rec['appellation']}) | {rec['profession']}/{rec['sub_profession']} · {rec['position']} ===",
            f"  满级含信赖: HP={st_m['max_hp']} ATK={st_m['atk']} DEF={st_m['def']} MR={st_m['magic_resistance']} DP={st_m['cost']} 阻挡={st_m['block_cnt']} 攻间隔={st_m['base_attack_time']}s 再部署={st_m['respawn_time']}s",
        ]
        if rec.get("range_str"):
            lines.append(f"  基础范围: {rec['range_str']}")
        if rec.get("trait"):
            lines.append(f"  特性: {rec['trait']}")
        for i, t in enumerate(rec.get("talents", []), 1):
            lines.append(f"  天赋{i} [{t['name']}]: {t['desc']}")
        for sk in rec.get("skills", []):
            dur = f"持续{sk['duration']}s" if (sk["duration"] or 0) > 0 else "瞬发/永续"
            rng = f" | 范围 {sk['range_str']}" if sk.get("range_str") else ""
            lines.append(
                f"  S{sk['index']} [{sk['name']}] ({sk['skill_id']} | {sk['sp_type']}/{sk['skill_type']} | SP {sk['init_sp']}/{sk['sp_cost']} | {dur}{rng}): {sk['desc']}"
            )
        for mod in rec.get("modules", []):
            lines.append(f"  模组 {mod['type_name']} [{mod['name']}] ({mod['attrs']}): {' ; '.join(mod['effects'])}")
        return "\n".join(lines)

    st0 = rec["stats_lvl0"]
    imm = "、".join(rec.get("immunities") or []) or "无"
    lines = [
        f"=== [敌人] {rec['name']} ({rec['id']} / {rec.get('index', '')}) | {rec['level_type']} · {rec['motion']} · {rec['levels_count']}档 ===",
        f"  0级面板: HP={st0['max_hp']} ATK={st0['atk']} DEF={st0['def']} MR={st0['magic_resistance']} 移速={st0['move_speed']} 攻间隔={st0['base_attack_time']}s 重量={st0['mass_level']} 射程={st0['range_radius']} 元素抗={st0['ep_damage_resistance']} 损伤抗={st0['ep_resistance']}",
        f"  异常免疫: {imm}",
    ]
    if rec.get("description"):
        lines.append(f"  描述: {rec['description']}")
    for ab in rec.get("abilities", []):
        lines.append(f"  能力: {ab}")
    return "\n".join(lines)
