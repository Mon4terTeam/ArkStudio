"""Zero-dependency JSON-RPC 2.0 MCP Server & Tool Dispatcher for Custom Arknights Operators & Enemies.

Supports BOTH:
  - Standard MCP stdio transport (`ark-battle mcp`)
  - Optional HTTP JSON-RPC endpoint (`ark-battle mcp --http 8765`)
  - Direct programmatic dispatch (`call_tool(name, arguments)`) used by CLI & tests
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import traceback
from typing import Any

from arkbattle._runtime_bridge import PROGRAM
from arkbattle.custom_ops.blueprint_export import publish_to_unit_blueprint
from arkbattle.custom_ops.chassis_catalog import (
    CURATED_CHASSIS,
    NATIVE_SKILL_CLASSES,
    get_action_node_schema,
    inspect_official_blueprint,
    search_action_nodes,
    search_official_units,
)
from arkbattle.custom_ops.compiler import validate_and_compile_unit
from arkbattle.custom_ops.enemy_blueprint_export import publish_enemy_to_unit_blueprint
from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
from arkbattle.custom_ops.enemy_spec import CURATED_ENEMY_CHASSIS, ENEMY_AUTHORING_PRIMITIVES_DOC
from arkbattle.custom_ops.enemy_store import (
    export_portable_enemy_bundle,
    list_custom_enemies,
    upsert_enemy_spec,
)
from arkbattle.custom_ops.enemy_trial import ENEMY_TRIAL_SCENARIOS, run_enemy_trial
from arkbattle.custom_ops.spec import MACRO_PRIMITIVES_DOC
from arkbattle.custom_ops.store import (
    clone_official_unit,
    export_portable_bundle,
    list_custom_units,
    load_unit_spec,
    upsert_unit_spec,
)
from arkbattle.custom_ops.trial import UNIT_TRIAL_SCENARIOS, run_unit_trial

SERVER_INFO = {
    "name": "ark-studio-mcp",
    "version": "2.1.0",
}
PROTOCOL_VERSION = "2024-11-05"


def _load_map_tools_module():
    tools_dir = str((PROGRAM / "tools").resolve())
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from map_editor import ai_tools  # type: ignore[import-not-found]
    return ai_tools


def get_all_tools_spec() -> list[dict[str, Any]]:
    try:
        map_mod = _load_map_tools_module()
        return list(TOOLS_SPEC) + list(map_mod.MAP_TOOLS_SPEC)
    except Exception:
        return list(TOOLS_SPEC)

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "list_chassis_and_carriers",
        "description": "List recommended curated official operator chassis (models/animations/attacks) and the 6 pure native BasicSkill subclasses synthesized directly by the C++ engine.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "search_official_units",
        "description": "Search the official Arknights operators catalog by Chinese/English name, id, profession, sub-profession, or skill/talent description keyword.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Substring to match name, id, sub-profession, or talent/skill text"},
                "profession": {"type": "string", "description": "Optional filter: WARRIOR, SNIPER, TANK, MEDIC, SUPPORT, CASTER, SPECIAL, PIONEER"},
                "sub_profession_id": {"type": "string", "description": "Optional sub-profession id e.g. primguard, lord, executor, musha"},
                "limit": {"type": "integer", "default": 12},
            },
            "required": [],
        },
    },
    {
        "name": "inspect_official_blueprint",
        "description": "Inspect the real decompiled blueprint (stats, range, talents, skills, BuffTemplates, ActionNodes) of an official operator by char_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "char_id": {"type": "string", "description": "Official operator id e.g. char_4187_graceb"},
                "buff_key": {"type": "string", "description": "Optional BuffTemplate key to inspect a specific buff subgraph"},
            },
            "required": ["char_id"],
        },
    },
    {
        "name": "list_macro_primitives",
        "description": "List all L1 direct ActionNode shorthands and L2a raw_node escape hatch supported by CustomOperatorSpec.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layer": {"type": "string", "description": "Optional filter: L1_buff_action, L2a_raw_node"},
            },
            "required": [],
        },
    },
    {
        "name": "search_action_nodes",
        "description": "Search all 1,691 native 2.8.01 Torappu.Battle.Action.Nodes.* classes by name, Chinese summary, or category.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keyword (Chinese or English)"},
                "category": {"type": "string", "description": "Optional category: damage, buff, flow, target, space, unit, skill, visual, blackboard, special"},
                "limit": {"type": "integer", "default": 20},
            },
            "required": [],
        },
    },
    {
        "name": "get_action_node_schema",
        "description": "Return exact serialized field names, types, and allowed 2.8.01 enum values for a native Torappu.Battle.Action.Nodes.* class.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "node_type": {"type": "string", "description": "Exact ActionNode class name e.g. Evade, DamageScale, AtkScaleUp, FixedValueDamage"},
            },
            "required": ["node_type"],
        },
    },
    {
        "name": "list_custom_units",
        "description": "List all saved custom operator specs in ark-battle/custom_units/.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_unit_spec",
        "description": "Read a saved custom operator UnitSpec JSON by unit_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"unit_id": {"type": "string"}},
            "required": ["unit_id"],
        },
    },
    {
        "name": "clone_official_unit",
        "description": "Create and save a starter custom operator UnitSpec cloned from an official operator's E2-max stats, range, trait, and chassis.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base_operator": {"type": "string", "description": "Official char_id or Chinese name"},
                "new_unit_id": {"type": "string", "description": "Must match ^char_[a-z0-9_]+$"},
                "new_name": {"type": "string", "description": "Display name for the new operator"},
            },
            "required": ["base_operator", "new_unit_id"],
        },
    },
    {
        "name": "validate_and_compile_unit",
        "description": "Statically validate a CustomOperatorSpec / UnitSpec dict against 2.8.01 schemas (full 39-field BuffData, 6 pure native BasicSkill classes, AuraAbility, ActionNodes, QuickJS tsc) and return compiled runtime bundle + DAG preview.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {"type": "object", "description": "Complete CustomOperatorSpec / UnitSpec JSON object"},
            },
            "required": ["spec"],
        },
    },
    {
        "name": "upsert_unit_spec",
        "description": "Validate, compile, and persist a custom operator UnitSpec to ark-battle/custom_units/<id>.spec.json (and .compiled.json).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {"type": "object", "description": "Complete CustomOperatorSpec / UnitSpec JSON object"},
            },
            "required": ["spec"],
        },
    },
    {
        "name": "run_unit_trial",
        "description": "Run a real headless 30Hz Arknights combat trial on a saved custom operator (or inline spec) and return stats_idle, stats_skill, range ASCII, blueprint_coverage, combat_metrics, runtime_errors, and acceptance_results.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unit_id": {"type": "string", "description": "Saved custom unit_id"},
                "spec": {"type": "object", "description": "Optional inline UnitSpec dict if not yet saved"},
                "scenario": {
                    "type": "string",
                    "enum": list(UNIT_TRIAL_SCENARIOS),
                    "default": "basic_combat",
                },
                "worker_slot": {"type": "string", "default": "w1"},
                "seed": {"type": "integer", "default": 20261219},
                "skill_slot": {"type": "integer"},
                "mode": {"type": "string", "enum": ["fast", "realtime"], "default": "fast"},
                "custom_enemies": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "For scenario='custom': [{frame, enemy_id, route_index, god_mode, level}]",
                },
                "duration_frames": {"type": "integer", "default": 600},
            },
            "required": [],
        },
    },
    {
        "name": "export_portable_bundle",
        "description": "Export a Windows-compatible pure-data ark-custom-manifest-v2 portable bundle (<unit_id>.manifest.json + spec.json + README.md) consumed directly by the pure-C++ ArkStudioPlayer.exe engine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "unit_id": {"type": "string"},
                "out_dir": {"type": "string", "description": "Optional destination directory"},
                "skill_slot": {"type": "integer", "description": "Optional 1-based skill slot to select for the primary manifest"},
            },
            "required": ["unit_id"],
        },
    },
    {
        "name": "publish_unit_to_blueprint",
        "description": "Publish a custom operator (including native ActionNode/BuffTemplate graphs AND TypeScript-AST-extracted QuickJS-NG hook graphs) into apps/operator-blueprint (Unit Blueprint Viewer).",
        "inputSchema": {
            "type": "object",
            "properties": {"unit_id": {"type": "string"}},
            "required": ["unit_id"],
        },
    },
    {
        "name": "list_enemy_chassis_and_primitives",
        "description": "List curated clean enemy chassis (melee/ranged/flying/minion) and native custom enemy authoring primitives.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "list_custom_enemies",
        "description": "List all saved custom enemy specs in ark-battle/custom_enemies/.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "validate_and_compile_enemy",
        "description": "Statically validate a CustomEnemySpec dict against 2.8.01 schemas and return its compiled portable runtime bundle.",
        "inputSchema": {
            "type": "object",
            "properties": {"spec": {"type": "object"}},
            "required": ["spec"],
        },
    },
    {
        "name": "upsert_enemy_spec",
        "description": "Validate, compile, and persist a CustomEnemySpec to ark-battle/custom_enemies/<id>.spec.json.",
        "inputSchema": {
            "type": "object",
            "properties": {"spec": {"type": "object"}},
            "required": ["spec"],
        },
    },
    {
        "name": "run_enemy_trial",
        "description": "Run a deterministic 30Hz headless combat trial on a custom enemy (verifies stats, OnBorn buffs, combat damage, script hooks, and determinism).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "enemy_id": {"type": "string"},
                "spec": {"type": "object"},
                "scenario": {"type": "string", "enum": list(ENEMY_TRIAL_SCENARIOS), "default": "boss_combat"},
                "worker_slot": {"type": "string", "default": "w1"},
                "seed": {"type": "integer", "default": 20261219},
                "mode": {"type": "string", "enum": ["fast", "realtime"], "default": "fast"},
                "level_path": {"type": "string", "description": "Optional custom level JSON path for scenario='custom_level'"},
                "operators": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of official operator IDs/names deployed against the enemy",
                },
                "duration_frames": {"type": "integer", "default": 450},
                "route_index": {"type": "integer", "default": 3},
            },
            "required": [],
        },
    },
    {
        "name": "export_portable_enemy_bundle",
        "description": "Export a Windows-compatible pure-data ark-custom-manifest-v2 portable enemy bundle (<enemy_id>.manifest.json + spec.json + README.md) consumed directly by the pure-C++ ArkStudioPlayer.exe engine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "enemy_id": {"type": "string"},
                "out_dir": {"type": "string"},
            },
            "required": ["enemy_id"],
        },
    },
    {
        "name": "publish_enemy_blueprint",
        "description": "Publish a custom enemy into apps/operator-blueprint (Unit Blueprint Viewer Boss tab).",
        "inputSchema": {
            "type": "object",
            "properties": {"enemy_id": {"type": "string"}},
            "required": ["enemy_id"],
        },
    },
]


def call_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute one MCP tool synchronously and return a JSON-serializable dict."""
    args = dict(arguments or {})
    if name == "list_chassis_and_carriers":
        return {"chassis": CURATED_CHASSIS, "native_skill_classes": NATIVE_SKILL_CLASSES}
    if name == "search_official_units":
        hits = search_official_units(
            query=str(args.get("query") or ""),
            profession=args.get("profession"),
            sub_profession_id=args.get("sub_profession_id"),
            limit=int(args.get("limit") or 12),
        )
        return {"count": len(hits), "units": hits}
    if name == "inspect_official_blueprint":
        return inspect_official_blueprint(str(args["char_id"]), buff_key=args.get("buff_key"))
    if name == "list_macro_primitives":
        layer = args.get("layer")
        items = [m for m in MACRO_PRIMITIVES_DOC if not layer or m["layer"] == layer]
        return {"count": len(items), "primitives": items}
    if name == "search_action_nodes":
        hits = search_action_nodes(
            query=str(args.get("query") or ""),
            category=args.get("category"),
            limit=int(args.get("limit") or 20),
        )
        return {"count": len(hits), "nodes": hits}
    if name == "get_action_node_schema":
        return get_action_node_schema(str(args["node_type"]))
    if name == "list_custom_units":
        rows = list_custom_units()
        return {"count": len(rows), "units": rows}
    if name == "get_unit_spec":
        return load_unit_spec(str(args["unit_id"]))
    if name == "clone_official_unit":
        return clone_official_unit(
            base_operator=str(args["base_operator"]),
            new_unit_id=str(args["new_unit_id"]),
            new_name=args.get("new_name"),
        )
    if name == "validate_and_compile_unit":
        return validate_and_compile_unit(dict(args["spec"]))
    if name == "upsert_unit_spec":
        return upsert_unit_spec(dict(args["spec"]))
    if name == "run_unit_trial":
        target = args.get("spec") if args.get("spec") is not None else args.get("unit_id")
        if not target:
            raise ValueError("run_unit_trial requires either 'unit_id' or 'spec'")
        return run_unit_trial(
            target,
            scenario=str(args.get("scenario") or "basic_combat"),
            worker_slot=str(args.get("worker_slot") or "w1"),
            seed=int(args.get("seed") or 20261219),
            skill_slot=args.get("skill_slot"),
            mode=str(args.get("mode") or "fast"),
            custom_enemies=args.get("custom_enemies"),
            duration_frames=int(args.get("duration_frames") or 600),
        )
    if name == "export_portable_bundle":
        return export_portable_bundle(
            unit_id=str(args["unit_id"]),
            out_dir=args.get("out_dir"),
            skill_slot=args.get("skill_slot"),
        )
    if name == "publish_unit_to_blueprint":
        return publish_to_unit_blueprint(str(args["unit_id"]))
    if name == "list_enemy_chassis_and_primitives":
        return {"chassis": CURATED_ENEMY_CHASSIS, "primitives": ENEMY_AUTHORING_PRIMITIVES_DOC}
    if name == "list_custom_enemies":
        rows = list_custom_enemies()
        return {"count": len(rows), "enemies": rows}
    if name == "validate_and_compile_enemy":
        return validate_and_compile_enemy(dict(args["spec"]))
    if name == "upsert_enemy_spec":
        return upsert_enemy_spec(dict(args["spec"]))
    if name == "run_enemy_trial":
        target = args.get("spec") if args.get("spec") is not None else args.get("enemy_id")
        if not target:
            raise ValueError("run_enemy_trial requires either 'enemy_id' or 'spec'")
        return run_enemy_trial(
            target,
            scenario=str(args.get("scenario") or "boss_combat"),
            worker_slot=str(args.get("worker_slot") or "w1"),
            seed=int(args.get("seed") or 20261219),
            mode=str(args.get("mode") or "fast"),
            level_path=args.get("level_path"),
            operators=args.get("operators"),
            duration_frames=int(args.get("duration_frames") or 450),
            route_index=int(args.get("route_index") or 3),
        )
    if name == "export_portable_enemy_bundle":
        return export_portable_enemy_bundle(enemy_id=str(args["enemy_id"]), out_dir=args.get("out_dir"))
    if name == "publish_enemy_blueprint":
        return publish_enemy_to_unit_blueprint(str(args["enemy_id"]))
    if name.startswith("map_"):
        map_mod = _load_map_tools_module()
        if name in map_mod.MAP_TOOL_NAMES:
            return map_mod.call_map_tool(name, args)
    raise KeyError(f"Unknown MCP tool: {name}")


