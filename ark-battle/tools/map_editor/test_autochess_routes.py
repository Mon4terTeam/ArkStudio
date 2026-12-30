"""Unit tests for the Local AutoChess Web Launcher REST API (`routes/autochess_routes.py`)."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
import sys
import unittest

_TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from map_editor._paths import ensure_sys_paths

ensure_sys_paths()

from map_editor.routes.autochess_routes import handle_autochess_get, handle_autochess_post


class _FakeHandler:
    def __init__(self) -> None:
        self.status: int | None = None
        self.payload: dict | None = None

    def _send_json(self, payload, status=HTTPStatus.OK) -> None:
        self.status = int(status)
        self.payload = payload


class _FakeState:
    pass


class TestAutoChessRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.state = _FakeState()

    def test_get_catalog(self) -> None:
        h = _FakeHandler()
        handled = handle_autochess_get(h, self.state, "/api/autochess/catalog")
        self.assertTrue(handled)
        self.assertEqual(h.status, 200)
        assert h.payload is not None
        self.assertTrue(h.payload["ok"])
        self.assertEqual(h.payload["version_id"], "V3_1_1_102")
        ver_ids = [v["version_id"] for v in h.payload["versions"]]
        self.assertEqual(ver_ids, ["V3_1_1_102", "V3_1_1", "V3_1"])
        bonus_v311 = next(b for b in h.payload["bands"] if b["band_id"] == "band_bonus")
        self.assertEqual(bonus_v311["total_hp"], 18)

        # Query explicit V3_1_1 (1.0.1 平衡性1) and V3_1 (初版)
        h_mid = _FakeHandler()
        self.assertTrue(handle_autochess_get(h_mid, self.state, "/api/autochess/catalog", {"version_id": ["V3_1_1"]}))
        self.assertEqual(h_mid.status, 200)
        assert h_mid.payload is not None
        self.assertEqual(h_mid.payload["version_id"], "V3_1_1")

        h_old = _FakeHandler()
        self.assertTrue(handle_autochess_get(h_old, self.state, "/api/autochess/catalog", {"version_id": ["V3_1"]}))
        self.assertEqual(h_old.status, 200)
        assert h_old.payload is not None
        self.assertEqual(h_old.payload["version_id"], "V3_1")
        bonus_v31 = next(b for b in h_old.payload["bands"] if b["band_id"] == "band_bonus")
        self.assertEqual(bonus_v31["total_hp"], 24)

        # Unknown version -> 400
        h_bad = _FakeHandler()
        self.assertTrue(handle_autochess_get(h_bad, self.state, "/api/autochess/catalog", {"version_id": ["V9_9"]}))
        self.assertEqual(h_bad.status, 400)

        mode_ids = [m["mode_id"] for m in h.payload["modes"]]
        self.assertIn("mode_single_funny", mode_ids)
        self.assertIn("mode_single_1", mode_ids)
        stage_ids = [s["stage_id"] for s in h.payload["stages"]]
        self.assertIn("act3autochess_m01", stage_ids)
        self.assertGreaterEqual(len(h.payload["bands"]), 60)
        self.assertGreaterEqual(len(h.payload["bonds"]), 25)
        self.assertGreaterEqual(len(h.payload["presets"]), 3)

    def test_get_status_idle_and_stop_idempotent(self) -> None:
        h1 = _FakeHandler()
        self.assertTrue(handle_autochess_get(h1, self.state, "/api/autochess/status"))
        self.assertEqual(h1.status, 200)
        assert h1.payload is not None
        self.assertFalse(h1.payload["running"])
        self.assertIsNone(h1.payload["match"])

        h2 = _FakeHandler()
        self.assertTrue(handle_autochess_post(h2, self.state, "/api/autochess/stop", {}))
        self.assertEqual(h2.status, 200)
        assert h2.payload is not None
        self.assertFalse(h2.payload["running"])

    def test_launch_dry_run_valid_and_invalid(self) -> None:
        h_ok = _FakeHandler()
        handled = handle_autochess_post(
            h_ok,
            self.state,
            "/api/autochess/launch",
            {
                "version_id": "V3_1",
                "mode_id": "mode_single_funny",
                "stage_id": "act3autochess_m01",
                "band_id": "band_amiya",
                "seed": 777,
                "sandbox_overrides": {"enabled": True, "bonus_gold": 25},
                "rule_overrides": [{"name": "test_yan", "bond_layer_multipliers": {"yanShip": 2.0}}],
                "client_overrides": {"effect_buffs": {"bondeffect_yan_2": {"atk": 0.8}}},
                "dry_run": True,
            },
        )
        self.assertTrue(handled)
        self.assertEqual(h_ok.status, 200)
        assert h_ok.payload is not None
        self.assertTrue(h_ok.payload["ok"])
        self.assertTrue(h_ok.payload["dry_run"])
        self.assertEqual(h_ok.payload["version_id"], "V3_1")
        self.assertTrue(h_ok.payload["sandbox_enabled"])
        self.assertEqual(h_ok.payload["rule_override_count"], 1)
        self.assertTrue(h_ok.payload["has_client_overrides"])

        # Unknown mode -> 400
        h_bad = _FakeHandler()
        handle_autochess_post(
            h_bad,
            self.state,
            "/api/autochess/launch",
            {"mode_id": "nonexistent_mode", "dry_run": True},
        )
        self.assertEqual(h_bad.status, 400)
        assert h_bad.payload is not None
        self.assertFalse(h_bad.payload["ok"])

    def test_unrelated_routes_not_claimed(self) -> None:
        h = _FakeHandler()
        self.assertFalse(handle_autochess_get(h, self.state, "/api/health"))
        self.assertFalse(handle_autochess_post(h, self.state, "/api/play/launch", {}))

    def test_catalog_bounties_broadcasts_and_default_cultivate_wired(self) -> None:
        from arkbattle.autochess.catalog import AutoChessCatalog
        from arkbattle.autochess.server import AutoChessServerConfig

        cat = AutoChessCatalog.load()
        self.assertEqual(len(cat.bounty_enemy_keys), len(cat.enemy_gain_effects))
        self.assertEqual(cat.broadcast_id_codes.get("comment_golden_char"), 1)
        self.assertIn("enemy_9038_achest", cat.dynamic_enemy_keys)
        self.assertEqual(AutoChessServerConfig().default_cultivate_effect_id, "aceffect_char_4")


if __name__ == "__main__":
    unittest.main()
