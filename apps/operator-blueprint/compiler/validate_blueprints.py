#!/usr/bin/env python3
"""Validate compiled operator blueprint JSONs against SCHEMA.md."""

from __future__ import annotations

import json
import sys
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "public" / "data"
VALID_KINDS = {"event", "flow", "ability", "projectile", "buff", "action", "selector", "presentation"}
VALID_EDGE_TYPES = {"exec", "data", "scope", "modifier"}
VALID_CATEGORIES = {"overview", "mode", "talent", "skill", "token"}
VALID_XREF_ROLES = {"apply", "check", "remove"}
VALID_XREF_LOC_TYPES = {"graph", "buff"}
VALID_ENTITY_TYPES = {"operator", "boss"}
FORBIDDEN_PHRASES = ("点击钻入", "双击钻入", "事件脚本")


def main() -> int:
    index_path = DATA_DIR / "index.json"
    assert index_path.exists(), f"Missing {index_path}"
    idx = json.loads(index_path.read_text(encoding="utf-8"))
    ops = idx.get("operators") or []
    assert len(ops) >= 7, f"Expected >= 7 operators in index.json, got {len(ops)}"

    errors: list[str] = []
    rows: list[str] = []
    indexed_ids: set[str] = set()
    boss_count = 0
    op_count = 0

    for op in ops:
        cid = op["id"]
        indexed_ids.add(cid)
        idx_etype = op.get("entityType", "operator")
        if idx_etype not in VALID_ENTITY_TYPES:
            errors.append(f"{cid}: invalid index entityType {idx_etype!r}")
        op_path = DATA_DIR / "operators" / f"{cid}.json"
        if not op_path.exists():
            errors.append(f"Missing file: {op_path}")
            continue
        raw_text = op_path.read_text(encoding="utf-8")
        for phrase in FORBIDDEN_PHRASES:
            if phrase in raw_text:
                errors.append(f"{cid}: contains forbidden wording {phrase!r}")

        doc = json.loads(raw_text)
        for req_key in ("meta", "ranges", "graphs", "buffSubgraphs", "buffXrefs"):
            if req_key not in doc:
                errors.append(f"{cid}: missing top-level key {req_key}")

        meta = doc["meta"]
        meta_etype = meta.get("entityType", "operator")
        if meta_etype not in VALID_ENTITY_TYPES:
            errors.append(f"{cid}: invalid meta.entityType {meta_etype!r}")
        if meta_etype == "boss":
            boss_count += 1
            if not isinstance(meta.get("bossLevels"), list) or not meta["bossLevels"]:
                errors.append(f"{cid}: boss missing non-empty bossLevels")
        else:
            op_count += 1
        ranges = doc["ranges"]
        graphs = doc["graphs"]
        buffs = doc["buffSubgraphs"]
        buff_xrefs = doc.get("buffXrefs") or {}

        if not isinstance(buff_xrefs, dict):
            errors.append(f"{cid}: buffXrefs must be a dict")
        equip_ids = {e["id"] for e in (meta.get("equips") or [])}

        if not ranges:
            errors.append(f"{cid}: empty ranges dict")
        if not buffs and meta.get("entityType") != "boss" and meta.get("rarity", 6) >= 3:
            errors.append(f"{cid}: empty buffSubgraphs dict")

        graph_ids = {g["id"] for g in graphs}
        graph_node_ids: dict[str, set[str]] = {}
        cats: dict[str, int] = {}
        total_nodes = 0
        total_edges = 0
        pres_nodes = 0
        base_only_nodes = 0
        equip_only_nodes = 0

        for g in graphs:
            cat = g["category"]
            cats[cat] = cats.get(cat, 0) + 1
            if cat not in VALID_CATEGORIES:
                errors.append(f"{cid}/{g['id']}: invalid category {cat}")
            if not g["nodes"]:
                errors.append(f"{cid}/{g['id']}: empty nodes")
            nids: set[str] = set()
            for n in g["nodes"]:
                total_nodes += 1
                if n["id"] in nids:
                    errors.append(f"{cid}/{g['id']}: duplicate node id {n['id']}")
                nids.add(n["id"])
                if n["kind"] not in VALID_KINDS:
                    errors.append(f"{cid}/{g['id']}/{n['id']}: invalid kind {n['kind']}")
                if n.get("isPresentation"):
                    pres_nodes += 1
                if n.get("targetGraphId") and n["targetGraphId"] not in graph_ids:
                    errors.append(f"{cid}/{g['id']}/{n['id']}: dangling targetGraphId {n['targetGraphId']}")
                if n.get("buffKey") and n["buffKey"] not in buffs:
                    errors.append(f"{cid}/{g['id']}/{n['id']}: missing buffKey {n['buffKey']}")
                if n.get("rangeId") and n["rangeId"] not in ranges:
                    errors.append(f"{cid}/{g['id']}/{n['id']}: missing rangeId {n['rangeId']}")
                es = n.get("equipScope")
                if es is not None:
                    mode = es.get("mode")
                    if mode == "equip_only":
                        equip_only_nodes += 1
                        if es.get("equipId") not in equip_ids:
                            errors.append(f"{cid}/{g['id']}/{n['id']}: unknown equipScope.equipId {es.get('equipId')}")
                        min_s, max_s = es.get("minStage"), es.get("maxStage")
                        if not (isinstance(min_s, int) and isinstance(max_s, int) and 1 <= min_s <= max_s <= 3):
                            errors.append(f"{cid}/{g['id']}/{n['id']}: invalid equipScope stage range {min_s}..{max_s}")
                    elif mode == "base_only":
                        base_only_nodes += 1
                        reps = es.get("replacedByEquipStages") or []
                        if not reps:
                            errors.append(f"{cid}/{g['id']}/{n['id']}: base_only missing replacedByEquipStages")
                        for r in reps:
                            if r.get("equipId") not in equip_ids:
                                errors.append(f"{cid}/{g['id']}/{n['id']}: unknown replacedBy equipId {r.get('equipId')}")
                    else:
                        errors.append(f"{cid}/{g['id']}/{n['id']}: invalid equipScope.mode {mode}")
                    if not isinstance(es.get("talentIndex"), int):
                        errors.append(f"{cid}/{g['id']}/{n['id']}: equipScope.talentIndex must be int")
            graph_node_ids[g["id"]] = nids
            for e in g["edges"]:
                total_edges += 1
                if e["edgeType"] not in VALID_EDGE_TYPES:
                    errors.append(f"{cid}/{g['id']}/{e['id']}: invalid edgeType {e['edgeType']}")
                if e["source"] not in nids or e["target"] not in nids:
                    errors.append(f"{cid}/{g['id']}/{e['id']}: dangling edge {e['source']} -> {e['target']}")

        req_cats = ["overview", "mode", "talent"]
        if meta.get("skills"):
            req_cats.append("skill")
        for req_cat in req_cats:
            if cats.get(req_cat, 0) == 0:
                errors.append(f"{cid}: missing required graph category {req_cat}")

        buff_nodes = 0
        buff_edges = 0
        buff_events = 0
        buff_node_ids: dict[str, set[str]] = {}
        marker_buffs = 0
        for bk, bg in buffs.items():
            buff_events += bg.get("eventCount", 0)
            if not isinstance(bg.get("isMarker"), bool):
                errors.append(f"{cid}/buff/{bk}: missing boolean isMarker")
            elif bg["isMarker"]:
                marker_buffs += 1
            expected_xc = len(buff_xrefs.get(bk, []))
            if bg.get("xrefCount") != expected_xc:
                errors.append(f"{cid}/buff/{bk}: xrefCount={bg.get('xrefCount')} != len(buffXrefs)={expected_xc}")
            bnids = set()
            for n in bg["nodes"]:
                buff_nodes += 1
                bnids.add(n["id"])
                if n["kind"] not in VALID_KINDS:
                    errors.append(f"{cid}/buff/{bk}/{n['id']}: invalid kind {n['kind']}")
                if n.get("targetGraphId") and n["targetGraphId"] not in graph_ids:
                    errors.append(f"{cid}/buff/{bk}/{n['id']}: dangling targetGraphId {n['targetGraphId']}")
            buff_node_ids[bk] = bnids
            for e in bg["edges"]:
                buff_edges += 1
                if e["edgeType"] not in VALID_EDGE_TYPES:
                    errors.append(f"{cid}/buff/{bk}/{e['id']}: invalid edgeType {e['edgeType']}")
                if e["source"] not in bnids or e["target"] not in bnids:
                    errors.append(f"{cid}/buff/{bk}/{e['id']}: dangling edge {e['source']} -> {e['target']}")

        # Validate buffXrefs integrity
        total_xrefs = 0
        for bk, items in buff_xrefs.items():
            if bk not in buffs:
                errors.append(f"{cid}/buffXrefs: key {bk!r} missing from buffSubgraphs")
            for idx_x, item in enumerate(items):
                total_xrefs += 1
                if item.get("role") not in VALID_XREF_ROLES:
                    errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: invalid role {item.get('role')}")
                lt = item.get("locationType")
                lid = item.get("locationId")
                nid = item.get("nodeId")
                if lt not in VALID_XREF_LOC_TYPES:
                    errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: invalid locationType {lt}")
                elif lt == "graph":
                    if lid not in graph_node_ids:
                        errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: unknown graph locationId {lid}")
                    elif nid not in graph_node_ids[lid]:
                        errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: unknown nodeId {nid} in graph {lid}")
                elif lt == "buff":
                    if lid not in buff_node_ids:
                        errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: unknown buff locationId {lid}")
                    elif nid not in buff_node_ids[lid]:
                        errors.append(f"{cid}/buffXrefs/{bk}[{idx_x}]: unknown nodeId {nid} in buff {lid}")

        ov = next(g for g in graphs if g["id"] == "overview")
        ov_title = {n["id"]: n["title"] for n in ov["nodes"]}
        switches = [f"{ov_title[e['source']]} -> {ov_title[e['target']]}" for e in ov["edges"] if e["edgeType"] == "modifier"]

        rows.append(
            f"{cid} ({meta['name']}): graphs={len(graphs)} {cats} | "
            f"nodes={total_nodes} (pres={pres_nodes}, base_only={base_only_nodes}, equip_only={equip_only_nodes}) edges={total_edges} | "
            f"buffs={len(buffs)} (markers={marker_buffs}, events={buff_events}, nodes={buff_nodes}) | "
            f"xrefs={total_xrefs} across {len(buff_xrefs)} keys | "
            f"tokens={[t['id'] for t in meta['tokens']]} | switches={switches}"
        )

    # Check all *.json files in public/data/operators/ (excluding index.json) are indexed
    ops_dir = DATA_DIR / "operators"
    if ops_dir.exists():
        for p in sorted(ops_dir.glob("*.json")):
            if p.name == "index.json":
                continue
            if p.stem not in indexed_ids:
                errors.append(f"Unindexed blueprint file in operators/: {p.name}")

    for r in rows:
        print(r)

    if errors:
        print(f"\n[FAIL] {len(errors)} validation errors:", file=sys.stderr)
        for err in errors[:30]:
            print("  -", err, file=sys.stderr)
        return 1

    print(f"\n[PASS] All {len(ops)} blueprints ({op_count} operators + {boss_count} bosses) validated with 0 errors!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
