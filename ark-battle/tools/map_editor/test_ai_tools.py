#!/usr/bin/env python3
"""Unit & integration tests for map_editor.ai_tools, `ark-battle map` CLI, and MCP server integration."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

_TOOLS_DIR = Path(__file__).resolve().parent.parent
_SRC_DIR = _TOOLS_DIR.parent / "src"
for p in (str(_TOOLS_DIR), str(_SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from arkbattle.custom_ops.mcp_server import handle_jsonrpc  # noqa: E402
from map_editor.ai_tools import MAP_TOOL_NAMES, MAP_TOOLS_SPEC, call_map_tool  # noqa: E402


def test_mcp_lists_and_calls_map_tools() -> None:
    resp = handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp is not None
    names = {t["name"] for t in resp["result"]["tools"]}
    missing = MAP_TOOL_NAMES - names
    assert not missing, f"MCP tools/list missing map tools: {missing}"
    assert len(MAP_TOOLS_SPEC) == len(MAP_TOOL_NAMES)

    resp_list = handle_jsonrpc(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "map_list", "arguments": {}}}
    )
    assert resp_list is not None and resp_list["result"]["isError"] is False
    parsed = json.loads(resp_list["result"]["content"][0]["text"])
    assert isinstance(parsed.get("projects"), list)
    assert isinstance(parsed.get("templates"), list)
    print("  [PASS] MCP tools/list & map_list call parity")


def test_search_and_inspect_real_leizi2() -> None:
    s_th = call_map_tool("map_search_assets", {"kind": "themes", "query": "act31", "limit": 5})
    assert s_th["total"] >= 1 and any(it["id"] == "act31side" for it in s_th["items"])

    s_en = call_map_tool("map_search_assets", {"kind": "enemies", "enemy_id": "enemy_2102_dytmbr"})
    assert s_en["kind"] == "enemy_detail" and s_en["enemy"]["name"] == "皮书生"

    ins = call_map_tool("map_inspect", {"name": "leizi2_mirrorlake_arena"})
    assert ins["width"] == 30 and ins["height"] == 9
    assert ins["validation"]["ok"] is True
    assert ins["validation"]["errors"] == [] and ins["validation"]["warnings"] == []
    assert "r 8:" in ins["ascii_map"] and len(ins["routes_summary"]) == 5
    assert set(ins["timeline"]["branches"].keys()) == {
        "east_phase2_wave",
        "east_phase2_hp78",
        "east_phase2_hp42",
    }
    print("  [PASS] map_search_assets & map_inspect on leizi2_mirrorlake_arena")


def test_full_authoring_lifecycle_in_temp_dir() -> None:
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "projects"
        bdir = Path(td) / "bundles"
        pdir.mkdir(parents=True, exist_ok=True)
        bdir.mkdir(parents=True, exist_ok=True)

        # 1. Create
        c = call_map_tool(
            "map_create",
            {"name": "ai_smoke_map", "width": 10, "height": 6, "theme_id": "act16side"},
            projects_dir=pdir,
        )
        assert c["ok"] is True and c["width"] == 10 and c["height"] == 6

        # 2. Edit terrain
        t = call_map_tool(
            "map_edit_terrain",
            {
                "name": "ai_smoke_map",
                "ops": [
                    {"op": "fill_rect", "r0": 0, "c0": 0, "r1": 5, "c1": 9, "tile_key": "tile_forbidden"},
                    {"op": "fill_rect", "r0": 2, "c0": 1, "r1": 3, "c1": 8, "tile_key": "tile_road"},
                    {"op": "fill_rect", "r0": 4, "c0": 3, "r1": 4, "c1": 6, "tile_key": "tile_wall"},
                    {
                        "op": "set_tiles",
                        "tiles": [
                            {"row": 2, "col": 0, "tile_key": "tile_start"},
                            {"row": 2, "col": 9, "tile_key": "tile_end"},
                        ],
                    },
                    {"op": "set_camera", "camera": {"type": "none", "view_mode": "auto"}},
                ],
            },
            projects_dir=pdir,
        )
        assert t["ok"] is True and t["errors"] == []

        # 3. Edit routes with stops[] shorthand + verify NRE guard rejects invalid checkpoints[0]
        try:
            call_map_tool(
                "map_edit_routes",
                {
                    "name": "ai_smoke_map",
                    "ops": [
                        {
                            "op": "set_routes",
                            "routes": [
                                {
                                    "start": [2, 0],
                                    "end": [2, 9],
                                    "checkpoints": [{"type": 1, "time": 3.0, "position": {"row": 2, "col": 4}}],
                                }
                            ],
                        }
                    ],
                },
                projects_dir=pdir,
            )
            raise AssertionError("Expected NRE guard error for checkpoints[0]=WAIT")
        except ValueError as exc:
            assert "checkpoints[0]" in str(exc)

        r = call_map_tool(
            "map_edit_routes",
            {
                "name": "ai_smoke_map",
                "ops": [
                    {
                        "op": "set_routes",
                        "routes": [
                            {
                                "motion": "WALK",
                                "start": [2, 0],
                                "end": [2, 9],
                                "stops": [{"row": 2, "col": 4, "wait": 2.5, "alert": True}],
                            }
                        ],
                    }
                ],
            },
            projects_dir=pdir,
        )
        assert r["ok"] is True
        assert r["routes_summary"][0]["reachable"] is True
        assert r["routes_summary"][0]["first_checkpoint_nre_risk"] is False
        assert r["routes_summary"][0]["wait_seconds"] == 2.5

        # 4. Edit mechanics (trap, region, level_options, affix w/ hiddenGroup)
        m = call_map_tool(
            "map_edit_mechanics",
            {
                "name": "ai_smoke_map",
                "ops": [
                    {
                        "op": "add_trap",
                        "trap": {"trap_id": "trap_001_crate", "row": 3, "col": 5, "direction": "RIGHT", "alias": "crate_1"},
                    },
                    {"op": "set_region", "name": "mid_zone", "region": {"rects": [[2, 3, 3, 6]], "tiles": []}},
                    {"op": "set_level_options", "level_options": {"initialCost": 20, "maxLifePoint": 5}},
                    {
                        "op": "upsert_affix",
                        "affix": {
                            "id": "opt_extra_wave",
                            "name": "追加增援",
                            "description": "启用额外隐藏组",
                            "enabled": False,
                            "category": "enemy",
                            "scope": "optional",
                            "score": 2,
                            "mutex_group": None,
                            "essential": False,
                            "source": "custom",
                            "runes": [{"key": "level_hidden_group_enable", "blackboard": {"key": "extra_g"}}],
                        },
                    },
                ],
            },
            projects_dir=pdir,
        )
        assert m["ok"] is True

        # 5. Edit waves (normal enemy + custom enemy auto-manifest + paired hiddenGroup)
        w = call_map_tool(
            "map_edit_waves",
            {
                "name": "ai_smoke_map",
                "ops": [
                    {
                        "op": "set_waves",
                        "waves": [
                            {
                                "pre_delay": 1.0,
                                "fragments": [
                                    {
                                        "pre_delay": 0.0,
                                        "actions": [
                                            {"type": "SPAWN", "key": "enemy_1007_slime", "count": 3, "pre_delay": 1.0, "interval": 2.0, "route_index": 0},
                                            {"type": "SPAWN", "key": "enemy_boss_leizi2", "count": 1, "pre_delay": 8.0, "route_index": 0, "hidden_group": "extra_g"},
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
            projects_dir=pdir,
        )
        assert w["ok"] is True and w["errors"] == [] and w["warnings"] == []

        # Verify auto-registration of custom manifest
        ins = call_map_tool("map_inspect", {"name": "ai_smoke_map", "sections": ["custom_manifests", "enemies"]}, projects_dir=pdir)
        assert any("boss_leizi2.manifest.json" in mf for mf in ins["sections"]["custom_manifests"])
        assert {e["id"] for e in ins["sections"]["enemies"]} >= {"enemy_1007_slime", "enemy_boss_leizi2"}

        # 6. Validate + Dry-Run Playtest + Export Bundle
        v = call_map_tool("map_validate", {"name": "ai_smoke_map"}, projects_dir=pdir)
        assert v["ok"] is True and v["errors"] == [] and v["warnings"] == [] and v["unreachable_routes"] == []

        pt = call_map_tool("map_playtest", {"name": "ai_smoke_map", "mode": "dry_run"}, projects_dir=pdir)
        assert pt["ok"] is True and pt["stage"]["scene_name"] == "empty_scene"

        ex = call_map_tool("map_export_bundle", {"name": "ai_smoke_map"}, projects_dir=pdir, bundles_dir=bdir)
        assert ex["ok"] is True and ex["file_count"] > 0

        # 7. Import official stage
        imp = call_map_tool("map_import_official", {"stage_id": "1-7", "name": "imp_1_7"}, projects_dir=pdir)
        assert imp["ok"] is True and imp["scene_mode"] == "native"
        print("  [PASS] Full create -> edit(terrain/routes/mechanics/waves) -> validate -> dry_run -> export -> import lifecycle")


def main() -> int:
    test_mcp_lists_and_calls_map_tools()
    test_search_and_inspect_real_leizi2()
    test_full_authoring_lifecycle_in_temp_dir()
    print("\nALL AI MAP TOOLS TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
