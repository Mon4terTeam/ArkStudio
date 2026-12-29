"""Publish compiled Custom Enemies into apps/operator-blueprint (Unit Blueprint Viewer, Boss tab)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import subprocess
from typing import Any

from arkbattle.custom_ops.blueprint_export import (
    ARKBP_SCRIPT,
    DATA_DIR,
    _build_buff_subgraphs,
    _convert_script_ast_to_graphs,
    _mk_edge,
    _mk_node,
)
from arkbattle.custom_ops.chassis_catalog import load_action_schemas
from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
from arkbattle.custom_ops.enemy_store import load_enemy_spec
from arkbattle.custom_ops.script_ast import extract_script_ast


def build_enemy_blueprint_and_curation(enemy_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    spec = load_enemy_spec(enemy_id)
    compiled = validate_and_compile_enemy(spec)
    if not compiled["ok"]:
        raise ValueError(f"Enemy {enemy_id} failed compilation: {compiled['errors']}")
    rb = compiled["runtime_bundle"]
    action_schemas = load_action_schemas()

    st = rb["stats"]
    ch = rb["chassis"]
    buff_subgraphs = _build_buff_subgraphs(rb, action_schemas)
    buff_xrefs: dict[str, list[dict[str, Any]]] = {bk: [] for bk in buff_subgraphs}

    def add_xref(bkey: str, role: str, gid: str, glabel: str, nid: str, ntitle: str, ncls: str, detail: str) -> None:
        buff_xrefs.setdefault(bkey, []).append({
            "role": role,
            "locationType": "graph",
            "locationId": gid,
            "locationLabel": glabel,
            "nodeId": nid,
            "nodeTitle": ntitle,
            "nodeClassName": ncls,
            "detail": detail,
        })

    def ev_ref(gid: str, nid: str) -> str:
        return f"ev:{rb['id']}:g/{gid}::{nid}"

    hb_abilities: list[dict[str, str]] = []
    if rb.get("description"):
        hb_abilities.append({"text": "单位说明", "textFormat": "TITLE"})
        hb_abilities.append({"text": str(rb["description"]), "textFormat": "NORMAL"})
    if rb.get("on_born_buff_keys"):
        hb_abilities.append({"text": "OnBorn 挂载 Buff", "textFormat": "TITLE"})
        hb_abilities.append({"text": "、".join(rb["on_born_buff_keys"]), "textFormat": "NORMAL"})
    if rb.get("custom_elements"):
        hb_abilities.append({"text": "自定义元素损伤", "textFormat": "TITLE"})
        hb_abilities.append(
            {"text": "、".join(ce["key"] for ce in rb["custom_elements"]), "textFormat": "NORMAL"}
        )

    boss_levels = [{
        "level": 0,
        "attributes": {
            "maxHp": st["max_hp"],
            "atk": st["atk"],
            "def": st["def"],
            "magicResistance": st["magic_resistance"],
            "moveSpeed": st["move_speed"],
            "attackSpeed": st["attack_speed"],
            "baseAttackTime": st["base_attack_time"],
            "massLevel": st["mass_level"],
            "hpRecoveryPerSec": st["hp_recovery_per_sec"],
            "stunImmune": st["stun_immune"],
            "silenceImmune": st["silence_immune"],
            "sleepImmune": st["sleep_immune"],
            "frozenImmune": st["frozen_immune"],
            "levitateImmune": st["levitate_immune"],
        },
        "lifePointReduce": ch["life_point_reduce"],
        "applyWay": ch["apply_way"],
        "motion": ch["motion"],
        "rangeRadius": ch["range_radius"],
    }]

    meta_tokens = [
        {"id": tk["id"], "name": tk.get("name") or tk["id"]}
        for tk in (rb.get("tokens") or [])
    ]

    meta = {
        "entityType": "boss",
        "id": rb["id"],
        "name": f"{rb['name']} [自定义]",
        "appellation": rb.get("appellation") or "CUSTOM",
        "profession": "BOSS",
        "subProfessionId": str(ch.get("level_type") or "BOSS").lower(),
        "rarity": 6,
        "description": rb.get("description") or f"自定义敌方单位（底模 {ch['base_enemy']}）",
        "bossHandbookAbilities": hb_abilities,
        "bossLevels": boss_levels,
        "traitBlackboards": [],
        "talents": [],
        "skills": [],
        "equips": [],
        "tokens": meta_tokens,
    }

    graphs: list[dict[str, Any]] = []
    cur_kept: list[dict[str, Any]] = []
    cur_state_edges: list[dict[str, Any]] = []
    cur_highlights: list[dict[str, Any]] = []

    # Optional QuickJS-NG AST graphs
    script_ast = rb.get("script_ast")
    if rb.get("script") and not script_ast:
        script_ast = extract_script_ast(rb["script"])
    script_graphs: list[dict[str, Any]] = []
    script_kept: list[dict[str, Any]] = []
    script_highlights: list[dict[str, Any]] = []
    if script_ast and script_ast.get("ok") and (script_ast.get("handlers") or []):
        script_graphs, script_kept, script_highlights, _ = _convert_script_ast_to_graphs(
            script_ast, rb["id"], buff_subgraphs, add_xref
        )

    # ------------------------------------------------------------------
    # Graph 1: overview
    # ------------------------------------------------------------------
    ov_nodes = [
        _mk_node(
            "overview_eve_1",
            "event",
            f"{rb['name']} · 出场初始化",
            f"CustomEnemy ({ch['level_type']})",
            (
                f"HP {st['max_hp']:,} · ATK {st['atk']} · DEF {st['def']} · MR {st['magic_resistance']:g} · "
                f"移速 {st['move_speed']} · 攻击间隔 {st['base_attack_time']}s · 重量 {st['mass_level']} · 底模 {ch['base_enemy']}"
            ),
            pins=[
                {"label": "面板", "value": f"HP {st['max_hp']:,} / ATK {st['atk']} / DEF {st['def']} / MR {st['magic_resistance']:g}", "bbKey": None, "scope": "unit"},
                {"label": "类型 / 移动", "value": f"{ch['level_type']} · {ch['apply_way']} / {ch['motion']}", "bbKey": None, "scope": "unit"},
                {"label": "OnBorn Buff / 自定义 Buff", "value": f"{len(rb.get('on_born_buff_keys') or [])} / {len(buff_subgraphs)}", "bbKey": None, "scope": "unit"},
            ],
            wiki_path="/unit/entity-and-states.html",
        ),
    ]
    ov_edges: list[dict[str, Any]] = []
    nseq = 2
    eseq = 1

    if rb.get("on_born_buff_keys"):
        tnid = f"overview_flo_{nseq}"
        nseq += 1
        ov_nodes.append(_mk_node(
            tnid,
            "flow",
            f"OnBorn 原生 Buff（{len(rb['on_born_buff_keys'])} 项）",
            "Enemy.OnBorn",
            " · ".join(rb["on_born_buff_keys"]),
            target_graph_id="talents",
        ))
        ov_edges.append(_mk_edge(f"overview_e_{eseq}", "overview_eve_1", tnid, "scope", "OnBorn 挂载"))
        eseq += 1

    for sg in script_graphs:
        qnid = f"overview_flo_{nseq}"
        nseq += 1
        ov_nodes.append(_mk_node(
            qnid,
            "flow",
            sg["label"],
            "QuickJS-NG AST",
            f"{sg.get('sublabel') or ''} · 共 {len(sg['nodes'])} 个 AST 节点（点击查看钩子执行图）",
            target_graph_id=sg["id"],
            wiki_path="/unit/entity-and-states.html",
        ))
        ov_edges.append(_mk_edge(f"overview_e_{eseq}", "overview_eve_1", qnid, "scope", "QuickJS-NG Hook"))
        eseq += 1

    graphs.append({
        "id": "overview",
        "category": "overview",
        "label": "敌方单位总览",
        "sublabel": "面板、原生 Buff 与脚本钩子入口",
        "skillIndex": None,
        "nodes": ov_nodes,
        "edges": ov_edges,
    })
    for n in ov_nodes:
        cur_kept.append({"ref": ev_ref("overview", n["id"]), "role": "trigger" if n["kind"] == "event" else "state"})

    # ------------------------------------------------------------------
    # Graph 2: talents (OnBorn Buffs)
    # ------------------------------------------------------------------
    if rb.get("on_born_buff_keys"):
        t_nodes = [
            _mk_node("talents_eve_1", "event", f"{rb['name']} · OnBorn Buff 入口", "Enemy.OnBorn", "敌方单位生成时自动挂载的原生 BuffData")
        ]
        t_edges: list[dict[str, Any]] = []
        tseq = 2
        teseq = 1
        cur_kept.append({"ref": ev_ref("talents", "talents_eve_1"), "role": "trigger"})

        for bk in rb["on_born_buff_keys"]:
            bn = f"talents_buf_{tseq}"
            tseq += 1
            bsub = buff_subgraphs.get(bk) or {}
            t_nodes.append(_mk_node(
                bn,
                "buff",
                f"挂载 Buff：{bk}",
                "BuffData",
                "；".join(bsub.get("attributes") or []) or f"含 {bsub.get('eventCount', 0)} 个事件动作链",
                buff_key=bk if bk in buff_subgraphs else None,
                wiki_path="/status/buff-system.html",
            ))
            t_edges.append(_mk_edge(f"talents_e_{teseq}", "talents_eve_1", bn, "exec", "OnBorn 挂载"))
            teseq += 1
            if bk in buff_subgraphs:
                add_xref(bk, "apply", "talents", "OnBorn Buff", bn, f"挂载 Buff：{bk}", "Enemy.OnBorn", "敌方单位生成时挂载")
            cur_kept.append({"ref": ev_ref("talents", bn), "role": "buff_chain"})

        graphs.append({
            "id": "talents",
            "category": "talent",
            "label": "OnBorn 原生 Buff",
            "sublabel": "生成即挂载的原生属性、异常与动作流 Buff",
            "skillIndex": None,
            "nodes": t_nodes,
            "edges": t_edges,
        })

    if script_graphs:
        graphs.extend(script_graphs)
        cur_kept.extend(script_kept)
        cur_highlights.extend(script_highlights)

    for bk, sub in buff_subgraphs.items():
        sub["xrefCount"] = len(buff_xrefs.get(bk) or [])

    operator_json = {
        "meta": meta,
        "ranges": {},
        "graphs": graphs,
        "buffSubgraphs": buff_subgraphs,
        "buffXrefs": buff_xrefs,
    }

    buff_roles: dict[str, dict[str, str]] = {}
    for bk, sub in buff_subgraphs.items():
        role = "stat_buff"
        if sub.get("isMarker"):
            role = "marker"
        elif sub["abnormalFlags"]:
            role = "dot_or_cc"
        elif sub["eventCount"] > 0 and not sub["attributes"]:
            role = "trigger_shell"
        buff_roles[bk] = {
            "title": sub["title"],
            "role": role,
            "summary": "；".join(
                x for x in [
                    "、".join(sub["attributes"]),
                    ("异常：" + "、".join(sub["abnormalFlags"])) if sub["abnormalFlags"] else "",
                    f"含 {sub['eventCount']} 个事件动作链" if sub["eventCount"] else "",
                ] if x
            ) or "原生 BuffData",
        }

    ab_deps = rb.get("ab_dependencies") or {}
    curation_json = {
        "schemaVersion": "1.0",
        "charId": rb["id"],
        "operatorName": meta["name"],
        "curatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "curator": "ark-custom-enemy/auto",
        "summary": {
            "headline": rb.get("description") or f"{rb['name']}（自定义敌方单位）",
            "coreLoop": rb.get("description") or f"{rb['name']}（底模 {ch['base_enemy']}，{ch['level_type']}）。",
            "highlights": cur_highlights,
            "quirks": [{
                "id": "q_enemy_verified_30hz",
                "title": "纯 C++20 ark-custom-manifest-v2 引擎注入（零私有 Boss 快捷方式）",
                "detail": (
                    f"通过 EnemyDB.data.enemies 直接注入并借用底模 {ch['base_enemy']}，"
                    f"AB 依赖：summon_enemies={ab_deps.get('summon_enemies', [])}，"
                    f"extra_buffs={ab_deps.get('extra_buffs', [])}，"
                    f"extra_tokens={ab_deps.get('extra_tokens', [])}。"
                ),
                "severity": "info",
                "scope": "global",
                "refs": [ev_ref("overview", "overview_eve_1")],
            }],
            "equipNotes": [],
        },
        "macros": [],
        "glue": [],
        "kept": cur_kept,
        "stateEdges": cur_state_edges,
        "buffRoles": buff_roles,
    }

    total_nodes = sum(len(g["nodes"]) for g in graphs)
    index_entry = {
        "id": rb["id"],
        "entityType": "boss",
        "name": meta["name"],
        "appellation": meta["appellation"],
        "profession": "BOSS",
        "subProfessionId": meta["subProfessionId"],
        "rarity": 6,
        "skills": [],
        "equips": [],
        "tokens": [t["id"] for t in meta_tokens],
        "nodeCount": total_nodes,
        "buffCount": len(buff_subgraphs),
    }

    return operator_json, curation_json, index_entry


def publish_enemy_to_unit_blueprint(enemy_id: str) -> dict[str, Any]:
    op_json, cur_json, idx_entry = build_enemy_blueprint_and_curation(enemy_id)

    op_path = DATA_DIR / "operators" / f"{enemy_id}.json"
    cur_path = DATA_DIR / "curations" / f"{enemy_id}.json"
    idx_path = DATA_DIR / "index.json"

    op_path.write_text(json.dumps(op_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    cur_path.write_text(json.dumps(cur_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    ops = [r for r in (idx.get("operators") or []) if r.get("id") != enemy_id]
    ops.insert(0, idx_entry)
    idx["operators"] = ops
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ver = subprocess.run(["python3", str(ARKBP_SCRIPT), "verify", enemy_id], capture_output=True, text=True, timeout=30)
    bld = subprocess.run(["python3", str(ARKBP_SCRIPT), "build-index"], capture_output=True, text=True, timeout=30)

    return {
        "ok": ver.returncode == 0 and bld.returncode == 0,
        "enemy_id": enemy_id,
        "operator_json": str(op_path),
        "curation_json": str(cur_path),
        "graphs": [g["id"] for g in op_json["graphs"]],
        "node_count": idx_entry["nodeCount"],
        "buff_count": idx_entry["buffCount"],
        "arkbp_verify_rc": ver.returncode,
        "arkbp_verify_out": (ver.stdout + ver.stderr).strip(),
        "url": f"http://localhost:5174/?op={enemy_id}",
    }
