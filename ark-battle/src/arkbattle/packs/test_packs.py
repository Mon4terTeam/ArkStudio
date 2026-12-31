"""Comprehensive tests for the unified `arkbattle.packs` (`ark-pack-v1`) subsystem & LaunchAssembler."""

from __future__ import annotations

from http import HTTPStatus
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

_ARK_BATTLE_ROOT = Path(__file__).resolve().parents[3]
_SRC_ROOT = _ARK_BATTLE_ROOT / "src"
_TOOLS_ROOT = _ARK_BATTLE_ROOT / "tools"
for _p in (str(_TOOLS_ROOT), str(_SRC_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from arkbattle.autochess.catalog import AutoChessCatalog
from arkbattle.autochess.launcher import build_autochess_battle_spec
from arkbattle.autochess.server import AutoChessServerConfig
from arkbattle.custom_ops.manifest_io import collect_manifest_asset_paths
from arkbattle.packs import (
    AssemblyRequest,
    LaunchAssembler,
    PackError,
    PackRegistry,
    load_pack_dict,
    load_pack_file,
)
from map_editor.play_launcher import PlaySessionLauncher
from map_editor.routes.autochess_routes import handle_autochess_post
from map_editor.routes.pack_routes import handle_pack_get, handle_pack_post


class _FakeHandler:
    def __init__(self) -> None:
        self.status: int | None = None
        self.payload: dict | None = None

    def _send_json(self, payload, status=HTTPStatus.OK) -> None:
        self.status = int(status)
        self.payload = payload


class _FakeState:
    pass


class TestPacksArchitecture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="ark_packs_test_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_dir, ignore_errors=True))

    def test_permissive_open_schema_and_unknown_namespaces(self) -> None:
        raw = {
            "schema": "ark-pack-v1",
            "id": "exp.roguelike.abyss_relic",
            "name": "深渊藏品实验包",
            "kind": "roguelike_relic",  # open custom kind
            "modes": ["roguelike", "future_coop"],  # open custom modes
            "requires": ["?mech.optional_nonexistent"],
            "custom_author_note": "preserved in extensions",  # unknown top-level field
            "contributions": {
                "roguelike_relics": {"relic_id": "rl_abyss_01", "atk_bonus": 0.25},  # unknown namespace
                "audio_banks": ["bgm_custom_abyss"],  # unknown namespace
            },
            "extensions": {"ui_badge": "experimental"},
        }
        pack = load_pack_dict(raw)
        self.assertEqual(pack.kind, "roguelike_relic")
        self.assertEqual(pack.extensions["ui_badge"], "experimental")
        self.assertEqual(pack.extensions["custom_author_note"], "preserved in extensions")
        self.assertTrue(pack.supports_mode("roguelike"))
        self.assertTrue(pack.supports_mode("future_coop"))
        self.assertFalse(pack.supports_mode("autochess"))

        reg = PackRegistry(roots=[], auto_discover=False)
        reg.register(pack)
        asm = LaunchAssembler(reg)
        res = asm.assemble(AssemblyRequest(mode="roguelike", pack_refs=[pack.id], out_dir=self.tmp_dir))
        self.assertTrue(res.ok, res.error_messages)
        self.assertEqual(len(res.warnings), 1)
        self.assertEqual(res.warnings[0].code, "missing_optional_dependency")
        self.assertEqual(
            res.extra_contributions["roguelike_relics"],
            [(pack.id, {"relic_id": "rl_abyss_01", "atk_bonus": 0.25})],
        )
        self.assertEqual(res.extra_contributions["audio_banks"], [(pack.id, ["bgm_custom_abyss"])])

    def test_script_source_file_containment_blocks_traversal(self) -> None:
        pack_dir = self.tmp_dir / "bad_pack"
        pack_dir.mkdir(parents=True)
        bad_file = pack_dir / "pack.json"
        bad_file.write_text(
            json.dumps(
                {
                    "schema": "ark-pack-v1",
                    "id": "bad.traversal",
                    "contributions": {
                        "manifest": {
                            "scripts": [{"id": "s", "source_file": "../../../../etc/passwd"}]
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(PackError):
            load_pack_file(bad_file)

    def test_disorder_ep_shared_dependency_and_isolation(self) -> None:
        reg = PackRegistry.default()
        self.assertEqual(reg.load_errors, [])
        asm = LaunchAssembler(reg)

        # 1. Normal stage / no disorder-dependent units -> mech.disorder_ep NOT mounted
        r_plain = asm.assemble(AssemblyRequest(mode="standard", pack_refs=[], out_dir=self.tmp_dir))
        self.assertTrue(r_plain.ok)
        self.assertEqual(r_plain.mount_plan.pack_ids, ())
        self.assertIsNone(r_plain.merged_manifest_path)

        r_cantor = asm.assemble(
            AssemblyRequest(mode="standard", pack_refs=["unit.char_custom_ember_cantor"], out_dir=self.tmp_dir)
        )
        self.assertTrue(r_cantor.ok)
        self.assertEqual(r_cantor.mount_plan.pack_ids, ("unit.char_custom_ember_cantor",))
        assert r_cantor.merged_manifest_doc is not None
        self.assertEqual(r_cantor.merged_manifest_doc["custom_elements"], [])

        # 2. Kristen alone -> auto-mounts mech.disorder_ep strictly before unit.char_krst
        r_krst = asm.assemble(
            AssemblyRequest(mode="standard", pack_refs=["unit.char_krst"], out_dir=self.tmp_dir)
        )
        self.assertTrue(r_krst.ok, r_krst.error_messages)
        self.assertEqual(r_krst.mount_plan.pack_ids, ("mech.disorder_ep", "unit.char_krst"))
        self.assertEqual(r_krst.mount_plan.auto_dependency_ids, ("mech.disorder_ep",))
        assert r_krst.merged_manifest_path is not None and r_krst.merged_manifest_doc is not None
        self.assertEqual([ce["key"] for ce in r_krst.merged_manifest_doc["custom_elements"]], ["disorder"])
        self.assertEqual([s["id"] for s in r_krst.merged_manifest_doc["scripts"]], ["mech_disorder_ep", "char_krst"])
        for label, abs_p in collect_manifest_asset_paths(r_krst.merged_manifest_doc, r_krst.merged_manifest_path.parent):
            self.assertTrue(abs_p.exists(), f"Missing asset for {label}: {abs_p}")

        # 3. Boss Leizi2 + Kristen together -> mech.disorder_ep mounted EXACTLY ONCE, zero conflict
        r_both = asm.assemble(
            AssemblyRequest(
                mode="standard",
                pack_refs=["unit.boss_leizi2", "unit.char_krst"],
                out_dir=self.tmp_dir,
            )
        )
        self.assertTrue(r_both.ok, r_both.error_messages)
        self.assertEqual(r_both.mount_plan.pack_ids, ("mech.disorder_ep", "unit.boss_leizi2", "unit.char_krst"))
        assert r_both.merged_manifest_doc is not None
        self.assertEqual([ce["key"] for ce in r_both.merged_manifest_doc["custom_elements"]], ["disorder"])
        script_ids = [s["id"] for s in r_both.merged_manifest_doc["scripts"]]
        self.assertEqual(script_ids.count("mech_disorder_ep"), 1)
        self.assertLess(script_ids.index("mech_disorder_ep"), script_ids.index("boss_leizi2_stage"))

        # 4. Capability reference (`provide:element:disorder`) resolves cleanly to mech.disorder_ep
        r_cap = asm.assemble(
            AssemblyRequest(mode="standard", pack_refs=["provide:element:disorder"], out_dir=self.tmp_dir)
        )
        self.assertTrue(r_cap.ok)
        self.assertEqual(r_cap.mount_plan.pack_ids, ("mech.disorder_ep",))

    def test_cycle_missing_mode_and_conflict_detection(self) -> None:
        reg = PackRegistry(roots=[], auto_discover=False)
        reg.register(load_pack_dict({"id": "cyc.a", "requires": ["cyc.b"]}))
        reg.register(load_pack_dict({"id": "cyc.b", "requires": ["cyc.a"]}))
        reg.register(load_pack_dict({"id": "need.missing", "requires": ["does.not.exist"]}))
        reg.register(load_pack_dict({"id": "ac.only", "modes": ["autochess"]}))
        reg.register(load_pack_dict({"id": "pair.x", "conflicts": ["pair.y"]}))
        reg.register(load_pack_dict({"id": "pair.y"}))

        # Semantic write conflict in manifest & autochess
        reg.register(
            load_pack_dict(
                {
                    "id": "elem.a",
                    "contributions": {
                        "manifest": {"custom_elements": [{"key": "frost_x", "enemy_break_damage": 3000}]}
                    },
                }
            )
        )
        reg.register(
            load_pack_dict(
                {
                    "id": "elem.b",
                    "contributions": {
                        "manifest": {"custom_elements": [{"key": "frost_x", "enemy_break_damage": 9000}]}
                    },
                }
            )
        )
        reg.register(
            load_pack_dict(
                {
                    "id": "elem.b_override",
                    "requires": ["elem.a"],
                    "overrides": ["elem.a"],
                    "contributions": {
                        "manifest": {"custom_elements": [{"key": "frost_x", "enemy_break_damage": 9000}]}
                    },
                }
            )
        )
        reg.register(
            load_pack_dict(
                {
                    "id": "ac.m1",
                    "modes": ["autochess"],
                    "contributions": {"autochess": {"client": {"bond_overrides": {"yanShip": {"activeCount": 2}}}}},
                }
            )
        )
        reg.register(
            load_pack_dict(
                {
                    "id": "ac.m2",
                    "modes": ["autochess"],
                    "contributions": {"autochess": {"client": {"bond_overrides": {"yanShip": {"activeCount": 4}}}}},
                }
            )
        )

        asm = LaunchAssembler(reg)

        p_cyc = asm.resolve(["cyc.a"])
        self.assertFalse(p_cyc.ok)
        self.assertTrue(any(e.code == "dependency_cycle" for e in p_cyc.errors))

        p_miss = asm.resolve(["need.missing"])
        self.assertFalse(p_miss.ok)
        self.assertTrue(any(e.code == "missing_dependency" for e in p_miss.errors))

        p_mode = asm.resolve(["ac.only"], mode="standard")
        self.assertFalse(p_mode.ok)
        self.assertTrue(any(e.code == "mode_incompatible" for e in p_mode.errors))

        p_conf = asm.resolve(["pair.x", "pair.y"])
        self.assertFalse(p_conf.ok)
        self.assertTrue(any(e.code == "explicit_conflict" for e in p_conf.errors))

        p_elem_conf = asm.resolve(["elem.a", "elem.b"])
        self.assertFalse(p_elem_conf.ok)
        self.assertTrue(any(e.code == "manifest_item_conflict" for e in p_elem_conf.errors))

        r_elem_ov = asm.assemble(
            AssemblyRequest(mode="standard", pack_refs=["elem.b_override"], out_dir=self.tmp_dir)
        )
        self.assertTrue(r_elem_ov.ok, r_elem_ov.error_messages)
        assert r_elem_ov.merged_manifest_doc is not None
        self.assertEqual(r_elem_ov.merged_manifest_doc["custom_elements"][0]["enemy_break_damage"], 9000)

        p_ac_conf = asm.resolve(["ac.m1", "ac.m2"], mode="autochess")
        self.assertFalse(p_ac_conf.ok)
        self.assertTrue(any(e.code == "autochess_client_conflict" for e in p_ac_conf.errors))

    def test_autochess_pack_and_cross_layer_mechanic_mounting(self) -> None:
        reg = PackRegistry.default()
        # Add an in-memory AutoChess pack that requires shared `mech.disorder_ep`!
        reg.register(
            load_pack_dict(
                {
                    "id": "ac.mod.disorder_test",
                    "name": "卫戍紊乱测试包",
                    "kind": "mode_mod",
                    "modes": ["autochess"],
                    "requires": ["mech.disorder_ep"],
                    "contributions": {
                        "autochess": {
                            "server": {
                                "rule_overrides": [
                                    {"name": "disorder_yan", "bond_layer_multipliers": {"yanShip": 2.0}}
                                ]
                            },
                            "client": {
                                "effect_buffs": {"bondeffect_yan_2": {"0:atk_base": 0.9}}
                            },
                        }
                    },
                }
            )
        )

        reg.register(
            load_pack_dict(
                {
                    "schema": "ark-pack-v1",
                    "id": "ac.mod.fast_core_test",
                    "name": "Test Fast Core",
                    "kind": "mode_mod",
                    "modes": ["autochess"],
                    "contributions": {
                        "autochess": {
                            "server": {
                                "rule_overrides": [
                                    {"name": "fast_core_test", "bond_threshold_deltas": {"yanShip": -1}}
                                ]
                            },
                            "client": {
                                "bond_overrides": {"yanShip": {"activeCount": 2}}
                            },
                        }
                    },
                }
            )
        )

        asm = LaunchAssembler(reg)
        assembled = asm.assemble(
            AssemblyRequest(
                mode="autochess",
                pack_refs=["ac.mod.fast_core_test", "ac.mod.disorder_test"],
                out_dir=self.tmp_dir,
            )
        )
        self.assertTrue(assembled.ok, assembled.error_messages)
        self.assertIn("mech.disorder_ep", assembled.mount_plan.pack_ids)
        self.assertIsNotNone(assembled.merged_manifest_path)
        self.assertEqual(len(assembled.autochess_rule_overrides), 2)
        self.assertEqual(assembled.autochess_client_overrides["bond_overrides"]["yanShip"]["activeCount"], 2)
        self.assertEqual(assembled.autochess_client_overrides["effect_buffs"]["bondeffect_yan_2"]["0:atk_base"], 0.9)

        # Verify build_autochess_battle_spec applies custom_manifest_path + client_overrides cleanly!
        cat = AutoChessCatalog.load()
        cfg = AutoChessServerConfig(
            mode_id="mode_single_funny",
            stage_id="act3autochess_m01",
            band_id="band_amiya",
            rule_overrides=assembled.autochess_rule_overrides,
        )
        spec = build_autochess_battle_spec(
            cat,
            "127.0.0.1:19999",
            cfg,
            stage_id="act3autochess_m01",
            preload_operator_limit=3,
            assembled=assembled,
        )
        self.assertEqual(spec.custom_manifest_path, assembled.merged_manifest_path)
        self.assertIn("bondeffect_yan_2", spec.pre_lua)
        self.assertIn("activeCount", spec.pre_lua)

    def test_rest_routes_and_play_launcher_unified_mount_plan(self) -> None:
        state = _FakeState()

        # 1. GET /api/packs?mode=autochess
        h_list = _FakeHandler()
        self.assertTrue(handle_pack_get(h_list, state, "/api/packs", {"mode": ["autochess"]}))
        self.assertEqual(h_list.status, 200)
        assert h_list.payload is not None
        ids = [p["id"] for p in h_list.payload["packs"]]
        self.assertIn("ac.mod.yan_concurrent_ep", ids)
        self.assertIn("ac.mod.reed2_victoria_doc", ids)
        self.assertIn("mech.disorder_ep", ids)

        # 2. POST /api/packs/resolve with Kristen manifest -> auto-includes mech.disorder_ep
        h_res = _FakeHandler()
        self.assertTrue(
            handle_pack_post(
                h_res,
                state,
                "/api/packs/resolve",
                {
                    "mode": "standard",
                    "manifest_paths": ["ark-battle/custom_units/exports/char_krst/char_krst.manifest.json"],
                },
            )
        )
        self.assertEqual(h_res.status, 200)
        assert h_res.payload is not None
        self.assertTrue(h_res.payload["ok"])
        self.assertEqual(h_res.payload["pack_ids"], ["mech.disorder_ep", "unit.char_krst"])
        self.assertEqual(h_res.payload["auto_dependency_ids"], ["mech.disorder_ep"])

        # 3. POST /api/autochess/launch dry_run with pack_ids=["ac.mod.yan_concurrent_ep"]
        h_ac = _FakeHandler()
        self.assertTrue(
            handle_autochess_post(
                h_ac,
                state,
                "/api/autochess/launch",
                {
                    "dry_run": True,
                    "mode_id": "mode_single_20",
                    "stage_id": "act3autochess_m01",
                    "band_id": "band_amiya",
                    "pack_ids": ["ac.mod.yan_concurrent_ep"],
                },
            )
        )
        self.assertEqual(h_ac.status, 200)
        assert h_ac.payload is not None
        self.assertTrue(h_ac.payload["ok"])
        self.assertTrue(h_ac.payload["has_client_overrides"])
        self.assertEqual(h_ac.payload["mount_plan"]["pack_ids"], ["ac.mod.yan_concurrent_ep"])

        # 4. PlaySessionLauncher official stage with Kristen -> mount_plan auto-pulls mech.disorder_ep
        launcher = PlaySessionLauncher(merged_manifests_dir=self.tmp_dir)
        plan_krst = launcher.launch(
            target="official",
            stage_id="1-7",
            squad=[
                {
                    "id": "char_krst",
                    "skill_slot": 1,
                    "is_custom": True,
                    "manifest_path": "ark-battle/custom_units/exports/char_krst/char_krst.manifest.json",
                }
            ],
            mode="validate_dry_run",
        )
        self.assertTrue(plan_krst["ok"], plan_krst)
        self.assertEqual(plan_krst["mount_plan"]["pack_ids"], ["mech.disorder_ep", "unit.char_krst"])

        # 5. PlaySessionLauncher official stage with ONLY official operator -> mount_plan is None (0 custom EP!)
        plan_vanilla = launcher.launch(
            target="official",
            stage_id="1-7",
            squad=[{"id": "char_1035_wisdel", "skill_slot": 3, "evolve": 2, "level": 90, "is_custom": False}],
            mode="validate_dry_run",
        )
        self.assertTrue(plan_vanilla["ok"], plan_vanilla)
        self.assertIsNone(plan_vanilla["mount_plan"])
        self.assertIsNone(plan_vanilla["manifests"]["merged_path"])

    def test_direct_battle_spec_pack_gate(self) -> None:
        """Even direct BattleSpec(custom_manifest_path=char_krst) or pack_ids auto-resolves mech.disorder_ep."""
        from arkbattle.prepare import BattleSpec, resolve_battle_spec_packs

        krst_mf = _ARK_BATTLE_ROOT / "custom_units" / "exports" / "char_krst" / "char_krst.manifest.json"
        resolved_1 = resolve_battle_spec_packs(
            BattleSpec(stage="1-7", operators=[], custom_manifest_path=krst_mf),
            state=self.tmp_dir,
        )
        assert resolved_1.custom_manifest_path is not None
        doc1 = json.loads(Path(resolved_1.custom_manifest_path).read_text(encoding="utf-8"))
        self.assertEqual([ce["key"] for ce in doc1["custom_elements"]], ["disorder"])
        self.assertEqual([s["id"] for s in doc1["scripts"]], ["mech_disorder_ep", "char_krst"])

        resolved_2 = resolve_battle_spec_packs(
            BattleSpec(stage="1-7", operators=[], pack_ids=["unit.char_krst"]),
            state=self.tmp_dir,
        )
        assert resolved_2.custom_manifest_path is not None
        doc2 = json.loads(Path(resolved_2.custom_manifest_path).read_text(encoding="utf-8"))
        self.assertEqual([ce["key"] for ce in doc2["custom_elements"]], ["disorder"])

        # Normal BattleSpec with no packs -> untouched (custom_manifest_path stays None)
        plain = resolve_battle_spec_packs(BattleSpec(stage="1-7", operators=[]), state=self.tmp_dir)
        self.assertIsNone(plain.custom_manifest_path)


if __name__ == "__main__":
    unittest.main()
