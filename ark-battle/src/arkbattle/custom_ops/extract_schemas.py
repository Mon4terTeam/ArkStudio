"""Extract authoritative 2.8.01 ActionNode & combat Enum schemas from dump.cs + action-nodes-catalog.json."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

WORKSPACE = Path(__file__).resolve().parents[4]
DUMP_CS = WORKSPACE / "docs/mechanics/assets/il2cpp/dump.cs"
ACTION_CATALOG = WORKSPACE / "docs/mechanics/.vitepress/dist/data/action-nodes-catalog.json"
OUT_DIR = WORKSPACE / "ark-battle/data"

ENUM_RE = re.compile(r"^(?:public|internal|protected|private)\s+enum\s+([\w.<>]+)\s*//")
ENUM_CONST_RE = re.compile(r"^\s*public const [\w.<>]+\s+(\w+)\s*=\s*(-?\d+);")
CLASS_RE = re.compile(r"^(?:public|internal|protected|private)\s+(?:abstract\s+|sealed\s+)?class\s+(Nodes\.[\w.<>]+)\s*(?::\s*([^/{]+))?//")
FIELD_RE = re.compile(r"^\s*(?:public|private|protected|internal)\s+(?:readonly\s+)?([\w.<>\[\],\s?]+?)\s+(\w+);\s*//\s*0x([0-9A-Fa-f]+)")
ACTION_INFO_RE = re.compile(r'\[ActionInfo\((.*)\)\]')

KEY_ENUMS = {
    "Buff.Event",
    "DamageType",
    "DamageTypeMask",
    "ElementType",
    "AttributeType",
    "AbnormalFlag",
    "AbnormalCombo",
    "BuffData.OverrideType",
    "BuffData.OnEventPriority",
    "BuffData.StatusResistable",
    "LifeType",
    "Nodes.ActionTargetType",
    "Nodes.ActionBlackboardSource",
    "Modifier.SourceAttackType",
    "Modifier.CancelReason",
    "Modifier.CancelReasonMask",
    "Modifier.SharedFlag",
    "Modifier.SharedFlagMask",
    "SourceApplyWay",
    "SourceApplyWayMask",
    "SkillType",
    "SkillDurationType",
    "SpType",
    "BuildableType",
    "ProfessionCategory",
    "SharedConsts.Direction",
    "AttributeModifierData.AttributeModifier.FormulaItemType",
    "TargetSideType",
    "MotionMode",
    "EnemyLevelType",
}


def extract_all() -> tuple[dict[str, Any], dict[str, Any]]:
    lines = DUMP_CS.read_text("utf-8", errors="replace").splitlines()
    # 1. Extract ALL enums (indexed by short name and full name)
    enums: dict[str, dict[str, int]] = {}
    enum_ns: dict[str, str] = {}
    cur_ns = ""
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        if ln.startswith("// Namespace:"):
            cur_ns = ln.split(":", 1)[1].strip()
            i += 1
            continue
        m = ENUM_RE.match(ln)
        if m:
            ename = m.group(1)
            vals: dict[str, int] = {}
            j = i + 1
            while j < n and lines[j].strip() != "}":
                cm = ENUM_CONST_RE.match(lines[j])
                if cm:
                    vals[cm.group(1)] = int(cm.group(2))
                j += 1
            if vals:
                # Prefer Torappu.* namespaces if duplicate short name
                if ename not in enums or cur_ns.startswith("Torappu"):
                    enums[ename] = vals
                    enum_ns[ename] = cur_ns
            i = j + 1
            continue
        i += 1

    # 2. Extract ALL `Nodes.*` classes with `[SerializeField]` fields & inheritance
    #    Skip editor-only `TNodeAction.Nodes.* : TNodeBase` subclasses so they never
    #    overwrite runtime `Torappu.Battle.Action.Nodes.* : ActionNode` classes.
    raw_nodes: dict[str, dict[str, Any]] = {}
    cur_ns = ""
    i = 0
    while i < n:
        ln = lines[i]
        if ln.startswith("// Namespace:"):
            cur_ns = ln.split(":", 1)[1].strip()
            i += 1
            continue
        m = CLASS_RE.match(ln)
        if not m:
            i += 1
            continue
        full_cls = m.group(1)  # e.g. Nodes.FixedValueDamage
        short_name = full_cls.split(".", 1)[1]
        bases_raw = (m.group(2) or "").strip()
        bases = [b.strip() for b in bases_raw.split(",") if b.strip()]
        base_class = bases[0] if bases else ""
        is_editor_tnode = (
            cur_ns.startswith("TNodeAction")
            or base_class.startswith("TNode")
            or short_name.endswith("TNodeData")
        )
        # Check preceding lines for [ActionInfo(...)]
        action_info = ""
        for back in range(1, 5):
            if i - back >= 0:
                am = ACTION_INFO_RE.search(lines[i - back])
                if am:
                    action_info = am.group(1)
                    break
        fields: list[dict[str, Any]] = []
        j = i + 1
        pending_serialize = False
        in_fields = False
        while j < n and lines[j] != "}":
            s = lines[j].strip()
            if s == "// Fields":
                in_fields = True
            elif s in ("// Properties", "// Methods"):
                in_fields = False
            elif in_fields:
                if s.startswith("[SerializeField]"):
                    pending_serialize = True
                elif s.startswith("["):
                    pass
                else:
                    fm = FIELD_RE.match(lines[j])
                    if fm:
                        ftype = fm.group(1).strip()
                        fname = fm.group(2).strip()
                        offset = "0x" + fm.group(3)
                        is_static = "static " in lines[j]
                        if not is_static and not fname.startswith("__Hotfix") and not fname.startswith("_c__Hotfix"):
                            # Include all [SerializeField] and public non-static fields
                            is_public = lines[j].lstrip().startswith("public ")
                            if pending_serialize or is_public:
                                fields.append({
                                    "name": fname,
                                    "type": ftype,
                                    "offset": offset,
                                    "serialized": pending_serialize,
                                })
                        pending_serialize = False
                    else:
                        pending_serialize = False
            j += 1
        if not is_editor_tnode:
            existing = raw_nodes.get(short_name)
            # Never overwrite a Torappu.Battle.Action ActionNode with a non-Torappu class
            should_store = (
                existing is None
                or (
                    not existing.get("_is_runtime_action", False)
                    and (cur_ns.startswith("Torappu.Battle.Action") or base_class == "ActionNode")
                )
            )
            if should_store:
                raw_nodes[short_name] = {
                    "name": short_name,
                    "full_class": f"Torappu.Battle.Action.{full_cls}",
                    "base_class": base_class,
                    "dump_line": i + 1,
                    "action_info": action_info,
                    "own_fields": fields,
                    "_is_runtime_action": cur_ns.startswith("Torappu.Battle.Action") or base_class == "ActionNode",
                }
        i = j + 1

    # 3. Resolve inherited fields from Nodes.* base classes
    def collect_fields(name: str, seen: set[str] | None = None) -> list[dict[str, Any]]:
        seen = seen or set()
        if name in seen or name not in raw_nodes:
            return []
        seen.add(name)
        node = raw_nodes[name]
        base = node["base_class"]
        inherited: list[dict[str, Any]] = []
        if base.startswith("Nodes."):
            inherited = collect_fields(base.split(".", 1)[1], seen)
        elif base in raw_nodes:
            inherited = collect_fields(base, seen)
        by_name = {f["name"]: f for f in inherited}
        out = list(inherited)
        for f in node["own_fields"]:
            if f["name"] not in by_name:
                out.append(f)
                by_name[f["name"]] = f
        return out

    # 4. Merge catalog summaries, BSON ref counts & refs
    cat_by_name: dict[str, dict[str, Any]] = {}
    if ACTION_CATALOG.is_file():
        cat = json.loads(ACTION_CATALOG.read_bytes())
        for item in cat.get("items") or []:
            cat_by_name[item["name"]] = item

    nodes_out: dict[str, Any] = {}
    used_enums: set[str] = set(KEY_ENUMS)
    for name, node in sorted(raw_nodes.items()):
        all_fields = collect_fields(name)
        enriched_fields = []
        for f in all_fields:
            ft = f["type"]
            # Check enum match (exact or nested under Nodes.X)
            enum_key = None
            if ft in enums:
                enum_key = ft
            elif f"Nodes.{ft}" in enums:
                enum_key = f"Nodes.{ft}"
            elif f"{name}.{ft}" in enums:
                enum_key = f"{name}.{ft}"
            elif f"Nodes.{name}.{ft}" in enums:
                enum_key = f"Nodes.{name}.{ft}"
            if enum_key:
                used_enums.add(enum_key)
            enriched_fields.append({
                "name": f["name"],
                "type": ft,
                "enum": enum_key,
            })
        ci = cat_by_name.get(name) or {}
        nodes_out[name] = {
            "name": name,
            "full_class": node["full_class"],
            "base_class": node["base_class"],
            "category": ci.get("cat") or "",
            "summary": ci.get("summary") or "",
            "action_info": node["action_info"],
            "dump_line": node["dump_line"],
            "rva": ci.get("rva") or "",
            "bson_count": ci.get("cnt", 0),
            "refs": ci.get("refs") or [],
            "fields": enriched_fields,
        }

    enums_out = {
        k: {"namespace": enum_ns.get(k, ""), "values": enums[k]}
        for k in sorted(used_enums)
        if k in enums
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "action_nodes_schema.json").write_text(
        json.dumps({"version": "2.8.01", "count": len(nodes_out), "nodes": nodes_out}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (OUT_DIR / "enums_schema.json").write_text(
        json.dumps({"version": "2.8.01", "count": len(enums_out), "enums": enums_out}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return nodes_out, enums_out


if __name__ == "__main__":
    nodes, enums = extract_all()
    print(f"Extracted {len(nodes)} ActionNode schemas and {len(enums)} combat enums into {OUT_DIR}")
    for sample in ("FixedValueDamage", "Evade", "DamageScale", "ApplyElementDamage", "ApplyElementDamageBasedOnDamageValue", "ModifyDamageType", "HealViaDamage", "BlockDamage"):
        if sample in nodes:
            print(f"  {sample}: {len(nodes[sample]['fields'])} fields -> {[f['name'] + ':' + f['type'] for f in nodes[sample]['fields'][:6]]}")
