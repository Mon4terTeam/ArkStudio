#!/usr/bin/env python3
"""
arkbp — Offline DAG Curation & Verification CLI for Arknights Operator Blueprints.

Provides layered read tools (L0 digest, L1 graph/buff, L2 raw node, accounting)
and non-destructive DAG-rewriting curation overlay management (macros, glue bypass,
kept refinements, state edges, buff roles, quirks & summary) with strict deterministic
100% graph-accounting verification.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "public" / "data"
OPERATORS_DIR = DATA_DIR / "operators"
CURATIONS_DIR = DATA_DIR / "curations"
INDEX_PATH = DATA_DIR / "index.json"
CURATIONS_INDEX_PATH = CURATIONS_DIR / "index.json"

VALID_MACRO_ROLES = {"trigger", "condition", "effect", "state", "buff_chain", "module", "summon"}
VALID_STATE_EDGE_KINDS = {"marks", "consumes", "triggers", "enhances", "switches_mode", "dataflow"}
VALID_BUFF_ROLES = {"marker", "trigger_shell", "stat_buff", "dot_or_cc", "module_override", "ui_guard"}
VALID_QUIRK_SEVERITIES = {"info", "important", "edge_case"}
BANNED_COPY = ("点击钻入", "双击钻入", "事件脚本", "精编", "立召", "手发", "敌友群伤")
BARE_SCALE_RE = re.compile(r"\{\{bb:[^}:]+(?:atk_scale|damage_scale)\}\}")


# ---------------------------------------------------------------------------
# Reference Helpers
# ---------------------------------------------------------------------------
def make_graph_ev(char_id: str, graph_id: str, node_id: str) -> str:
    return f"ev:{char_id}:g/{graph_id}::{node_id}"


def make_buff_ev(char_id: str, buff_key: str, node_id: str | None = None) -> str:
    if node_id:
        return f"ev:{char_id}:b/{buff_key}::{node_id}"
    return f"ev:{char_id}:b/{buff_key}"


def parse_ev(ref: str) -> dict[str, Any] | None:
    """Parse ev:<char_id>:g/<graph_id>::<node_id> or ev:<char_id>:b/<buff_key>[::<node_id>]."""
    if not isinstance(ref, str) or not ref.startswith("ev:"):
        return None
    rest = ref[3:]
    sep = rest.find(":")
    if sep <= 0:
        return None
    char_id = rest[:sep]
    body = rest[sep + 1 :]
    if body.startswith("g/"):
        payload = body[2:]
        if "::" not in payload:
            return None
        graph_id, node_id = payload.split("::", 1)
        if not graph_id or not node_id:
            return None
        return {"charId": char_id, "kind": "graph_node", "graphId": graph_id, "nodeId": node_id}
    if body.startswith("b/"):
        payload = body[2:]
        if not payload:
            return None
        if "::" in payload:
            buff_key, node_id = payload.split("::", 1)
            if not buff_key or not node_id:
                return None
            return {"charId": char_id, "kind": "buff_node", "buffKey": buff_key, "nodeId": node_id}
        return {"charId": char_id, "kind": "buff", "buffKey": payload, "nodeId": None}
    return None


def equip_scope_signature(scope: dict[str, Any] | None) -> str:
    """Canonical string signature of a node's equipScope for homogeneity checks."""
    if not scope:
        return "unscoped"
    mode = scope.get("mode")
    if mode == "equip_only":
        return f"equip_only:{scope.get('equipId')}:{scope.get('minStage')}:{scope.get('maxStage')}"
    if mode == "base_only":
        reps = sorted(
            (r.get("equipId"), r.get("minStage"), r.get("maxStage"))
            for r in (scope.get("replacedByEquipStages") or [])
        )
        return f"base_only:{reps}"
    return f"other:{json.dumps(scope, sort_keys=True, ensure_ascii=False)}"


# ---------------------------------------------------------------------------
# Data Loading & Indexing
# ---------------------------------------------------------------------------
def load_operator(char_id: str) -> dict[str, Any]:
    path = OPERATORS_DIR / f"{char_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Operator data not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_curation(char_id: str) -> dict[str, Any] | None:
    path = CURATIONS_DIR / f"{char_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


