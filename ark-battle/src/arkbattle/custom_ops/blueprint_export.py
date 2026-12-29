"""Publish compiled Custom Operators into apps/operator-blueprint (Unit Blueprint Viewer).

Emits native Operator Blueprint IR v1.1 (`public/data/operators/<id>.json`),
100%-accounted AI Curation overlay (`public/data/curations/<id>.json`),
and updates `public/data/index.json` + `curations/index.json`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from typing import Any

from arkbattle.custom_ops.chassis_catalog import (
    load_action_schemas,
    load_enum_schemas,
    load_official_buff_table,
)
from arkbattle.custom_ops.compiler import get_enum_table, validate_and_compile_unit
from arkbattle.custom_ops.script_ast import extract_script_ast
from arkbattle.custom_ops.store import load_unit_spec

REPO_ROOT = Path(__file__).resolve().parents[4]
BLUEPRINT_APP = REPO_ROOT / "apps/operator-blueprint"
DATA_DIR = BLUEPRINT_APP / "public/data"
RANGE_TABLE_PATH = REPO_ROOT / "docs/mechanics/assets/client_data/range_table.json"
CHAR_TABLE_PATH = REPO_ROOT / "docs/mechanics/assets/client_data/character_table.json"
ARKBP_SCRIPT = BLUEPRINT_APP / "compiler/arkbp.py"

_CHAR_TABLE_CACHE: dict[str, Any] | None = None


def _resolve_token_name(token_id: str) -> str:
    global _CHAR_TABLE_CACHE
    if _CHAR_TABLE_CACHE is None:
        if CHAR_TABLE_PATH.is_file():
            raw = json.loads(CHAR_TABLE_PATH.read_text(encoding="utf-8"))
            _CHAR_TABLE_CACHE = raw.get("Characters") or raw
        else:
            _CHAR_TABLE_CACHE = {}
    row = _CHAR_TABLE_CACHE.get(token_id)
    if isinstance(row, dict):
        name = row.get("name") or row.get("Name")
        if name:
            return str(name)
    return token_id


SCRIPT_EVENT_META: dict[str, tuple[str, str, str]] = {
    "characterBorn": ("角色落地钩子（characterBorn）", "BattleHookBus.characterBorn", "/unit/entity-and-states.html"),
    "enemyBorn": ("敌方生成钩子（enemyBorn）", "BattleHookBus.enemyBorn", "/unit/entity-and-states.html"),
    "entityFinish": ("实体离场钩子（entityFinish）", "BattleHookBus.entityFinish", "/unit/entity-and-states.html"),
    "skillStart": ("技能开启钩子（skillStart）", "BattleHookBus.skillStart", "/unit/skill/lifecycle-and-subclasses.html"),
    "skillEnd": ("技能结束钩子（skillEnd）", "BattleHookBus.skillEnd", "/unit/skill/lifecycle-and-subclasses.html"),
    "projectileBorn": ("投射物生成钩子（projectileBorn）", "Projectile.OnBorn", "/combat/projectiles.html"),
    "projectileHit": ("投射物命中钩子（projectileHit）", "Projectile.OnHitTarget", "/combat/projectiles.html"),
    "projectileStop": ("投射物终止钩子（projectileStop）", "Projectile.OnStop", "/combat/projectiles.html"),
    "projectileBounce": ("投射物反弹钩子（projectileBounce）", "CustomTrajectory.OnBounce", "/combat/projectiles.html"),
    "projectileCustomHit": ("自定义弹道命中钩子（projectileCustomHit）", "CustomTrajectory.OnHit", "/combat/projectiles.html"),
    "stageTimer": ("关卡定时队列钩子（stageTimer）", "CustomStageSystem.OnTimer", "/unit/attack-rhythm.html"),
    "stageZoneEnter": ("进入关卡区域钩子（stageZoneEnter）", "CustomStageSystem.OnZoneEnter", "/combat/block-and-targeting.html"),
    "stageZoneExit": ("离开关卡区域钩子（stageZoneExit）", "CustomStageSystem.OnZoneExit", "/combat/block-and-targeting.html"),
    "stageZoneTick": ("关卡区域驻留钩子（stageZoneTick）", "CustomStageSystem.OnZoneTick", "/combat/block-and-targeting.html"),
    "overrideAttr": ("属性查询覆写（overrideAttr）", "Attributes.GetValue", "/combat/attributes.html"),
    "overrideBlockRadius": ("阻挡半径覆写（overrideBlockRadius）", "BlockManager.GetBlockRadius", "/combat/block-and-targeting.html"),
    "overrideMotionBlock": ("移动方式阻挡覆写（overrideMotionBlock）", "Enemy._CheckMotionModeBlockable", "/combat/block-and-targeting.html"),
    "checkBuildable": ("部署与叠放规则拦截（checkBuildable）", "Tile.CheckBuildable / LocateCharacter", "/map/map-and-pathfinding.html"),
    "beforeApplyModifier": ("伤害/治疗结算前拦截（beforeApplyModifier）", "Entity.DoApplyModifier (Pre)", "/combat/damage.html"),
    "afterApplyModifier": ("伤害/治疗结算后回调（afterApplyModifier）", "Entity.DoApplyModifier (Post)", "/combat/damage.html"),
    "calculateDamage": ("伤害计算前拦截（calculateDamage）", "Entity.OnCalculateDamage", "/combat/damage.html"),
    "beforeSetHp": ("生命值改写拦截（beforeSetHp）", "Entity.SetHpInternal", "/combat/damage.html"),
    "queryMaxEs": ("屏障上限查询（queryMaxEs）", "Entity.GetMaxEs", "/combat/damage.html"),
    "buffStart": ("Buff 生效钩子（buffStart）", "Buff.OnStart", "/status/buff-system.html"),
    "buffFinish": ("Buff 结束钩子（buffFinish）", "Buff.OnFinish", "/status/buff-system.html"),
    "actionNode": ("ActionNode 原生桥接（actionNode）", "Nodes.LuaNode", "/status/action-nodes-catalog.html"),
    "abilityCastStart": ("能力施放前拦截（abilityCastStart）", "Ability.OnSpellStart", "/unit/attack-rhythm.html"),
    "elementBreak": ("元素爆发触发钩子（elementBreak）", "CustomEpSystem.OnBreak", "/combat/elemental-damage.html"),
    "elementBreakEnd": ("元素爆发结束钩子（elementBreakEnd）", "CustomEpSystem.OnBreakEnd", "/combat/elemental-damage.html"),
    "tick": ("30Hz 帧循环钩子（tick）", "BattleController.Tick", "/unit/attack-rhythm.html"),
}

SCRIPT_API_META: dict[str, tuple[str, str, str, str]] = {
    "spawnToken": ("ability", "summon", "召唤实体", "/unit/entity-and-states.html"),
    "spawnEnemy": ("ability", "summon", "按路径生成可移动单位", "/unit/entity-and-states.html"),
    "spawnStaticProjectile": ("projectile", "effect", "部署静态弹道", "/combat/projectiles.html"),
    "setProjectileTrajectory": ("projectile", "state", "设置纯C++参数化弹道", "/combat/projectiles.html"),
    "setProjectileLifeTime": ("projectile", "state", "调整投射物存续时间", "/combat/projectiles.html"),
    "stopProjectile": ("projectile", "state", "终止投射物", "/combat/projectiles.html"),
    "stageSchedule": ("action", "state", "注册 30Hz 确定性延时事件", "/unit/attack-rhythm.html"),
    "setUnitPursuit": ("action", "state", "设置纯C++自主追击寻路", "/combat/block-and-targeting.html"),
    "addBuff": ("buff", "buff_chain", "施加 Buff", "/status/buff-system.html"),
    "removeBuff": ("buff", "buff_chain", "移除 Buff", "/status/buff-system.html"),
    "dealRawDamage": ("action", "effect", "造成固定数值伤害", "/combat/damage.html"),
    "dealDamage": ("action", "effect", "造成攻击倍率伤害", "/combat/damage.html"),
    "dealElementDamage": ("action", "effect", "施加元素损伤", "/combat/elemental-damage.html"),
    "dealCustomElementDamage": ("action", "effect", "施加自定义元素损伤", "/combat/elemental-damage.html"),
    "heal": ("action", "effect", "治疗目标", "/combat/heal-and-recovery.html"),
    "modifySp": ("action", "effect", "变更技力", "/unit/skill/lifecycle-and-subclasses.html"),
    "watchAttributes": ("action", "state", "注册属性动态耦合监听", "/combat/attributes.html"),
    "watchBlock": ("action", "state", "注册阻挡动态耦合监听", "/combat/block-and-targeting.html"),
    "setHp": ("action", "state", "改写生命值", "/combat/damage.html"),
    "setEs": ("action", "state", "更新屏障值（Entity.m_es）", "/combat/damage.html"),
    "setMaxEsRatio": ("action", "state", "设置屏障上限比例", "/combat/damage.html"),
    "setMotionMode": ("action", "state", "改写移动方式", "/unit/entity-and-states.html"),
    "resetMotionMode": ("action", "state", "恢复移动方式", "/unit/entity-and-states.html"),
    "finishEntity": ("action", "state", "强制实体离场", "/unit/entity-and-states.html"),
    "setFieldNumber": ("action", "state", "写入反射字段", "/unit/entity-and-states.html"),
    "pointInPolygon": ("selector", "condition", "多边形几何区域判定", "/combat/block-and-targeting.html"),
    "pointToSegmentDist": ("selector", "condition", "线段距离共振判定", "/combat/block-and-targeting.html"),
    "dist": ("selector", "condition", "欧氏距离判定", "/combat/block-and-targeting.html"),
}

SCRIPT_DOMAIN_GROUPS: list[tuple[str, str, str, str, set[str]]] = [
    (
        "script_lattice",
        "token",
        "QuickJS-NG：布阵与弹道钩子",
        "characterBorn / tick / projectile* / entityFinish（TypeScript AST 自动抽取）",
        {"characterBorn", "enemyBorn", "entityFinish", "tick", "projectileBorn", "projectileHit", "projectileStop", "projectileBounce", "projectileCustomHit"},
    ),
    (
        "script_overrides",
        "talent",
        "QuickJS-NG：零 Hotfix 属性与阻挡耦合",
        "overrideAttr / overrideBlockRadius / overrideMotionBlock / checkBuildable / beforeSetHp / queryMaxEs",
        {"overrideAttr", "overrideBlockRadius", "overrideMotionBlock", "checkBuildable", "beforeSetHp", "queryMaxEs"},
    ),
    (
        "script_combat",
        "talent",
        "QuickJS-NG：管线改写与事件钩子",
        "beforeApplyModifier / afterApplyModifier / calculateDamage / abilityCastStart / elementBreak* / stage* / skill* / buff* / actionNode",
        {
            "beforeApplyModifier",
            "afterApplyModifier",
            "calculateDamage",
            "abilityCastStart",
            "elementBreak",
            "elementBreakEnd",
            "stageTimer",
            "stageZoneEnter",
            "stageZoneExit",
            "stageZoneTick",
            "skillStart",
            "skillEnd",
            "buffStart",
            "buffFinish",
            "actionNode",
        },
    ),
]

SP_TYPE_CN = {
    "INCREASE_WITH_TIME": "自动回复",
    "INCREASE_WHEN_ATTACK": "攻击回复",
    "INCREASE_WHEN_TAKEN_DAMAGE": "受击回复",
    "ATTACK_OR_DAMAGE": "攻击/受击回复",
    "PASSIVE": "被动",
    "NONE": "无",
}
SKILL_TYPE_CN = {
    "MANUAL": "手动触发",
    "AUTO": "自动触发",
    "PASSIVE": "被动生效",
}
ELEM_CN = {
    "SANITY": "神经损伤",
    "WATER": "侵蚀损伤",
    "FIRE": "灼燃损伤",
    "DARK": "凋亡损伤",
    "ANGER": "狂躁损伤",
}
DMG_CN = {
    "PHYSICAL": "物理伤害",
    "MAGICAL": "法术伤害",
    "PURE": "真实伤害",
    "ELEMENT": "元素伤害",
    "HEAL": "治疗",
}
FORMULA_CN = {
    "ADDITION": "基础加算",
    "MULTIPLIER": "倍率",
    "FINAL_ADDITION": "最终加算",
    "FINAL_SCALER": "最终乘算",
}


def _load_preset_range(range_id: str) -> list[dict[str, int]]:
    if RANGE_TABLE_PATH.is_file():
        rt = json.loads(RANGE_TABLE_PATH.read_text(encoding="utf-8"))
        table = rt.get("Ranges") or rt
        entry = table.get(range_id)
        if entry:
            grids = entry.get("Grids") or entry.get("grids") or []
            return [{"row": int(g.get("Row", g.get("row", 0))), "col": int(g.get("Col", g.get("col", 0)))} for g in grids]
    if range_id == "1-1":
        return [{"row": 0, "col": 0}, {"row": 0, "col": 1}]
    return [{"row": 0, "col": 0}]


def _mk_node(
    nid: str,
    kind: str,
    title: str,
    class_name: str,
    summary: str,
    *,
    pins: list[dict[str, Any]] | None = None,
    range_id: str | None = None,
    buff_key: str | None = None,
    target_graph_id: str | None = None,
    wiki_path: str | None = None,
    raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": nid,
        "kind": kind,
        "title": title,
        "className": class_name,
        "isPresentation": False,
        "summary": summary,
        "pins": pins or [],
        "rangeId": range_id,
        "buffKey": buff_key,
        "targetGraphId": target_graph_id,
        "wikiPath": wiki_path,
        "raw": raw or {},
    }


def _mk_edge(eid: str, src: str, tgt: str, edge_type: str = "exec", label: str = "") -> dict[str, Any]:
    return {"id": eid, "source": src, "target": tgt, "edgeType": edge_type, "label": label}


def _fmt_attr_mod(am: dict[str, Any]) -> str:
    attr = am["attribute_type"]
    fi = am["formula_item"]
    val = float(am.get("value", 0.0))
    suffix = ""
    if am.get("load_from_blackboard"):
        suffix += " [BB]"
    if am.get("fetch_base_value_from_source_entity"):
        suffix += " [SourceBase]"
    if fi == "MULTIPLIER":
        return f"{attr} {val:+.0%} (倍率){suffix}"
    if fi == "FINAL_SCALER":
        return f"{attr} ×{val:g} (最终乘算){suffix}"
    return f"{attr} {val:+g} ({FORMULA_CN.get(fi, fi)}){suffix}"


def _convert_script_ast_to_graphs(
    script_ast: dict[str, Any],
    unit_id: str,
    buff_subgraphs: dict[str, dict[str, Any]],
    add_xref: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    """Convert extracted TS AST handlers into Blueprint graphs, kept entries, highlights, and event->graphId map."""
    handlers = script_ast.get("handlers") or []
    if not handlers:
        return [], [], [], {}

    total_nodes = sum(len(h.get("nodes") or []) for h in handlers)
    use_domain_split = len(handlers) > 5 or total_nodes > 35

    if not use_domain_split:
        buckets: list[tuple[str, str, str, str, list[dict[str, Any]]]] = [
            (
                "script_hooks",
                "talent",
                "QuickJS-NG 原生 Hook 管线",
                f"TypeScript AST 自动抽取 · {len(handlers)} 个钩子",
                handlers,
            )
        ]
    else:
        buckets = []
        assigned: set[int] = set()
        for gid, cat, glabel, gsub, ev_set in SCRIPT_DOMAIN_GROUPS:
            hs = [h for i, h in enumerate(handlers) if h.get("event") in ev_set]
            for i, h in enumerate(handlers):
                if h.get("event") in ev_set:
                    assigned.add(i)
            if hs:
                eff_cat = cat
                if gid == "script_lattice":
                    has_spawns = any(
                        n.get("apiName") in ("spawnToken", "spawnEnemy", "spawnStaticProjectile")
                        for h in hs
                        for n in (h.get("nodes") or [])
                    )
                    if not has_spawns:
                        eff_cat = "talent"
                buckets.append((gid, eff_cat, glabel, gsub, hs))
        leftover = [h for i, h in enumerate(handlers) if i not in assigned]
        if leftover:
            buckets.append((
                "script_other",
                "talent",
                "QuickJS-NG：其他原生钩子",
                "TypeScript AST 自动抽取",
                leftover,
            ))

    out_graphs: list[dict[str, Any]] = []
    out_kept: list[dict[str, Any]] = []
    out_highlights: list[dict[str, Any]] = []
    event_to_graph: dict[str, str] = {}

    for gid, cat, glabel, gsub, hs in buckets:
        g_nodes: list[dict[str, Any]] = []
        g_edges: list[dict[str, Any]] = []
        root_refs: list[str] = []

        for h in hs:
            ev_name = str(h.get("event") or "unknown")
            event_to_graph.setdefault(ev_name, gid)
            ev_title, ev_cls, ev_wiki = SCRIPT_EVENT_META.get(
                ev_name, (f"钩子回调（{ev_name}）", f"BattleHookBus.{ev_name}", "/unit/entity-and-states.html")
            )
            state_writes = h.get("stateWrites") or []
            telem_cnt = int(h.get("telemetrySkipped") or 0)

            for n in h.get("nodes") or []:
                nid = f"{gid}_{n['id']}"
                nkind = n.get("kind")
                line = int(n.get("line") or h.get("startLine") or 0)

                if nkind == "event":
                    params_str = ", ".join(h.get("params") or [])
                    pins = [
                        {"label": "回调签名", "value": f"({params_str})", "bbKey": None, "scope": "script"},
                        {"label": "源码行号", "value": f"L{h.get('startLine', 0)}-L{h.get('endLine', 0)}", "bbKey": None, "scope": "script"},
                    ]
                    if state_writes:
                        pins.append({"label": "状态缓存写入", "value": "、".join(state_writes), "bbKey": None, "scope": "script"})
                    if telem_cnt > 0:
                        pins.append({"label": "已过滤埋点调用", "value": f"{telem_cnt} 处 telemetry", "bbKey": None, "scope": "script"})
                    summary_parts = [f"QuickJS-NG 注册 ark.on(\"{ev_name}\", ({params_str}))"]
                    if state_writes and len(h.get("nodes") or []) == 1:
                        summary_parts.append(f"维护内部状态缓存：{', '.join(state_writes)}")
                    g_nodes.append(_mk_node(
                        nid, "event", ev_title, ev_cls,
                        " · ".join(summary_parts),
                        pins=pins,
                        wiki_path=ev_wiki,
                        raw=n,
                    ))
                    out_kept.append({"ref": f"ev:{unit_id}:g/{gid}::{nid}", "role": "trigger"})
                    root_refs.append(f"ev:{unit_id}:g/{gid}::{nid}")

                elif nkind == "cond":
                    ckind = n.get("condKind") or "if"
                    expr = str(n.get("expr") or "")
                    short_expr = expr if len(expr) <= 46 else expr[:43] + "..."
                    if ckind == "guard":
                        title = f"前置过滤：{short_expr}"
                        cls = "QuickJS Guard"
                        summary = f"若满足 {expr} 则提前返回/跳过（L{line}）"
                    elif ckind == "loop":
                        title = f"遍历循环：{short_expr}"
                        cls = "QuickJS Loop"
                        summary = f"循环条件 {expr}（L{line}）"
                    elif ckind == "switch":
                        title = f"分支切换：{short_expr}"
                        cls = "QuickJS Switch"
                        summary = f"按 {expr} 分发执行（L{line}）"
                    else:
                        title = f"条件分支：{short_expr}"
                        cls = "QuickJS Branch"
                        summary = f"条件表达式：{expr}（L{line}）"

                    checked_buffs = n.get("checkedBuffKeys") or []
                    bkey_for_node = next((bk for bk in checked_buffs if bk in buff_subgraphs), None)
                    pins = [{"label": "表达式", "value": expr, "bbKey": None, "scope": "script"}]
                    if checked_buffs:
                        pins.append({"label": "检测 Buff", "value": "、".join(checked_buffs), "bbKey": None, "scope": "buff"})
                    g_nodes.append(_mk_node(
                        nid, "flow", title, cls, summary,
                        pins=pins,
                        buff_key=bkey_for_node,
                        wiki_path="/status/buff-system.html" if checked_buffs else None,
                        raw=n,
                    ))
                    out_kept.append({"ref": f"ev:{unit_id}:g/{gid}::{nid}", "role": "condition"})
                    for cbk in checked_buffs:
                        if cbk in buff_subgraphs:
                            add_xref(cbk, "check", gid, glabel, nid, title, "ark.hasBuff", f"在 {ev_name} (L{line}) 中检测该 Buff")

                elif nkind == "mutate":
                    tgt = str(n.get("target") or "proxy")
                    op = str(n.get("operator") or "=")
                    rhs = str(n.get("expr") or ", ".join(n.get("args") or []))
                    title = f"原地改写 {tgt}" if op != "call" else f"调用代理 {tgt}()"
                    cls = "ArkAttackInfoProxy" if "atkInfo" in tgt else "ArkModifierProxy"
                    summary = f"零拷贝原地修改底层 C++ 结构体：{tgt} {op} {rhs}（L{line}）" if op != "call" else f"零拷贝调用 {tgt}({rhs})（L{line}）"
                    g_nodes.append(_mk_node(
                        nid, "action", title, cls, summary,
                        pins=[
                            {"label": "目标字段", "value": tgt, "bbKey": None, "scope": "script"},
                            {"label": "改写表达式", "value": rhs or "—", "bbKey": None, "scope": "script"},
                        ],
                        wiki_path="/combat/damage.html",
                        raw=n,
                    ))
                    out_kept.append({"ref": f"ev:{unit_id}:g/{gid}::{nid}", "role": "effect"})

                elif nkind == "return":
                    expr = str(n.get("expr") or "")
                    short_expr = expr if len(expr) <= 44 else expr[:41] + "..."
                    title = f"返回覆写值：{short_expr}"
                    g_nodes.append(_mk_node(
                        nid, "action", title, f"{ev_cls} (Return)",
                        f"将计算结果直接返回给 C++ 原生钩子 {ev_cls}：{expr}（L{line}）",
                        pins=[{"label": "返回值表达式", "value": expr, "bbKey": None, "scope": "script"}],
                        wiki_path=ev_wiki,
                        raw=n,
                    ))
                    out_kept.append({"ref": f"ev:{unit_id}:g/{gid}::{nid}", "role": "effect"})

                else:
                    api_name = str(n.get("apiName") or "")
                    api_full = str(n.get("api") or api_name)
                    args = n.get("args") or []
                    bp_kind, c_role, cn_prefix, wiki_p = SCRIPT_API_META.get(
                        api_name, ("action", "effect", f"调用 {api_full}", "/unit/entity-and-states.html")
                    )

                    token_key = n.get("tokenKey")
                    proj_key = n.get("projectileKey")
                    bkey = n.get("buffKey")
                    if token_key:
                        tok_cn = _resolve_token_name(token_key)
                        title = f"{cn_prefix}：{tok_cn} ({token_key})"
                    elif proj_key:
                        title = f"{cn_prefix}：{proj_key}"
                    elif bkey and api_name in ("addBuff", "removeBuff"):
                        title = f"{cn_prefix}：{bkey}"
                    else:
                        title = cn_prefix

                    pins = []
                    for a_idx, a_txt in enumerate(args[:6]):
                        pins.append({"label": f"arg[{a_idx}]", "value": str(a_txt), "bbKey": None, "scope": "script"})
                    if token_key:
                        pins.insert(0, {"label": "实体标识", "value": f"{token_key} ({_resolve_token_name(token_key)})", "bbKey": None, "scope": "unit"})
                    if proj_key:
                        pins.insert(0, {"label": "投射物标识", "value": proj_key, "bbKey": None, "scope": "projectile"})
                    if bkey:
                        pins.insert(0, {"label": "Buff 标识", "value": bkey, "bbKey": None, "scope": "buff"})

                    bkey_for_node = bkey if (bkey and bkey in buff_subgraphs) else None
                    g_nodes.append(_mk_node(
                        nid, bp_kind, title, api_full,
                        f"执行 {api_full}({', '.join(str(a) for a in args)})（L{line}）",
                        pins=pins,
                        buff_key=bkey_for_node,
                        wiki_path=wiki_p,
                        raw=n,
                    ))
                    out_kept.append({"ref": f"ev:{unit_id}:g/{gid}::{nid}", "role": c_role})
                    if bkey and bkey in buff_subgraphs:
                        xref_role = "remove" if api_name == "removeBuff" else "apply"
                        add_xref(
                            bkey, xref_role, gid, glabel, nid, title, api_full,
                            f"在 {ev_name} (L{line}) 中通过 {api_full} {'移除' if xref_role == 'remove' else '施加'}",
                        )

            for e in h.get("edges") or []:
                g_edges.append(_mk_edge(
                    f"{gid}_{e['id']}",
                    f"{gid}_{e['source']}",
                    f"{gid}_{e['target']}",
                    e.get("edgeType") or "exec",
                    e.get("label") or "",
                ))

        out_graphs.append({
            "id": gid,
            "category": cat,
            "label": glabel,
            "sublabel": gsub,
            "skillIndex": None,
            "nodes": g_nodes,
            "edges": g_edges,
        })
        ev_names_str = "、".join(h["event"] for h in hs)
        out_highlights.append({
            "label": glabel,
            "detail": f"由 TypeScript AST 自动抽取 {len(hs)} 个 QuickJS-NG 钩子（{ev_names_str}），共 {len(g_nodes)} 个执行节点与 {len(g_edges)} 条控制流边。",
            "refs": root_refs[:4],
        })

    return out_graphs, out_kept, out_highlights, event_to_graph


def _fmt_action_pin_val(fv: Any) -> str:
    if isinstance(fv, dict) and "__enum__" in fv:
        return str(fv["value"])
    if isinstance(fv, dict) and "__buff_key__" in fv:
        return str(fv["__buff_key__"])
    if isinstance(fv, dict) and "__buff_keys__" in fv:
        return ", ".join(str(x) for x in (fv["__buff_keys__"] or []))
    if isinstance(fv, dict) and "__target_options__" in fv:
        return json.dumps(fv["__target_options__"], ensure_ascii=False)
    if isinstance(fv, dict) and "node_type" in fv:
        return f"Nodes.{fv['node_type']}"
    if isinstance(fv, list) and fv and all(isinstance(x, dict) and "node_type" in x for x in fv):
        return "[" + ", ".join(f"Nodes.{x['node_type']}" for x in fv) + "]"
    return str(fv)


def _build_buff_subgraphs(rb: dict[str, Any], action_schemas: dict[str, Any]) -> dict[str, dict[str, Any]]:
    subgraphs: dict[str, dict[str, Any]] = {}
    all_custom_buffs: list[dict[str, Any]] = list(rb.get("custom_buffs") or [])
    seen_custom_keys: set[str] = {str(b["buff_key"]) for b in all_custom_buffs}
    for tok_or_tr in list(rb.get("tokens") or []) + list(rb.get("traps") or []):
        for tb in tok_or_tr.get("custom_buffs") or []:
            tbk = str(tb["buff_key"])
            if tbk not in seen_custom_keys:
                seen_custom_keys.add(tbk)
                all_custom_buffs.append(tb)
    for cb in all_custom_buffs:
        bkey = cb["buff_key"]
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        seq = 1
        eseq = 1
        for ev_name, action_list in (cb.get("events") or {}).items():
            ev_nid = f"buff_{bkey}_eve_{seq}"
            seq += 1
            nodes.append(_mk_node(
                ev_nid, "event", f"事件：{ev_name}", ev_name,
                f"Buff 生命周期事件 {ev_name} · 共 {len(action_list)} 个原生 ActionNode",
                wiki_path="/status/buff-system.html",
            ))
            prev = ev_nid
            for nd in action_list:
                nt = nd["node_type"]
                meta = action_schemas.get(nt) or {}
                act_nid = f"buff_{bkey}_act_{seq}"
                seq += 1
                pins = []
                for fk, fv in (nd.get("fields") or {}).items():
                    pins.append({"label": fk, "value": _fmt_action_pin_val(fv), "bbKey": None, "scope": "buff"})
                nodes.append(_mk_node(
                    act_nid, "action", nt, f"Nodes.{nt}",
                    meta.get("summary") or f"原生 ActionNode Nodes.{nt}",
                    pins=pins,
                    wiki_path="/status/action-nodes-catalog.html",
                    raw=nd,
                ))
                edges.append(_mk_edge(f"buff_{bkey}_e_{eseq}", prev, act_nid, "exec", "顺序执行"))
                eseq += 1
                prev = act_nid

        attrs_txt = [_fmt_attr_mod(am) for am in (cb.get("attr_modifiers") or [])]
        abn_flags = [a["name"] if isinstance(a, dict) else str(a) for a in (cb.get("abnormal_flags") or [])]
        abn_imms = [a["name"] if isinstance(a, dict) else str(a) for a in (cb.get("abnormal_immunes") or [])]
        abn_antis = [a["name"] if isinstance(a, dict) else str(a) for a in (cb.get("abnormal_antis") or [])]
        abn_combos = [a["name"] if isinstance(a, dict) else str(a) for a in (cb.get("abnormal_combos") or [])]
        abn_combo_imms = [a["name"] if isinstance(a, dict) else str(a) for a in (cb.get("abnormal_combo_immunes") or [])]

        life_time = -1.0 if cb.get("life_time_type") == "INFINITY" else float(cb.get("life_time") or 0.0)
        ev_cnt = len(cb.get("events") or {})
        is_marker = (ev_cnt == 0 and not attrs_txt and not abn_flags and not abn_imms and not abn_combos and not abn_antis)

        subgraphs[bkey] = {
            "buffKey": bkey,
            "templateKey": cb.get("template_key") or bkey,
            "effectKey": cb.get("effect_key") or None,
            "title": f"Buff：{bkey}",
            "lifeTime": life_time,
            "durationKey": cb.get("duration_key") or None,
            "overrideType": cb.get("override_type", "UNIQUE"),
            "statusResistable": cb.get("status_resistable", "AUTOMATIC"),
            "onEventPriority": cb.get("on_event_priority", "DEFAULT"),
            "attributes": attrs_txt,
            "abnormalFlags": abn_flags,
            "abnormalImmunes": abn_imms,
            "abnormalAntis": abn_antis,
            "abnormalCombos": abn_combos,
            "abnormalComboImmunes": abn_combo_imms,
            "blackboard": cb.get("blackboard") or {},
            "eventCount": ev_cnt,
            "isMarker": is_marker,
            "xrefCount": 0,
            "nodes": nodes,
            "edges": edges,
            "raw": cb,
        }

    # Generically populate referenced official BuffDB entries from buff_table.json (zero hardcoded buff keys!)
    extra_buffs = (rb.get("ab_dependencies") or {}).get("extra_buffs") or []
    if extra_buffs:
        official_table = load_official_buff_table()
        enums = load_enum_schemas()
        abn_by_int = {v: k for k, v in get_enum_table(enums, "AbnormalFlag").items()}
        attr_by_int = {v: k for k, v in get_enum_table(enums, "AttributeType").items()}
        fi_by_int = {v: k for k, v in get_enum_table(enums, "AttributeModifierData.AttributeModifier.FormulaItemType").items()}
        ov_by_int = {v: k for k, v in get_enum_table(enums, "BuffData.OverrideType").items()}
        for bk in extra_buffs:
            if bk in subgraphs:
                continue
            entry = official_table.get(bk)
            if not isinstance(entry, dict):
                continue
            attrs_obj = entry.get("Attributes") or {}
            attrs_txt = []
            for am in attrs_obj.get("AttributeModifiers") or []:
                at_name = attr_by_int.get(am.get("AttributeType"), str(am.get("AttributeType")))
                fi_name = fi_by_int.get(am.get("FormulaItem"), "ADDITION")
                attrs_txt.append(_fmt_attr_mod({"attribute_type": at_name, "formula_item": fi_name, "value": float(am.get("Value") or 0.0)}))
            abn_flags = [abn_by_int.get(x, str(x)) for x in (attrs_obj.get("AbnormalFlags") or [])]
            abn_imms = [abn_by_int.get(x, str(x)) for x in (attrs_obj.get("AbnormalImmunes") or [])]
            bb_dict = {
                str(p.get("Key")): (p.get("ValueStr") if p.get("ValueStr") is not None else p.get("Value"))
                for p in (entry.get("Blackboard") or [])
                if isinstance(p, dict) and p.get("Key")
            }
            subgraphs[bk] = {
                "buffKey": bk,
                "templateKey": str(entry.get("TemplateKey") or bk),
                "title": f"官方 BuffDB：{bk}",
                "lifeTime": float(entry.get("LifeTime") or 0.0),
                "durationKey": entry.get("DurationKey") or None,
                "overrideType": ov_by_int.get(entry.get("OverrideType"), "DEFAULT"),
                "attributes": attrs_txt,
                "abnormalFlags": abn_flags,
                "abnormalImmunes": abn_imms,
                "blackboard": bb_dict,
                "eventCount": 0,
                "isMarker": False,
                "xrefCount": 0,
                "nodes": [
                    _mk_node(
                        f"buff_{bk}_official_1",
                        "event",
                        f"官方 BuffDB：{bk}",
                        str(entry.get("TemplateKey") or bk),
                        f"直接引用官方 BuffTable 原版定义（templateKey={entry.get('TemplateKey') or bk}）",
                        wiki_path="/status/buff-system.html",
                    )
                ],
                "edges": [],
                "raw": {"officialBuffKey": bk},
            }

    return subgraphs


def build_operator_blueprint_and_curation(unit_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build (operator_json, curation_json, index_entry) from a saved custom operator spec."""
    spec = load_unit_spec(unit_id)
    compiled = validate_and_compile_unit(spec)
    if not compiled["ok"]:
        raise ValueError(f"Unit {unit_id} failed compilation: {compiled['errors']}")
    rb = compiled["runtime_bundle"]
    action_schemas = load_action_schemas()

    st = rb["stats"]
    ch = rb["chassis"]
    base_range_id = rb["base_range_id"]
    ranges: dict[str, list[dict[str, int]]] = {}
    for cr in rb.get("custom_ranges") or []:
        ranges[cr["id"]] = [{"row": int(rc[0]), "col": int(rc[1])} for rc in cr["grids"]]
    if base_range_id not in ranges:
        ranges[base_range_id] = _load_preset_range(base_range_id)
    for t in rb.get("talents") or []:
        trid = t.get("range_id")
        if trid and trid not in ranges:
            ranges[trid] = _load_preset_range(trid)
    for sk in rb.get("skills") or []:
        srid = sk.get("range_id")
        if srid and srid not in ranges:
            ranges[srid] = _load_preset_range(srid)
        for au in sk.get("auras") or []:
            arid = au.get("range_id")
            if arid and arid not in ranges:
                ranges[arid] = _load_preset_range(arid)
    for au in rb.get("auras") or []:
        arid = au.get("range_id")
        if arid and arid not in ranges:
            ranges[arid] = _load_preset_range(arid)

    buff_subgraphs = _build_buff_subgraphs(rb, action_schemas)
    buff_xrefs: dict[str, list[dict[str, Any]]] = {bk: [] for bk in buff_subgraphs}

    def add_xref(bkey: str, role: str, graph_id: str, graph_label: str, nid: str, ntitle: str, ncls: str, detail: str) -> None:
        buff_xrefs.setdefault(bkey, []).append({
            "role": role,
            "locationType": "graph",
            "locationId": graph_id,
            "locationLabel": graph_label,
            "nodeId": nid,
            "nodeTitle": ntitle,
            "nodeClassName": ncls,
            "detail": detail,
        })

    dmg_label = DMG_CN.get(
        (rb.get("base_attack") or {}).get("damage_type") or "PHYSICAL",
        "物理伤害",
    )
    visual_ref = ch.get("skin_id") or ch.get("base_operator") or "ZeroChassis"
    stats_line = (
        f"生命 {st['max_hp']} · 攻击 {st['atk']} · 防御 {st['def']} · 法抗 {st['magic_resistance']:g} · "
        f"阻挡 {st['block_cnt']} · 费用 {st['cost']} · 攻击间隔 {st['base_attack_time']}s · 攻速 {st['attack_speed']:g} · "
        f"{dmg_label} · 外观 {visual_ref}"
    )

    meta_talents = []
    for idx, t in enumerate(rb.get("talents") or []):
        meta_talents.append({
            "index": idx,
            "name": t["name"],
            "isHidden": False,
            "candidates": [{
                "phase": 2,
                "potential": 0,
                "description": t.get("description") or t["name"],
                "rangeId": t.get("range_id") or None,
                "bb": {},
            }],
        })

    meta_skills = []
    for idx, sk in enumerate(rb.get("skills") or []):
        sk_bb = dict(sk.get("blackboard") or {})
        if sk.get("duration_type") == "AMMO" and sk.get("ammo_count"):
            sk_bb.setdefault("ammo_count", sk["ammo_count"])
        meta_skills.append({
            "index": idx,
            "id": sk["id"],
            "name": sk["name"],
            "iconId": sk.get("icon_id") or sk["id"],
            "spType": SP_TYPE_CN.get(sk["sp_type"], sk["sp_type"]),
            "skillType": SKILL_TYPE_CN.get(sk["skill_type"], sk["skill_type"]),
            "skillClass": sk["skill_class"],
            "durationType": sk["duration_type"],
            "levels": [{
                "level": 10,
                "spCost": sk["sp_cost"],
                "initSp": sk["init_sp"],
                "duration": sk["duration"],
                "rangeId": sk.get("range_id") or base_range_id,
                "description": sk.get("description") or sk["name"],
                "bb": sk_bb,
            }],
        })

    extra_tokens = list((rb.get("ab_dependencies") or {}).get("extra_tokens") or [])
    extra_projectiles = list((rb.get("ab_dependencies") or {}).get("extra_projectiles") or [])
    meta_tokens = [{"id": tk["id"], "name": tk.get("name") or tk["id"]} for tk in (rb.get("tokens") or []) + (rb.get("traps") or [])]
    seen_meta_tok_ids = {t["id"] for t in meta_tokens}
    for tk in extra_tokens:
        if tk not in seen_meta_tok_ids:
            meta_tokens.append({"id": tk, "name": _resolve_token_name(tk)})

    meta = {
        "id": rb["id"],
        "name": f"{rb['name']} [自定义]",
        "appellation": f"Custom · {visual_ref}",
        "profession": ch["profession"],
        "subProfessionId": ch["sub_profession_id"],
        "rarity": rb.get("rarity", 6),
        "description": rb.get("trait_description") or rb.get("description") or stats_line,
        "traitBlackboards": [],
        "talents": meta_talents,
        "skills": meta_skills,
        "equips": [],
        "tokens": meta_tokens,
    }

    graphs: list[dict[str, Any]] = []
    cur_kept: list[dict[str, Any]] = []
    cur_state_edges: list[dict[str, Any]] = []
    cur_highlights: list[dict[str, Any]] = []

    def ev_ref(gid: str, nid: str) -> str:
        return f"ev:{rb['id']}:g/{gid}::{nid}"

    script_ast = compiled.get("script_ast")
    if rb.get("script") and not script_ast:
        script_ast = extract_script_ast(rb["script"])
    script_graphs: list[dict[str, Any]] = []
    script_kept: list[dict[str, Any]] = []
    script_highlights: list[dict[str, Any]] = []
    script_event_to_graph: dict[str, str] = {}
    if script_ast and script_ast.get("ok") and (script_ast.get("handlers") or []):
        script_graphs, script_kept, script_highlights, script_event_to_graph = _convert_script_ast_to_graphs(
            script_ast, rb["id"], buff_subgraphs, add_xref
        )

    # ------------------------------------------------------------------
    # Graph 1: overview
    # ------------------------------------------------------------------
    ov_nodes: list[dict[str, Any]] = []
    ov_edges: list[dict[str, Any]] = []
    ov_nodes.append(_mk_node(
        "overview_eve_1", "event", f"{rb['name']} · 落地初始化", "CustomCharacter",
        stats_line,
        pins=[
            {"label": "生命 / 攻击 / 防御 / 法抗", "value": f"{st['max_hp']} / {st['atk']} / {st['def']} / {st['magic_resistance']:g}", "bbKey": None, "scope": "unit"},
            {"label": "阻挡 / 费用 / 攻击间隔", "value": f"{st['block_cnt']} / {st['cost']} / {st['base_attack_time']}s", "bbKey": None, "scope": "unit"},
            {"label": "外观 / 职业分支", "value": f"{visual_ref} ({ch['profession']}/{ch['sub_profession_id']})", "bbKey": None, "scope": "unit"},
        ],
        range_id=base_range_id,
        wiki_path="/unit/entity-and-states.html",
    ))
    ov_nodes.append(_mk_node(
        "overview_flo_2", "flow", "形态 0：常态普攻", "UnitMode[0]",
        f"{ch['position']} · {dmg_label} · 攻击间隔 {st['base_attack_time']}s（点击进入常态攻击图）",
        range_id=base_range_id,
        target_graph_id="mode_0",
    ))
    ov_edges.append(_mk_edge("overview_e_1", "overview_eve_1", "overview_flo_2", "scope", "常态形态"))

    ov_nodes.append(_mk_node(
        "overview_flo_3", "flow", f"特性与天赋（{len(rb.get('talents') or [])} 个）", "Talents",
        " · ".join(t["name"] for t in (rb.get("talents") or [])) or "无天赋",
        target_graph_id="talents",
    ))
    ov_edges.append(_mk_edge("overview_e_2", "overview_eve_1", "overview_flo_3", "scope", "OnBorn 挂载"))

    for s_idx, sk in enumerate(rb.get("skills") or []):
        snid = f"overview_abi_{4 + s_idx}"
        dur_txt = f"{sk['ammo_count']} 发弹药 (AMMO)" if sk.get("duration_type") == "AMMO" else f"持续 {sk['duration']:g}s"
        ov_nodes.append(_mk_node(
            snid, "ability", f"技能 {sk['slot']}：{sk['name']}", sk["skill_class"],
            f"{SP_TYPE_CN.get(sk['sp_type'], sk['sp_type'])} · {SKILL_TYPE_CN.get(sk['skill_type'], sk['skill_type'])} · SP {sk['init_sp']}/{sk['sp_cost']} · {dur_txt}",
            pins=[
                {"label": "技力", "value": f"初始 {sk['init_sp']} / 消耗 {sk['sp_cost']}", "bbKey": None, "scope": "skill"},
                {"label": "原生技能类", "value": sk["skill_class"], "bbKey": None, "scope": "skill"},
            ],
            range_id=sk.get("range_id") or base_range_id,
            target_graph_id=f"skill_{s_idx}",
            wiki_path="/unit/skill/lifecycle-and-subclasses.html",
        ))
        ov_edges.append(_mk_edge(f"overview_e_{3 + s_idx}", "overview_eve_1", snid, "scope", f"主技能 S{sk['slot']}"))

    ov_edge_seq = 3 + len(rb.get("skills") or [])
    for sg_idx, sg in enumerate(script_graphs):
        q_nid = f"overview_flo_{4 + len(rb.get('skills') or []) + sg_idx}"
        ov_nodes.append(_mk_node(
            q_nid, "flow", sg["label"], "QuickJS-NG AST",
            f"{sg.get('sublabel') or ''} · 共 {len(sg['nodes'])} 个 AST 节点（点击查看钩子执行图）",
            target_graph_id=sg["id"],
            wiki_path="/unit/entity-and-states.html",
        ))
        ov_edges.append(_mk_edge(f"overview_e_{ov_edge_seq}", "overview_eve_1", q_nid, "scope", "QuickJS-NG Hook"))
        ov_edge_seq += 1

    graphs.append({
        "id": "overview",
        "category": "overview",
        "label": "干员总览",
        "sublabel": "面板、底模与全部能力入口",
        "skillIndex": None,
        "nodes": ov_nodes,
        "edges": ov_edges,
    })
    for n in ov_nodes:
        cur_kept.append({"ref": ev_ref("overview", n["id"]), "role": "trigger" if n["kind"] == "event" else "effect"})

    # ------------------------------------------------------------------
    # Graph 2: mode_0 (Base attack)
    # ------------------------------------------------------------------
    m0_nodes = [
        _mk_node("mode_0_eve_1", "event", "形态 0：常态攻击", "UnitMode[0]", f"范围 {base_range_id} · 攻速 {st['attack_speed']:g} · 攻击间隔 {st['base_attack_time']}s", range_id=base_range_id),
        _mk_node(
            "mode_0_abi_2", "ability", f"主攻击：{dmg_label}", "AbilityStandard",
            f"零底模原生攻击组件（外观 {visual_ref}）；基础攻击力 {st['atk']}",
            pins=[
                {"label": "基础攻击力", "value": str(st["atk"]), "bbKey": None, "scope": "unit"},
                {"label": "基础攻击间隔", "value": f"{st['base_attack_time']}s", "bbKey": None, "scope": "unit"},
            ],
            range_id=base_range_id,
            wiki_path="/unit/attack-rhythm.html",
        ),
        _mk_node("mode_0_act_3", "action", "常规伤害结算", "BattleFormula.CalculateDamage", f"计算 {dmg_label}（受天赋与技能的原生 Buff 修正）", wiki_path="/combat/damage.html"),
    ]
    m0_edges = [
        _mk_edge("mode_0_e_1", "mode_0_eve_1", "mode_0_abi_2", "exec", "主攻击"),
        _mk_edge("mode_0_e_2", "mode_0_abi_2", "mode_0_act_3", "exec", "命中目标"),
    ]
    graphs.append({
        "id": "mode_0",
        "category": "mode",
        "label": "形态 0：常态",
        "sublabel": "主攻击节拍与伤害链路",
        "skillIndex": None,
        "nodes": m0_nodes,
        "edges": m0_edges,
    })
    for n in m0_nodes:
        cur_kept.append({"ref": ev_ref("mode_0", n["id"]), "role": "trigger" if n["kind"] == "event" else "effect"})

    # ------------------------------------------------------------------
    # Graph 3: talents (Native TalentSpec + AuraAbility)
    # ------------------------------------------------------------------
    t_nodes: list[dict[str, Any]] = []
    t_edges: list[dict[str, Any]] = []
    t_seq = 1
    t_eseq = 1

    def t_id(prefix: str) -> str:
        nonlocal t_seq
        val = f"talents_{prefix}_{t_seq}"
        t_seq += 1
        return val

    def t_edge(src: str, tgt: str, et: str = "exec", lbl: str = "") -> None:
        nonlocal t_eseq
        t_edges.append(_mk_edge(f"talents_e_{t_eseq}", src, tgt, et, lbl))
        t_eseq += 1

    root_t = t_id("eve")
    t_nodes.append(_mk_node(
        root_t, "event", f"{rb['name']} · 天赋与被动入口", "OnBorn",
        rb.get("trait_description") or rb.get("description") or stats_line,
        range_id=base_range_id,
    ))
    cur_kept.append({"ref": ev_ref("talents", root_t), "role": "trigger"})

    def _emit_aura_nodes(
        parent_id: str,
        au: dict[str, Any],
        gid: str,
        glabel: str,
        id_fn: Any,
        edge_fn: Any,
        nodes_list: list[dict[str, Any]],
        edge_label: str,
        fallback_range_id: str,
    ) -> None:
        an = id_fn("abi")
        side_cn = {"ALLY": "友方", "ENEMY": "敌方", "BOTH_ALLY_AND_ENEMY": "敌我双方"}.get(str(au.get("target_side")), str(au.get("target_side")))
        au_rid = au.get("range_id") or fallback_range_id
        nodes_list.append(_mk_node(
            an, "ability", f"原生光环：{au['id']}", "AuraAbility",
            f"范围模式 {au.get('range_mode')} · 目标 {side_cn}/{au.get('target_category')} · selfOption={au.get('self_option')}",
            range_id=au_rid,
            wiki_path="/status/buff-system.html",
        ))
        edge_fn(parent_id, an, "exec", edge_label)
        cur_kept.append({"ref": ev_ref(gid, an), "role": "effect"})
        for bk in list(au.get("buff_keys") or []) + list(au.get("passive_buff_keys") or []):
            bn = id_fn("buf")
            bsub = buff_subgraphs.get(bk) or {}
            nodes_list.append(_mk_node(
                bn, "buff", f"光环 Buff：{bk}", "BuffData",
                f"由原生 AuraAbility ({au['id']}) 自动维护 · 含 {bsub.get('eventCount', 0)} 个事件链",
                buff_key=bk if bk in buff_subgraphs else None,
                wiki_path="/status/buff-system.html",
            ))
            edge_fn(an, bn, "exec", "范围内挂载")
            if bk in buff_subgraphs:
                add_xref(bk, "apply", gid, glabel, bn, f"光环 Buff：{bk}", "AuraAbility", f"由光环 {au['id']} 挂载")
            cur_kept.append({"ref": ev_ref(gid, bn), "role": "buff_chain"})

    for tidx, t in enumerate(rb.get("talents") or []):
        tf = t_id("flo")
        t_nodes.append(_mk_node(
            tf, "flow", f"天赋 {tidx + 1}：{t['name']}", f"Talent[{tidx}]",
            t.get("description") or "",
            range_id=t.get("range_id") or None,
        ))
        t_edge(root_t, tf, "scope", f"天赋 {tidx + 1}")
        cur_kept.append({"ref": ev_ref("talents", tf), "role": "trigger"})

        for bk in t.get("buff_keys") or []:
            bn = t_id("buf")
            bsub = buff_subgraphs.get(bk) or {}
            t_nodes.append(_mk_node(
                bn, "buff", f"挂载 Buff：{bk}", "BuffData",
                f"OnBorn 常驻挂载 · 含 {bsub.get('eventCount', 0)} 个事件动作链",
                buff_key=bk if bk in buff_subgraphs else None,
                wiki_path="/status/buff-system.html",
            ))
            t_edge(tf, bn, "exec", "OnBorn 挂载")
            if bk in buff_subgraphs:
                add_xref(bk, "apply", "talents", "特性与天赋", bn, f"挂载 Buff：{bk}", "OnBorn", f"天赋 {tidx + 1} 落地挂载")
            cur_kept.append({"ref": ev_ref("talents", bn), "role": "buff_chain"})

        for au in rb.get("auras") or []:
            if au.get("talent_id") == t["id"]:
                _emit_aura_nodes(tf, au, "talents", "特性与天赋", t_id, t_edge, t_nodes, "天赋光环", t.get("range_id") or base_range_id)

    for au in rb.get("auras") or []:
        if au.get("talent_id") is None:
            _emit_aura_nodes(root_t, au, "talents", "特性与天赋", t_id, t_edge, t_nodes, "常驻光环", base_range_id)

    graphs.append({
        "id": "talents",
        "category": "talent",
        "label": "特性与天赋",
        "sublabel": "原生天赋挂载、AuraAbility 与 Buff 结构",
        "skillIndex": None,
        "nodes": t_nodes,
        "edges": t_edges,
    })

    # ------------------------------------------------------------------
    # Graph 4+: Pure Native Skills
    # ------------------------------------------------------------------
    for s_idx, sk in enumerate(rb.get("skills") or []):
        gid = f"skill_{s_idx}"
        glabel = f"技能 {sk['slot']}：{sk['name']}"
        s_nodes: list[dict[str, Any]] = []
        s_edges: list[dict[str, Any]] = []
        s_seq = 1
        s_eseq = 1

        def s_id(prefix: str) -> str:
            nonlocal s_seq
            val = f"{gid}_{prefix}_{s_seq}"
            s_seq += 1
            return val

        def s_edge(src: str, tgt: str, et: str = "exec", lbl: str = "") -> None:
            nonlocal s_eseq
            s_edges.append(_mk_edge(f"{gid}_e_{s_eseq}", src, tgt, et, lbl))
            s_eseq += 1

        root_s = s_id("eve")
        dur_pin = f"{sk['ammo_count']} 发弹药 (AMMO)" if sk.get("duration_type") == "AMMO" else f"{sk['duration']:g}s"
        s_nodes.append(_mk_node(
            root_s, "event", f"技能 {sk['slot']}：{sk['name']}", sk["skill_class"],
            sk.get("description") or f"{SP_TYPE_CN.get(sk['sp_type'], sk['sp_type'])} · {SKILL_TYPE_CN.get(sk['skill_type'], sk['skill_type'])}",
            pins=[
                {"label": "初始技力 / 消耗", "value": f"{sk['init_sp']} / {sk['sp_cost']}", "bbKey": None, "scope": "skill"},
                {"label": "回复 / 触发 / 时长", "value": f"{SP_TYPE_CN.get(sk['sp_type'], sk['sp_type'])} · {SKILL_TYPE_CN.get(sk['skill_type'], sk['skill_type'])} · {dur_pin}", "bbKey": None, "scope": "skill"},
            ],
            range_id=sk.get("range_id") or base_range_id,
            wiki_path="/unit/skill/lifecycle-and-subclasses.html",
        ))
        cur_kept.append({"ref": ev_ref(gid, root_s), "role": "trigger"})

        buff_groups = [
            ("buff_keys", "技能 Buff", "OnSkillStart"),
            ("passive_buff_keys", "技能被动 Buff", "OnInit Passive"),
            ("during_buff_keys", "持续期间 Buff", "DuringSkill"),
            ("after_buff_keys", "技能结束 Buff", "OnSkillEnd"),
            ("discard_buff_keys", "提前关闭 Buff", "OnDiscard"),
        ]
        for field_name, lbl_prefix, edge_lbl in buff_groups:
            for bk in sk.get(field_name) or []:
                bn = s_id("buf")
                bsub = buff_subgraphs.get(bk) or {}
                s_nodes.append(_mk_node(
                    bn, "buff", f"{lbl_prefix}：{bk}", "BuffData",
                    "；".join(bsub.get("attributes") or []) or f"含 {bsub.get('eventCount', 0)} 个事件动作链",
                    buff_key=bk if bk in buff_subgraphs else None,
                    wiki_path="/status/buff-system.html",
                ))
                s_edge(root_s, bn, "exec", edge_lbl)
                if bk in buff_subgraphs:
                    add_xref(bk, "apply", gid, glabel, bn, f"{lbl_prefix}：{bk}", sk["skill_class"], f"{edge_lbl} 挂载")
                cur_kept.append({"ref": ev_ref(gid, bn), "role": "buff_chain"})

        ra = sk.get("replacement_attack")
        if isinstance(ra, dict):
            ra_nid = s_id("abi")
            dt_cn = DMG_CN.get(ra.get("damage_type", "PHYSICAL"), ra.get("damage_type", "PHYSICAL"))
            s_nodes.append(_mk_node(
                ra_nid, "ability", f"替换攻击：{ra.get('ability_class')} ({ra.get('atk_scale', 1.0):.0%} {dt_cn})",
                str(ra.get("ability_class") or "MeleeAttack"),
                f"ReplacementSkill 原生替换攻击 · damageType={ra.get('damage_type')} · atkScale={ra.get('atk_scale')}",
                wiki_path="/unit/skill/lifecycle-and-subclasses.html",
            ))
            s_edge(root_s, ra_nid, "exec", "替换下次普攻")
            cur_kept.append({"ref": ev_ref(gid, ra_nid), "role": "effect"})

        for au in sk.get("auras") or []:
            _emit_aura_nodes(root_s, au, gid, glabel, s_id, s_edge, s_nodes, "技能光环", sk.get("range_id") or base_range_id)

        if "skillStart" in script_event_to_graph or "skillEnd" in script_event_to_graph:
            hook_ev = "skillStart" if "skillStart" in script_event_to_graph else "skillEnd"
            hook_gid = script_event_to_graph[hook_ev]
            q_bridge = s_id("flo")
            s_nodes.append(_mk_node(
                q_bridge, "flow", f"触发 QuickJS-NG 技能钩子（{hook_ev}）", f"BattleHookBus.{hook_ev}",
                f"技能生命周期同步调用 QuickJS-NG 引擎钩子逻辑（点击跳转至 {hook_gid} 视图）",
                target_graph_id=hook_gid,
                wiki_path="/unit/skill/lifecycle-and-subclasses.html",
            ))
            s_edge(root_s, q_bridge, "exec", "QuickJS-NG Hook")
            cur_kept.append({"ref": ev_ref(gid, q_bridge), "role": "trigger"})

        graphs.append({
            "id": gid,
            "category": "skill",
            "label": glabel,
            "sublabel": f"{sk['skill_class']} · SP {sk['init_sp']}/{sk['sp_cost']} · {SKILL_TYPE_CN.get(sk['skill_type'], sk['skill_type'])}",
            "skillIndex": s_idx,
            "nodes": s_nodes,
            "edges": s_edges,
        })

    if script_graphs:
        graphs.extend(script_graphs)
        cur_kept.extend(script_kept)
        cur_highlights.extend(script_highlights)

    for bk, sub in buff_subgraphs.items():
        sub["xrefCount"] = len(buff_xrefs.get(bk) or [])

    operator_json = {
        "meta": meta,
        "ranges": ranges,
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
        default_summary = (
            f"标记型 Buff（被引用 {sub.get('xrefCount', 0)} 次）"
            if sub.get("isMarker")
            else "原生 BuffData"
        )
        buff_roles[bk] = {
            "title": sub["title"],
            "role": role,
            "summary": "；".join(
                x for x in [
                    "、".join(sub["attributes"]),
                    ("异常：" + "、".join(sub["abnormalFlags"])) if sub["abnormalFlags"] else "",
                    f"含 {sub['eventCount']} 个事件动作链" if sub["eventCount"] else "",
                ] if x
            ) or default_summary,
        }

    qjs_note = ""
    if script_ast and script_ast.get("ok") and (script_ast.get("summary") or {}).get("handlerCount", 0) > 0:
        ssum = script_ast["summary"]
        qjs_note = (
            f"；内置 QuickJS-NG 引擎脚本（TS AST 自动抽取 {ssum['handlerCount']} 个钩子 / "
            f"{ssum['totalNodes']} 节点 / {ssum['totalEdges']} 边）"
        )
    ab_deps = rb["ab_dependencies"]
    curation_json = {
        "schemaVersion": "1.0",
        "charId": rb["id"],
        "operatorName": meta["name"],
        "curatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "curator": "ark-custom-operator/auto",
        "summary": {
            "headline": rb.get("description") or f"{rb['name']}（自定义干员）",
            "coreLoop": f"{stats_line}。{rb.get('trait_description') or rb.get('description') or ''}",
            "highlights": cur_highlights,
            "quirks": [
                {
                    "id": "q_verified_30hz",
                    "title": "纯 C++20 ark-custom-manifest-v2 引擎驱动（纯原生 BasicSkill + 全字段 BuffData）",
                    "detail": (
                        f"外观 {visual_ref}，AB 依赖：extra_buffs={ab_deps.get('extra_buffs', [])}，"
                        f"extra_tokens={extra_tokens}，extra_projectiles={extra_projectiles}{qjs_note}。"
                    ),
                    "severity": "info",
                    "scope": "global",
                    "refs": [ev_ref("overview", "overview_eve_1")],
                }
            ],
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
        "name": meta["name"],
        "appellation": meta["appellation"],
        "profession": ch["profession"],
        "subProfessionId": ch["sub_profession_id"],
        "rarity": rb.get("rarity", 6),
        "skills": [{"id": s["id"], "name": s["name"]} for s in (rb.get("skills") or [])],
        "equips": [],
        "tokens": [t["id"] for t in meta_tokens],
        "nodeCount": total_nodes,
        "buffCount": len(buff_subgraphs),
    }

    return operator_json, curation_json, index_entry


def publish_to_unit_blueprint(unit_id: str) -> dict[str, Any]:
    """Write operator & curation JSON into apps/operator-blueprint, update index, and verify via arkbp.py."""
    op_json, cur_json, idx_entry = build_operator_blueprint_and_curation(unit_id)

    op_path = DATA_DIR / "operators" / f"{unit_id}.json"
    cur_path = DATA_DIR / "curations" / f"{unit_id}.json"
    idx_path = DATA_DIR / "index.json"

    op_path.write_text(json.dumps(op_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    cur_path.write_text(json.dumps(cur_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    ops = [r for r in (idx.get("operators") or []) if r.get("id") != unit_id]
    ops.insert(0, idx_entry)
    idx["operators"] = ops
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ver = subprocess.run(
        ["python3", str(ARKBP_SCRIPT), "verify", unit_id],
        capture_output=True, text=True, timeout=30,
    )
    bld = subprocess.run(
        ["python3", str(ARKBP_SCRIPT), "build-index"],
        capture_output=True, text=True, timeout=30,
    )

    return {
        "ok": ver.returncode == 0 and bld.returncode == 0,
        "unit_id": unit_id,
        "operator_json": str(op_path),
        "curation_json": str(cur_path),
        "graphs": [g["id"] for g in op_json["graphs"]],
        "node_count": idx_entry["nodeCount"],
        "buff_count": idx_entry["buffCount"],
        "arkbp_verify_rc": ver.returncode,
        "arkbp_verify_out": (ver.stdout + ver.stderr).strip(),
        "arkbp_build_index_rc": bld.returncode,
        "url": f"http://localhost:5174/?op={unit_id}",
    }