def handle_jsonrpc(req: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP request; return None for notifications."""
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": get_all_tools_spec()}}
    if method == "tools/call":
        tname = params.get("name")
        targs = params.get("arguments") or {}
        try:
            out = call_tool(str(tname), targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            err_payload = {"error": str(exc), "traceback": traceback.format_exc(limit=5)}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False, indent=2)}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP server over stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def serve_http(host: str = "127.0.0.1", port: int = 8765) -> None:
    """Run optional HTTP POST /mcp JSON-RPC endpoint."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            try:
                req = json.loads(body.decode("utf-8"))
                resp = handle_jsonrpc(req) or {"jsonrpc": "2.0", "result": None}
                out = json.dumps(resp, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            except Exception as exc:
                err = json.dumps({"error": str(exc)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)

        def log_message(self, fmt: str, *args: Any) -> None:
            pass

    srv = HTTPServer((host, port), Handler)
    print(f"[ark-custom-operator-mcp] Listening on http://{host}:{port}/mcp", file=sys.stderr, flush=True)
    srv.serve_forever()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ArkCustomOperator MCP Server")
    ap.add_argument("--http", type=int, default=0, help="Serve HTTP JSON-RPC on this port instead of stdio")
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args(argv)
    if args.http > 0:
        serve_http(args.host, args.http)
    else:
        serve_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