class OperatorIndex:
    """Fast lookup tables over a single compiled operator JSON."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.char_id: str = data["meta"]["id"]
        self.graphs: dict[str, dict[str, Any]] = {g["id"]: g for g in data.get("graphs") or []}
        self.graph_nodes: dict[tuple[str, str], dict[str, Any]] = {}
        self.non_pres_evs: dict[str, dict[str, Any]] = {}
        self.all_graph_evs: dict[str, dict[str, Any]] = {}

        for gid, g in self.graphs.items():
            for n in g.get("nodes") or []:
                nid = n["id"]
                self.graph_nodes[(gid, nid)] = n
                ev = make_graph_ev(self.char_id, gid, nid)
                self.all_graph_evs[ev] = {"graphId": gid, "node": n}
                if not n.get("isPresentation"):
                    self.non_pres_evs[ev] = {"graphId": gid, "node": n}

        self.buffs: dict[str, dict[str, Any]] = data.get("buffSubgraphs") or {}
        self.buff_nodes: dict[tuple[str, str], dict[str, Any]] = {}
        for bk, b in self.buffs.items():
            for n in b.get("nodes") or []:
                self.buff_nodes[(bk, n["id"])] = n

    def resolve_ev(self, ref: str) -> dict[str, Any] | None:
        p = parse_ev(ref)
        if not p or p["charId"] != self.char_id:
            return None
        if p["kind"] == "graph_node":
            node = self.graph_nodes.get((p["graphId"], p["nodeId"]))
            if not node:
                return None
            return {**p, "node": node}
        if p["kind"] == "buff":
            buff = self.buffs.get(p["buffKey"])
            if not buff:
                return None
            return {**p, "buff": buff}
        if p["kind"] == "buff_node":
            node = self.buff_nodes.get((p["buffKey"], p["nodeId"]))
            if not node:
                return None
            return {**p, "node": node}
        return None


# ---------------------------------------------------------------------------
# Verification & Graph Accounting
# ---------------------------------------------------------------------------
def verify_curation(op_data: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    idx = OperatorIndex(op_data)
    errors: list[str] = []
    warnings: list[str] = []

    if cur.get("charId") != idx.char_id:
        errors.append(f"charId mismatch: expected {idx.char_id}, got {cur.get('charId')!r}")

    # Banned copy & bare multiplier check across entire curation JSON
    serialized = json.dumps(cur, ensure_ascii=False)
    for banned in BANNED_COPY:
        if banned in serialized:
            errors.append(f"Forbidden copy found in curation: {banned!r}")
    bare_scales = BARE_SCALE_RE.findall(serialized)
    if bare_scales:
        errors.append(
            f"Bare multiplier placeholder without :0% or :x format found: {bare_scales[:3]}"
        )

    # Summary checks
    summary = cur.get("summary") or {}
    if not isinstance(summary, dict):
        errors.append("summary must be an object")
    else:
        if not (summary.get("headline") or "").strip():
            errors.append("summary.headline is required and non-empty")
        if not (summary.get("coreLoop") or "").strip():
            errors.append("summary.coreLoop is required and non-empty")
        for i, hl in enumerate(summary.get("highlights") or []):
            for ref in hl.get("refs") or []:
                if not idx.resolve_ev(ref):
                    errors.append(f"summary.highlights[{i}] dangling ref: {ref}")
        for i, q in enumerate(summary.get("quirks") or []):
            sev = q.get("severity", "info")
            if sev not in VALID_QUIRK_SEVERITIES:
                errors.append(f"summary.quirks[{i}] invalid severity: {sev!r}")
            refs = q.get("refs") or []
            if not refs:
                warnings.append(f"summary.quirks[{i}] ({q.get('id')}) has no ev: refs")
            for ref in refs:
                if not idx.resolve_ev(ref):
                    errors.append(f"summary.quirks[{i}] dangling ref: {ref}")
        for i, en in enumerate(summary.get("equipNotes") or []):
            for ref in en.get("refs") or []:
                if not idx.resolve_ev(ref):
                    errors.append(f"summary.equipNotes[{i}] dangling ref: {ref}")

    # Partition tracking for non-presentation graph nodes
    # ev -> ("macro:<id>" | "glue" | "kept")
    assignments: dict[str, str] = {}
    macro_ids_by_graph: dict[str, set[str]] = {}
    macro_id_set: set[str] = set()
    kept_node_ids_by_graph: dict[str, set[str]] = {}

    # 1. Macros
    macros = cur.get("macros") or []
    for i, m in enumerate(macros):
        mid = m.get("id")
        gid = m.get("graphId")
        role = m.get("role")
        if not mid or not isinstance(mid, str):
            errors.append(f"macros[{i}] missing string id")
            continue
        if mid in macro_id_set:
            errors.append(f"duplicate macro id: {mid}")
        macro_id_set.add(mid)
        if gid not in idx.graphs:
            errors.append(f"macro {mid}: unknown graphId {gid!r}")
            continue
        if mid in {n["id"] for n in idx.graphs[gid].get("nodes") or []}:
            errors.append(f"macro {mid}: collides with raw nodeId in graph {gid}")
        macro_ids_by_graph.setdefault(gid, set()).add(mid)

        if role not in VALID_MACRO_ROLES:
            errors.append(f"macro {mid}: invalid role {role!r}")
        if not (m.get("title") or "").strip():
            errors.append(f"macro {mid}: missing title")
        if not (m.get("summary") or "").strip():
            errors.append(f"macro {mid}: missing summary")

        srefs = m.get("sourceRefs") or []
        if not srefs:
            errors.append(f"macro {mid}: sourceRefs cannot be empty")
            continue

        graph_member_scopes: set[str] = set()
        graph_member_count = 0
        for ref in srefs:
            res = idx.resolve_ev(ref)
            if not res:
                errors.append(f"macro {mid}: dangling sourceRef {ref}")
                continue
            if res["kind"] == "graph_node":
                if res["graphId"] != gid:
                    errors.append(
                        f"macro {mid}: graph_node sourceRef {ref} belongs to {res['graphId']!r}, not macro.graphId {gid!r}"
                    )
                    continue
                graph_member_count += 1
                node = res["node"]
                graph_member_scopes.add(equip_scope_signature(node.get("equipScope")))
                if ref in assignments:
                    errors.append(
                        f"macro {mid}: node {ref} already assigned to {assignments[ref]}"
                    )
                else:
                    assignments[ref] = f"macro:{mid}"

        if graph_member_count == 0:
            errors.append(f"macro {mid}: must include at least one g/{gid}::... node in sourceRefs")
        if len(graph_member_scopes) > 1:
            errors.append(
                f"macro {mid}: mixes incompatible equipScopes across sourceRefs: {sorted(graph_member_scopes)}"
            )

    # 2. Glue
    glue_list = cur.get("glue") or []
    for i, g_item in enumerate(glue_list):
        ref = g_item.get("ref")
        reason = (g_item.get("reason") or "").strip()
        if not reason:
            errors.append(f"glue[{i}] ({ref}): missing reason")
        res = idx.resolve_ev(ref)
        if not res or res["kind"] != "graph_node":
            errors.append(f"glue[{i}]: invalid or dangling graph_node ref {ref!r}")
            continue
        if ref in assignments:
            errors.append(f"glue[{i}]: node {ref} already assigned to {assignments[ref]}")
        else:
            assignments[ref] = "glue"

    # 3. Kept
    kept_list = cur.get("kept") or []
    for i, k_item in enumerate(kept_list):
        ref = k_item.get("ref")
        res = idx.resolve_ev(ref)
        if not res or res["kind"] != "graph_node":
            errors.append(f"kept[{i}]: invalid or dangling graph_node ref {ref!r}")
            continue
        role = k_item.get("role")
        if role and role not in VALID_MACRO_ROLES:
            errors.append(f"kept[{i}] ({ref}): invalid role {role!r}")
        if ref in assignments:
            errors.append(f"kept[{i}]: node {ref} already assigned to {assignments[ref]}")
        else:
            assignments[ref] = "kept"
            kept_node_ids_by_graph.setdefault(res["graphId"], set()).add(res["nodeId"])

    # 4. State Edges
    state_edges = cur.get("stateEdges") or []
    se_ids: set[str] = set()
    for i, se in enumerate(state_edges):
        seid = se.get("id")
        gid = se.get("graphId")
        src = se.get("source")
        tgt = se.get("target")
        kind = se.get("kind")
        if not seid:
            errors.append(f"stateEdges[{i}]: missing id")
        elif seid in se_ids:
            errors.append(f"duplicate stateEdge id: {seid}")
        else:
            se_ids.add(seid)
        if gid not in idx.graphs:
            errors.append(f"stateEdge {seid}: unknown graphId {gid!r}")
            continue
        if kind not in VALID_STATE_EDGE_KINDS:
            errors.append(f"stateEdge {seid}: invalid kind {kind!r}")
        if not (se.get("label") or "").strip():
            errors.append(f"stateEdge {seid}: missing label")
        valid_targets = macro_ids_by_graph.get(gid, set()) | kept_node_ids_by_graph.get(gid, set())
        if src not in valid_targets:
            errors.append(f"stateEdge {seid}: source {src!r} is not a surviving macro or kept node in graph {gid!r}")
        if tgt not in valid_targets:
            errors.append(f"stateEdge {seid}: target {tgt!r} is not a surviving macro or kept node in graph {gid!r}")
        if src == tgt:
            errors.append(f"stateEdge {seid}: self-loop on {src!r}")
        bk = se.get("buffKey")
        if bk and bk not in idx.buffs:
            errors.append(f"stateEdge {seid}: unknown buffKey {bk!r}")
        for ref in se.get("refs") or []:
            if not idx.resolve_ev(ref):
                errors.append(f"stateEdge {seid}: dangling ref {ref}")

    # 5. Buff Roles
    buff_roles = cur.get("buffRoles") or {}
    if not isinstance(buff_roles, dict):
        errors.append("buffRoles must be an object")
        buff_roles = {}
    for bk, info in buff_roles.items():
        if bk not in idx.buffs:
            errors.append(f"buffRoles[{bk!r}]: unknown buffKey")
            continue
        role = info.get("role")
        if role not in VALID_BUFF_ROLES:
            errors.append(f"buffRoles[{bk!r}]: invalid role {role!r}")
        if not (info.get("title") or "").strip():
            errors.append(f"buffRoles[{bk!r}]: missing title")
        if not (info.get("summary") or "").strip():
            errors.append(f"buffRoles[{bk!r}]: missing summary")
        fm = info.get("foldedIntoMacroId")
        if fm and fm not in macro_id_set:
            errors.append(f"buffRoles[{bk!r}]: foldedIntoMacroId {fm!r} not found in macros")

    # 6. Accounting & Coverage
    unaccounted_by_graph: dict[str, list[dict[str, Any]]] = {}
    accounted_non_pres = 0
    for ev, entry in idx.non_pres_evs.items():
        if ev in assignments:
            accounted_non_pres += 1
        else:
            gid = entry["graphId"]
            n = entry["node"]
            unaccounted_by_graph.setdefault(gid, []).append(
                {
                    "ev": ev,
                    "id": n["id"],
                    "kind": n["kind"],
                    "title": n["title"],
                    "className": n["className"],
                    "equipScope": n.get("equipScope"),
                }
            )

    total_non_pres = len(idx.non_pres_evs)
    node_cov = 100.0 if total_non_pres == 0 else round(100.0 * accounted_non_pres / total_non_pres, 2)
    unclassified_buffs = [bk for bk in idx.buffs.keys() if bk not in buff_roles]
    total_buffs = len(idx.buffs)
    classified_buffs = total_buffs - len(unclassified_buffs)
    buff_cov = 100.0 if total_buffs == 0 else round(100.0 * classified_buffs / total_buffs, 2)

    if unaccounted_by_graph:
        missing_total = total_non_pres - accounted_non_pres
        errors.append(
            f"Incomplete graph accounting: {missing_total}/{total_non_pres} non-presentation nodes unaccounted ({node_cov}%)"
        )
    if unclassified_buffs:
        errors.append(
            f"Incomplete buffRoles: {len(unclassified_buffs)}/{total_buffs} buffs unclassified ({buff_cov}%)"
        )

    return {
        "charId": idx.char_id,
        "operatorName": op_data["meta"]["name"],
        "valid": len(errors) == 0,
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "totalNonPresNodes": total_non_pres,
            "accountedNonPresNodes": accounted_non_pres,
            "nodeCoveragePct": node_cov,
            "macroCount": len(macros),
            "glueCount": len(glue_list),
            "keptCount": len(kept_list),
            "stateEdgeCount": len(state_edges),
            "totalBuffs": total_buffs,
            "classifiedBuffs": classified_buffs,
            "buffCoveragePct": buff_cov,
            "quirkCount": len((summary.get("quirks") or []) if isinstance(summary, dict) else []),
        },
        "unaccountedByGraph": unaccounted_by_graph,
        "unclassifiedBuffs": unclassified_buffs,
    }


# ---------------------------------------------------------------------------
# Subcommand Handlers
# ---------------------------------------------------------------------------
def cmd_list(_args: argparse.Namespace) -> int:
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    rows = []
    for op in index.get("operators") or []:
        cid = op["id"]
        cur = load_curation(cid)
        row: dict[str, Any] = {
            "id": cid,
            "entityType": op.get("entityType", "operator"),
            "name": op["name"],
            "profession": op["profession"],
            "rarity": op["rarity"],
            "nodeCount": op.get("nodeCount"),
            "buffCount": op.get("buffCount"),
            "curated": cur is not None,
        }
        if cur is not None:
            v = verify_curation(load_operator(cid), cur)
            row["valid"] = v["valid"]
            row["nodeCoveragePct"] = v["stats"]["nodeCoveragePct"]
            row["buffCoveragePct"] = v["stats"]["buffCoveragePct"]
            row["macros"] = v["stats"]["macroCount"]
            row["glue"] = v["stats"]["glueCount"]
            row["stateEdges"] = v["stats"]["stateEdgeCount"]
            row["quirks"] = v["stats"]["quirkCount"]
        rows.append(row)
    print(json.dumps({"operatorCount": len(rows), "operators": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    meta = op["meta"]
    cid = meta["id"]

    visible_talents = []
    hidden_talent_count = 0
    for t in meta.get("talents") or []:
        if t.get("isHidden"):
            hidden_talent_count += 1
            continue
        top = (t.get("candidates") or [{}])[-1]
        visible_talents.append(
            {
                "index": t["index"],
                "name": t["name"],
                "description": top.get("description", ""),
                "bb": top.get("bb") or {},
            }
        )

    skills_summary = []
    for sk in meta.get("skills") or []:
        top = (sk.get("levels") or [{}])[-1]
        skills_summary.append(
            {
                "index": sk["index"],
                "id": sk["id"],
                "name": sk["name"],
                "spType": sk.get("spType"),
                "skillType": sk.get("skillType"),
                "spCost": top.get("spCost"),
                "initSp": top.get("initSp"),
                "duration": top.get("duration"),
                "description": top.get("description", ""),
                "bb": top.get("bb") or {},
            }
        )

    equips_summary = []
    for eq in meta.get("equips") or []:
        stages = []
        for st in eq.get("stages") or []:
            stages.append(
                {
                    "stage": st["stage"],
                    "traitOverride": st.get("traitOverride") or "",
                    "talentOverrides": [
                        {
                            "talentIndex": to.get("talentIndex"),
                            "name": to.get("name"),
                            "description": to.get("description"),
                            "bb": to.get("bb") or {},
                        }
                        for to in (st.get("talentOverrides") or [])
                    ],
                }
            )
        equips_summary.append(
            {"id": eq["id"], "name": eq["name"], "typeName": eq["typeName"], "stages": stages}
        )

    graphs_summary = []
    for g in op.get("graphs") or []:
        nodes = g.get("nodes") or []
        non_pres = [n for n in nodes if not n.get("isPresentation")]
        base_only = sum(1 for n in non_pres if (n.get("equipScope") or {}).get("mode") == "base_only")
        equip_only = sum(1 for n in non_pres if (n.get("equipScope") or {}).get("mode") == "equip_only")
        graphs_summary.append(
            {
                "id": g["id"],
                "category": g.get("category"),
                "label": g.get("label"),
                "sublabel": g.get("sublabel"),
                "totalNodes": len(nodes),
                "nonPresNodes": len(non_pres),
                "baseOnlyNodes": base_only,
                "equipOnlyNodes": equip_only,
                "edges": len(g.get("edges") or []),
            }
        )

    buffs_summary = []
    for bk, b in (op.get("buffSubgraphs") or {}).items():
        buffs_summary.append(
            {
                "buffKey": bk,
                "ev": make_buff_ev(cid, bk),
                "templateKey": b.get("templateKey"),
                "isMarker": bool(b.get("isMarker")),
                "eventCount": b.get("eventCount", 0),
                "xrefCount": b.get("xrefCount", 0),
                "attributes": (b.get("attributes") or [])[:4],
                "abnormalFlags": b.get("abnormalFlags") or [],
                "abnormalImmunes": b.get("abnormalImmunes") or [],
                "lifeTime": b.get("lifeTime"),
                "overrideType": b.get("overrideType"),
            }
        )

    xrefs_compact = {}
    for bk, items in (op.get("buffXrefs") or {}).items():
        if not items:
            continue
        xrefs_compact[bk] = [
            {
                "role": it["role"],
                "loc": f"{it['locationType']}:{it['locationId']}",
                "ev": (
                    make_graph_ev(cid, it["locationId"], it["nodeId"])
                    if it["locationType"] == "graph"
                    else make_buff_ev(cid, it["locationId"], it["nodeId"])
                ),
                "cls": it.get("nodeClassName"),
                "detail": it.get("detail"),
            }
            for it in items
        ]

    out = {
        "meta": {
            "id": cid,
            "entityType": meta.get("entityType", "operator"),
            "name": meta["name"],
            "appellation": meta.get("appellation"),
            "profession": meta.get("profession"),
            "subProfessionId": meta.get("subProfessionId"),
            "rarity": meta.get("rarity"),
            "description": meta.get("description"),
            "talents": visible_talents,
            "hiddenTalentCount": hidden_talent_count,
            "skills": skills_summary,
            "equips": equips_summary,
            "tokens": meta.get("tokens") or [],
        },
        "graphs": graphs_summary,
        "buffs": buffs_summary,
        "buffXrefs": xrefs_compact,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_graph(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    cid = op["meta"]["id"]
    g = next((x for x in (op.get("graphs") or []) if x["id"] == args.graph_id), None)
    if not g:
        print(json.dumps({"error": f"Graph {args.graph_id!r} not found in {cid}"}, ensure_ascii=False), file=sys.stderr)
        return 1

    nodes_out = []
    kept_ids = set()
    for n in g.get("nodes") or []:
        if not args.include_presentation and n.get("isPresentation"):
            continue
        kept_ids.add(n["id"])
        nodes_out.append(
            {
                "ev": make_graph_ev(cid, g["id"], n["id"]),
                "id": n["id"],
                "kind": n["kind"],
                "title": n["title"],
                "className": n["className"],
                "isPresentation": bool(n.get("isPresentation")),
                "summary": n.get("summary", ""),
                "pins": n.get("pins") or [],
                "buffKey": n.get("buffKey"),
                "targetGraphId": n.get("targetGraphId"),
                "rangeId": n.get("rangeId"),
                "equipScope": n.get("equipScope"),
            }
        )

    edges_out = [
        {
            "id": e["id"],
            "source": e["source"],
            "target": e["target"],
            "edgeType": e.get("edgeType"),
            "label": e.get("label", ""),
        }
        for e in (g.get("edges") or [])
        if e["source"] in kept_ids and e["target"] in kept_ids
    ]

    print(
        json.dumps(
            {
                "charId": cid,
                "graphId": g["id"],
                "category": g.get("category"),
                "label": g.get("label"),
                "sublabel": g.get("sublabel"),
                "nodes": nodes_out,
                "edges": edges_out,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_buff(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    cid = op["meta"]["id"]
    b = (op.get("buffSubgraphs") or {}).get(args.buff_key)
    if not b:
        print(json.dumps({"error": f"Buff {args.buff_key!r} not found in {cid}"}, ensure_ascii=False), file=sys.stderr)
        return 1

    nodes_out = [
        {
            "ev": make_buff_ev(cid, args.buff_key, n["id"]),
            "id": n["id"],
            "kind": n["kind"],
            "title": n["title"],
            "className": n["className"],
            "isPresentation": bool(n.get("isPresentation")),
            "summary": n.get("summary", ""),
            "pins": n.get("pins") or [],
            "buffKey": n.get("buffKey"),
            "targetGraphId": n.get("targetGraphId"),
        }
        for n in (b.get("nodes") or [])
    ]
    xrefs = [
        {
            **it,
            "ev": (
                make_graph_ev(cid, it["locationId"], it["nodeId"])
                if it["locationType"] == "graph"
                else make_buff_ev(cid, it["locationId"], it["nodeId"])
            ),
        }
        for it in ((op.get("buffXrefs") or {}).get(args.buff_key) or [])
    ]
    out = {
        "ev": make_buff_ev(cid, args.buff_key),
        "buffKey": b["buffKey"],
        "templateKey": b.get("templateKey"),
        "title": b.get("title"),
        "isMarker": bool(b.get("isMarker")),
        "lifeTime": b.get("lifeTime"),
        "durationKey": b.get("durationKey"),
        "overrideType": b.get("overrideType"),
        "attributes": b.get("attributes") or [],
        "abnormalFlags": b.get("abnormalFlags") or [],
        "abnormalImmunes": b.get("abnormalImmunes") or [],
        "blackboard": b.get("blackboard") or {},
        "eventCount": b.get("eventCount", 0),
        "nodes": nodes_out,
        "edges": b.get("edges") or [],
        "xrefs": xrefs,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_node(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    idx = OperatorIndex(op)
    res = idx.resolve_ev(args.ev_ref)
    if not res:
        print(json.dumps({"error": f"Could not resolve {args.ev_ref!r}"}, ensure_ascii=False), file=sys.stderr)
        return 1

    if res["kind"] == "graph_node":
        g = idx.graphs[res["graphId"]]
        nid = res["nodeId"]
        incoming = [e for e in g.get("edges") or [] if e["target"] == nid]
        outgoing = [e for e in g.get("edges") or [] if e["source"] == nid]
        out = {"ev": args.ev_ref, "graphId": res["graphId"], "node": res["node"], "incoming": incoming, "outgoing": outgoing}
    elif res["kind"] == "buff_node":
        b = idx.buffs[res["buffKey"]]
        nid = res["nodeId"]
        incoming = [e for e in b.get("edges") or [] if e["target"] == nid]
        outgoing = [e for e in b.get("edges") or [] if e["source"] == nid]
        out = {"ev": args.ev_ref, "buffKey": res["buffKey"], "node": res["node"], "incoming": incoming, "outgoing": outgoing}
    else:
        out = {"ev": args.ev_ref, "buff": res["buff"]}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_accounting(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    cur = load_curation(args.char_id) or {"charId": op["meta"]["id"]}
    report = verify_curation(op, cur)
    print(
        json.dumps(
            {
                "charId": report["charId"],
                "operatorName": report["operatorName"],
                "hasCurationFile": (CURATIONS_DIR / f"{args.char_id}.json").exists(),
                "stats": report["stats"],
                "unaccountedByGraph": report["unaccountedByGraph"],
                "unclassifiedBuffs": report["unclassifiedBuffs"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def make_empty_curation(op: dict[str, Any]) -> dict[str, Any]:
    meta = op["meta"]
    return {
        "schemaVersion": "1.0",
        "charId": meta["id"],
        "operatorName": meta["name"],
        "curatedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "curator": "arkbp/agent",
        "summary": {
            "headline": "",
            "coreLoop": "",
            "highlights": [],
            "quirks": [],
            "equipNotes": [],
        },
        "macros": [],
        "glue": [],
        "kept": [],
        "stateEdges": [],
        "buffRoles": {},
    }


def rebuild_curations_index() -> dict[str, Any]:
    CURATIONS_DIR.mkdir(parents=True, exist_ok=True)
    entries = {}
    for p in sorted(CURATIONS_DIR.glob("*.json")):
        if p.name == "index.json":
            continue
        cid = p.stem
        try:
            op = load_operator(cid)
            cur = json.loads(p.read_text(encoding="utf-8"))
            v = verify_curation(op, cur)
            entries[cid] = {
                "charId": cid,
                "operatorName": op["meta"]["name"],
                "valid": v["valid"],
                "curatedAt": cur.get("curatedAt"),
                "headline": (cur.get("summary") or {}).get("headline", ""),
                "stats": v["stats"],
            }
        except Exception as exc:
            entries[cid] = {"charId": cid, "valid": False, "error": str(exc)}
    payload = {
        "schemaVersion": "1.0",
        "updatedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(entries),
        "curations": entries,
    }
    CURATIONS_INDEX_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def cmd_init(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    CURATIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = CURATIONS_DIR / f"{args.char_id}.json"
    if path.exists() and not args.force:
        print(json.dumps({"error": f"{path} already exists (use --force to overwrite)"}, ensure_ascii=False), file=sys.stderr)
        return 1
    cur = make_empty_curation(op)
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rebuild_curations_index()
    print(json.dumps({"initialized": str(path), "charId": args.char_id}, ensure_ascii=False, indent=2))
    return 0


def merge_curation(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base))
    if "summary" in patch and isinstance(patch["summary"], dict):
        out.setdefault("summary", {})
        for k, v in patch["summary"].items():
            out["summary"][k] = v

    if "macros" in patch:
        by_id = {m["id"]: m for m in (out.get("macros") or []) if m.get("id")}
        for m in patch["macros"] or []:
            by_id[m["id"]] = m
        out["macros"] = list(by_id.values())

    if "glue" in patch:
        by_ref = {g["ref"]: g for g in (out.get("glue") or []) if g.get("ref")}
        for g in patch["glue"] or []:
            by_ref[g["ref"]] = g
        out["glue"] = list(by_ref.values())

    if "kept" in patch:
        by_ref = {k["ref"]: k for k in (out.get("kept") or []) if k.get("ref")}
        for k in patch["kept"] or []:
            by_ref[k["ref"]] = k
        out["kept"] = list(by_ref.values())

    if "stateEdges" in patch:
        by_id = {e["id"]: e for e in (out.get("stateEdges") or []) if e.get("id")}
        for e in patch["stateEdges"] or []:
            by_id[e["id"]] = e
        out["stateEdges"] = list(by_id.values())

    if "buffRoles" in patch and isinstance(patch["buffRoles"], dict):
        out.setdefault("buffRoles", {})
        out["buffRoles"].update(patch["buffRoles"])

    for k in ("curator",):
        if k in patch:
            out[k] = patch[k]
    return out


def cmd_apply(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    if args.file == "-":
        patch = json.loads(sys.stdin.read())
    else:
        patch = json.loads(Path(args.file).read_text(encoding="utf-8"))

    existing = load_curation(args.char_id)
    if args.merge and existing is not None:
        cur = merge_curation(existing, patch)
    else:
        base = make_empty_curation(op)
        cur = merge_curation(base, patch)

    cur["schemaVersion"] = "1.0"
    cur["charId"] = op["meta"]["id"]
    cur["operatorName"] = op["meta"]["name"]
    cur["curatedAt"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    report = verify_curation(op, cur)
    if args.strict and not report["valid"]:
        print(json.dumps({"saved": False, **report}, ensure_ascii=False, indent=2))
        return 1

    CURATIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = CURATIONS_DIR / f"{args.char_id}.json"
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not getattr(args, "no_index", False):
        rebuild_curations_index()
    print(json.dumps({"saved": True, "path": str(path), **report}, ensure_ascii=False, indent=2))
    return 0 if report["valid"] else 2


def cmd_verify(args: argparse.Namespace) -> int:
    if args.all:
        CURATIONS_DIR.mkdir(parents=True, exist_ok=True)
        files = [p for p in sorted(CURATIONS_DIR.glob("*.json")) if p.name != "index.json"]
        if not files:
            print(json.dumps({"verified": 0, "allValid": True, "reports": []}, ensure_ascii=False, indent=2))
            return 0
        reports = []
        all_ok = True
        for p in files:
            cid = p.stem
            op = load_operator(cid)
            cur = json.loads(p.read_text(encoding="utf-8"))
            r = verify_curation(op, cur)
            if not r["valid"]:
                all_ok = False
            reports.append(
                {
                    "charId": r["charId"],
                    "operatorName": r["operatorName"],
                    "valid": r["valid"],
                    "errorCount": r["errorCount"],
                    "warningCount": r["warningCount"],
                    "errors": r["errors"],
                    "stats": r["stats"],
                }
            )
        print(json.dumps({"verified": len(reports), "allValid": all_ok, "reports": reports}, ensure_ascii=False, indent=2))
        return 0 if all_ok else 1

    if not args.char_id:
        print("Error: pass <char_id> or --all", file=sys.stderr)
        return 1
    op = load_operator(args.char_id)
    cur = load_curation(args.char_id)
    if cur is None:
        print(json.dumps({"charId": args.char_id, "valid": False, "errors": ["No curation file found"]}, ensure_ascii=False, indent=2))
        return 1
    r = verify_curation(op, cur)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["valid"] else 1


def cmd_build_index(_args: argparse.Namespace) -> int:
    payload = rebuild_curations_index()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    path = CURATIONS_DIR / f"{args.char_id}.json"
    removed = False
    if path.exists():
        path.unlink()
        removed = True
    rebuild_curations_index()
    print(json.dumps({"charId": args.char_id, "removed": removed}, ensure_ascii=False, indent=2))
    return 0


def _equip_scope_visible(scope: dict[str, Any] | None, equip_id: str | None, stage: int) -> bool:
    if not scope:
        return True
    mode = scope.get("mode")
    if mode == "equip_only":
        return bool(equip_id and scope.get("equipId") == equip_id and int(scope.get("minStage", 1)) <= stage <= int(scope.get("maxStage", 3)))
    if mode == "base_only":
        if not equip_id:
            return True
        for rep in scope.get("replacedByEquipStages") or []:
            if rep.get("equipId") == equip_id and int(rep.get("minStage", 1)) <= stage <= int(rep.get("maxStage", 3)):
                return False
        return True
    return True


def rewrite_graph_preview(
    op: dict[str, Any],
    cur: dict[str, Any],
    graph_id: str,
    equip_id: str | None = None,
    stage: int = 0,
) -> dict[str, Any]:
    cid = op["meta"]["id"]
    g = next((x for x in (op.get("graphs") or []) if x["id"] == graph_id), None)
    if not g:
        raise ValueError(f"Graph {graph_id!r} not found")

    # 1. Filter by equipScope and non-presentation
    raw_nodes = {
        n["id"]: n
        for n in (g.get("nodes") or [])
        if not n.get("isPresentation") and _equip_scope_visible(n.get("equipScope"), equip_id, stage)
    }
    edges = [
        {"source": e["source"], "target": e["target"], "edgeType": e.get("edgeType", "exec"), "label": e.get("label", "")}
        for e in (g.get("edges") or [])
        if e["source"] in raw_nodes and e["target"] in raw_nodes
    ]

    # 2. Bypass glue nodes transitively
    glue_ids = set()
    for item in cur.get("glue") or []:
        p = parse_ev(item.get("ref", ""))
        if p and p["kind"] == "graph_node" and p["graphId"] == graph_id and p["nodeId"] in raw_nodes:
            glue_ids.add(p["nodeId"])

    active_ids = set(raw_nodes.keys()) - glue_ids
    adj: dict[str, list[dict[str, Any]]] = {}
    for e in edges:
        adj.setdefault(e["source"], []).append(e)

    bridged_edges: list[dict[str, Any]] = []
    seen_e: set[tuple[str, str, str]] = set()
    for src in active_ids:
        # BFS through glue nodes
        stack = [(e["target"], e["edgeType"], e["label"]) for e in adj.get(src, [])]
        visited_glue: set[str] = set()
        while stack:
            tgt, etype, lbl = stack.pop(0)
            if tgt in active_ids:
                if tgt != src:
                    k = (src, tgt, lbl)
                    if k not in seen_e:
                        seen_e.add(k)
                        bridged_edges.append({"source": src, "target": tgt, "edgeType": etype, "label": lbl})
            elif tgt in glue_ids and tgt not in visited_glue:
                visited_glue.add(tgt)
                for ne in adj.get(tgt, []):
                    next_lbl = ne["label"] or lbl
                    stack.append((ne["target"], ne["edgeType"] or etype, next_lbl))

    # 3. Collapse macros
    node_to_macro: dict[str, str] = {}
    active_macros: dict[str, dict[str, Any]] = {}
    for m in cur.get("macros") or []:
        if m.get("graphId") != graph_id:
            continue
        members = []
        for ref in m.get("sourceRefs") or []:
            p = parse_ev(ref)
            if p and p["kind"] == "graph_node" and p["graphId"] == graph_id and p["nodeId"] in active_ids:
                members.append(p["nodeId"])
        if members:
            active_macros[m["id"]] = {**m, "activeMemberCount": len(members)}
            for nid in members:
                node_to_macro[nid] = m["id"]

    # 4. Kept overrides
    kept_map: dict[str, dict[str, Any]] = {}
    for k in cur.get("kept") or []:
        p = parse_ev(k.get("ref", ""))
        if p and p["kind"] == "graph_node" and p["graphId"] == graph_id:
            kept_map[p["nodeId"]] = k

    out_nodes: list[dict[str, Any]] = []
    surviving_ids: set[str] = set()
    for mid, m in active_macros.items():
        surviving_ids.add(mid)
        out_nodes.append({"id": mid, "type": "macro", "role": m["role"], "title": m["title"], "members": m["activeMemberCount"]})
    for nid in active_ids:
        if nid in node_to_macro:
            continue
        surviving_ids.add(nid)
        n = raw_nodes[nid]
        ov = kept_map.get(nid) or {}
        out_nodes.append({"id": nid, "type": "kept", "role": ov.get("role"), "title": ov.get("title") or n["title"]})

    out_edges: list[dict[str, Any]] = []
    seen_out: set[tuple[str, str, str]] = set()
    for e in bridged_edges:
        s = node_to_macro.get(e["source"], e["source"])
        t = node_to_macro.get(e["target"], e["target"])
        if s == t or s not in surviving_ids or t not in surviving_ids:
            continue
        k = (s, t, e["label"])
        if k not in seen_out:
            seen_out.add(k)
            out_edges.append({"source": s, "target": t, "edgeType": e["edgeType"], "label": e["label"]})

    # 5. State edges
    for se in cur.get("stateEdges") or []:
        if se.get("graphId") != graph_id:
            continue
        if se["source"] in surviving_ids and se["target"] in surviving_ids:
            out_edges.append({"source": se["source"], "target": se["target"], "edgeType": f"state:{se['kind']}", "label": se["label"]})

    return {
        "charId": cid,
        "graphId": graph_id,
        "equip": f"{equip_id}@Lv{stage}" if equip_id else "none",
        "rawNodeCount": len(raw_nodes),
        "curatedNodeCount": len(out_nodes),
        "glueBypassed": len(glue_ids),
        "macrosActive": len(active_macros),
        "nodes": out_nodes,
        "edges": out_edges,
    }


def cmd_preview(args: argparse.Namespace) -> int:
    op = load_operator(args.char_id)
    cur = load_curation(args.char_id)
    if cur is None:
        print(json.dumps({"error": f"No curation found for {args.char_id}"}, ensure_ascii=False), file=sys.stderr)
        return 1
    out = rewrite_graph_preview(op, cur, args.graph_id, equip_id=args.equip, stage=args.stage)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="arkbp", description="Arknights Operator Blueprint DAG Curation CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List operators and curation status")

    p_dig = sub.add_parser("digest", help="L0 compact overview of one operator")
    p_dig.add_argument("char_id")

    p_g = sub.add_parser("graph", help="L1 compact DAG dump of one graph")
    p_g.add_argument("char_id")
    p_g.add_argument("graph_id")
    p_g.add_argument("--include-presentation", action="store_true")

    p_b = sub.add_parser("buff", help="L1/L2 Buff subgraph + xrefs dump")
    p_b.add_argument("char_id")
    p_b.add_argument("buff_key")

    p_n = sub.add_parser("node", help="L2 raw node payload + incident edges")
    p_n.add_argument("char_id")
    p_n.add_argument("ev_ref")

    p_acc = sub.add_parser("accounting", help="List unaccounted non-presentation nodes and unclassified buffs")
    p_acc.add_argument("char_id")

    p_init = sub.add_parser("init", help="Initialize an empty curation overlay file")
    p_init.add_argument("char_id")
    p_init.add_argument("--force", action="store_true")

    p_app = sub.add_parser("apply", help="Apply curation JSON (--file path or - for stdin) and verify")
    p_app.add_argument("char_id")
    p_app.add_argument("--file", required=True, help="JSON file path or '-' for stdin")
    p_app.add_argument("--merge", action="store_true", help="Merge into existing curation instead of replacing")
    p_app.add_argument("--strict", action="store_true", help="Refuse to save if verification has any errors")
    p_app.add_argument("--no-index", action="store_true", help="Skip rebuilding curations/index.json (safe for parallel batch workers)")

    p_ver = sub.add_parser("verify", help="Deterministically verify graph invariants and 100%% node accounting")
    p_ver.add_argument("char_id", nargs="?")
    p_ver.add_argument("--all", action="store_true")

    sub.add_parser("build-index", help="Rebuild public/data/curations/index.json")

    p_rst = sub.add_parser("reset", help="Delete curation overlay for an operator")
    p_rst.add_argument("char_id")

    p_pre = sub.add_parser("preview", help="Preview rewritten curated DAG for one graph and optional module")
    p_pre.add_argument("char_id")
    p_pre.add_argument("graph_id")
    p_pre.add_argument("--equip", default=None)
    p_pre.add_argument("--stage", type=int, default=0)

    args = parser.parse_args()
    handlers = {
        "list": cmd_list,
        "digest": cmd_digest,
        "graph": cmd_graph,
        "buff": cmd_buff,
        "node": cmd_node,
        "accounting": cmd_accounting,
        "init": cmd_init,
        "apply": cmd_apply,
        "verify": cmd_verify,
        "build-index": cmd_build_index,
        "reset": cmd_reset,
        "preview": cmd_preview,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
