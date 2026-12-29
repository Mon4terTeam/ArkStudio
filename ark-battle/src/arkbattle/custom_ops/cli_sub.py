"""CLI subcommands (`ark-battle unit ...`, `ark-battle enemy ...`, and `ark-battle mcp`) backed by custom_ops MCP tools."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from arkbattle.custom_ops.enemy_trial import ENEMY_TRIAL_SCENARIOS
from arkbattle.custom_ops.mcp_server import call_tool, serve_http, serve_stdio
from arkbattle.custom_ops.trial import UNIT_TRIAL_SCENARIOS


def _print_json(obj) -> int:
    print(json.dumps(obj, ensure_ascii=False, indent=2))
    return 0


def _read_json_arg(path_or_json: str) -> dict:
    p = Path(path_or_json)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(path_or_json)


def register_custom_ops_subparsers(sub: argparse._SubParsersAction) -> None:
    # 1. `ark-battle mcp`
    p_mcp = sub.add_parser("mcp", help="Run the ArkCustomOperator JSON-RPC 2.0 MCP server (stdio or --http)")
    p_mcp.add_argument("--http", type=int, default=0, help="Serve HTTP JSON-RPC on this port instead of stdio")
    p_mcp.add_argument("--host", default="127.0.0.1")
    p_mcp.set_defaults(func=lambda a: (serve_http(a.host, a.http) if a.http > 0 else serve_stdio()) or 0)

    # 2. `ark-battle unit ...`
    p_unit = sub.add_parser("unit", help="Custom Operator Blueprint Workbench CLI (1:1 mirror of MCP tools)")
    usub = p_unit.add_subparsers(dest="unit_cmd", required=True)

    u_ch = usub.add_parser("chassis", help="List curated operator chassis and pure native BasicSkill subclasses")
    u_ch.set_defaults(func=lambda a: _print_json(call_tool("list_chassis_and_carriers")))

    u_so = usub.add_parser("search-official", help="Search official operators catalog")
    u_so.add_argument("query", nargs="?", default="")
    u_so.add_argument("--profession", default=None)
    u_so.add_argument("--sub", dest="sub_profession_id", default=None)
    u_so.add_argument("--limit", type=int, default=12)
    u_so.set_defaults(func=lambda a: _print_json(call_tool("search_official_units", {
        "query": a.query, "profession": a.profession, "sub_profession_id": a.sub_profession_id, "limit": a.limit,
    })))

    u_io = usub.add_parser("inspect-official", help="Inspect official operator blueprint JSON")
    u_io.add_argument("char_id")
    u_io.set_defaults(func=lambda a: _print_json(call_tool("inspect_official_blueprint", {"char_id": a.char_id})))

    u_mc = usub.add_parser("macros", help="List L1 direct ActionNode shorthands")
    u_mc.add_argument("--layer", default=None)
    u_mc.set_defaults(func=lambda a: _print_json(call_tool("list_macro_primitives", {"layer": a.layer})))

    u_sn = usub.add_parser("search-nodes", help="Search 1,691 native 2.8.01 ActionNodes")
    u_sn.add_argument("query", nargs="?", default="")
    u_sn.add_argument("--category", default=None)
    u_sn.add_argument("--limit", type=int, default=20)
    u_sn.set_defaults(func=lambda a: _print_json(call_tool("search_action_nodes", {
        "query": a.query, "category": a.category, "limit": a.limit,
    })))

    u_ns = usub.add_parser("node-schema", help="Get exact serialized field schema of a native ActionNode")
    u_ns.add_argument("node_type")
    u_ns.set_defaults(func=lambda a: _print_json(call_tool("get_action_node_schema", {"node_type": a.node_type})))

    u_ls = usub.add_parser("list", help="List saved custom operators")
    u_ls.set_defaults(func=lambda a: _print_json(call_tool("list_custom_units")))

    u_sh = usub.add_parser("show", help="Show saved custom operator UnitSpec")
    u_sh.add_argument("unit_id")
    u_sh.set_defaults(func=lambda a: _print_json(call_tool("get_unit_spec", {"unit_id": a.unit_id})))

    u_cl = usub.add_parser("clone", help="Clone an official operator as a starter custom UnitSpec")
    u_cl.add_argument("base_operator")
    u_cl.add_argument("new_unit_id")
    u_cl.add_argument("--name", default=None)
    u_cl.set_defaults(func=lambda a: _print_json(call_tool("clone_official_unit", {
        "base_operator": a.base_operator, "new_unit_id": a.new_unit_id, "new_name": a.name,
    })))

    u_val = usub.add_parser("validate", help="Statically validate & compile a UnitSpec JSON file")
    u_val.add_argument("spec_path")
    u_val.set_defaults(func=lambda a: _print_json(call_tool("validate_and_compile_unit", {"spec": _read_json_arg(a.spec_path)})))

    u_up = usub.add_parser("upsert", help="Validate, compile, and save a UnitSpec JSON file")
    u_up.add_argument("spec_path")
    u_up.set_defaults(func=lambda a: _print_json(call_tool("upsert_unit_spec", {"spec": _read_json_arg(a.spec_path)})))

    u_tr = usub.add_parser("trial", help="Run a headless 30Hz combat trial for a custom operator")
    u_tr.add_argument("unit_id")
    u_tr.add_argument("--scenario", default="basic_combat", choices=list(UNIT_TRIAL_SCENARIOS))
    u_tr.add_argument("--slot", default="w1")
    u_tr.add_argument("--seed", type=int, default=20261219)
    u_tr.add_argument("--skill-slot", type=int, default=None)
    u_tr.add_argument("--mode", default="fast", choices=["fast", "realtime"])
    u_tr.add_argument("--duration-frames", type=int, default=600)
    u_tr.set_defaults(func=lambda a: _print_json(call_tool("run_unit_trial", {
        "unit_id": a.unit_id, "scenario": a.scenario, "worker_slot": a.slot,
        "seed": a.seed, "skill_slot": a.skill_slot, "mode": a.mode, "duration_frames": a.duration_frames,
    })))

    u_ex = usub.add_parser("export", help="Export Windows-portable bundle for a custom operator")
    u_ex.add_argument("unit_id")
    u_ex.add_argument("--out", default=None)
    u_ex.set_defaults(func=lambda a: _print_json(call_tool("export_portable_bundle", {
        "unit_id": a.unit_id, "out_dir": a.out,
    })))

    u_sc = usub.add_parser("schema", help="Print the CustomOperatorSpec / UnitSpec JSON Schema")
    u_sc.set_defaults(func=lambda a: _print_json(__import__("arkbattle.custom_ops.spec", fromlist=["UnitSpec"]).UnitSpec.model_json_schema()))

    u_pb = usub.add_parser("publish-blueprint", help="Publish custom operator into apps/operator-blueprint")
    u_pb.add_argument("unit_id")
    u_pb.set_defaults(func=lambda a: _print_json(call_tool("publish_unit_to_blueprint", {"unit_id": a.unit_id})))

    # 3. `ark-battle enemy ...`
    p_enemy = sub.add_parser("enemy", help="Custom Enemy Workbench CLI")
    esub = p_enemy.add_subparsers(dest="enemy_cmd", required=True)

    e_ch = esub.add_parser("chassis", help="List curated enemy chassis and native authoring primitives")
    e_ch.set_defaults(func=lambda a: _print_json(call_tool("list_enemy_chassis_and_primitives")))

    e_ls = esub.add_parser("list", help="List saved custom enemies")
    e_ls.set_defaults(func=lambda a: _print_json(call_tool("list_custom_enemies")))

    e_sc = esub.add_parser("schema", help="Print CustomEnemySpec JSON Schema")
    e_sc.set_defaults(func=lambda a: _print_json(__import__("arkbattle.custom_ops.enemy_spec", fromlist=["CustomEnemySpec"]).CustomEnemySpec.model_json_schema()))

    e_val = esub.add_parser("validate", help="Statically validate & compile a CustomEnemySpec JSON")
    e_val.add_argument("spec_path")
    e_val.set_defaults(func=lambda a: _print_json(call_tool("validate_and_compile_enemy", {"spec": _read_json_arg(a.spec_path)})))

    e_up = esub.add_parser("upsert", help="Validate, compile, and save a CustomEnemySpec JSON")
    e_up.add_argument("spec_path")
    e_up.set_defaults(func=lambda a: _print_json(call_tool("upsert_enemy_spec", {"spec": _read_json_arg(a.spec_path)})))

    e_tr = esub.add_parser("trial", help="Run 30Hz headless custom enemy trial")
    e_tr.add_argument("enemy_id")
    e_tr.add_argument("--scenario", default="boss_combat", choices=list(ENEMY_TRIAL_SCENARIOS))
    e_tr.add_argument("--slot", default="w1")
    e_tr.add_argument("--seed", type=int, default=20261219)
    e_tr.add_argument("--mode", default="fast", choices=["fast", "realtime"])
    e_tr.add_argument("--duration-frames", type=int, default=450)
    e_tr.set_defaults(func=lambda a: _print_json(call_tool("run_enemy_trial", {
        "enemy_id": a.enemy_id, "scenario": a.scenario, "worker_slot": a.slot,
        "seed": a.seed, "mode": a.mode, "duration_frames": a.duration_frames,
    })))

    e_ex = esub.add_parser("export", help="Export Windows-portable bundle for a custom enemy")
    e_ex.add_argument("enemy_id")
    e_ex.add_argument("--out", default=None)
    e_ex.set_defaults(func=lambda a: _print_json(call_tool("export_portable_enemy_bundle", {"enemy_id": a.enemy_id, "out_dir": a.out})))

    e_pb = esub.add_parser("publish-blueprint", help="Publish custom enemy into apps/operator-blueprint (Boss tab)")
    e_pb.add_argument("enemy_id")
    e_pb.set_defaults(func=lambda a: _print_json(call_tool("publish_enemy_blueprint", {"enemy_id": a.enemy_id})))

    # 4. `ark-battle map ...` (SSOT mirror of map_* MCP tools)
    p_map = sub.add_parser("map", help="Custom Map Workbench CLI (1:1 mirror of map_* MCP tools)")
    msub = p_map.add_subparsers(dest="map_cmd", required=True)

    m_ls = msub.add_parser("list", help="List saved EditorProject maps and starter templates")
    m_ls.set_defaults(func=lambda a: _print_json(call_tool("map_list")))

    m_sa = msub.add_parser("search", help="Search official/custom map assets (themes, tiles, brushes, props, waters, traps, enemies, stages, ...)")
    m_sa.add_argument("kind")
    m_sa.add_argument("query", nargs="?", default="")
    m_sa.add_argument("--theme", dest="theme_id", default=None)
    m_sa.add_argument("--enemy-id", dest="enemy_id", default=None)
    m_sa.add_argument("--limit", type=int, default=20)
    m_sa.set_defaults(func=lambda a: _print_json(call_tool("map_search_assets", {
        "kind": a.kind, "query": a.query, "theme_id": a.theme_id, "enemy_id": a.enemy_id, "limit": a.limit,
    })))

    m_in = msub.add_parser("inspect", help="Inspect a saved map (ASCII grid, routes, timelines, validation, optional raw sections)")
    m_in.add_argument("name")
    m_in.add_argument("--sections", default="", help="Comma-separated raw JSON sections to include")
    m_in.set_defaults(func=lambda a: _print_json(call_tool("map_inspect", {
        "name": a.name,
        "sections": [s.strip() for s in a.sections.split(",") if s.strip()] or None,
    })))

    m_cr = msub.add_parser("create", help="Create and save a new EditorProject map")
    m_cr.add_argument("name")
    m_cr.add_argument("--width", type=int, default=12)
    m_cr.add_argument("--height", type=int, default=8)
    m_cr.add_argument("--theme", dest="theme_id", default="act16side")
    m_cr.add_argument("--camera", dest="camera_type", default="none", choices=["none", "draggable", "scripted_move"])
    m_cr.add_argument("--vision", dest="vision_mode", default="none")
    m_cr.add_argument("--include-mechanics", action="store_true")
    m_cr.set_defaults(func=lambda a: _print_json(call_tool("map_create", {
        "name": a.name, "width": a.width, "height": a.height, "theme_id": a.theme_id,
        "camera_type": a.camera_type, "vision_mode": a.vision_mode, "include_mechanics": a.include_mechanics,
    })))

    m_im = msub.add_parser("import", help="Losslessly import an official or Crisis Contract stage")
    m_im.add_argument("stage_id")
    m_im.add_argument("--name", default=None)
    m_im.add_argument("--theme", dest="theme_id", default=None)
    m_im.set_defaults(func=lambda a: _print_json(call_tool("map_import_official", {
        "stage_id": a.stage_id, "name": a.name, "theme_id": a.theme_id,
    })))

    def _read_ops_arg(path_or_json: str) -> list:
        parsed = _read_json_arg(path_or_json)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict) and isinstance(parsed.get("ops"), list):
            return parsed["ops"]
        raise ValueError("Expected JSON array of ops or object with 'ops' list")

    for sub_cmd, tool_name, help_txt in (
        ("edit-terrain", "map_edit_terrain", "Apply Layer-1 terrain/visual/camera/vision ops JSON"),
        ("edit-mechanics", "map_edit_mechanics", "Apply Layer-2/4 traps/regions/director/affixes ops JSON"),
        ("edit-routes", "map_edit_routes", "Apply Layer-3 route ops JSON (supports stops[] shorthand)"),
        ("edit-waves", "map_edit_waves", "Apply Layer-3 enemies/waves/branches ops JSON"),
    ):
        p_ed = msub.add_parser(sub_cmd, help=help_txt)
        p_ed.add_argument("name")
        p_ed.add_argument("ops_json", help="Inline JSON array/object or path to JSON file")
        p_ed.set_defaults(func=(lambda tn: lambda a: _print_json(call_tool(tn, {
            "name": a.name, "ops": _read_ops_arg(a.ops_json),
        })))(tool_name))

    m_val = msub.add_parser("validate", help="Compile & validate a saved map project")
    m_val.add_argument("name")
    m_val.add_argument("--difficulty", default="NORMAL", choices=["NORMAL", "FOUR_STAR"])
    m_val.add_argument("--affixes", default="", help="Comma-separated selected optional affix IDs")
    m_val.set_defaults(func=lambda a: _print_json(call_tool("map_validate", {
        "name": a.name,
        "difficulty": a.difficulty,
        "selected_affix_ids": [s.strip() for s in a.affixes.split(",") if s.strip()] or None,
    })))

    m_rn = msub.add_parser("render", help="Render 3D multi-view preview PNGs for a saved map")
    m_rn.add_argument("name")
    m_rn.add_argument("--force-reload", action="store_true")
    m_rn.add_argument("--server-url", default="http://127.0.0.1:8766")
    m_rn.set_defaults(func=lambda a: _print_json(call_tool("map_render_preview", {
        "name": a.name, "force_reload": a.force_reload, "server_url": a.server_url,
    })))

    m_pt = msub.add_parser("playtest", help="Run dry-run preflight or 30Hz headless smoke playtest")
    m_pt.add_argument("name")
    m_pt.add_argument("--mode", default="dry_run", choices=["dry_run", "smoke"])
    m_pt.add_argument("--difficulty", default="NORMAL", choices=["NORMAL", "FOUR_STAR"])
    m_pt.add_argument("--frames", type=int, default=300)
    m_pt.add_argument("--squad-json", default="", help="Optional inline JSON or file for squad[]")
    m_pt.set_defaults(func=lambda a: _print_json(call_tool("map_playtest", {
        "name": a.name,
        "mode": a.mode,
        "difficulty": a.difficulty,
        "frames": a.frames,
        "squad": _read_json_arg(a.squad_json) if a.squad_json else None,
    })))

    m_ex = msub.add_parser("export", help="Export Windows-portable standalone custom map bundle")
    m_ex.add_argument("name")
    m_ex.add_argument("--out-name", default=None)
    m_ex.set_defaults(func=lambda a: _print_json(call_tool("map_export_bundle", {
        "name": a.name, "out_name": a.out_name,
    })))

    m_call = msub.add_parser("call", help="Invoke any map_* MCP tool directly with a JSON payload")
    m_call.add_argument("tool_name")
    m_call.add_argument("args_json", nargs="?", default="{}")
    m_call.set_defaults(func=lambda a: _print_json(call_tool(a.tool_name, _read_json_arg(a.args_json))))
