#!/usr/bin/env python3
"""End-to-End Automated API & Live <1s Hot-Reload Test Suite for Phase B Map Editor Backend.

Starts `server.py` on an ephemeral port (`port=0`, never touches `:8765`), verifies:
  1. `/api/health`, `/api/themes` (121 official packs), `/api/thumbs/act16side.png`,
     `/api/themes/act16side`, `/api/functional`, `/api/presets` (8 moods, 4 shadow profiles, >=78 waters).
  2. `/api/projects`, `POST /api/projects/new`, `POST /api/projects/import_stage("GA-2")`,
     `POST /api/projects/save` + `GET /api/projects/<name>`, `POST /api/projects/compile`.
  3. Live Unity initial render (`full_reload`) -> valid PNG, `errors == []`.
  4. Live `<1s` Hot-Reload (`hot_reload`) switching lighting from daylight to `neon_night` + warm lamp:
     measures exact `build_ms` & `total_ms` and proves significant visual pixel change (`MAE > 15`).
  5. Live 30Hz Playtest (`POST /api/preview/playtest`) -> deploys operator & steps 60 frames cleanly.
  6. Portable `POST /api/projects/export_bundle` -> verifies `validate(check_files=True) == []`.
  7. Clean teardown (`POST /api/preview/stop`) -> `warm_active == False`, `0` editor warm players left.

Never writes to `/tmp`; temporary test artifacts live strictly under `ark-battle/state/tmp_qa/`
and are cleaned up in `finally:`.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
ARK_BATTLE_ROOT = REPO_ROOT / "ark-battle"
TOOLS_DIR = ARK_BATTLE_ROOT / "tools"
SRC_DIR = ARK_BATTLE_ROOT / "src"

sys.path.insert(0, str(SRC_DIR))
sys.path.insert(0, str(TOOLS_DIR))

from arkbattle.prepare import extract_battle_dep_atoms  # noqa: E402
from arkbattle.rune_packages import (  # noqa: E402
    DIFFICULTY_MASK_MAP,
    MAP_AFFECTING_RUNE_KEYS,
    OFFICIAL_RUNE_KEYS,
    normalize_blackboard_list,
    normalize_rune_packages,
    normalize_rune_selector,
    parse_difficulty_mask,
)
from arkbattle.sandbox import (  # noqa: E402
    _build_planner_level_view,
    _route_global_buff_secondary_assets,
)
from arkbattle.session import list_warm_players  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from map_editor.project import (  # noqa: E402
    CompiledProject,
    build_enemy_overwritten_data,
    compile_project,
    extract_enemy_overrides,
    import_stage_project,
    new_project,
    normalize_branches,
    normalize_layer3_action,
    normalize_layer3_checkpoint,
    validate_project,
)
from map_editor.render import (  # noqa: E402
    RenderFrame,
    RenderViewFrame,
    extract_camera_viewpoints,
)
from map_editor.server import create_server  # noqa: E402
from map_editor.session_bridge import compile_project as legacy_compile_project  # noqa: E402

TMP_TEST_DIR = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "test_map_editor").resolve()


def _http_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 180.0) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _http_bytes(url: str, timeout: float = 30.0) -> tuple[int, str, bytes]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, str(resp.headers.get("Content-Type") or ""), resp.read()


def _png_mae(a: bytes, b: bytes) -> float:
    ia = np.asarray(Image.open(io.BytesIO(a)).convert("RGB"), dtype=np.float32)
    ib = np.asarray(Image.open(io.BytesIO(b)).convert("RGB"), dtype=np.float32)
    return round(float(np.abs(ia - ib).mean()), 2)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_solid_png_jpg(rgb: tuple[int, int, int], size: tuple[int, int] = (64, 36)) -> tuple[bytes, bytes]:
    im = Image.new("RGB", size, rgb)
    pb = io.BytesIO()
    im.save(pb, format="PNG")
    jb = io.BytesIO()
    im.save(jb, format="JPEG", quality=85)
    return pb.getvalue(), jb.getvalue()


def test_extract_camera_viewpoints() -> None:
    """Verify ordered, deduplicated multi-camera viewpoint extraction from projects & configs."""
    plain = {"components": {"camera": {"type": "none"}}, "director": []}
    v_plain = extract_camera_viewpoints(plain)
    assert len(v_plain) == 1 and v_plain[0].id == "view_0" and v_plain[0].label == "初始视角"
    assert v_plain[0].offset == (0.0, 0.0, 0.0)

    leizi_path = ARK_BATTLE_ROOT / "state" / "editor_projects" / "leizi2_mirrorlake_arena.json"
    if leizi_path.is_file():
        leizi_proj = json.loads(leizi_path.read_text(encoding="utf-8"))
        v_leizi = extract_camera_viewpoints(leizi_proj)
        assert len(v_leizi) == 2, f"Expected 2 deduplicated viewpoints for leizi2, got {v_leizi}"
        assert v_leizi[0].id == "view_0" and v_leizi[0].offset == (-8.5, -0.88, -1.72)
        assert v_leizi[1].id == "view_1" and v_leizi[1].offset == (8.5, -0.88, -1.72)
        assert "phase2_shift_to_east" in v_leizi[1].label

    multi = {
        "width": 20,
        "height": 9,
        "components": {"camera": {"type": "scripted_move", "origin_offset": [-4.0, 0.0, -1.0]}},
        "director": [
            {
                "id": "near_origin_dup",
                "do": [{"action": "camera.move", "offset": [-4.02, 0.01, -1.0]}],
            },
            {
                "id": "shift_mid",
                "do": [{"action": "camera.move", "offset": [0.0, 0.0, -1.0]}],
            },
            {
                "id": "shift_mid_dup",
                "do": [{"action": "camera.move", "offset": [0.01, -0.01, -1.0]}],
            },
            {
                "id": "shift_east",
                "do": [{"action": "camera.move", "offset": [4.5, -0.5, -1.2]}],
            },
            {
                "id": "grid_pan",
                "do": [{"action": "camera.move", "target_grid": [4, 18]}],
            },
        ],
    }
    v_multi = extract_camera_viewpoints(multi)
    assert [v.id for v in v_multi] == ["view_0", "view_1", "view_2", "view_3"]
    assert v_multi[1].offset == (0.0, 0.0, -1.0)
    assert v_multi[2].offset == (4.5, -0.5, -1.2)
    assert v_multi[3].target_grid == (4, 18)
    print("  [PASS] Multi-viewpoint extraction & 0.05-tolerance deduplication")


def test_multi_view_preview_api_schema() -> None:
    """Verify multi-view preview API schema & per-view PNG/JPG serving without launching Wine."""
    import hashlib

    png0, jpg0 = _make_solid_png_jpg((20, 90, 180))
    png1, jpg1 = _make_solid_png_jpg((200, 80, 40))
    sha0 = hashlib.sha256(png0).hexdigest()
    sha1 = hashlib.sha256(png1).hexdigest()

    fake_frame = RenderFrame(
        jpg_bytes=jpg0,
        sha256=sha0,
        width=64,
        height=36,
        mode="full_reload",
        rendered_frame=42,
        build_ms=120.0,
        total_ms=340.0,
        timings_ms={"views_count": 2},
        telemetry={},
        errors=[],
        warnings=[],
        extra={},
        views=(
            RenderViewFrame(
                id="view_0",
                label="初始视角",
                offset=(-8.5, -0.88, -1.72),
                jpg_bytes=jpg0,
                sha256=sha0,
                width=64,
                height=36,
                rule_id=None,
                _png_bytes=png0,
            ),
            RenderViewFrame(
                id="view_1",
                label="推镜 1 · phase2_shift_to_east",
                offset=(8.5, -0.88, -1.72),
                jpg_bytes=jpg1,
                sha256=sha1,
                width=64,
                height=36,
                rule_id="phase2_shift_to_east",
                _png_bytes=png1,
            ),
        ),
        _png_bytes=png0,
    )

    srv = create_server(host="127.0.0.1", port=0, slot="sw_editor_mv_unit", quiet=True)
    srv.editor_state.engine.render_project = lambda *a, **kw: fake_frame  # type: ignore[method-assign]
    base = f"http://127.0.0.1:{srv.server_port}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        st, sub = _http_json(
            f"{base}/api/preview/jobs",
            method="POST",
            payload={"kind": "render", "project": {"name": "mv_test"}},
        )
        assert st == 202 and sub["ok"] is True
        jid = sub["job"]["job_id"]

        snap = None
        for _ in range(40):
            st, js = _http_json(f"{base}/api/preview/jobs/{jid}")
            assert st == 200 and js["ok"] is True
            snap = js["job"]
            if snap["state"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.05)
        assert snap is not None and snap["state"] == "done", snap
        assert snap["png_url"] and snap["jpg_url"]
        assert "image_url" not in snap and "fast_image_url" not in snap
        assert len(snap["views"]) == 2
        v0, v1 = snap["views"]
        assert v0["id"] == "view_0" and v0["label"] == "初始视角" and v0["offset"] == [-8.5, -0.88, -1.72]
        assert v1["id"] == "view_1" and v1["offset"] == [8.5, -0.88, -1.72]
        assert v0["width"] == 64 and v0["height"] == 36

        st, ct, b_top = _http_bytes(f"{base}{snap['png_url']}")
        assert st == 200 and "image/png" in ct and b_top == png0
        st, ct, b_top_j = _http_bytes(f"{base}{snap['jpg_url']}")
        assert st == 200 and "image/jpeg" in ct and b_top_j == jpg0
        st, ct, b_v0 = _http_bytes(f"{base}{v0['png_url']}")
        assert st == 200 and "image/png" in ct and b_v0 == png0
        st, ct, b_v1 = _http_bytes(f"{base}{v1['png_url']}")
        assert st == 200 and "image/png" in ct and b_v1 == png1
        st, ct, b_v1j = _http_bytes(f"{base}{v1['jpg_url']}")
        assert st == 200 and "image/jpeg" in ct and b_v1j == jpg1

        st, latest_v = _http_json(f"{base}/api/preview/latest/views")
        assert st == 200 and latest_v["ok"] is True and len(latest_v["views"]) == 2
        st, ct, b_lv1 = _http_bytes(f"{base}/api/preview/latest/views/view_1.png")
        assert st == 200 and "image/png" in ct and b_lv1 == png1

        st, sync_res = _http_json(
            f"{base}/api/preview/render",
            method="POST",
            payload={"project": {"name": "mv_sync"}},
        )
        assert st == 200 and sync_res["ok"] is True and len(sync_res["views"]) == 2
        assert sync_res["png_url"] and sync_res["jpg_url"]
        print("  [PASS] Multi-view preview API schema & per-view PNG/JPG endpoints")
    finally:
        srv.editor_state.preview_jobs.shutdown()
        srv.shutdown()
        srv.server_close()


def test_compiled_project_3tier_hashes() -> None:
    """Verify CompiledProject dataclass, 3-tier hash invariants, and legacy facade compatibility."""
    base_proj = new_project(width=12, height=8, theme_id="act16side", name="hash_test")
    c0 = compile_project(base_proj)
    assert isinstance(c0, CompiledProject)
    assert c0.topology_hash and c0.visual_hash and c0.warnings == []

    # Legacy 5-tuple facade compatibility for external example scripts
    b_leg, l_leg, cfg_leg, lvl_leg, w_leg = legacy_compile_project(base_proj)
    assert cfg_leg == c0.map_config and lvl_leg == c0.level_doc and w_leg == c0.warnings
    assert b_leg is not None and l_leg is not None

    # Tier 1: Pure-logic edit (level_options / enemies / waves) keeps BOTH topology_hash & visual_hash unchanged!
    logic_proj = json.loads(json.dumps(base_proj))
    logic_proj["level_options"]["initialCost"] = 45
    logic_proj["enemies"] = [{"id": "enemy_1007_slime", "level": 0, "overrides": {"maxHp": 9999}}]
    c_logic = compile_project(logic_proj)
    assert c_logic.topology_hash == c0.topology_hash, "Pure-logic edit must NOT change topology_hash!"
    assert c_logic.visual_hash == c0.visual_hash, "Pure-logic edit must NOT change visual_hash!"

    # Tier 2: Visual-only edit (lighting mood / point lamp) changes visual_hash ONLY!
    vis_proj = json.loads(json.dumps(base_proj))
    vis_proj["lighting"]["mood"] = "neon_night"
    c_vis = compile_project(vis_proj)
    assert c_vis.topology_hash == c0.topology_hash, "Visual-only edit must NOT change topology_hash!"
    assert c_vis.visual_hash != c0.visual_hash, "Visual-only edit MUST change visual_hash!"

    # Tier 3: Topology edit (tile change) changes topology_hash!
    topo_proj = json.loads(json.dumps(base_proj))
    topo_proj["tiles"][0]["tile_key"] = "tile_hole"
    c_topo = compile_project(topo_proj)
    assert c_topo.topology_hash != c0.topology_hash, "Topology edit MUST change topology_hash!"
    print("  [PASS] CompiledProject SSOT & 3-tier hash invariants (logic / visual / topology)")


def test_affix_layer_compiler_and_hashes() -> None:
    """Verify Affix Layer compilation, validation, 5-key PackedRuneData, and 3-tier hash invariance."""
    base_proj = new_project(width=12, height=8, theme_id="act16side", name="affix_test")
    base_proj["enemies"] = [{"id": "enemy_1007_slime", "level": 0}]
    c0 = compile_project(base_proj)
    assert c0.errors == [] and c0.active_affix_count == 0 and c0.total_score == 0.0
    assert "runes_draft" not in base_proj and "affixes" in base_proj

    # 1. Pure combat-stat affix edit MUST NOT change topology_hash or visual_hash!
    stat_proj = json.loads(json.dumps(base_proj))
    stat_proj["affixes"] = [
        {
            "id": "af_always_hp",
            "name": "敌方生命强化",
            "description": "敌人生命×1.5",
            "enabled": True,
            "category": "enemy",
            "scope": "always",
            "score": 0,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "source_ref": None,
            "runes": [{"key": "enemy_attribute_mul", "blackboard": {"max_hp": 1.5, "atk": 1.2}}],
        },
        {
            "id": "af_challenge_lp",
            "name": "突袭目标生命=1",
            "description": "突袭目标生命=1",
            "enabled": True,
            "category": "global",
            "scope": "challenge",
            "score": 1,
            "mutex_group": None,
            "essential": False,
            "source": "custom",
            "source_ref": None,
            "runes": [{"key": "global_lifepoint", "blackboard": {"value": 1}}],
        },
        {
            "id": "af_opt_a",
            "name": "可选合约A",
            "description": "费用×2",
            "enabled": True,
            "category": "ally",
            "scope": "optional",
            "score": 2,
            "mutex_group": "cost_grp",
            "essential": True,
            "source": "official_crisis",
            "source_ref": "test:a",
            "runes": [
                {
                    "key": "char_cost_mul",
                    "selector": {"professionMask": 514, "buildableMask": 3, "charIdFilter": []},
                    "blackboard": {"scale": 2.0},
                }
            ],
        },
        {
            "id": "af_opt_b",
            "name": "可选合约B",
            "description": "费用×3",
            "enabled": False,
            "category": "ally",
            "scope": "optional",
            "score": 3,
            "mutex_group": "cost_grp",
            "essential": True,
            "source": "official_crisis",
            "source_ref": "test:b",
            "runes": [
                {
                    "key": "char_cost_mul",
                    "selector": {"professionMask": 514, "buildableMask": 3},
                    "blackboard": {"scale": 3.0},
                }
            ],
        },
    ]

    # NORMAL default (selected_affix_ids=None): always + enabled optional (af_opt_a), NOT challenge
    cn = compile_project(stat_proj, difficulty="NORMAL")
    assert cn.errors == [] and cn.active_affix_count == 2 and cn.total_score == 2.0
    assert cn.topology_hash == c0.topology_hash, "Pure stat affixes MUST NOT change topology_hash!"
    assert cn.visual_hash == c0.visual_hash, "Pure stat affixes MUST NOT change visual_hash!"

    # Verify strict 5-key PackedRuneData + strict 3-key Blackboard + 2/3-key RuneData
    assert len(cn.rune_packages) == 2
    for pkg in cn.rune_packages:
        assert set(pkg.keys()) == {"id", "points", "mutexGroupKey", "description", "runes"}
        for r in pkg["runes"]:
            assert set(r.keys()) in ({"key", "blackboard"}, {"key", "selector", "blackboard"})
            for pair in r["blackboard"]:
                assert set(pair.keys()) == {"key", "value", "valueStr"}
    opt_a_rune = cn.rune_packages[1]["runes"][0]
    assert "charIdFilter" not in opt_a_rune["selector"], "Empty filter list must be omitted from selector"

    # FOUR_STAR with explicit selected_affix_ids=["af_opt_b"]: always + challenge + af_opt_b
    cc = compile_project(stat_proj, difficulty="FOUR_STAR", selected_affix_ids=["af_opt_b"])
    assert cc.errors == [] and cc.active_affix_count == 3 and cc.total_score == 4.0
    assert [p["id"] for p in cc.rune_packages] == ["af_always_hp", "af_challenge_lp", "af_opt_b"]
    assert cc.topology_hash == c0.topology_hash

    # Essential mutex group unselected -> error!
    v_miss = validate_project(stat_proj, difficulty="NORMAL", selected_affix_ids=[])
    assert v_miss["ok"] is False and any("必选互斥词条组" in e for e in v_miss["errors"])

    # Mutex group conflict (both af_opt_a and af_opt_b selected) -> error!
    v_conflict = validate_project(stat_proj, difficulty="NORMAL", selected_affix_ids=["af_opt_a", "af_opt_b"])
    assert v_conflict["ok"] is False and any("互斥词条组" in e for e in v_conflict["errors"])

    # Unknown rune key -> error!
    bad_key_proj = json.loads(json.dumps(base_proj))
    bad_key_proj["affixes"] = [
        {
            "id": "af_bad",
            "name": "坏词条",
            "enabled": True,
            "scope": "always",
            "runes": [{"key": "char_attribute_mulkkk", "blackboard": {"atk": 2.0}}],
        }
    ]
    v_bad = validate_project(bad_key_proj)
    assert v_bad["ok"] is False and any("char_attribute_mulkkk" in e for e in v_bad["errors"])

    # Map-affecting affix (global_forbid_location) MUST change topology_hash (and NOT visual_hash) + out-of-bounds warning!
    map_proj = json.loads(json.dumps(base_proj))
    map_proj["affixes"] = [
        {
            "id": "af_forbid",
            "name": "禁用部署位",
            "enabled": True,
            "category": "map",
            "scope": "always",
            "runes": [{"key": "global_forbid_location", "blackboard": {"location": "(2,4)|(99,99)"}}],
        },
        {
            "id": "af_rep",
            "name": "敌人替换警告",
            "enabled": True,
            "category": "enemy",
            "scope": "always",
            "runes": [{"key": "level_enemy_replace", "blackboard": {"key": "enemy_missing_999", "value": "enemy_1007_slime"}}],
        },
    ]
    c_map = compile_project(map_proj)
    assert c_map.errors == []
    assert c_map.topology_hash != c0.topology_hash, "global_forbid_location MUST change topology_hash!"
    assert c_map.visual_hash == c0.visual_hash, "global_forbid_location must NOT change visual_hash!"
    assert any("超出地图范围" in w for w in c_map.warnings), c_map.warnings
    assert any("enemy_missing_999" in w for w in c_map.warnings), c_map.warnings
    print("  [PASS] Affix Layer compiler, validator, 5-key PackedRuneData & 3-tier hash invariance")


def test_sdk_rune_packages_sandbox_and_prepare() -> None:
    """Verify rune_packages SSOT, sandbox custom-level Planner view & globalBuff routing, and prepare dep_atoms."""
    assert len(OFFICIAL_RUNE_KEYS) == 83
    assert "global_forbid_location" in MAP_AFFECTING_RUNE_KEYS and "env_system_new" in MAP_AFFECTING_RUNE_KEYS
    assert DIFFICULTY_MASK_MAP == {"NONE": 0, "NORMAL": 1, "FOUR_STAR": 2, "EASY": 4, "SIX_STAR": 8, "ALL": 15}
    assert parse_difficulty_mask("ALL") == 15
    assert parse_difficulty_mask("FOUR_STAR") == 2
    assert parse_difficulty_mask("NORMAL|FOUR_STAR") == 3
    assert parse_difficulty_mask(8) == 8

    # Blackboard normalization (dict + list -> strict 3-key)
    bb_from_dict = normalize_blackboard_list({"max_hp": 1.5, "enemy": "enemy_1007_slime"})
    assert bb_from_dict == [
        {"key": "max_hp", "value": 1.5, "valueStr": None},
        {"key": "enemy", "value": 0.0, "valueStr": "enemy_1007_slime"},
    ]
    bb_from_list = normalize_blackboard_list([{"key": "scale", "value": 2}])
    assert bb_from_list == [{"key": "scale", "value": 2.0, "valueStr": None}]

    # Selector validation (omits empty/None; rejects unknown fields)
    assert normalize_rune_selector({"professionMask": 514, "charIdFilter": [], "mapTagFilter": None}) == {"professionMask": 514}
    try:
        normalize_rune_selector({"unknownField": 1})
        raise AssertionError("Expected ValueError for unknown selector field")
    except ValueError:
        pass

    # sandbox._build_planner_level_view: non-mutating merged view for level_enemy_replace + string difficultyMask + config_blackboard
    raw_level = {
        "enemyDbRefs": [{"id": "enemy_1007_slime", "level": 0}, {"id": "enemy_1007_slime_2", "level": 0}],
        "options": {"configBlackBoard": [{"key": "enable_camera", "value": 1.0, "valueStr": None}]},
        "runes": [
            {
                "difficultyMask": "FOUR_STAR",
                "key": "level_enemy_replace",
                "blackboard": [
                    {"key": "key", "value": 0.0, "valueStr": "enemy_1007_slime"},
                    {"key": "value", "value": 0.0, "valueStr": "enemy_1007_slime_2"},
                ],
            },
            {
                "difficultyMask": "ALL",
                "key": "level_config_balckboard_add",
                "blackboard": [{"key": "custom_flag", "value": 1.0, "valueStr": None}],
            },
        ],
    }
    snap_before = json.dumps(raw_level, sort_keys=True)
    view = _build_planner_level_view(raw_level)
    assert json.dumps(raw_level, sort_keys=True) == snap_before, "_build_planner_level_view must NOT mutate caller level_json!"
    assert [r["id"] for r in view["enemy_db_references"]] == ["enemy_1007_slime", "enemy_1007_slime_2"]
    assert view["config_blackboard"] == raw_level["options"]["configBlackBoard"]
    assert [r["difficultyMask"] for r in view["runes"]] == [2, 15]

    # sandbox._route_global_buff_secondary_assets: overrideCameraEffect -> effect, create_buff_by_id -> buff
    routed: list[tuple[str, str]] = []

    class _FakePlanner:
        def route(self, cat: str, key: str, _reason: str) -> None:
            routed.append((cat, key))

        def buff(self, key: str, _reason: str) -> None:
            routed.append(("buff", key))

    _route_global_buff_secondary_assets(
        _FakePlanner(),
        "create_buff_by_id",
        "cam_fx_01",
        [{"key": "buff_key", "value": 0.0, "valueStr": "stun_buff_01"}, {"key": "effect", "value": 0.0, "valueStr": "hit_fx_02"}],
        "test",
    )
    assert ("effect", "cam_fx_01") in routed and ("effect", "hit_fx_02") in routed and ("buff", "stun_buff_01") in routed

    # prepare.extract_battle_dep_atoms: custom_difficulty distinguishes Normal vs Challenge on warm sessions!
    from types import SimpleNamespace

    fake_ver = SimpleNamespace(material_version="v1", manifest_sha256="abc")
    base_kw: dict[str, Any] = dict(
        version=fake_ver,
        sandbox_cfg={"mode": "DEFAULT", "game_tag": "", "rune_packages": [], "roguelike": {}},
        resolved_ops=[],
        custom_level_data={"levelId": "Custom/test", "mapData": {"tiles": []}, "runes": raw_level["runes"]},
        external_scene_bundle=None,
        external_dep_bundles=None,
        custom_manifest_local_path=None,
        all_extra_enemies=[],
        all_extra_skills=[],
        all_extra_buffs=[],
        all_extra_tokens=[],
        all_extra_projectiles=[],
        all_extra_effects=[],
        all_extra_skins=[],
        all_extra_skill_icons=[],
        all_extra_visual_operators=[],
    )
    atoms_norm = extract_battle_dep_atoms(stage_obj={"difficulty": "NORMAL", "stage_type": "MAIN"}, **base_kw)
    atoms_chal = extract_battle_dep_atoms(stage_obj={"difficulty": "FOUR_STAR", "stage_type": "MAIN"}, **base_kw)
    assert ("custom_difficulty", 1) in atoms_norm
    assert ("custom_difficulty", 2) in atoms_chal
    assert atoms_norm != atoms_chal
    print("  [PASS] SDK rune_packages, sandbox Planner level view + globalBuff routing, prepare dep_atoms difficulty")


def test_stage_importer_affixes() -> None:
    """Verify official stage importer auto-wires built-in LevelData.runes without dumping optional catalogs."""
    p17 = import_stage_project("main_01-07", unpack_scene=False)
    assert p17["options"].get("disable_imported_runes") is True
    assert len(p17["affixes"]) == 1
    chal_af = p17["affixes"][0]
    assert chal_af["scope"] == "challenge" and chal_af["source"] == "imported"
    assert "自然回复速度减半" in chal_af["description"], chal_af["description"]
    assert len(chal_af["runes"]) == 3
    cn = compile_project(p17, difficulty="NORMAL")
    cc = compile_project(p17, difficulty="FOUR_STAR")
    assert cn.level_doc.get("runes") in (None, []) and cn.active_affix_count == 0
    assert cc.level_doc.get("runes") in (None, []) and cc.active_affix_count == 1 and len(cc.rune_packages) == 1

    # Main 15-17 stage must NOT dump its 4 optionalRunes into project.affixes
    p15 = import_stage_project("main_15-02", unpack_scene=False)
    assert p15["options"].get("disable_imported_runes") is True
    assert all(a["scope"] != "optional" for a in p15["affixes"])
    assert any("移动速度提升" in a["description"] for a in p15["affixes"])

    # RecalRune Crisis stage promotes all 17 stage-bound contracts cleanly into project.affixes
    for rc_ref in ("level_recalrune_01-01", "Obt/Recalrune/level_recalrune_01-01"):
        p_rc = import_stage_project(rc_ref, unpack_scene=False)
        assert p_rc["source_stage_id"] == "level_recalrune_01-01"
        assert p_rc["name"] == "#爱国者之死"
        assert len(p_rc["affixes"]) == 17, f"Expected 17 Crisis contracts, got {len(p_rc['affixes'])}"
        always_af = [a for a in p_rc["affixes"] if a["scope"] == "always"]
        opt_af = [a for a in p_rc["affixes"] if a["scope"] == "optional"]
        assert len(always_af) == 1 and always_af[0]["id"] == "base" and always_af[0]["enabled"] is True
        assert always_af[0]["essential"] is True and always_af[0]["mutex_group"] is None
        assert len(opt_af) == 16 and all(a["enabled"] is False for a in opt_af)
        assert all(
            a["source"] == "official_crisis" and a["source_ref"] == "level_recalrune_01-01"
            for a in p_rc["affixes"]
        )
        # Default preview compile (selected_affix_ids=None) succeeds with fixed base only
        # and keeps native official scene with zero bogus warnings.
        assert p_rc["scene_name"] == "obt/main/level_main_07-16"
        c_rc_base = compile_project(p_rc, check_files=False)
        assert c_rc_base.errors == [] and c_rc_base.active_affix_count == 1 and c_rc_base.total_score == 0.0
        assert c_rc_base.warnings == [], f"Official RecalRune stage must compile with 0 bogus warnings: {c_rc_base.warnings}"
        assert c_rc_base.scene_name == "obt/main/level_main_07-16"
        assert c_rc_base.use_native_scene is True
        assert c_rc_base.map_config.get("enabled") is False
        # Explicit selection compiles with 0 errors, 0 warnings, native scene intact, and exact score
        c_rc_sel = compile_project(
            p_rc,
            check_files=False,
            selected_affix_ids=["enemy_leveltype_attribute_a", "enemy_patrt_5"],
        )
        assert c_rc_sel.errors == [], c_rc_sel.errors
        assert c_rc_sel.warnings == [], c_rc_sel.warnings
        assert c_rc_sel.use_native_scene is True and c_rc_sel.scene_name == "obt/main/level_main_07-16"
        assert c_rc_sel.total_score == 5.0 and c_rc_sel.active_affix_count == 3
        assert len(c_rc_sel.rune_packages) == 3
        # Layer 3 gameplay edit (level_options / enemies) keeps native scene intact
        p_rc_l3 = json.loads(json.dumps(p_rc))
        p_rc_l3["level_options"]["initialCost"] = 50
        c_rc_l3 = compile_project(p_rc_l3, check_files=False)
        assert c_rc_l3.use_native_scene is True and c_rc_l3.scene_name == "obt/main/level_main_07-16"
        # Layer 1/2 visual edit switches explicit scene_mode to 'custom' while KEEPING native scene_name
        p_rc_l1 = json.loads(json.dumps(p_rc))
        p_rc_l1["scene_mode"] = "custom"
        p_rc_l1["lighting"]["exposure"] = 1.25
        c_rc_l1 = compile_project(p_rc_l1, check_files=False)
        assert c_rc_l1.use_native_scene is False
        assert c_rc_l1.map_config.get("enabled") is True
        assert c_rc_l1.scene_name == "obt/main/level_main_07-16"
        assert c_rc_l1.topology_hash != c_rc_base.topology_hash
        # Missing essential fork & mutex conflict rejected cleanly
        v_rc_miss = validate_project(p_rc, selected_affix_ids=["enemy_patrt_5"])
        assert v_rc_miss["ok"] is False and any("enemy_leveltype" in e for e in v_rc_miss["errors"])
        v_rc_dup = validate_project(
            p_rc,
            selected_affix_ids=["enemy_leveltype_attribute_a", "enemy_leveltype_attribute_b"],
        )
        assert v_rc_dup["ok"] is False and any("enemy_leveltype" in e for e in v_rc_dup["errors"])

    # Historical CC v1 permanent (黄铁峡谷), CC v1 rotation (遗弃地块), and CC v2 main (墨染书阁)
    # resolve real native scenes, hydrate contracts cleanly, preserve built-in host runes, and compile w/ 0 errors/warnings
    p_cc1 = import_stage_project("level_rune_03-01", unpack_scene=False)
    assert p_cc1["source_stage_id"] == "level_rune_03-01"
    assert p_cc1["scene_name"] == "obt/rune/level_rune_03-01"
    assert len(p_cc1["affixes"]) == 28
    c_cc1 = compile_project(p_cc1, selected_affix_ids=["enemy_crowns_3", "global_lifepoint_1"], check_files=False)
    assert c_cc1.errors == [] and c_cc1.warnings == [], (c_cc1.errors, c_cc1.warnings)
    assert c_cc1.use_native_scene is True and c_cc1.total_score == 4.0 and c_cc1.active_affix_count == 2

    p_cc6_rot = import_stage_project("level_rune_08-02", unpack_scene=False)
    assert p_cc6_rot["scene_name"] == "obt/rune/level_rune_08-02"
    assert len(p_cc6_rot["affixes"]) == 33
    c_cc6_rot = compile_project(p_cc6_rot, selected_affix_ids=["global_forbidloc_bmod_2", "enemy_emppnt_3"], check_files=False)
    assert c_cc6_rot.errors == [] and c_cc6_rot.warnings == [], (c_cc6_rot.errors, c_cc6_rot.warnings)
    assert c_cc6_rot.use_native_scene is True and c_cc6_rot.total_score == 5.0

    p_v2_5 = import_stage_project("level_crisis_v2_05-01", unpack_scene=False)
    assert p_v2_5["scene_name"] == "obt/crisis/v2/level_crisis_v2_05-01"
    assert len(p_v2_5["affixes"]) == 64
    c_v2_5 = compile_project(
        p_v2_5,
        selected_affix_ids=["enemy_atk_1", "enemy_atk_2", "ly_bookimmune_1"],
        check_files=False,
    )
    assert c_v2_5.errors == [] and c_v2_5.warnings == [], (c_v2_5.errors, c_v2_5.warnings)
    assert c_v2_5.use_native_scene is True and c_v2_5.active_affix_count == 3
    assert any(r.get("key") == "env_system_new" for r in (c_v2_5.level_doc.get("runes") or []))

    # Side-story stage (HS-8) resolves to its real native scene & preserves native visuals
    p_hs8 = import_stage_project("HS-8", unpack_scene=False)
    assert p_hs8["scene_name"] == "activities/act31side/level_act31side_08"
    c_hs8 = compile_project(p_hs8, check_files=False)
    assert c_hs8.errors == [] and c_hs8.warnings == [], c_hs8.warnings
    assert c_hs8.scene_name == "activities/act31side/level_act31side_08"
    assert c_hs8.use_native_scene is True and c_hs8.map_config.get("enabled") is False

    # Explicit theme replacement disables native scene and clears native scene binding
    p_rc_themed = import_stage_project("level_recalrune_01-01", theme_id="act16side", unpack_scene=False)
    c_rc_themed = compile_project(p_rc_themed, check_files=False)
    assert c_rc_themed.use_native_scene is False and c_rc_themed.scene_name == ""
    assert c_rc_themed.map_config.get("enabled") is True

    # Camera framing SSOT (view_mode / view_pos / fov): default 'auto' preserves native scene;
    # explicit non-auto override forwards cleanly into map_config['components']['camera']
    p_rc_cam_auto = json.loads(json.dumps(p_rc))
    p_rc_cam_auto["components"]["camera"] = {"type": "none", "view_mode": "auto", "fov": 40.0}
    c_rc_cam_auto = compile_project(p_rc_cam_auto, check_files=False)
    assert c_rc_cam_auto.use_native_scene is True and c_rc_cam_auto.errors == [] and c_rc_cam_auto.warnings == []

    p_rc_cam_custom = json.loads(json.dumps(p_rc))
    p_rc_cam_custom["scene_mode"] = "custom"
    p_rc_cam_custom["components"]["camera"] = {
        "type": "none",
        "view_mode": "custom",
        "view_pos": [0.0, -7.2, -11.5],
        "fov": 45.0,
    }
    c_rc_cam_custom = compile_project(p_rc_cam_custom, check_files=False)
    assert c_rc_cam_custom.use_native_scene is False
    assert c_rc_cam_custom.scene_name == "obt/main/level_main_07-16"
    assert c_rc_cam_custom.warnings == [], c_rc_cam_custom.warnings
    assert c_rc_cam_custom.map_config["components"]["camera"] == {
        "type": "none",
        "view_mode": "custom",
        "view_pos": [0.0, -7.2, -11.5],
        "fov": 45.0,
    }

    p_custom_cam = new_project(
        width=14,
        height=9,
        theme_id="act16side",
        name="cam_framing_test",
        components={"camera": {"type": "scripted_move", "view_mode": "up", "fov": 90.0}},
    )
    p_custom_cam["imported_level_extras"] = {"level_id": "Custom/leizi2_mirrorlake_arena"}
    c_custom_cam = compile_project(p_custom_cam, check_files=False)
    assert c_custom_cam.errors == [] and c_custom_cam.warnings == [], c_custom_cam.warnings
    assert c_custom_cam.scene_name == "" and c_custom_cam.use_native_scene is False
    assert c_custom_cam.map_config.get("enabled") is True
    assert "scene_name" not in c_custom_cam.map_config
    assert c_custom_cam.map_config["components"]["camera"]["view_mode"] == "up"
    assert c_custom_cam.map_config["components"]["camera"]["fov"] == 65.0

    # Regression check on saved custom arena project leizi2_mirrorlake_arena.json (#29/#30 + Zero-Shell)
    from map_editor.play_launcher import PlaySessionLauncher
    from map_editor.render import RenderEngine

    assert not hasattr(RenderEngine(), "host_stage"), "Legacy RenderEngine.host_stage must be deleted"
    leizi2_path = REPO_ROOT / "ark-battle" / "state" / "editor_projects" / "leizi2_mirrorlake_arena.json"
    if leizi2_path.is_file():
        p_leizi2 = json.loads(leizi2_path.read_text(encoding="utf-8"))
        c_leizi2 = compile_project(p_leizi2, check_files=False)
        assert c_leizi2.scene_name == "" and c_leizi2.use_native_scene is False
        assert c_leizi2.map_config.get("enabled") is True
        dry_leizi2 = PlaySessionLauncher().launch(
            mode="validate_dry_run",
            target="project",
            project=p_leizi2,
            squad=[{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
        )
        assert dry_leizi2["ok"] is True
        assert dry_leizi2["stage"]["scene_name"] == "empty_scene"
        assert dry_leizi2["stage"]["use_native_scene"] is False

    # Theme-overridden imported stage also routes to Zero-Shell empty_scene
    dry_themed = PlaySessionLauncher().launch(
        mode="validate_dry_run",
        target="project",
        project=p_rc_themed,
        squad=[{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
    )
    assert dry_themed["ok"] is True
    assert dry_themed["stage"]["scene_name"] == "empty_scene"
    assert dry_themed["stage"]["use_native_scene"] is False

    # Regression: explicit scene_mode="native" survives browser JS JSON.parse/JSON.stringify
    # float->int round-trips cleanly with zero hidden hash drift!
    def _simulate_js_roundtrip(obj: Any) -> Any:
        if isinstance(obj, bool):
            return obj
        if isinstance(obj, float) and obj.is_integer():
            return int(obj)
        if isinstance(obj, dict):
            return {k: _simulate_js_roundtrip(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_simulate_js_roundtrip(v) for v in obj]
        return obj

    for stage_ref, exp_scene in (
        ("level_rune_02-02", "obt/rune/level_rune_02-02"),
        ("level_recalrune_01-01", "obt/main/level_main_07-16"),
        ("HS-8", "activities/act31side/level_act31side_08"),
        ("level_crisis_v2_03-01", "obt/crisis/v2/level_crisis_v2_03-01"),
        ("level_crisis_v2_05-01", "obt/crisis/v2/level_crisis_v2_05-01"),
    ):
        p_orig = import_stage_project(stage_ref, unpack_scene=False)
        assert p_orig["scene_mode"] == "native"
        assert "native_visual_hash" not in (p_orig.get("options") or {})
        p_js = _simulate_js_roundtrip(p_orig)
        c_js = compile_project(p_js, check_files=False)
        assert c_js.scene_name == exp_scene, (stage_ref, c_js.scene_name)
        assert c_js.use_native_scene is True, f"Explicit scene_mode=native failed on {stage_ref}!"
        assert c_js.map_config.get("enabled") is False

    # Regression: imported official dormant dynamic tiles (e.g. 浸血焦土's 28 clean tile_toxicroad)
    # MUST keep empty blackboard=[] instead of silently injecting TILE_BLACKBOARD_DEFAULTS (dynamic=1.0)!
    p_scorched = import_stage_project("level_crisis_v2_03-01", unpack_scene=False)
    c_scorched = compile_project(p_scorched, check_files=False)
    sc_md = c_scorched.level_doc["mapData"]
    sc_dyn_tiles = [
        (r, c, sc_md["tiles"][idx]["tileKey"])
        for r, row in enumerate(sc_md["map"])
        for c, idx in enumerate(row)
        if any(b.get("key") == "dynamic" and float(b.get("value") or 0) >= 1.0 for b in (sc_md["tiles"][idx].get("blackboard") or []))
    ]
    assert len(sc_dyn_tiles) == 3, f"Expected exactly 3 initial polluted tiles on 浸血焦土, got {len(sc_dyn_tiles)}: {sc_dyn_tiles[:8]}"

    # Zero-Shell Theme Pack metadata backfill propagation (highland_height, emission, effects, bg)
    for tid, exp_hh, exp_em, exp_cam_fx, exp_map_fx in (
        ("rogue5_4-3", 0.40, "#0A5000", "", ["mapeff_rogue5_4_3"]),
        ("act31side", 0.37, "#0A5000", "", []),
        ("main_07", 0.20, "#0A5000", "screen_core_01", []),
        ("act16side", 0.25, "#0A5000", "", ["map_lateran_01"]),
        ("act56side", 0.50, "#54541F", "", []),
    ):
        tp_proj = new_project(width=10, height=6, theme_id=tid, name=f"tp_{tid}")
        tp_comp = compile_project(tp_proj, check_files=False)
        assert tp_comp.errors == [], (tid, tp_comp.errors)
        assert abs(float(tp_comp.map_config["highland_height"]) - exp_hh) < 1e-4, (tid, tp_comp.map_config.get("highland_height"))
        assert tp_comp.map_config["emission_color"] == exp_em, (tid, tp_comp.map_config.get("emission_color"))
        assert tp_comp.map_config.get("camera_effect", "") == exp_cam_fx, (tid, tp_comp.map_config.get("camera_effect"))
        assert list(tp_comp.map_config.get("map_effects") or []) == exp_map_fx, (tid, tp_comp.map_config.get("map_effects"))
        assert len(tp_comp.map_config.get("camera_background_color") or []) == 3

    print("  [PASS] Official stage importer built-in affixes + Crisis 17-contract hydration + native scene routing + Zero-Shell empty_scene + JS float-hash round-trip + theme backfill")


def test_p0_engine_parity_enums_actions_routes_and_director() -> None:
    """Verify P0 2.8.01 engine-parity fixes: enums, action normalization, route guards, hiddenGroups, and enemy_level_mask."""
    # 1. Fixed ActionType, RandomType, RefreshType, CheckpointType enums
    act_show = normalize_layer3_action({"actionType": "SHOW_ALL_HIDDEN_CARDS", "count": 0})
    assert act_show["actionType"] == 12 and act_show["count"] == 0
    act_empty = normalize_layer3_action(
        {
            "actionType": "EMPTY",
            "count": 0,
            "randomType": "NEVER",
            "refreshType": "PER_SETTLE_DAY",
            "notCountInTotal": True,
            "hiddenGroup": "",
        }
    )
    assert act_empty["actionType"] == 13
    assert act_empty["count"] == 0
    assert act_empty["randomType"] == 2
    assert act_empty["refreshType"] == 3
    assert act_empty["notCountInTotal"] is True
    assert act_empty["hiddenGroup"] is None, "Empty string hiddenGroup MUST become None (2.8.01 null-ref guard)!"

    act_season = normalize_layer3_action(
        {
            "actionType": "SPAWN",
            "key": "enemy_1007_slime",
            "count": 0,
            "randomType": "PER_SEASON",
            "refreshType": "NEVER",
            "hiddenGroup": "   ",
        }
    )
    assert act_season["count"] == 1, "SPAWN(0) must clamp count >= 1"
    assert act_season["randomType"] == 4 and act_season["refreshType"] == 2
    assert act_season["hiddenGroup"] is None

    act_hg = normalize_layer3_action({"actionType": "SPAWN", "key": "enemy_1007_slime", "hiddenGroup": "  raid_a  "})
    assert act_hg["hiddenGroup"] == "raid_a"

    cp_map_off = normalize_layer3_checkpoint({"type": "MAP_OFFSET_MOVE", "position": {"row": 2, "col": 3}}, 12, 8)
    assert cp_map_off["type"] == 10

    # 2. Branch SPAWN(0) / PREVIEW_CURSOR(1) force useExtraRoute=True and validate strictly against extra_routes
    brs = normalize_branches(
        {
            "b_boss": {
                "phases": [
                    {
                        "preDelay": 0.0,
                        "actions": [
                            {"actionType": "SPAWN", "key": "enemy_1007_slime", "routeIndex": 0, "useExtraRoute": False},
                            {"actionType": "PREVIEW_CURSOR", "routeIndex": 0, "useExtraRoute": False, "count": 0},
                            {"actionType": "PLAY_BGM", "key": "boss_bgm", "count": 0},
                        ],
                    }
                ]
            }
        }
    )
    b_acts = brs["b_boss"]["phases"][0]["actions"]
    assert b_acts[0].get("useExtraRoute") is True
    assert b_acts[1].get("useExtraRoute") is True and b_acts[1]["count"] == 0
    assert "useExtraRoute" not in b_acts[2] and b_acts[2]["count"] == 0

    proj = new_project(width=12, height=8, theme_id="act16side", name="p0_parity")
    proj["routes"] = [
        {
            "motionMode": 0,
            "startPosition": {"row": 4, "col": 10},
            "endPosition": {"row": 4, "col": 1},
            "checkpoints": [{"type": 0, "time": 0.0, "position": {"row": 4, "col": 5}}],
            "allowDiagonalMove": True,
        }
    ]
    proj["extra_routes"] = []
    proj["branches"] = {
        "b_bad": {
            "phases": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {"actionType": 0, "key": "enemy_1007_slime", "routeIndex": 0, "useExtraRoute": False},
                        {"actionType": 1, "routeIndex": 0, "useExtraRoute": False},
                    ],
                }
            ]
        }
    }
    proj["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": 0.0,
            "fragments": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 0,
                            "key": "enemy_1007_slime",
                            "count": 2,
                            "routeIndex": 0,
                            "notCountInTotal": True,
                            "hiddenGroup": "",
                        }
                    ],
                }
            ],
        }
    ]
    c_br = compile_project(proj, check_files=False)
    assert c_br.errors == []
    # Branch must fail validation against empty extra_routes even though routes[0] exists!
    assert any("branches[b_bad].phases[0].actions[0]" in w and "extra_routes=0" in w for w in c_br.warnings), c_br.warnings
    assert any("branches[b_bad].phases[0].actions[1]" in w and "extra_routes=0" in w for w in c_br.warnings), c_br.warnings
    w_act = c_br.level_doc["waves"][0]["fragments"][0]["actions"][0]
    assert w_act["notCountInTotal"] is True and w_act["hiddenGroup"] is None

    # 3. Route checkpoint NRE guard, unpaired DISAPPEAR(5), and single-node non-looping PATROL_MOVE(8)
    bad_rt_proj = new_project(width=12, height=8, theme_id="act16side", name="p0_routes")
    bad_rt_proj["routes"] = [
        {
            "motionMode": 0,
            "startPosition": {"row": 4, "col": 10},
            "endPosition": {"row": 4, "col": 1},
            "checkpoints": [
                {"type": 1, "time": 2.0, "position": {"row": 4, "col": 10}},
                {"type": 5, "time": 0.0, "position": {"row": 4, "col": 6}},
            ],
        },
        {
            "motionMode": 0,
            "startPosition": {"row": 4, "col": 10},
            "endPosition": {"row": 4, "col": 1},
            "checkpoints": [
                {"type": 0, "time": 0.0, "position": {"row": 4, "col": 7}},
                {"type": 8, "time": 0.0, "position": {"row": 4, "col": 5}},
                {"type": 0, "time": 0.0, "position": {"row": 4, "col": 3}},
            ],
        },
        {
            "motionMode": 0,
            "startPosition": {"row": 4, "col": 10},
            "endPosition": {"row": 4, "col": 1},
            "checkpoints": [
                {"type": 10, "time": 0.0, "position": {"row": 4, "col": 7}},
                {"type": 5, "time": 0.0, "position": {"row": 4, "col": 6}},
                {"type": 1, "time": 1.0, "position": {"row": 4, "col": 6}},
                {"type": 6, "time": 0.0, "position": {"row": 4, "col": 3}},
                {"type": 8, "time": 0.0, "position": {"row": 4, "col": 4}},
                {"type": 8, "time": 0.0, "position": {"row": 4, "col": 2}},
            ],
        },
    ]
    bad_rt_proj["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": 0.0,
            "fragments": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {"actionType": 0, "key": "enemy_1007_slime", "count": 1, "routeIndex": 0, "hiddenGroup": "ghost_grp"}
                    ],
                }
            ],
        }
    ]
    bad_rt_proj["affixes"] = [
        {
            "id": "af_hg_unused",
            "name": "未引用隐藏组",
            "enabled": True,
            "scope": "always",
            "runes": [{"key": "level_hidden_group_enable", "blackboard": {"key": "unused_grp"}}],
        }
    ]
    c_rt = compile_project(bad_rt_proj, check_files=False)
    assert c_rt.errors == []
    # WAIT_FOR_SECONDS(1) at checkpoints[0] is standard in official Arknights stages and must NOT warn
    assert not any("GetDistToFinal" in w or "NullReferenceException" in w for w in c_rt.warnings), c_rt.warnings
    assert any("routes[0].checkpoints[1]" in w and "DISAPPEAR(5)" in w for w in c_rt.warnings), c_rt.warnings
    assert any("routes[1].checkpoints[1]" in w and "PATROL_MOVE(8)" in w for w in c_rt.warnings), c_rt.warnings
    assert not any("routes[2]" in w for w in c_rt.warnings), f"Valid route 2 must NOT warn: {c_rt.warnings}"
    assert any("ghost_grp" in w for w in c_rt.warnings), c_rt.warnings
    assert any("unused_grp" in w for w in c_rt.warnings), c_rt.warnings

    # 4. Director units.clear enemy_level_mask pass-through (list & string forms)
    dir_proj = new_project(width=12, height=8, theme_id="act16side", name="p0_director_mask")
    dir_proj["director"] = [
        {
            "id": "clear_mobs_only",
            "once": True,
            "on": {"event": "time", "at": 10.0},
            "do": [
                {
                    "action": "units.clear",
                    "enemies": {"mode": "kill", "enemy_level_mask": ["normal", "ELITE"]},
                    "enemy_level_mask": "NORMAL|ELITE",
                }
            ],
        }
    ]
    c_dir = compile_project(dir_proj, check_files=False)
    assert c_dir.errors == [] and c_dir.warnings == [], f"Unexpected warnings: {c_dir.warnings}"
    uc_act = c_dir.map_config["director"][0]["do"][0]
    assert uc_act["enemy_level_mask"] == ["NORMAL", "ELITE"]
    assert uc_act["enemies"]["enemy_level_mask"] == ["NORMAL", "ELITE"]
    print("  [PASS] P0 engine-parity fixes (enums, hiddenGroup null, branch extra_routes, route guards, units.clear enemy_level_mask)")


def test_full_enemy_overrides_and_stage_roundtrip() -> None:
    """Verify full 2.8.01 EnemyData.overrides compilation, DB skill hydration, and lossless round-trip."""
    entry = {
        "id": "enemy_1506_patrt",
        "level": 0,
        "use_db": True,
        "overrides": {
            "maxHp": 90000,
            "atk": 2200,
            "def": 1800,
            "magicResistance": 60.0,
            "moveSpeed": 0.55,
            "baseAttackTime": 3.2,
            "attackSpeed": 120.0,
            "massLevel": 9,
            "hpRecoveryPerSec": 150.0,
            "epDamageResistance": 25.0,
            "epResistance": 30.0,
            "blockVolume": 3,
            "tauntLevel": 2,
            "lifePointReduce": 5,
            "rangeRadius": 2.4,
            "notCountInTotal": True,
            "levelType": "BOSS",
            "motion": "FLY",
            "applyWay": "ALL",
            "enemyTags": ["sarkaz", "boss_custom"],
            "immunities": {
                "stunImmune": True,
                "frozenImmune": True,
                "silenceImmune": False,
                "levitateImmune": True,
                "isolateImmune": True,
            },
            # Partial skill override: must hydrate untouched initCooldown=15.0 from DB for throwspear[Rage]!
            "skills": [
                {
                    "prefabKey": "throwspear[Rage]",
                    "cooldown": 10.0,
                    "blackboard": {"atk_scale": 2.5},
                }
            ],
            "spData": {"spType": "INCREASE_WHEN_ATTACK", "maxSp": 6, "initSp": 2, "increment": 1.0},
            "talentBlackboard": {"enemy_talent_disabled": 1, "custom_tag": "phase2"},
        },
    }
    od = build_enemy_overwritten_data(entry)
    assert od is not None
    attrs = od["attributes"]
    assert attrs["maxHp"] == {"m_defined": True, "m_value": 90000}
    assert attrs["blockVolume"] == {"m_defined": True, "m_value": 3}
    assert attrs["massLevel"] == {"m_defined": True, "m_value": 9}
    assert attrs["baseAttackTime"] == {"m_defined": True, "m_value": 3.2}
    assert attrs["attackSpeed"] == {"m_defined": True, "m_value": 120.0}
    assert attrs["hpRecoveryPerSec"] == {"m_defined": True, "m_value": 150.0}
    assert attrs["epDamageResistance"] == {"m_defined": True, "m_value": 25.0}
    assert attrs["epResistance"] == {"m_defined": True, "m_value": 30.0}
    assert attrs["tauntLevel"] == {"m_defined": True, "m_value": 2}
    assert attrs["stunImmune"] == {"m_defined": True, "m_value": True}
    assert attrs["silenceImmune"] == {"m_defined": True, "m_value": False}
    assert attrs["isolateImmune"] == {"m_defined": True, "m_value": True}
    assert "sleepImmune" not in attrs, "Untouched attributes must NOT be emitted with m_defined=True"

    assert od["lifePointReduce"] == {"m_defined": True, "m_value": 5}
    assert od["rangeRadius"] == {"m_defined": True, "m_value": 2.4}
    assert od["notCountInTotal"] == {"m_defined": True, "m_value": True}
    assert od["levelType"] == {"m_defined": True, "m_value": 2}
    assert od["motion"] == {"m_defined": True, "m_value": 1}
    assert od["applyWay"] == {"m_defined": True, "m_value": 3}
    assert od["enemyTags"] == {"m_defined": True, "m_value": ["sarkaz", "boss_custom"]}

    assert len(od["skills"]) == 1
    sk = od["skills"][0]
    assert sk["prefabKey"] == "throwspear[Rage]"
    assert sk["cooldown"] == 10.0 and sk["initCooldown"] == 15.0, f"Expected DB initCooldown=15.0 hydrated, got {sk}"
    assert sk["blackboard"] == [{"key": "atk_scale", "value": 2.5, "valueStr": None}]

    assert od["spData"] == {"spType": 2, "maxSp": 6, "initSp": 2, "increment": 1.0}
    assert od["talentBlackboard"] == [
        {"key": "enemy_talent_disabled", "value": 1.0, "valueStr": None},
        {"key": "custom_tag", "value": 0.0, "valueStr": "phase2"},
    ]

    # Round-trip extraction -> re-compilation must match cleanly!
    extracted = extract_enemy_overrides(od)
    assert extracted is not None
    assert extracted["blockVolume"] == 3 and extracted["rangeRadius"] == 2.4
    assert extracted["levelType"] == "BOSS" and extracted["motion"] == "FLY" and extracted["applyWay"] == "ALL"
    assert extracted["enemyTags"] == ["sarkaz", "boss_custom"]
    assert extracted["immunities"]["silenceImmune"] is False and extracted["immunities"]["isolateImmune"] is True
    assert extracted["talentBlackboard"]["enemy_talent_disabled"] == 1.0
    assert extracted["talentBlackboard"]["custom_tag"] == "phase2"
    od2 = build_enemy_overwritten_data({"id": "enemy_1506_patrt", "level": 0, "use_db": True, "overrides": extracted})
    assert od2 == od

    # Official stage import with skills, talentBlackboard, spData, and synthetic useDb=False variants
    p_faust = import_stage_project("main_06-06", unpack_scene=False)
    faust_en = next(e for e in p_faust["enemies"] if e["id"] == "enemy_1508_faust")
    assert "skills" in faust_en["overrides"] and "talentBlackboard" in faust_en["overrides"]
    assert faust_en["overrides"]["skills"][1]["blackboard"]["branch_id"] == "faust_ballis"
    c_faust = compile_project(p_faust, check_files=False)
    faust_ref = next(r for r in c_faust.level_doc["enemyDbRefs"] if r["id"] == "enemy_1508_faust")
    assert faust_ref["overwrittenData"]["skills"][1]["blackboard"] == [
        {"key": "branch_id", "value": 0.0, "valueStr": "faust_ballis"}
    ]

    p_ro4 = import_stage_project("ro4_b_7", unpack_scene=False)
    syn_en = next(e for e in p_ro4["enemies"] if e["id"] == "enemy_1126_spslme_2_b")
    assert syn_en["use_db"] is False and syn_en["prefab_key"] == "enemy_1126_spslme_2" and syn_en.get("name")
    assert "spData" in syn_en["overrides"] and "talentBlackboard" in syn_en["overrides"]
    c_ro4 = compile_project(p_ro4, check_files=False)
    syn_ref = next(r for r in c_ro4.level_doc["enemyDbRefs"] if r["id"] == "enemy_1126_spslme_2_b")
    assert syn_ref["useDb"] is False
    assert syn_ref["overwrittenData"]["prefabKey"] == {"m_defined": True, "m_value": "enemy_1126_spslme_2"}
    print("  [PASS] Full EnemyData.overrides compilation, DB skill hydration & lossless official stage round-trip")


def _test_unified_preview_root_mode() -> None:
    """Verify `--preview-root ark-battle/exports/video_preview` serves galleries on `/` AND editor on `/editor/`."""
    preview_root = (ARK_BATTLE_ROOT / "exports" / "video_preview").resolve()
    if not preview_root.is_dir():
        print("  [SKIP] Unified --preview-root mode skipped (optional local exports/video_preview not present)")
        return

    srv = create_server(
        host="127.0.0.1",
        port=0,
        slot="sw_editor_unified",
        idle_timeout_sec=60.0,
        preview_root=preview_root,
        quiet=True,
    )
    base = f"http://127.0.0.1:{srv.server_port}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        st, health = _http_json(f"{base}/api/health")
        assert st == 200 and health["ok"] is True and health["preview_root"] == str(preview_root)
        assert health["editor_url"] == "/editor/"

        # Gallery root & any existing nested preview page
        st, ct, root_html = _http_bytes(f"{base}/")
        assert st == 200 and "text/html" in ct and len(root_html) > 50

        for rel_page in (
            "custom_map_preview/custom_map_v2/index.html",
            "custom_map_preview/custom_map_v2/mechanics_demo.html",
            "leizi2_boss_showcase/index.html",
        ):
            if (preview_root / rel_page).is_file():
                st, ct, page_html = _http_bytes(f"{base}/{rel_page}")
                assert st == 200 and "text/html" in ct and b"<html" in page_html.lower()

        # `/editor` -> 302 redirect to `/editor/`
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            opener.open(f"{base}/editor", timeout=10.0)
            raise AssertionError("Expected 302 redirect for /editor -> /editor/")
        except urllib.error.HTTPError as err:
            assert err.code == 302 and err.headers.get("Location") == "/editor/", (
                f"Unexpected redirect for /editor: {err.code} -> {err.headers.get('Location')}"
            )

        # `/editor/` serves Vite `web/dist/` bundle exclusively (no legacy static/app.js fallback)
        st, ct, ed_html = _http_bytes(f"{base}/editor/")
        assert st == 200 and "text/html" in ct and b"<html" in ed_html.lower()
        html_str = ed_html.decode("utf-8", errors="replace")
        asset_refs = re.findall(r'(?:src|href)="(/editor/assets/[^"]+)"', html_str)
        assert asset_refs, "Expected Vite /editor/assets/* references in web/dist/index.html"
        for ref in asset_refs:
            ast, act, abody = _http_bytes(f"{base}{ref}")
            assert ast == 200 and len(abody) > 100, f"Asset {ref} failed: {ast} ({act})"

        # `/skin-review/` remains served from static/skin_review.html
        st, ct, sr_html = _http_bytes(f"{base}/skin-review/")
        assert st == 200 and "text/html" in ct and b"<html" in sr_html.lower()

        # `/api/themes` serves all 121 themes in unified mode too
        st, themes_doc = _http_json(f"{base}/api/themes")
        assert st == 200 and len(themes_doc["themes"]) == 121
        print(
            "  [PASS] Unified --preview-root mode: "
            "/, /custom_map_preview/custom_map_v2/{index,mechanics_demo}.html, "
            "/editor -> 302 /editor/, /editor/ Vite assets, /skin-review/, /api/themes (121) all 200 OK"
        )
    finally:
        srv.editor_state.preview_jobs.shutdown()
        srv.shutdown()
        srv.server_close()


def test_full_2801_leveldata_lossless_passthrough() -> None:
    """Verify zero-loss round-trip of ALL 2.8.01 LevelData fields across 7 real exotic stages + synthetic all-fields."""
    from custom_map_kit.level_builder import CustomLevelBuilder
    from map_editor.project import normalize_project

    def _diff_semantic(a: Any, b: Any, path: str = "") -> list[tuple[str, Any, Any]]:
        diffs: list[tuple[str, Any, Any]] = []
        if path.endswith(".blackboard") and a in (None, []) and b in (None, []):
            return diffs
        if path == ".cameraPlugin" and (a or "") == (b or ""):
            return diffs
        if (
            isinstance(a, (int, float))
            and isinstance(b, (int, float))
            and not isinstance(a, bool)
            and not isinstance(b, bool)
        ):
            if abs(float(a) - float(b)) < 1e-4:
                return diffs
        if type(a) is not type(b):
            return [(path, a, b)]
        if isinstance(a, dict):
            for k in sorted(set(a.keys()) | set(b.keys())):
                sub = f"{path}.{k}"
                if k == "notCountInTotal" and (a.get(k) in (None, False)) and (b.get(k) in (None, False)):
                    continue
                if k not in a:
                    diffs.append((sub, "<MISSING>", b[k]))
                elif k not in b:
                    diffs.append((sub, a[k], "<MISSING>"))
                else:
                    diffs.extend(_diff_semantic(a[k], b[k], sub))
        elif isinstance(a, list):
            if len(a) != len(b):
                diffs.append((f"{path} (len)", len(a), len(b)))
            for i in range(min(len(a), len(b))):
                diffs.extend(_diff_semantic(a[i], b[i], f"{path}[{i}]"))
        elif a != b:
            diffs.append((path, a, b))
        return diffs

    real_stages = [
        ("main_14-09", "main_14-09"),
        ("tr_07", "tr_07"),
        ("act29side_04", "act29side_04"),
        ("a003_08", "a003_08"),
        ("act25side_03", "act25side_03"),
        ("lt_01_03", "lt_01_03"),
        ("level_crisis_v2_03-01", "obt/crisis/v2/level_crisis_v2_03-01"),
    ]
    for sid, lid in real_stages:
        raw = CustomLevelBuilder.from_stage(lid, allow_standalone_fallback=False).to_level_dict(ensure_playable=False)
        proj = import_stage_project(sid, unpack_scene=False)
        comp = compile_project(proj, check_files=False)
        assert comp.errors == [], f"{sid} compile errors: {comp.errors}"
        got = comp.level_doc
        # Verify built-in runes were either preserved in level_doc.runes OR promoted cleanly into rune_packages
        raw_runes = raw.get("runes") or []
        got_runes = got.get("runes") or []
        pkg_runes = [r for p in comp.rune_packages for r in (p.get("runes") or [])]
        assert len(got_runes) + len(pkg_runes) >= len(
            [r for r in raw_runes if int(r.get("difficultyMask", 15)) & 1]
        ), (sid, len(raw_runes), len(got_runes), len(pkg_runes))
        diffs = [d for d in _diff_semantic(raw, got) if d[0] != ".runes"]
        assert diffs == [], f"{sid} had unexpected semantic round-trip diffs: {diffs[:10]}"

    # Spot-check concrete exotic mechanisms across those real stages
    c_14 = compile_project(import_stage_project("main_14-09", unpack_scene=False), check_files=False)
    assert len(c_14.level_doc["predefines"]["characterInsts"]) == 12
    assert c_14.level_doc["operaConfig"] == "main_14-09"

    c_tr7 = compile_project(import_stage_project("tr_07", unpack_scene=False), check_files=False)
    assert len(c_tr7.level_doc["predefines"]["characterInsts"]) == 1
    assert len(c_tr7.level_doc["predefines"]["characterCards"]) == 2
    assert c_tr7.level_doc["options"]["isTrainingLevel"] is True

    c_zt4 = compile_project(import_stage_project("act29side_04", unpack_scene=False), check_files=False)
    assert len(c_zt4.level_doc["mapData"]["blockEdges"]) == 8

    c_of8 = compile_project(import_stage_project("a003_08", unpack_scene=False), check_files=False)
    assert c_of8.level_doc["environmentSe"] == "magma"

    c_lt3 = compile_project(import_stage_project("lt_01_03", unpack_scene=False), check_files=False)
    assert len(c_lt3.level_doc["globalBuffs"]) == 1
    assert c_lt3.level_doc["globalBuffs"][0]["prefabKey"] == "legion_mode_enemy_boost"
    assert c_lt3.level_doc["waves"][2]["postDelay"] == -1.0

    # Synthetic full-coverage round-trip for rare 2.8.01 fields (hardPredefines, masks, layerRects, etc.)
    syn = new_project(width=8, height=6, theme_id="act16side", name="syn_full_2801")
    syn["tiles"][0]["player_side_mask"] = 2
    syn["tiles"][0]["advanced_buildable_mask"] = 4
    syn["traps"] = [
        {
            "trap_id": "trap_008_farm",
            "row": 2,
            "col": 3,
            "direction": "LEFT",
            "hidden": True,
            "alias": "farm#99",
            "level": 80,
            "phase": 2,
            "favor_point": 25570,
            "potential_rank": 5,
            "skill_index": 1,
            "main_skill_lvl": 10,
            "skin_id": "trap_skin_01",
            "tmpl_id": "tmpl_01",
            "uni_equip_ids": [{"id": "uniequip_001", "level": 3}],
            "show_sp_illust": True,
            "master_infos": [{"masterId": "m1"}],
            "extra_bb": [{"key": "cost", "value": 5.0, "valueStr": None}],
            "override_talents": [{"key": "t1", "value": 1.0}],
        }
    ]
    syn["waves"] = [
        {
            "preDelay": 0.0,
            "postDelay": -1.0,
            "maxTimeWaitingForNextWave": -1.0,
            "fragments": [
                {
                    "preDelay": 0.0,
                    "actions": [
                        {
                            "actionType": 0,
                            "key": "enemy_1007_slime",
                            "count": 1,
                            "preDelay": 0.0,
                            "interval": 1.0,
                            "routeIndex": 0,
                            "randomSpawnGroupKey": "grpA",
                            "randomSpawnGroupPackKey": "packA",
                            "randomType": 1,
                            "refreshType": 2,
                            "weight": 75,
                            "extraMeta": {"note": "boss_meta"},
                        }
                    ],
                }
            ],
        }
    ]
    syn["imported_level_extras"] = {
        "map_id": "map_test_99",
        "environment_se": "beach",
        "random_seed": 777888,
        "tiles_disallow_to_locate": [{"row": 1, "col": 2}],
        "exclude_char_id_list": ["char_002_amiya"],
        "map_effects": [{"key": "mapeff_test_01", "offset": {"x": 0.0, "y": 0.0, "z": 0.0}, "direction": 0}],
        "layer_rects": ["(0,0),(3,3)"],
        "character_insts": [{"position": {"row": 1, "col": 1}, "direction": 1, "inst": {"characterKey": "char_002_amiya", "level": 50, "phase": 1}}],
        "character_cards": [{"initialCnt": 1, "inst": {"characterKey": "char_151_myrtle", "level": 70, "phase": 2}}],
        "hard_predefines": {
            "characterInsts": [],
            "tokenInsts": [{"position": {"row": 2, "col": 2}, "direction": 0, "inst": {"characterKey": "trap_001_crate", "level": 1, "phase": 0}}],
            "characterCards": [],
            "tokenCards": [],
        },
    }
    syn_norm = normalize_project(syn)
    syn_comp = compile_project(syn_norm, check_files=False)
    assert syn_comp.errors == [], syn_comp.errors
    sd = syn_comp.level_doc
    assert sd["mapId"] == "map_test_99"
    assert sd["environmentSe"] == "beach"
    assert sd["randomSeed"] == 777888
    assert sd["tilesDisallowToLocate"] == [{"row": 1, "col": 2}]
    assert sd["excludeCharIdList"] == ["char_002_amiya"]
    assert sd["mapData"]["effects"] == [{"key": "mapeff_test_01", "offset": {"x": 0.0, "y": 0.0, "z": 0.0}, "direction": 0}]
    assert sd["mapData"]["layerRects"] == ["(0,0),(3,3)"]
    t0 = sd["mapData"]["tiles"][0]
    assert t0["playerSideMask"] == 2 and t0["advancedBuildableMask"] == 4
    assert len(sd["predefines"]["characterInsts"]) == 1
    assert len(sd["predefines"]["characterCards"]) == 1
    assert len(sd["hardPredefines"]["tokenInsts"]) == 1
    tok0 = sd["predefines"]["tokenInsts"][0]
    assert tok0["inst"]["level"] == 80 and tok0["inst"]["phase"] == 2
    assert tok0["inst"]["favorPoint"] == 25570 and tok0["inst"]["potentialRank"] == 5
    assert tok0["skinId"] == "trap_skin_01" and tok0["tmplId"] == "tmpl_01"
    assert tok0["showSpIllust"] is True and tok0["uniEquipIds"] == [{"id": "uniequip_001", "level": 3}]
    assert tok0["masterInfos"] == [{"masterId": "m1"}] and tok0["overrideTalents"] == [{"key": "t1", "value": 1.0}]
    act0 = sd["waves"][0]["fragments"][0]["actions"][0]
    assert act0["randomSpawnGroupKey"] == "grpA" and act0["randomSpawnGroupPackKey"] == "packA"
    assert act0["randomType"] == 1 and act0["refreshType"] == 2 and act0["weight"] == 75
    assert act0["extraMeta"] == {"note": "boss_meta"}
    assert sd["waves"][0]["postDelay"] == -1.0

    print("  [PASS] Full 2.8.01 LevelData zero-diff passthrough across 7 real exotic stages + synthetic all-fields")


def run_tests(*, skip_live: bool = False, save_renders_dir: Path | None = None, slot: str = "sw_editor") -> None:
    t0 = time.monotonic()
    test_compiled_project_3tier_hashes()
    test_affix_layer_compiler_and_hashes()
    test_sdk_rune_packages_sandbox_and_prepare()
    test_stage_importer_affixes()
    test_p0_engine_parity_enums_actions_routes_and_director()
    test_full_enemy_overrides_and_stage_roundtrip()
    test_full_2801_leveldata_lossless_passthrough()
    test_extract_camera_viewpoints()
    test_multi_view_preview_api_schema()
    _test_unified_preview_root_mode()
    TMP_TEST_DIR.mkdir(parents=True, exist_ok=True)
    test_projects_dir = TMP_TEST_DIR / "projects"
    test_bundles_dir = TMP_TEST_DIR / "bundles"

    srv = create_server(
        host="127.0.0.1",
        port=0,
        slot=slot,
        idle_timeout_sec=120.0,
        quiet=True,
        projects_dir=test_projects_dir,
        bundles_dir=test_bundles_dir,
    )
    port = srv.server_port
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    try:
        # 1. Health & Catalog endpoints
        st, health = _http_json(f"{base}/api/health")
        assert st == 200 and health["ok"] is True and health["warm_active"] is False

        st, themes_doc = _http_json(f"{base}/api/themes")
        assert st == 200 and len(themes_doc["themes"]) == 121, f"Expected 121 themes, got {len(themes_doc['themes'])}"

        st, ct, thumb_bytes = _http_bytes(f"{base}/api/thumbs/act16side.png")
        assert st == 200 and "image/png" in ct and len(thumb_bytes) > 500
        Image.open(io.BytesIO(thumb_bytes)).verify()

        st, detail = _http_json(f"{base}/api/themes/act16side")
        assert st == 200 and detail["canonical_id"] == "act16side"
        assert detail["mechanics_preset"]["schema_version"] == 2
        assert len(detail["brushes"]) > 0 and len(detail["props"]) > 0
        assert detail["brushes"][0].get("thumb_url", "").startswith("/api/thumbs/brush/act16side/")
        assert detail["props"][0].get("thumb_url", "").startswith("/api/thumbs/prop/act16side/")

        st, func_doc = _http_json(f"{base}/api/functional")
        assert st == 200 and len(func_doc.get("b_class_3d_fallbacks") or {}) >= 20
        assert len(func_doc.get("flat_decal_fallbacks") or {}) >= 6
        assert "tile_balloon" in func_doc.get("tile_defaults", {})

        st, presets = _http_json(f"{base}/api/presets")
        assert st == 200 and len(presets["moods"]) == 8 and len(presets["shadow_profiles"]) == 4
        assert len(presets["waters"]) >= 78, f"Expected >=78 official waters, got {len(presets['waters'])}"
        assert presets["waters"][0].get("thumb_url", "").startswith("/api/thumbs/water/")
        assert presets["waters"][0].get("label")

        # 1b. 4-Layer Preview & Official Catalog Endpoints (/api/surfaces, /api/enemies, /api/traps, /api/tiles, /api/icons, /api/thumbs/*)
        st, surfs_doc = _http_json(f"{base}/api/surfaces")
        assert st == 200 and len(surfs_doc["surfaces"]) == 847, f"Expected 847 surfaces, got {len(surfs_doc['surfaces'])}"
        assert surfs_doc["surfaces"][0]["slot_label"] and surfs_doc["surfaces"][0]["activity_name"]
        st, ct, s_png = _http_bytes(f"{base}/api/surfaces/act16side/highland_top.png")
        assert st == 200 and "image/png" in ct and len(s_png) > 200
        Image.open(io.BytesIO(s_png)).verify()

        first_bid = detail["brushes"][0]["brush_id"]
        first_pid = detail["props"][0]["prop_id"]
        for url_path in (
            f"/api/thumbs/brush/act16side/{first_bid}.png",
            f"/api/thumbs/prop/act16side/{first_pid}.png",
            "/api/thumbs/water/act40side/0.png",
            "/api/thumbs/tile/tile_healing.png",
            "/api/icons/enemies/enemy_1007_slime.png",
            "/api/icons/traps/trap_001_crate.png",
            "/api/icons/operators/char_180_amgoat.png",
        ):
            st, ct, pbytes = _http_bytes(f"{base}{url_path}")
            assert st == 200 and "image/png" in ct and len(pbytes) > 100, f"Bad PNG at {url_path}"
            Image.open(io.BytesIO(pbytes)).verify()

        st, enemies_doc = _http_json(f"{base}/api/enemies")
        assert st == 200 and len(enemies_doc["enemies"]) >= 2000
        sample_en = next(e for e in enemies_doc["enemies"] if e["id"] == "enemy_1007_slime")
        assert sample_en["name"] and sample_en["motion"] in ("WALK", "FLY") and sample_en["levelType"] in ("NORMAL", "ELITE", "BOSS")
        assert sample_en["icon_url"] == "/api/icons/enemies/enemy_1007_slime.png"

        # 1b-ii. GET /api/catalog/enemies/{enemy_id}/detail?level={lvl} (level inheritance, spData, custom enemy, 404)
        st, pat0 = _http_json(f"{base}/api/catalog/enemies/enemy_1506_patrt/detail?level=0")
        assert st == 200 and pat0["id"] == "enemy_1506_patrt" and pat0["is_custom"] is False
        assert pat0["level"] == 0 and pat0["level_count"] == 2 and pat0["levels"] == [0, 1]
        assert pat0["attributes"]["maxHp"] == 45000 and pat0["attributes"]["atk"] == 1600
        assert pat0["attributes"]["def"] == 500 and pat0["attributes"]["magicResistance"] == 45.0
        assert pat0["attributes"]["blockVolume"] == -1 and pat0["attributes"]["massLevel"] == 7
        assert pat0["immunities"]["silenceImmune"] is True and pat0["immunities"]["stunImmune"] is False
        assert len(pat0["immunities"]) == 12 and len(pat0["attributes"]) == 13
        assert pat0["levelType"] == "BOSS" and pat0["motion"] == "WALK" and pat0["applyWay"] == "MELEE"
        assert "sarkaz" in pat0["enemyTags"] and pat0["spData"] is None
        assert len(pat0["skills"]) == 3 and len(pat0["talentBlackboard"]) >= 10

        st, pat1 = _http_json(f"{base}/api/catalog/enemies/enemy_1506_patrt/detail?level=1")
        assert st == 200 and pat1["level"] == 1
        assert pat1["attributes"]["maxHp"] == 60000 and pat1["attributes"]["atk"] == 2000
        assert pat1["attributes"]["def"] == 500 and pat1["attributes"]["moveSpeed"] == 0.4
        assert pat1["immunities"]["silenceImmune"] is True
        assert len(pat1["skills"]) == 3 and len(pat1["talentBlackboard"]) == len(pat0["talentBlackboard"])
        immo1 = next(s for s in pat1["skills"] if s["prefabKey"] == "Immo[Rage]")
        assert abs(immo1["blackboard"][0]["value"] - 0.05) < 1e-4

        st, vts = _http_json(f"{base}/api/catalog/enemies/enemy_10023_vtsnky/detail")
        assert st == 200 and vts["spData"] == {"spType": 2, "maxSp": 3, "initSp": 0, "increment": 1.0}

        custom_en_list = [e for e in enemies_doc["enemies"] if e.get("is_custom")]
        if custom_en_list:
            ceid = custom_en_list[0]["id"]
            st, cdet = _http_json(f"{base}/api/catalog/enemies/{ceid}/detail")
            assert st == 200 and cdet["id"] == ceid and cdet["is_custom"] is True
            assert cdet["level"] == 0 and cdet["level_count"] == 1 and cdet["levels"] == [0]
            assert cdet["skills"] == [] and cdet["talentBlackboard"] == [] and cdet["spData"] is None
            assert len(cdet["immunities"]) == 12 and len(cdet["attributes"]) == 13

        try:
            _http_json(f"{base}/api/catalog/enemies/enemy_definitely_missing_999/detail")
            raise AssertionError("Expected HTTP 404 for unknown enemy ID")
        except urllib.error.HTTPError as err:
            assert err.code == 404
            err_body = json.loads(err.read().decode("utf-8"))
            assert err_body["ok"] is False and "error" in err_body

        st, traps_doc = _http_json(f"{base}/api/traps")
        assert st == 200 and len(traps_doc["traps"]) == 173
        crate = next(t for t in traps_doc["traps"] if t["trap_id"] == "trap_001_crate")
        assert crate["name"] == "障碍物" and crate["icon_url"] == "/api/icons/traps/trap_001_crate.png"

        st, tiles_doc = _http_json(f"{base}/api/tiles")
        assert st == 200 and len(tiles_doc["tiles"]) >= 94
        heal_tile = next(t for t in tiles_doc["tiles"] if t["tile_key"] == "tile_healing")
        assert heal_tile["name"] == "医疗符文" and heal_tile["thumb_url"] == "/api/thumbs/tile/tile_healing.png"

        st, ops_doc = _http_json(f"{base}/api/operators")
        assert st == 200 and len(ops_doc["operators"]) >= 400

        # 1b-iii. Unified GET /api/stages includes all 56 official Crisis stages under category == "危机合约"
        # (8 RecalRune + 30 historical CC v1 Beta~#12 + 18 historical CC v2 #1~#5)
        st, stages_doc = _http_json(f"{base}/api/stages")
        assert st == 200 and stages_doc["total"] == len(stages_doc["stages"])
        all_stage_ids = [s["stage_id"] for s in stages_doc["stages"]]
        assert len(all_stage_ids) == len(set(all_stage_ids)), "Duplicate stage_id detected in /api/stages!"
        crisis_in_stages = [s for s in stages_doc["stages"] if s.get("category") == "危机合约"]
        assert len(crisis_in_stages) == 56, f"Expected 56 危机合约 stages in /api/stages, got {len(crisis_in_stages)}"
        rc01_stage = next(s for s in crisis_in_stages if s["stage_id"] == "level_recalrune_01-01")
        assert rc01_stage["name"] == "#爱国者之死" and rc01_stage["code"] == "7-18"
        assert rc01_stage["activity_name"] == "苦难摇篮"
        cc1_stage = next(s for s in crisis_in_stages if s["stage_id"] == "level_rune_03-01")
        assert cc1_stage["name"] == "荒野 黄铁峡谷" and cc1_stage["code"] == "CC#1-常驻"
        ccv2_5_stage = next(s for s in crisis_in_stages if s["stage_id"] == "level_crisis_v2_05-01")
        assert ccv2_5_stage["name"] == "大炎 墨染书阁" and ccv2_5_stage["code"] == "V2#5-主测"

        from urllib.parse import quote as _url_quote

        st, crisis_filtered = _http_json(f"{base}/api/stages?category={_url_quote('危机合约')}")
        assert st == 200 and len(crisis_filtered["stages"]) == 56

        # 1c. Layer 4 Clean Authoring Catalog (/api/affixes/catalog) — 21 templates + 83 rune keys (zero stage-bound dumps)
        st, affix_cat = _http_json(f"{base}/api/affixes/catalog")
        assert st == 200
        assert "official_presets" not in affix_cat, "Stage-bound contracts must NOT be dumped in /api/affixes/catalog!"
        assert len(affix_cat["templates"]) == 21, f"Expected 21 templates, got {len(affix_cat['templates'])}"
        assert len(affix_cat["rune_keys"]) == 83, f"Expected 83 rune keys, got {len(affix_cat['rune_keys'])}"
        assert affix_cat["stats"] == {
            "template_count": 21,
            "rune_key_count": 83,
            "crisis_stage_count": 56,
        }, affix_cat["stats"]
        tpl_pkgs = [
            {
                "id": p["id"],
                "points": p["score"],
                "mutexGroupKey": p["mutex_group"],
                "description": p["description"],
                "runes": p["runes"],
            }
            for p in affix_cat["templates"]
        ]
        assert len(normalize_rune_packages(tpl_pkgs, validate_keys=True)) == 21

        # 1d. Stage-Bound Crisis Contract Board (/api/play/crisis_stages) — 56 official Crisis stages (8 RecalRune + 30 CC v1 + 18 CC v2)
        st, crisis_doc = _http_json(f"{base}/api/play/crisis_stages")
        assert st == 200
        crisis_stages = crisis_doc["stages"]
        assert len(crisis_stages) == 56, f"Expected 56 official crisis stages, got {len(crisis_stages)}"
        recal_stages = [s for s in crisis_stages if s.get("era") == "recalrune"]
        ccv1_stages = [s for s in crisis_stages if s.get("era") == "cc_v1"]
        ccv2_stages = [s for s in crisis_stages if s.get("era") == "cc_v2"]
        assert len(recal_stages) == 8 and len(ccv1_stages) == 30 and len(ccv2_stages) == 18
        assert sum(len(s["contracts"]) for s in recal_stages) == 164
        total_crisis_contracts = sum(len(s["contracts"]) for s in crisis_stages)
        assert total_crisis_contracts == 1808, f"Expected 1808 total crisis contracts, got {total_crisis_contracts}"

        st01 = next(s for s in crisis_stages if s["stage_id"] == "level_recalrune_01-01")
        assert st01["level_id"] == "Obt/Recalrune/level_recalrune_01-01"
        assert st01["season_id"] == "recalRune_season_1"
        assert st01["name"] == "#爱国者之死" and st01["source_name"] == "苦难摇篮"
        assert st01["junior_score"] == 8 and st01["senior_score"] == 15
        assert len(st01["contracts"]) == 17, f"Expected 17 contracts in 01-01, got {len(st01['contracts'])}"
        c01_by_id = {c["id"]: c for c in st01["contracts"]}

        # Fixed stage-base: enabled=True, scope="always", essential=True, mutex_group=None
        c_base = c01_by_id["base"]
        assert c_base["enabled"] is True and c_base["scope"] == "always"
        assert c_base["essential"] is True and c_base["mutex_group"] is None
        assert c_base["source"] == "official_crisis"

        # Selectable 5-pt Patriot contract: enabled=False, scope="optional", score=5
        c_patrt = c01_by_id["enemy_patrt_5"]
        assert c_patrt["score"] == 5 and c_patrt["enabled"] is False and c_patrt["scope"] == "optional"
        assert c_patrt["essential"] is False and c_patrt["mutex_group"] is None

        # Essential A/B fork contracts: enabled=False, scope="optional", essential=True, shared mutex_group
        c_fork_a = c01_by_id["enemy_leveltype_attribute_a"]
        c_fork_b = c01_by_id["enemy_leveltype_attribute_b"]
        assert c_fork_a["essential"] is True and c_fork_b["essential"] is True
        assert c_fork_a["mutex_group"] == "enemy_leveltype" and c_fork_b["mutex_group"] == "enemy_leveltype"
        assert c_fork_a["enabled"] is False and c_fork_b["enabled"] is False
        assert c_fork_a["scope"] == "optional" and c_fork_b["scope"] == "optional"

        # Every contract across all 56 stages normalizes into strict C++-compatible 5-key PackedRuneData!
        all_crisis_pkgs = [
            {
                "id": c["id"],
                "points": c["score"],
                "mutexGroupKey": c["mutex_group"],
                "description": c["description"],
                "runes": c["runes"],
            }
            for s in crisis_stages
            for c in s["contracts"]
        ]
        assert len(normalize_rune_packages(all_crisis_pkgs, validate_keys=True)) == total_crisis_contracts

        print(
            f"  [PASS] Catalogs & Previews: 121 themes, 847 surfaces, {len(enemies_doc['enemies'])} enemies, "
            f"{len(traps_doc['traps'])} traps, {len(tiles_doc['tiles'])} tiles, "
            f"{len(presets['waters'])} waters, 21 affix templates + 83 rune keys, "
            f"{len(crisis_stages)} official crisis stages ({total_crisis_contracts} stage-bound contracts), "
            f"brush/prop/water/tile/icon PNGs all 200 OK"
        )

        # 2. Project CRUD, templates, import_stage, compile, export_bundle
        st, proj_list = _http_json(f"{base}/api/projects")
        assert st == 200 and len(proj_list["templates"]) >= 4

        st, new_res = _http_json(
            f"{base}/api/projects/new",
            method="POST",
            payload={"width": 12, "height": 8, "theme_id": "act16side", "include_mechanics": False, "name": "demo_arena"},
        )
        assert st == 200 and new_res["ok"] is True
        proj = new_res["project"]
        assert proj["width"] == 12 and proj["height"] == 8 and len(proj["tiles"]) == 96
        assert proj["components"]["camera"]["type"] == "none"
        assert proj["components"]["vision"]["mode"] == "none"

        # Zero implicit auto-mounting on large map (32x20) + non-binding hint emission!
        st, big_res = _http_json(
            f"{base}/api/projects/new",
            method="POST",
            payload={"width": 32, "height": 20, "theme_id": "act13side", "include_mechanics": True, "name": "big_zero_auto"},
        )
        assert st == 200 and big_res["ok"] is True
        big_proj = big_res["project"]
        assert big_proj["width"] == 32 and big_proj["height"] == 20
        assert big_proj["components"]["camera"]["type"] == "none", "Must NEVER silently auto-mount camera on large map!"
        assert big_proj["components"]["vision"]["mode"] == "none", "Must NEVER silently auto-mount vision on night theme!"
        hint_ids = {h["id"] for h in (big_res.get("hints") or [])}
        assert "hint:large_map_camera" in hint_ids and "hint:vision_night" in hint_ids, hint_ids

        st, imp_res = _http_json(
            f"{base}/api/projects/import_stage",
            method="POST",
            payload={"stage_id": "GA-2", "theme_id": None},
        )
        assert st == 200 and imp_res["ok"] is True
        ga2_proj = imp_res["project"]
        assert ga2_proj["width"] == 11 and ga2_proj["height"] == 7 and ga2_proj["theme_id"] == "act16side"
        assert len(ga2_proj.get("enemies") or []) >= 1 and len(ga2_proj.get("routes") or []) >= 1
        assert len(ga2_proj.get("waves") or []) >= 1

        # Import Crisis stage via HTTP POST /api/projects/import_stage
        st, imp_rc_res = _http_json(
            f"{base}/api/projects/import_stage",
            method="POST",
            payload={"stage_id": "level_recalrune_01-01"},
        )
        assert st == 200 and imp_rc_res["ok"] is True
        rc_proj = imp_rc_res["project"]
        assert rc_proj["source_stage_id"] == "level_recalrune_01-01"
        assert rc_proj["scene_name"] == "obt/main/level_main_07-16"
        assert len(rc_proj["affixes"]) == 17
        assert sum(1 for a in rc_proj["affixes"] if a["scope"] == "always" and a["enabled"]) == 1
        assert sum(1 for a in rc_proj["affixes"] if a["scope"] == "optional" and not a["enabled"]) == 16

        # Dry-run launch of imported #爱国者之死 project must use native 7-18 scene with 0 bogus warnings
        st, play_rc_proj = _http_json(
            f"{base}/api/play/launch",
            method="POST",
            payload={
                "mode": "validate_dry_run",
                "target": "project",
                "project": rc_proj,
                "selected_affix_ids": ["enemy_leveltype_attribute_a", "enemy_patrt_5"],
                "squad": [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
            },
        )
        assert st == 200 and play_rc_proj["ok"] is True
        assert play_rc_proj["stage"]["scene_name"] == "obt/main/level_main_07-16"
        assert play_rc_proj["stage"]["use_native_scene"] is True
        assert play_rc_proj["warnings"] == [], f"Unexpected warnings on imported Patriot launch: {play_rc_proj['warnings']}"

        # Preview Release-on-Play: playable_window releases background preview worker BEFORE launch; dry_run does NOT
        call_order: list[str] = []
        orig_restart = srv.editor_state.preview_jobs.restart_engine
        orig_launch = srv.editor_state.play_launcher.launch
        try:
            def _spy_restart() -> dict[str, Any]:
                call_order.append("release_preview")
                return {"ok": True, "warm_active": False}

            def _spy_launch(**kwargs: Any) -> dict[str, Any]:
                call_order.append(f"launch:{kwargs.get('mode')}")
                return {"ok": True, "mode": kwargs.get("mode"), "target": kwargs.get("target")}

            srv.editor_state.preview_jobs.restart_engine = _spy_restart  # type: ignore[method-assign]
            srv.editor_state.play_launcher.launch = _spy_launch  # type: ignore[method-assign]

            st, r_dry = _http_json(
                f"{base}/api/play/launch",
                method="POST",
                payload={"mode": "validate_dry_run", "project": ga2_proj, "squad": []},
            )
            assert st == 200 and r_dry["ok"] is True
            assert call_order == ["launch:validate_dry_run"], f"dry_run must NOT release preview: {call_order}"

            call_order.clear()
            st, r_win = _http_json(
                f"{base}/api/play/launch",
                method="POST",
                payload={"mode": "playable_window", "project": ga2_proj, "squad": []},
            )
            assert st == 200 and r_win["ok"] is True
            assert call_order == ["release_preview", "launch:playable_window"], (
                f"playable_window MUST release preview BEFORE launch: {call_order}"
            )
        finally:
            srv.editor_state.preview_jobs.restart_engine = orig_restart  # type: ignore[method-assign]
            srv.editor_state.play_launcher.launch = orig_launch  # type: ignore[method-assign]

        # 2b. Full 4-Layer Project Compilation & Portable Bundle Export
        tile_by_rc = {(t["row"], t["col"]): t for t in proj["tiles"]}
        tile_by_rc[(4, 3)]["tile_key"] = "tile_healing"
        tile_by_rc[(4, 6)]["tile_key"] = "tile_telin"
        tile_by_rc[(3, 6)]["tile_key"] = "tile_telout"
        tile_by_rc[(3, 4)]["tile_key"] = "tile_grass"
        tile_by_rc[(2, 5)]["tile_key"] = "tile_hole"
        proj["tiles"] = list(tile_by_rc.values())
        # Layer 1: cross-theme global surface override + per-cell surface override + visual-layer prop
        proj["surface_overrides"] = {
            "lowland_road": {"theme_id": "act40side", "slot": "lowland_road"},
        }
        proj["tile_surface_overrides"] = {
            "4_4": {"theme_id": "act25side", "slot": "lowland_floor"},
        }
        proj["visual_layers"] = [{"name": "phase2_decor", "initial_visible": False}]
        proj["props"] = [
            {
                "prop_id": first_pid,
                "theme": "act16side",
                "row": 1,
                "col": 2,
                "layer": "phase2_decor",
                "name": "pillar_p2",
            }
        ]
        proj["traps"] = [{"trap_id": "trap_001_crate", "row": 4, "col": 8, "direction": "LEFT"}]
        proj["waters"] = [
            {"r0": 1, "c0": 4, "r1": 2, "c1": 7, "water": "act40side:MT_Courtyard_water", "surface_z": 0.14, "basin_depth": 0.55}
        ]
        proj["stacked_mechanics"] = ["act47side", "act25side"]
        # Layer 2: explicit camera + region + director rule (runtime tile mutation + visual layer toggle)
        proj["components"]["camera"] = {"type": "scripted_move", "origin_offset": [0.0, 0.0, 0.0], "move_time": 1.5}
        proj["regions"] = {"collapse_zone": {"rects": [[3, 5, 3, 5]], "tiles": []}}
        proj["vars"] = {"phase": 1}
        proj["director"] = [
            {
                "id": "phase2_shift",
                "once": True,
                "on": {"event": "time", "at": 8.0},
                "if": [{"var": "phase", "op": "eq", "value": 1}],
                "do": [
                    {"action": "tile.set_tile_type", "region": "collapse_zone", "tile_key": "tile_hole"},
                    {"action": "visual_layer.set_active", "layer": "phase2_decor", "visible": True},
                    {"action": "var.set", "key": "phase", "value": 2},
                ],
            }
        ]
        # Layer 3: custom enemy overrides + route with checkpoints + wave + level_options
        proj["level_options"] = {
            "initialCost": 25,
            "maxCost": 99,
            "maxLifePoint": 5,
            "characterLimit": 10,
            "moveMultiplier": 0.6,
        }
        proj["enemies"] = [
            {
                "id": "enemy_1007_slime",
                "level": 1,
                "overrides": {"maxHp": 6500, "atk": 320, "moveSpeed": 1.15, "lifePointReduce": 2},
            }
        ]
        proj["routes"] = [
            {
                "motionMode": 0,
                "startPosition": {"row": 4, "col": 10},
                "endPosition": {"row": 4, "col": 1},
                "checkpoints": [
                    {"type": 0, "time": 0.0, "position": {"row": 4, "col": 5}},
                    {"type": 1, "time": 2.0, "position": {"row": 4, "col": 5}},
                ],
                "allowDiagonalMove": True,
            }
        ]
        proj["waves"] = [
            {
                "preDelay": 1.0,
                "postDelay": 0.0,
                "fragments": [
                    {
                        "preDelay": 0.0,
                        "actions": [
                            {
                                "actionType": 0,
                                "key": "enemy_1007_slime",
                                "count": 4,
                                "preDelay": 0.5,
                                "interval": 2.0,
                                "routeIndex": 0,
                                "autoPreviewRoute": True,
                            }
                        ],
                    }
                ],
            }
        ]

        st, save_res = _http_json(
            f"{base}/api/projects/save",
            method="POST",
            payload={"name": "demo_arena", "project": proj},
        )
        assert st == 200 and save_res["ok"] is True

        st, load_res = _http_json(f"{base}/api/projects/demo_arena")
        assert st == 200 and load_res["project"]["name"] == "demo_arena"

        st, comp_res = _http_json(
            f"{base}/api/projects/compile",
            method="POST",
            payload={"project": proj},
        )
        assert st == 200 and comp_res["ok"] is True and comp_res["warnings"] == [], f"Compile warnings: {comp_res['warnings']}"
        assert comp_res["topology_hash"] and comp_res["visual_hash"]

        # Fast in-memory POST /api/projects/validate endpoint
        st, val_res = _http_json(
            f"{base}/api/projects/validate",
            method="POST",
            payload={"project": proj},
        )
        assert st == 200 and val_res["ok"] is True and val_res["errors"] == [] and val_res["warnings"] == []
        assert val_res["topology_hash"] == comp_res["topology_hash"]
        assert val_res["visual_hash"] == comp_res["visual_hash"]
        assert val_res["active_affix_count"] == 0 and val_res["total_score"] == 0.0

        # HTTP POST /api/projects/validate + /api/play/launch with difficulty & selected_affix_ids
        af_http_proj = json.loads(json.dumps(proj))
        af_http_proj["affixes"] = [
            {
                "id": "af_c",
                "name": "突袭测试",
                "enabled": True,
                "scope": "challenge",
                "score": 1,
                "runes": [{"key": "global_lifepoint", "blackboard": {"value": 1}}],
            },
            {
                "id": "af_o",
                "name": "可选合约",
                "enabled": False,
                "scope": "optional",
                "score": 2.5,
                "mutex_group": "m1",
                "essential": True,
                "runes": [{"key": "enemy_attribute_mul", "blackboard": {"max_hp": 1.5}}],
            },
        ]
        st, val_af = _http_json(
            f"{base}/api/projects/validate",
            method="POST",
            payload={"project": af_http_proj, "difficulty": "FOUR_STAR", "selected_affix_ids": ["af_o"]},
        )
        assert st == 200 and val_af["ok"] is True and val_af["active_affix_count"] == 2 and val_af["total_score"] == 3.5
        assert val_af["topology_hash"] == comp_res["topology_hash"], "Pure combat affixes must keep topology_hash invariant!"

        st, play_ok = _http_json(
            f"{base}/api/play/launch",
            method="POST",
            payload={
                "mode": "validate_dry_run",
                "project": af_http_proj,
                "difficulty": "FOUR_STAR",
                "selected_affix_ids": ["af_o"],
                "squad": [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
            },
        )
        assert st == 200 and play_ok["ok"] is True and play_ok["target"] == "project"
        assert play_ok["difficulty"] == "FOUR_STAR"
        assert play_ok["active_affix_count"] == 2 and play_ok["total_score"] == 3.5

        try:
            _http_json(
                f"{base}/api/play/launch",
                method="POST",
                payload={
                    "mode": "validate_dry_run",
                    "project": af_http_proj,
                    "difficulty": "NORMAL",
                    "selected_affix_ids": [],
                    "squad": [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
                },
            )
            raise AssertionError("Expected HTTP 400 when essential mutex group is unselected")
        except urllib.error.HTTPError as err:
            assert err.code == 400, f"Expected 400, got {err.code}"

        # Multi-target /api/play/launch: target="official" + target="crisis"
        squad_one = [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}]
        st, play_off = _http_json(
            f"{base}/api/play/launch",
            method="POST",
            payload={
                "mode": "validate_dry_run",
                "target": "official",
                "stage_id": "1-7",
                "difficulty": "FOUR_STAR",
                "squad": squad_one,
            },
        )
        assert st == 200 and play_off["ok"] is True and play_off["target"] == "official"
        assert play_off["difficulty"] == "FOUR_STAR" and play_off["stage"]["stage_id"] == "main_01-07#f#"
        assert play_off["total_score"] == 0.0 and play_off["active_affix_count"] == 0

        st, play_crisis = _http_json(
            f"{base}/api/play/launch",
            method="POST",
            payload={
                "mode": "validate_dry_run",
                "target": "crisis",
                "stage_id": "level_recalrune_01-01",
                "selected_affix_ids": ["enemy_leveltype_attribute_a", "enemy_patrt_5", "enemy_sotiab_3"],
                "squad": squad_one,
            },
        )
        assert st == 200 and play_crisis["ok"] is True and play_crisis["target"] == "crisis"
        assert play_crisis["total_score"] == 8.0 and play_crisis["active_affix_count"] == 4
        assert play_crisis["rune_package_count"] == 4
        assert play_crisis["stage"]["level_id"] == "Obt/Recalrune/level_recalrune_01-01"

        # Crisis mutex conflict -> HTTP 400
        try:
            _http_json(
                f"{base}/api/play/launch",
                method="POST",
                payload={
                    "mode": "validate_dry_run",
                    "target": "crisis",
                    "stage_id": "level_recalrune_01-01",
                    "selected_affix_ids": ["enemy_leveltype_attribute_a", "enemy_sotiab_2", "enemy_sotiab_3"],
                    "squad": squad_one,
                },
            )
            raise AssertionError("Expected HTTP 400 on crisis mutex_group conflict")
        except urllib.error.HTTPError as err:
            assert err.code == 400, f"Expected 400, got {err.code}"

        # Crisis missing essential fork -> HTTP 400
        try:
            _http_json(
                f"{base}/api/play/launch",
                method="POST",
                payload={
                    "mode": "validate_dry_run",
                    "target": "crisis",
                    "stage_id": "level_recalrune_01-01",
                    "selected_affix_ids": ["enemy_patrt_5"],
                    "squad": squad_one,
                },
            )
            raise AssertionError("Expected HTTP 400 when crisis essential fork is missing")
        except urllib.error.HTTPError as err:
            assert err.code == 400, f"Expected 400, got {err.code}"

        bad_proj = json.loads(json.dumps(proj))
        bad_proj["theme_id"] = "nonexistent_theme_xyz"
        st, bad_val = _http_json(
            f"{base}/api/projects/validate",
            method="POST",
            payload={"project": bad_proj},
        )
        assert st == 200 and bad_val["ok"] is False and len(bad_val["errors"]) == 1
        mc = comp_res["map_config"]
        cl = comp_res["custom_level"]
        assert mc["per_cell_ground_graphics"] is True
        assert "act40side" in mc["surfaces"]["lowland_road"]["texture_path"]
        assert "tile_road" not in (mc.get("tile_key_styles") or {}), (
            "Global surface_overrides['lowland_road'] must clear shadowed tile_key_styles['tile_road']!"
        )
        # Verify template:waterfront has recessed tile_deepwater cells & compiles cleanly with 0 warnings
        st, wf_load = _http_json(f"{base}/api/projects/template:waterfront")
        assert st == 200 and wf_load["ok"] is True
        wf_proj = wf_load["project"]
        assert sum(1 for t in wf_proj["tiles"] if t["tile_key"] == "tile_deepwater") >= 8
        st, wf_comp = _http_json(f"{base}/api/projects/compile", method="POST", payload={"project": wf_proj})
        assert st == 200 and wf_comp["ok"] is True and wf_comp["warnings"] == [], wf_comp["warnings"]
        assert any(
            ov.get("row") == 4 and ov.get("col") == 4 and "act25side" in ((ov.get("surface") or {}).get("texture_path") or "")
            for ov in (mc.get("cell_overrides") or [])
        ), "Per-cell tile_surface_overrides not compiled into cell_overrides!"
        assert any(
            ly.get("name") == "phase2_decor" and len(ly.get("props") or []) == 1
            for ly in (mc.get("visual_layers") or [])
        ), "Prop with layer was not routed into visual_layers!"
        assert len(mc.get("director") or []) == 1 and mc["director"][0]["id"] == "phase2_shift"
        assert cl["options"]["initialCost"] == 25 and cl["options"]["maxLifePoint"] == 5
        slime_ref = next(r for r in cl["enemyDbRefs"] if r["id"] == "enemy_1007_slime")
        assert slime_ref["level"] == 1
        assert slime_ref["overwrittenData"]["attributes"]["maxHp"]["m_value"] == 6500
        assert slime_ref["overwrittenData"]["lifePointReduce"]["m_value"] == 2
        assert len(cl["routes"]) == 1 and len(cl["routes"][0]["checkpoints"]) == 2
        assert len(cl["waves"]) == 1 and cl["waves"][0]["fragments"][0]["actions"][0]["count"] == 4

        st, exp_res = _http_json(
            f"{base}/api/projects/export_bundle",
            method="POST",
            payload={"name": "demo_arena_bundle", "project": proj},
        )
        assert st == 200 and exp_res["ok"] is True and exp_res["warnings"] == []
        bundle_dir = Path(exp_res["bundle_dir"])
        assert (bundle_dir / "map_config.json").is_file() and (bundle_dir / "custom_level.json").is_file()
        assert CustomMapBuilder.from_config_file(bundle_dir / "map_config.json").validate(check_files=True) == []
        print(
            f"  [PASS] 4-Layer Projects CRUD, import_stage('GA-2') 11x7 + L3 routes/waves, "
            f"cross-theme surfaces + L2 director + L3 overrides compile, "
            f"export_bundle ({len(exp_res['files'])} files, 0 warnings)"
        )

        # 3. Live Unity Render + <1s Hot-Reload + 30Hz Playtest + Clean Teardown
        if not skip_live:
            # Build clean live arena (with functional tiles, zero planar-mirror double-pass overhead so Lavapipe runs <1s)
            st, live_new = _http_json(
                f"{base}/api/projects/new",
                method="POST",
                payload={"width": 12, "height": 8, "theme_id": "act16side", "include_mechanics": False, "name": "live_hot"},
            )
            live_proj = live_new["project"]
            ltmap = {(t["row"], t["col"]): t for t in live_proj["tiles"]}
            ltmap[(4, 3)]["tile_key"] = "tile_healing"
            ltmap[(4, 6)]["tile_key"] = "tile_telin"
            ltmap[(3, 6)]["tile_key"] = "tile_telout"
            ltmap[(3, 4)]["tile_key"] = "tile_grass"
            ltmap[(2, 5)]["tile_key"] = "tile_hole"
            live_proj["tiles"] = list(ltmap.values())
            live_proj["surface_overrides"] = {
                "lowland_road": {"theme_id": "act40side", "slot": "lowland_road"},
            }
            live_proj["regions"] = {"mid_tile": {"rects": [[4, 5, 4, 5]], "tiles": []}}
            live_proj["director"] = [
                {
                    "id": "open_pit_late",
                    "once": True,
                    "on": {"event": "time", "at": 15.0},
                    "do": [{"action": "tile.set_tile_type", "region": "mid_tile", "tile_key": "tile_hole"}],
                }
            ]
            live_proj["enemies"] = [
                {"id": "enemy_1007_slime", "level": 0, "overrides": {"maxHp": 4000}}
            ]
            live_proj["routes"] = [
                {
                    "motionMode": 0,
                    "startPosition": {"row": 4, "col": 10},
                    "endPosition": {"row": 4, "col": 1},
                    "checkpoints": [{"type": 0, "time": 0.0, "position": {"row": 4, "col": 5}}],
                    "allowDiagonalMove": True,
                }
            ]
            live_proj["waves"] = [
                {
                    "preDelay": 0.5,
                    "postDelay": 0.0,
                    "fragments": [
                        {
                            "preDelay": 0.0,
                            "actions": [
                                {
                                    "actionType": 0,
                                    "key": "enemy_1007_slime",
                                    "count": 3,
                                    "preDelay": 0.2,
                                    "interval": 1.5,
                                    "routeIndex": 0,
                                    "autoPreviewRoute": True,
                                }
                            ],
                        }
                    ],
                }
            ]
            live_proj["traps"] = [{"trap_id": "trap_001_crate", "row": 4, "col": 8, "direction": "LEFT"}]
            live_proj["lighting"] = {"mood": "daylight_crisp"}

            # 3a. Initial full_reload
            st, r1 = _http_json(f"{base}/api/preview/render", method="POST", payload={"project": live_proj})
            assert st == 200 and r1["ok"] is True and r1["errors"] == [], f"Initial render failed: {r1}"
            assert r1["mode"] == "full_reload"
            st, ct, png_day = _http_bytes(f"{base}{r1['png_url']}")
            assert st == 200 and "image/png" in ct and len(png_day) > 20_000
            im_day = Image.open(io.BytesIO(png_day))
            assert im_day.size[0] == 1280 and im_day.size[1] >= 680

            # 3b. <1s Hot-Reload #1 (tweak lighting to neon_night + add warm/cool point lamps — topology unchanged!)
            night_proj = json.loads(json.dumps(live_proj))
            night_proj["lighting"] = {"mood": "neon_night"}
            night_proj["lights"] = [
                {"kind": "point", "row": 4, "col": 4, "color": [1.0, 0.55, 0.2], "intensity": 3.5, "range": 7.5, "height": 2.0},
                {"kind": "point", "row": 4, "col": 8, "color": [0.2, 0.75, 1.0], "intensity": 3.5, "range": 7.5, "height": 2.0},
            ]
            st, r2 = _http_json(f"{base}/api/preview/render", method="POST", payload={"project": night_proj})
            assert st == 200 and r2["ok"] is True and r2["errors"] == [], f"Hot-reload failed: {r2}"
            assert r2["mode"] == "hot_reload", f"Expected hot_reload, got {r2['mode']}"
            st, ct, png_night = _http_bytes(f"{base}{r2['png_url']}")
            assert st == 200 and "image/png" in ct and len(png_night) > 20_000
            mae_day_night = _png_mae(png_day, png_night)

            # 3c. <1s Hot-Reload #2 (golden_sunset) to measure steady-state hot-reload latency
            sunset_proj = json.loads(json.dumps(live_proj))
            sunset_proj["lighting"] = {"mood": "golden_sunset"}
            st, r3 = _http_json(f"{base}/api/preview/render", method="POST", payload={"project": sunset_proj})
            assert st == 200 and r3["ok"] is True and r3["mode"] == "hot_reload" and r3["errors"] == []
            st, _ct, png_sunset = _http_bytes(f"{base}{r3['png_url']}")
            mae_night_sunset = _png_mae(png_night, png_sunset)

            print(
                f"  [PASS] Live Hot-Reload: full={r1['total_ms']}ms | "
                f"hot#1(neon_night) build={r2['build_ms']}ms total={r2['total_ms']}ms (MAE={mae_day_night}) | "
                f"hot#2(golden_sunset) build={r3['build_ms']}ms total={r3['total_ms']}ms (MAE={mae_night_sunset})"
            )
            assert mae_day_night > 12.0, f"Expected large daylight->neon_night visual change, got MAE={mae_day_night}"
            assert mae_night_sunset > 10.0, f"Expected large neon_night->golden_sunset visual change, got MAE={mae_night_sunset}"
            assert r2["build_ms"] < 1000.0 and r3["build_ms"] < 1000.0, (
                f"Expected C++ hot-reload build_ms < 1000ms, got {r2['build_ms']}ms / {r3['build_ms']}ms"
            )
            assert min(r2["total_ms"], r3["total_ms"]) < 2500.0, (
                f"Expected fast total hot-reload < 2500ms on software Vulkan, got {r2['total_ms']}ms / {r3['total_ms']}ms"
            )

            # 3d. Live 30Hz Playtest
            st, pt = _http_json(
                f"{base}/api/preview/playtest",
                method="POST",
                payload={"project": live_proj, "deploy_op": "char_180_amgoat", "deploy_dir": "RIGHT", "frames": 60},
            )
            assert st == 200 and pt["ok"] is True and pt["mode"] == "playtest" and pt["errors"] == []
            assert pt["deployed"] is not None and pt["state"]["chars_count"] >= 1
            st, _ct, png_play = _http_bytes(f"{base}{pt['png_url']}")
            assert st == 200 and len(png_play) > 20_000
            print(
                f"  [PASS] Live 30Hz Playtest: frame={pt['state']['frame']} deployed={pt['deployed']} "
                f"chars={pt['state']['chars_count']} enemies={pt['state']['enemies_count']} ({pt['total_ms']}ms)"
            )

            if save_renders_dir is not None:
                save_renders_dir.mkdir(parents=True, exist_ok=True)
                (save_renders_dir / "editor_hot_daylight.png").write_bytes(png_day)
                (save_renders_dir / "editor_hot_neon_night.png").write_bytes(png_night)
                (save_renders_dir / "editor_hot_sunset.png").write_bytes(png_sunset)
                (save_renders_dir / "editor_playtest.png").write_bytes(png_play)

            # 3e. Explicit stop & teardown verification
            st, stop_res = _http_json(f"{base}/api/preview/stop", method="POST", payload={})
            assert st == 200 and stop_res["ok"] is True and stop_res["warm_active"] is False
            remaining = [w for w in list_warm_players() if str(w.get("key") or "").startswith(slot)]
            assert not remaining, f"Warm editor players still alive after stop: {remaining}"
            print(f"  [PASS] Clean Stop: warm_active=False, remaining '{slot}' players=0")
        else:
            print("  [SKIP] Live Unity hot-reload & playtest skipped (--skip-live)")
    finally:
        srv.editor_state.preview_jobs.shutdown()
        srv.shutdown()
        srv.server_close()
        if TMP_TEST_DIR.exists():
            shutil.rmtree(TMP_TEST_DIR, ignore_errors=True)

    print(f"\nALL PHASE B MAP EDITOR TESTS PASSED in {time.monotonic() - t0:.2f}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase B Map Editor API & Live Hot-Reload Tests")
    parser.add_argument("--skip-live", action="store_true", help="Skip live Wine/Unity rendering tests")
    parser.add_argument("--slot", default="sw_editor", help="Warm slot name (default: sw_editor)")
    parser.add_argument("--save-renders", default=None, help="Optional dir to save hot-reload verification PNGs")
    args = parser.parse_args(argv)
    run_tests(
        skip_live=args.skip_live,
        save_renders_dir=Path(args.save_renders) if args.save_renders else None,
        slot=args.slot,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
