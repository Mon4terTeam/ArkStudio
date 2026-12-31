#!/usr/bin/env python3
"""Unit tests for ``map_editor.squad_catalog`` (operator catalog, manifest merger, HTTP router/dispatcher)."""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from map_editor.project import CompiledProject, compile_project, new_project  # noqa: E402
from map_editor.squad_catalog import (  # noqa: E402
    ARK_BATTLE_ROOT,
    DEFAULT_MERGED_MANIFESTS_DIR,
    PlaySessionLauncher,
    SquadHttpDispatcher,
    _collect_manifest_relative_paths,
    get_crisis_stages,
    get_operator_catalog,
    list_custom_operators,
    list_official_operators,
    merge_explicit_manifests,
    resolve_custom_asset_file,
)


class TestSquadCatalog(unittest.TestCase):
    def test_list_official_operators(self) -> None:
        ops = list_official_operators()
        self.assertGreaterEqual(len(ops), 300, f"Expected 300+ official operators, got {len(ops)}")
        by_id = {o["id"]: o for o in ops}

        # Verify key playable operators with Chinese names, professions, rarities, skills
        wisdel = by_id.get("char_1035_wisdel")
        self.assertIsNotNone(wisdel)
        assert wisdel is not None
        self.assertEqual(wisdel["name"], "维什戴尔")
        self.assertEqual(wisdel["profession"], "SNIPER")
        self.assertEqual(wisdel["profession_cn"], "狙击")
        self.assertEqual(wisdel["rarity"], 6)
        self.assertEqual(wisdel["max_evolve"], 2)
        self.assertEqual(len(wisdel["skills"]), 3)
        self.assertEqual(wisdel["skills"][2]["name"], "爆裂黎明")
        self.assertFalse(wisdel["is_custom"])

        svash2 = by_id.get("char_1045_svash2")
        self.assertIsNotNone(svash2)
        assert svash2 is not None
        self.assertEqual(svash2["name"], "凛御银灰")
        self.assertEqual(svash2["profession"], "PIONEER")
        self.assertEqual(svash2["profession_cn"], "先锋")

        # Tokens/traps/unobtainable must be excluded
        for cid in by_id:
            self.assertTrue(cid.startswith("char_"), f"Non-char leaked: {cid}")
        self.assertNotIn("char_504_rguard", by_id)

        # Limit parameter
        top5 = list_official_operators(limit=5)
        self.assertEqual(len(top5), 5)

    def test_list_custom_operators_and_asset_security(self) -> None:
        customs = list_custom_operators()
        ids = {c["id"] for c in customs}
        self.assertIn("char_krst", ids)
        self.assertIn("char_custom_ember_cantor", ids)

        # Deduplicated cleanly by (id, manifest_path)
        pairs = [(c["id"], c["manifest_path"]) for c in customs]
        self.assertEqual(len(pairs), len(set(pairs)))

        # Standalone manifests are prioritized first
        krst_entries = [c for c in customs if c["id"] == "char_krst"]
        self.assertGreaterEqual(len(krst_entries), 1)
        first_krst = krst_entries[0]
        self.assertEqual(first_krst["name"], "克里斯滕")
        self.assertEqual(first_krst["profession"], "CASTER")
        self.assertEqual(first_krst["profession_cn"], "术师")
        self.assertTrue(first_krst["is_custom"])
        self.assertTrue(first_krst["manifest_path"].endswith("char_krst/char_krst.manifest.json"))
        self.assertIsNotNone(first_krst["icon_url"])
        self.assertGreaterEqual(len(first_krst["skills"]), 2)

        # Asset resolution succeeds for valid relative path
        resolved_avatar = resolve_custom_asset_file(first_krst["manifest_path"], first_krst["avatar_file"])
        self.assertTrue(resolved_avatar.is_file())

        # Strict path-traversal protection outside custom_units root
        with self.assertRaises(PermissionError):
            resolve_custom_asset_file(first_krst["manifest_path"], "../../../../etc/passwd")
        with self.assertRaises(PermissionError):
            resolve_custom_asset_file(first_krst["manifest_path"], "/etc/passwd")
        with self.assertRaises(PermissionError):
            resolve_custom_asset_file("ark-battle/pyproject.toml", "pyproject.toml")

    def test_merge_explicit_manifests(self) -> None:
        out_dir = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "editor_merged_manifests_test").resolve()
        self.addCleanup(lambda: shutil.rmtree(out_dir, ignore_errors=True))

        # 0 paths -> None
        self.assertIsNone(merge_explicit_manifests([], out_dir=out_dir))

        # 1 path with no requires -> exact resolved path (zero-copy passthrough)
        p_krst = "ark-battle/custom_units/exports/char_krst/char_krst.manifest.json"
        p_cantor = "ark-battle/custom_units/exports/char_custom_ember_cantor/char_custom_ember_cantor.manifest.json"
        p_boss = "ark-battle/custom_units/exports/boss_leizi2/boss_leizi2.manifest.json"

        single_plain = merge_explicit_manifests([p_cantor], out_dir=out_dir)
        self.assertIsNotNone(single_plain)
        assert single_plain is not None
        self.assertTrue(single_plain.as_posix().endswith("char_custom_ember_cantor/char_custom_ember_cantor.manifest.json"))

        # 1 path declaring requires=["mech.disorder_ep"] -> auto-pulls shared disorder mechanic pack!
        single_krst = merge_explicit_manifests([p_krst], out_dir=out_dir)
        self.assertIsNotNone(single_krst)
        assert single_krst is not None
        krst_doc = json.loads(single_krst.read_text(encoding="utf-8"))
        self.assertEqual([ce["key"] for ce in krst_doc["custom_elements"]], ["disorder"])
        self.assertIn("mech_disorder_ep", [s["id"] for s in krst_doc["scripts"]])

        # 2+ manifests -> merged cleanly in tmp_qa with EVERY rewritten relative path existing on disk
        merged_2 = merge_explicit_manifests([p_krst, p_cantor], out_dir=out_dir)
        self.assertIsNotNone(merged_2)
        assert merged_2 is not None
        self.assertTrue(merged_2.is_file())
        self.assertTrue(merged_2.is_relative_to(out_dir))
        self.assertFalse(str(merged_2).startswith("/tmp"))

        doc2 = json.loads(merged_2.read_text(encoding="utf-8"))
        self.assertEqual(doc2["schema"], "ark-custom-manifest-v2")
        op_ids_2 = [o["id"] for o in doc2["operators"]]
        self.assertEqual(op_ids_2, ["char_krst", "char_custom_ember_cantor"])
        self.assertEqual([s["id"] for s in doc2["scripts"]], ["mech_disorder_ep", "char_krst", "char_custom_ember_cantor"])
        for sc in doc2["scripts"]:
            self.assertTrue(sc["source"].strip().startswith("(() =>"), f"Expected IIFE wrap on {sc['id']}")

        refs_2 = _collect_manifest_relative_paths(doc2, merged_2.parent)
        self.assertGreater(len(refs_2), 5)
        for label, abs_p in refs_2:
            self.assertTrue(abs_p.is_file(), f"Broken rewritten path for {label}: {abs_p}")

        # 3 manifests (boss + custom ops) with skill selection & operator filter
        merged_3 = merge_explicit_manifests(
            [p_boss, p_krst, p_cantor],
            out_dir=out_dir,
            selected_operator_skills={"char_krst": 2},
            only_operator_ids={"char_krst"},
        )
        self.assertIsNotNone(merged_3)
        assert merged_3 is not None
        doc3 = json.loads(merged_3.read_text(encoding="utf-8"))
        self.assertEqual([o["id"] for o in doc3["operators"]], ["char_krst"])
        self.assertEqual(doc3["operators"][0]["selected_skill_slot"], 2)
        self.assertIn("enemy_boss_leizi2", [e["id"] for e in doc3["enemies"]])
        self.assertIn("disorder", [ce["key"] for ce in doc3["custom_elements"]])
        for label, abs_p in _collect_manifest_relative_paths(doc3, merged_3.parent):
            self.assertTrue(abs_p.is_file(), f"Broken rewritten path in 3-way merge for {label}: {abs_p}")

    def test_dispatcher_and_http_endpoints(self) -> None:
        proj = new_project(width=12, height=8, theme_id="act16side", name="unit_test_stage")
        self.assertIsInstance(compile_project(proj), CompiledProject)
        launcher = PlaySessionLauncher(merged_manifests_dir=DEFAULT_MERGED_MANIFESTS_DIR)
        dispatcher = SquadHttpDispatcher(
            get_project_fn=lambda: proj,
            compile_project_fn=compile_project,
            launcher=launcher,
        )

        # Mount on a live loopback stdlib ThreadingHTTPServer (same transport as server.py)
        class _TestHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_bytes(self, data: bytes, ctype: str, *, status: int = 200, cache_control: str = "no-store") -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", cache_control)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if not dispatcher.try_handle_stdlib(self, "GET", parsed.path, parse_qs(parsed.query)):
                    self._send_bytes(b'{"error":"not found"}', "application/json", status=404)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
                if not dispatcher.try_handle_stdlib(self, "POST", parsed.path, parse_qs(parsed.query), body):
                    self._send_bytes(b'{"error":"not found"}', "application/json", status=404)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"

            # 1. GET /api/operators
            with urlopen(f"{base}/api/operators?source=all") as resp:
                self.assertEqual(resp.status, 200)
                cat = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(len(cat["official"]), 300)
            self.assertGreaterEqual(len(cat["custom"]), 2)
            self.assertEqual(len(cat["professions"]), 8)

            # 2. GET /api/operators/custom-asset (valid PNG)
            krst = next(c for c in cat["custom"] if c["id"] == "char_krst")
            with urlopen(f"{base}{krst['icon_url']}") as resp:
                self.assertEqual(resp.status, 200)
                png_bytes = resp.read()
                self.assertTrue(png_bytes.startswith(b"\x89PNG"))

            # 3. GET /api/operators/avatar/{char_id} (official PNG via IconCache)
            with urlopen(f"{base}/api/operators/avatar/char_1035_wisdel") as resp:
                self.assertEqual(resp.status, 200)
                self.assertTrue(resp.read().startswith(b"\x89PNG"))

            # 4. GET /api/play/status
            with urlopen(f"{base}/api/play/status") as resp:
                self.assertEqual(resp.status, 200)
                st = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(st["running"])

            # 5. POST /api/play/launch (validate_dry_run with official + custom + explicit project manifest)
            launch_body = json.dumps(
                {
                    "mode": "validate_dry_run",
                    "project_custom_manifests": [
                        "ark-battle/custom_units/exports/boss_leizi2/boss_leizi2.manifest.json"
                    ],
                    "squad": [
                        {"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False},
                        {"id": "char_179_cgbird", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False},
                        {
                            "id": "char_krst",
                            "skill_slot": 1,
                            "evolve": 2,
                            "level": 90,
                            "is_custom": True,
                            "manifest_path": "ark-battle/custom_units/exports/char_krst/char_krst.manifest.json",
                        },
                        {
                            "id": "char_custom_ember_cantor",
                            "skill_slot": 3,
                            "evolve": 2,
                            "level": 90,
                            "is_custom": True,
                            "manifest_path": "ark-battle/custom_units/exports/char_custom_ember_cantor/char_custom_ember_cantor.manifest.json",
                        },
                    ],
                }
            ).encode("utf-8")
            req = Request(f"{base}/api/play/launch", data=launch_body, headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 200)
                res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(res["ok"], f"Dry run failed: {res}")
            self.assertEqual(res["mode"], "validate_dry_run")
            self.assertEqual(res["operators"]["total"], 4)
            self.assertEqual(len(res["operators"]["official"]), 2)
            self.assertEqual(len(res["operators"]["custom"]), 2)
            self.assertIsNotNone(res["manifests"]["merged_path"])
            self.assertTrue(Path(res["manifests"]["merged_path"]).is_file())
            self.assertEqual(res["errors"], [])

            # 6. POST /api/play/stop (idempotent when stopped)
            req_stop = Request(f"{base}/api/play/stop", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req_stop) as resp:
                self.assertEqual(resp.status, 200)
                st2 = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(st2["running"])

            # 7. POST /api/play/launch with difficulty + selected_affix_ids + 400 error on invalid affixes
            affix_proj = new_project(width=12, height=8, theme_id="act16side", name="affix_launch_stage")
            affix_proj["affixes"] = [
                {
                    "id": "af_always",
                    "name": "常驻强化",
                    "enabled": True,
                    "scope": "always",
                    "score": 0,
                    "runes": [{"key": "enemy_attribute_mul", "blackboard": {"max_hp": 1.3}}],
                },
                {
                    "id": "af_chal",
                    "name": "突袭",
                    "enabled": True,
                    "scope": "challenge",
                    "score": 1,
                    "runes": [{"key": "global_lifepoint", "blackboard": {"value": 1}}],
                },
                {
                    "id": "af_opt_1",
                    "name": "合约1",
                    "enabled": False,
                    "scope": "optional",
                    "score": 2,
                    "mutex_group": "g1",
                    "essential": True,
                    "runes": [{"key": "global_cost_recovery_mul", "blackboard": {"scale": 2.0}}],
                },
                {
                    "id": "af_opt_2",
                    "name": "合约2",
                    "enabled": False,
                    "scope": "optional",
                    "score": 3,
                    "mutex_group": "g1",
                    "essential": True,
                    "runes": [{"key": "global_cost_recovery_mul", "blackboard": {"scale": 3.0}}],
                },
            ]
            squad_min = [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}]
            req_chal = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "project": affix_proj,
                    "squad": squad_min,
                    "difficulty": "FOUR_STAR",
                    "selected_affix_ids": ["af_opt_2"],
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req_chal) as resp:
                self.assertEqual(resp.status, 200)
                res_chal = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(res_chal["ok"], res_chal)
            self.assertEqual(res_chal["difficulty"], "FOUR_STAR")
            self.assertEqual(res_chal["active_affix_count"], 3)
            self.assertEqual(res_chal["total_score"], 4.0)
            self.assertEqual(res_chal["rune_package_count"], 3)

            # Conflicting mutex_group in selected_affix_ids MUST return HTTP 400!
            req_bad = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "project": affix_proj,
                    "squad": squad_min,
                    "difficulty": "NORMAL",
                    "selected_affix_ids": ["af_opt_1", "af_opt_2"],
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req_bad)
            self.assertEqual(ctx.exception.code, 400)

            # 8. GET /api/play/crisis_stages & POST /api/play/launch for official & crisis targets
            with urlopen(f"{base}/api/play/crisis_stages") as resp:
                self.assertEqual(resp.status, 200)
                c_doc = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(len(c_doc["stages"]), 56)
            recal_only = [s for s in c_doc["stages"] if s.get("era") == "recalrune"]
            self.assertEqual(len(recal_only), 8)
            self.assertEqual(sum(len(s["contracts"]) for s in recal_only), 164)
            self.assertEqual(sum(len(s["contracts"]) for s in c_doc["stages"]), 1808)

            # target="official" (code="GA-2", NORMAL + custom op)
            req_off = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "target": "official",
                    "stage_id": "GA-2",
                    "difficulty": "FOUR_STAR",
                    "squad": [
                        {"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False},
                        {
                            "id": "char_krst",
                            "skill_slot": 2,
                            "evolve": 2,
                            "level": 90,
                            "is_custom": True,
                            "manifest_path": "ark-battle/custom_units/exports/char_krst/char_krst.manifest.json",
                        },
                    ],
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req_off) as resp:
                self.assertEqual(resp.status, 200)
                res_off = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(res_off["ok"], res_off)
            self.assertEqual(res_off["target"], "official")
            self.assertEqual(res_off["difficulty"], "FOUR_STAR")
            self.assertEqual(res_off["stage"]["code"], "GA-2")
            self.assertEqual(res_off["operators"]["total"], 2)
            self.assertEqual(res_off["total_score"], 0.0)
            self.assertEqual(res_off["active_affix_count"], 0)

            # target="crisis" with valid selection (alias "recalRune_01-01" accepted too!)
            req_crisis = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "target": "crisis",
                    "stage_id": "recalRune_01-01",
                    "selected_affix_ids": [
                        "enemy_leveltype_attribute_b",
                        "enemy_patrt_5",
                        "enemy_sotiab_3",
                        "char_exclude_guard_2",
                    ],
                    "squad": squad_min,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req_crisis) as resp:
                self.assertEqual(resp.status, 200)
                res_crisis = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(res_crisis["ok"], res_crisis)
            self.assertEqual(res_crisis["target"], "crisis")
            self.assertEqual(res_crisis["difficulty"], "NORMAL")
            self.assertEqual(res_crisis["stage"]["stage_id"], "level_recalrune_01-01")
            self.assertEqual(res_crisis["stage"]["level_id"], "Obt/Recalrune/level_recalrune_01-01")
            self.assertEqual(res_crisis["total_score"], 10.0)
            self.assertEqual(res_crisis["active_affix_count"], 5)  # fixed base + 4 selected
            self.assertEqual(res_crisis["rune_package_count"], 5)
            self.assertIn("base", res_crisis["selected_contract_ids"])
            for pkg in res_crisis["rune_packages"]:
                self.assertEqual(set(pkg.keys()), {"id", "points", "mutexGroupKey", "description", "runes"})

            # Crisis mutex conflict -> HTTP 400!
            req_crisis_conflict = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "target": "crisis",
                    "stage_id": "level_recalrune_01-01",
                    "selected_affix_ids": ["enemy_leveltype_attribute_a", "char_groatk_2", "char_groatk_3"],
                    "squad": squad_min,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as ctx_cc:
                urlopen(req_crisis_conflict)
            self.assertEqual(ctx_cc.exception.code, 400)

            # Crisis missing essential fork -> HTTP 400!
            req_crisis_missing = Request(
                f"{base}/api/play/launch",
                data=json.dumps({
                    "mode": "validate_dry_run",
                    "target": "crisis",
                    "stage_id": "level_recalrune_01-01",
                    "selected_affix_ids": ["enemy_patrt_5"],
                    "squad": squad_min,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as ctx_cm:
                urlopen(req_crisis_missing)
            self.assertEqual(ctx_cm.exception.code, 400)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_catalog_filters(self) -> None:
        cat = get_operator_catalog(q="克里斯滕", source="custom")
        self.assertEqual(len(cat["official"]), 0)
        self.assertGreaterEqual(len(cat["custom"]), 1)
        self.assertTrue(all(o["id"] == "char_krst" for o in cat["custom"]))

        cat_med = get_operator_catalog(profession="MEDIC", rarity=6, source="official")
        self.assertGreaterEqual(len(cat_med["official"]), 3)
        self.assertTrue(all(o["profession"] == "MEDIC" and o["rarity"] == 6 for o in cat_med["official"]))

    def test_explicit_manifest_enforcement_and_official_only_boss_stage(self) -> None:
        out_dir = (ARK_BATTLE_ROOT / "state" / "tmp_qa" / "editor_merged_manifests_test2").resolve()
        self.addCleanup(lambda: shutil.rmtree(out_dir, ignore_errors=True))
        proj = new_project(width=12, height=8, theme_id="act16side", name="explicit_check")
        launcher = PlaySessionLauncher(merged_manifests_dir=out_dir)

        # Registered custom operator WITHOUT explicit manifest_path resolves via implicit unit pack ID
        # (and automatically pulls transitive mechanic dependency mech.disorder_ep)
        res_implicit = launcher.launch(
            project=proj,
            squad=[{"id": "char_krst", "skill_slot": 2, "is_custom": True}],
            compile_project_fn=compile_project,
            mode="validate_dry_run",
        )
        self.assertTrue(res_implicit["ok"], f"Expected implicit unit resolution to succeed: {res_implicit}")
        self.assertEqual([c["id"] for c in res_implicit["operators"]["custom"]], ["char_krst"])
        mp_imp = Path(res_implicit["manifests"]["merged_path"])
        doc_imp = json.loads(mp_imp.read_text(encoding="utf-8"))
        self.assertEqual([o["id"] for o in doc_imp["operators"]], ["char_krst"])
        self.assertEqual(doc_imp["operators"][0]["selected_skill_slot"], 2)
        self.assertIn("disorder", [ce["key"] for ce in doc_imp.get("custom_elements") or []])

        # Unregistered custom operator missing explicit manifest_path MUST still fail
        res_missing = launcher.launch(
            project=proj,
            squad=[{"id": "char_unregistered_custom_xyz", "skill_slot": 1, "is_custom": True}],
            compile_project_fn=compile_project,
            mode="validate_dry_run",
        )
        self.assertFalse(res_missing["ok"])
        self.assertTrue(any("manifest_path" in e for e in res_missing["errors"]))

        # Official-only squad on stage mounting boss_leizi2.manifest.json keeps boss but excludes unpicked custom ops
        res_boss_only = launcher.launch(
            project=proj,
            project_custom_manifests=[
                "ark-battle/custom_units/exports/boss_leizi2/boss_leizi2.manifest.json"
            ],
            squad=[{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
            compile_project_fn=compile_project,
            mode="validate_dry_run",
        )
        self.assertTrue(res_boss_only["ok"], f"Unexpected errors: {res_boss_only}")
        mp = Path(res_boss_only["manifests"]["merged_path"])
        doc = json.loads(mp.read_text(encoding="utf-8"))
        self.assertEqual(doc["operators"], [])
        self.assertIn("enemy_boss_leizi2", [e["id"] for e in doc["enemies"]])

        # playable_window with no X11/macOS display returns clean error without spawning subprocess
        if sys.platform != "win32":
            prev_disp = os.environ.pop("DISPLAY", None)
            try:
                res_nodisp = launcher.launch(
                    project=proj,
                    squad=[{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
                    compile_project_fn=compile_project,
                    mode="playable_window",
                    display="" if sys.platform == "darwin" else None,
                )
                self.assertFalse(res_nodisp["ok"])
                self.assertFalse(res_nodisp["display_available"])
                self.assertTrue(any("DISPLAY" in e for e in res_nodisp["errors"]))
                self.assertFalse(launcher.status()["running"])
            finally:
                if prev_disp is not None:
                    os.environ["DISPLAY"] = prev_disp

    def test_crisis_stage_compilation_and_validation_rules(self) -> None:
        stages = get_crisis_stages()
        self.assertEqual(len(stages), 56)
        recal_only = [s for s in stages if s.get("era") == "recalrune"]
        self.assertEqual(len(recal_only), 8)
        self.assertEqual(sum(len(s["contracts"]) for s in recal_only), 164)
        self.assertEqual(sum(len(s["contracts"]) for s in stages), 1808)

        launcher = PlaySessionLauncher(merged_manifests_dir=DEFAULT_MERGED_MANIFESTS_DIR)
        squad = [{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}]

        # Historical CC v1 permanent (黄铁峡谷) + CC v2 main (墨染书阁) launch & mutex validation!
        res_cc1 = launcher.launch(
            target="crisis",
            stage_id="level_rune_03-01",
            selected_affix_ids=["enemy_crowns_3", "global_lifepoint_1", "enemy_hp_3"],
            squad=squad,
            mode="validate_dry_run",
        )
        self.assertTrue(res_cc1["ok"], res_cc1)
        self.assertEqual(res_cc1["stage"]["level_id"], "obt/rune/level_rune_03-01")
        self.assertEqual(res_cc1["total_score"], 7.0)
        self.assertEqual(res_cc1["rune_package_count"], 3)

        # CC v1 mutex conflict (enemy_hp_1 + enemy_hp_3 share same mutex_group) raises ValueError
        with self.assertRaises(ValueError):
            launcher.launch(
                target="crisis",
                stage_id="level_rune_03-01",
                selected_affix_ids=["enemy_hp_1", "enemy_hp_3"],
                squad=squad,
                mode="validate_dry_run",
            )

        # CC v2 main (墨染书阁) stackable additive indicators stack cleanly; exclusive fork rejects conflict
        res_v2_5 = launcher.launch(
            target="crisis",
            stage_id="level_crisis_v2_05-01",
            selected_affix_ids=["enemy_atk_1", "enemy_atk_2", "ly_bookimmune_1"],
            squad=squad,
            mode="validate_dry_run",
        )
        self.assertTrue(res_v2_5["ok"], res_v2_5)
        self.assertEqual(res_v2_5["stage"]["level_id"], "obt/crisis/v2/level_crisis_v2_05-01")
        self.assertEqual(res_v2_5["rune_package_count"], 3)
        with self.assertRaises(ValueError):
            launcher.launch(
                target="crisis",
                stage_id="level_crisis_v2_05-01",
                selected_affix_ids=["global_costrecovery_1", "global_costrecovery_3"],
                squad=squad,
                mode="validate_dry_run",
            )

        # Valid compilation on 01-03 (has 3 essential fork groups: token_build, enemy_speed, enemy_silenceImmue)
        res_03 = launcher.launch(
            target="crisis",
            stage_id="level_recalrune_01-03",
            selected_affix_ids=["token_build_a", "enemy_speed_a", "enemy_silenceImmue_a"],
            squad=squad,
            mode="validate_dry_run",
        )
        self.assertTrue(res_03["ok"], res_03)
        self.assertEqual(res_03["target"], "crisis")
        self.assertEqual(res_03["active_affix_count"], 4)  # base + 3 forks
        self.assertEqual(res_03["total_score"], 0.0)

        # Missing one of the 3 essential forks raises ValueError
        with self.assertRaises(ValueError) as ctx_miss:
            launcher.launch(
                target="crisis",
                stage_id="level_recalrune_01-03",
                selected_affix_ids=["token_build_a", "enemy_speed_a"],
                squad=squad,
                mode="validate_dry_run",
            )
        self.assertIn("enemy_silenceImmue", str(ctx_miss.exception))

        # Both choices of an essential fork selected raises ValueError
        with self.assertRaises(ValueError) as ctx_dup:
            launcher.launch(
                target="crisis",
                stage_id="level_recalrune_01-01",
                selected_affix_ids=["enemy_leveltype_attribute_a", "enemy_leveltype_attribute_b"],
                squad=squad,
                mode="validate_dry_run",
            )
        self.assertIn("enemy_leveltype", str(ctx_dup.exception))

        # Unknown contract id raises ValueError
        with self.assertRaises(ValueError):
            launcher.launch(
                target="crisis",
                stage_id="level_recalrune_01-01",
                selected_affix_ids=["enemy_leveltype_attribute_a", "bogus_contract_xyz"],
                squad=squad,
                mode="validate_dry_run",
            )

        # Unknown stage_id raises ValueError
        with self.assertRaises(ValueError):
            launcher.launch(
                target="crisis",
                stage_id="nonexistent_crisis_stage",
                selected_affix_ids=[],
                squad=squad,
                mode="validate_dry_run",
            )

        # Official IS roguelike stage launches via target="official"
        res_rl = launcher.launch(
            target="official",
            stage_id="ro1_n_1_1",
            squad=squad,
            mode="validate_dry_run",
        )
        self.assertTrue(res_rl["ok"], res_rl)
        self.assertEqual(res_rl["target"], "official")
        self.assertEqual(res_rl["stage"]["level_id"], "Obt/Roguelike/RO1/level_rogue1_1-1")

    def test_operator_modules_trust_potential_and_is_battle_masters(self) -> None:
        ops = {o["id"]: o for o in list_official_operators()}
        kalts = ops["char_003_kalts"]
        mod_ids = [m["id"] for m in kalts["modules"]]
        self.assertIn("uniequip_002_kalts", mod_ids)
        self.assertIn("uniequip_003_kalts", mod_ids)
        self.assertIn("uniequip_004_kalts", mod_ids)
        isw_mod = next(m for m in kalts["modules"] if m["id"] == "uniequip_004_kalts")
        self.assertEqual(isw_mod["type_label"], "肉鸽α")
        self.assertTrue(isw_mod["is_special"])

        mcnist = ops["char_4230_mcnist"]
        self.assertEqual([b["id"] for b in mcnist["battle_masters"]], ["master_mcnist_2", "master_mcnist_3"])
        radian = ops["char_4195_radian"]
        self.assertEqual([b["id"] for b in radian["battle_masters"]], ["master_radian_6"])

        launcher = PlaySessionLauncher(merged_manifests_dir=DEFAULT_MERGED_MANIFESTS_DIR)
        res = launcher.launch(
            target="official",
            stage_id="1-7",
            mode="validate_dry_run",
            squad=[
                {
                    "id": "char_003_kalts",
                    "skill_slot": 3,
                    "evolve": 2,
                    "level": 90,
                    "potential": 6,
                    "favor_percent": 100,
                    "module_id": "uniequip_003_kalts",
                    "module_level": 3,
                    "is_custom": False,
                },
                {
                    "id": "char_4230_mcnist",
                    "skill_slot": 3,
                    "evolve": 2,
                    "level": 90,
                    "module_id": "uniequip_002_mcnist",
                    "module_level": 3,
                    "battle_masters": [
                        {"id": "master_mcnist_2", "level": 3},
                        {"id": "master_mcnist_3", "level": 2},
                    ],
                    "is_custom": False,
                },
            ],
        )
        self.assertTrue(res["ok"], res)
        off_by_id = {o["id"]: o for o in res["operators"]["official"]}
        self.assertEqual(off_by_id["char_003_kalts"]["module"], {"id": "uniequip_003_kalts", "level": 3})
        self.assertEqual(off_by_id["char_003_kalts"]["potential_rank"], 5)
        self.assertEqual(off_by_id["char_003_kalts"]["favor_battle_phase"], 50)
        self.assertEqual(
            off_by_id["char_4230_mcnist"]["battle_masters"],
            [{"id": "master_mcnist_2", "level": 3}, {"id": "master_mcnist_3", "level": 2}],
        )

        # Reject invalid module ID for operator
        bad_mod = launcher.launch(
            target="official",
            stage_id="1-7",
            mode="validate_dry_run",
            squad=[
                {
                    "id": "char_003_kalts",
                    "skill_slot": 3,
                    "evolve": 2,
                    "level": 90,
                    "module_id": "uniequip_002_mcnist",
                    "module_level": 3,
                    "is_custom": False,
                }
            ],
        )
        self.assertFalse(bad_mod["ok"])
        self.assertTrue(any("不支持模组" in e for e in bad_mod["errors"]))

        # Reject invalid battle mastery ID
        bad_bm = launcher.launch(
            target="official",
            stage_id="1-7",
            mode="validate_dry_run",
            squad=[
                {
                    "id": "char_4230_mcnist",
                    "skill_slot": 3,
                    "evolve": 2,
                    "level": 90,
                    "battle_masters": [{"id": "master_radian_6", "level": 3}],
                    "is_custom": False,
                }
            ],
        )
        self.assertFalse(bad_bm["ok"])
        self.assertTrue(any("不支持战斗精通" in e for e in bad_bm["errors"]))

        # Warn if below unlock level
        under_lv = launcher.launch(
            target="official",
            stage_id="1-7",
            mode="validate_dry_run",
            squad=[
                {
                    "id": "char_003_kalts",
                    "skill_slot": 3,
                    "evolve": 2,
                    "level": 1,
                    "module_id": "uniequip_003_kalts",
                    "module_level": 3,
                    "is_custom": False,
                }
            ],
        )
        self.assertTrue(under_lv["ok"], under_lv)
        self.assertTrue(any("解锁要求" in w for w in under_lv["warnings"]))


if __name__ == "__main__":
    unittest.main()
