"""Lean structural tests for the pure-Python AutoChess engine & catalog.

Focuses on version-independent invariants: table loading, shop/merge/fusion mechanics,
bond activation, garrison opcode coverage, and full R1..R15 lifecycle smoke.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from arkbattle.autochess.bonds import recalculate_bonds
from arkbattle.autochess.catalog import AutoChessCatalog, AutoChessCatalogError, GarrisonSpec
from arkbattle.autochess.garrisons import GarrisonEvent, dispatch_garrisons, get_supported_effect_types
from arkbattle.autochess.shop import (
    buy_chess,
    decay_upgrade_price,
    equip_item,
    grant_char_chess,
    grant_equip_chess,
    move_chess,
    pick_self_choice,
    refresh_shop,
    sell_chess,
    toggle_freeze,
    upgrade_shop,
)
from arkbattle.autochess.state import AutoChessMatch, GameState, ItemType, PositionType, StepActionOp
from arkbattle.autochess.waves import (
    compute_leak_hp_damage,
    finish_prep_round,
    get_boss_history_since,
    ingest_round_enemies,
    on_kill_enemy,
    on_self_battle_finish,
    queue_boss_action,
    register_bounty,
    start_prep_round,
    step_boss_lockstep,
)


class TestAutoChessCoreInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = AutoChessCatalog.load()

    def test_catalog_loads_versions_and_fails_loud_on_missing_table(self) -> None:
        c = self.catalog
        self.assertGreater(len(c.modes), 0)
        self.assertGreater(len(c.stages), 0)
        self.assertGreater(len(c.bosses), 0)
        self.assertGreater(len(c.bonds), 0)
        self.assertGreater(len(c.char_chesses), 0)
        self.assertGreater(len(c.trap_chesses), 0)
        # All advertised revisions load cleanly
        for v in c.available_versions:
            loaded = AutoChessCatalog.load(version_id=v.version_id)
            self.assertEqual(loaded.version_id, v.version_id)
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(AutoChessCatalogError):
                AutoChessCatalog.load(activity_table_path=Path(td) / "missing.json")

    def test_shop_roll_freeze_upgrade_and_pool_invariants(self) -> None:
        m1 = AutoChessMatch.create(self.catalog, mode_id="mode_single_20", seed=12345)
        m2 = AutoChessMatch.create(self.catalog, mode_id="mode_single_20", seed=12345)
        p1, p2 = m1.players[0], m2.players[0]
        p1.gold = p2.gold = 20

        # Unfilled DIY slots and fused golden T6 equips never pollute initial pools
        for cid in m1.char_pool:
            self.assertTrue(bool(self.catalog.char_shop_chesses[cid].char_id))
        for tid in p1.equip_pool:
            self.assertFalse(self.catalog.trap_chesses[tid].is_golden)

        s1 = refresh_shop(m1, p1, free=True, is_round_auto=True)
        s2 = refresh_shop(m2, p2, free=True, is_round_auto=True)
        self.assertEqual([s.chess_id for s in s1], [s.chess_id for s in s2])
        self.assertEqual(len([s for s in s1 if s.item_type == ItemType.EQUIP]), 1)

        # Freeze preserves unsold slots across round start
        frozen_ids = [s.chess_id for s in p1.shop_slots]
        toggle_freeze(p1, True)
        refresh_shop(m1, p1, free=True, is_round_auto=True)
        self.assertEqual([s.chess_id for s in p1.shop_slots], frozen_ids)
        self.assertFalse(p1.shop_frozen)

        # Upgrade decay & upgrade progression
        init_upg = p1.upgrade_price
        decay_upgrade_price(p1)
        self.assertEqual(p1.upgrade_price, max(0, init_upg - 1))
        self.assertTrue(upgrade_shop(m1, p1).ok)
        self.assertEqual(p1.shop_level, 2)

    def test_char_triple_merge_and_equip_merge_fusion(self) -> None:
        m = AutoChessMatch.create(self.catalog, mode_id="mode_single_20", seed=77)
        p = m.players[0]
        p.gold = 50

        target_cid = next(cid for cid in m.char_pool if self.catalog.get_char_tier(cid) == 1)
        pool_before = m.char_pool[target_cid]
        c1, _ = grant_char_chess(m, p, target_cid)
        move_chess(m, p, c1.inst_id, PositionType.BOARD, grid_pos=(2, 3))
        eq, _, _ = grant_equip_chess(m, p, "chess_item_1_01_e_a")
        self.assertTrue(equip_item(m, p, eq.inst_id, c1.inst_id).ok)
        grant_char_chess(m, p, target_cid)
        _, merges = grant_char_chess(m, p, target_cid)

        self.assertEqual(len(merges), 1)
        self.assertEqual(len(p.chesses), 1)
        gold_unit = next(iter(p.chesses.values()))
        self.assertTrue(gold_unit.is_golden)
        # Triple-merge detaches equips back to EQUIP_DECK and creates COMB discovery offer
        self.assertEqual(gold_unit.attached_equip_ids, [])
        self.assertEqual(eq.position_type, PositionType.EQUIP_DECK)
        self.assertEqual(p.pending_choices[0].offer_kind, "comb")
        self.assertTrue(pick_self_choice(m, p, 0).ok)

        self.assertTrue(sell_chess(m, p, gold_unit.inst_id).ok)
        self.assertEqual(m.char_pool[target_cid], pool_before)

        # 2-to-1 equip merge + fusable equip fusion smoke
        grant_equip_chess(m, p, "chess_item_1_02_e_a")
        eq_g, em, _ = grant_equip_chess(m, p, "chess_item_1_02_e_a")
        self.assertEqual(len(em), 1)
        self.assertTrue(eq_g.is_golden)

        fusable = next(t for t in self.catalog.trap_chesses.values() if t.can_fuse and t.fuse_with and t.fuse_result)
        grant_equip_chess(m, p, fusable.chess_id, from_pool=False)
        fused, _, fusions = grant_equip_chess(m, p, fusable.fuse_with, from_pool=False)
        self.assertEqual(len(fusions), 1)
        self.assertEqual(fused.chess_id, fusable.fuse_result)

    def test_bonds_activate_and_garrison_opcodes_covered(self) -> None:
        server_types = {
            g.effect_type
            for g in self.catalog.garrisons.values()
            if g.event_type.startswith("SERVER_") and g.effect_type
        }
        self.assertEqual(server_types - get_supported_effect_types(), set())

        m = AutoChessMatch.create(self.catalog, mode_id="mode_single_20", seed=99)
        p = m.players[0]
        # Unknown garrison type degrades safely without crashing
        self.catalog.garrisons["__test_unknown__"] = GarrisonSpec(
            garrison_id="__test_unknown__",
            event_type=GarrisonEvent.PREP_START,
            effect_type="SERVER_FUTURE_OP",
            battle_rune_key=None,
            description="",
            blackboard={},
            blackboard_str={},
        )
        try:
            u, _ = grant_char_chess(m, p, next(iter(m.char_pool)), from_pool=False, trigger_gain=False)
            move_chess(m, p, u.inst_id, PositionType.BOARD, grid_pos=(0, 0))
            recalculate_bonds(m, p)
            dispatch_garrisons(m, p, GarrisonEvent.PREP_START)
        finally:
            self.catalog.garrisons.pop("__test_unknown__", None)

    def test_full_r1_to_r15_lifecycle_and_boss_lockstep(self) -> None:
        m = AutoChessMatch.create(
            self.catalog,
            mode_id="mode_single_20",
            stage_id="act3autochess_m01",
            seed=2026,
            player_uids=("solo_tester",),
            band_ids=("band_sarkazb",),
            boss_id="boss_1",
            hidden_boss_id="boss_8",
        )
        p = m.players[0]
        uploaded = [
            {"enemyType": 0, "enemyKey": "enemy_1422_lrsldr", "actionIndex": 0, "count": 2, "round": r}
            for r in range(1, 16)
        ]
        plans = ingest_round_enemies(m, uploaded)
        self.assertEqual(len(plans), 15)
        self.assertTrue(plans[14].is_boss_round)
        self.assertTrue(plans[15].is_boss_round)

        for r in range(1, 14):
            start_prep_round(m, r)
            self.assertIn(m.state, (GameState.PREPARE, GameState.SP_PREPARE))
            for slot in p.shop_slots:
                if slot.item_type == ItemType.CHAR and not slot.sold and p.gold >= slot.price:
                    buy_chess(m, p, slot.slot_id)
                    break
            if r == 3:
                register_bounty(m, p, "enemyeffect_3_3", enemy_key="enemy_1355_mrfly_2")
            self.assertEqual(finish_prep_round(m), GameState.BATTLE)
            if r == 3:
                self.assertGreater(on_kill_enemy(m, p, "enemy_1355_mrfly_2"), 0)
            leaked = ["enemy_1427_lrnazg"] * 15 if r == 5 else ()
            if leaked:
                self.assertEqual(compute_leak_hp_damage(m, leaked), self.catalog.const_data.cost_player_hp_limit)
            on_self_battle_finish(m, p, win=(not leaked), leaked_enemies=leaked)

        # R14 Boss kill -> R15 Hidden Boss overtime wipe
        start_prep_round(m, 14)
        self.assertEqual(finish_prep_round(m), GameState.BOSS_BATTLE)
        ls = m.boss_lockstep
        assert ls is not None
        queue_boss_action(ls, client_seq=0, uid_index=0, operate=StepActionOp.COST_BOSS_HP, param_list=[ls.cur_hp, 1001, 1, 0])
        step_boss_lockstep(m)
        self.assertTrue(ls.finished and ls.boss_dead)
        self.assertEqual(len(get_boss_history_since(ls, 0)), 1)

        start_prep_round(m, 15)
        self.assertEqual(finish_prep_round(m), GameState.BOSS_BATTLE)
        ls15 = m.boss_lockstep
        assert ls15 is not None
        self.assertTrue(ls15.is_hidden_boss)
        ls15.timeout_seq = 1
        ls15.team_hp = 1
        for _ in range(11):
            step_boss_lockstep(m)
            if ls15.finished:
                break
        self.assertTrue(ls15.finished and not ls15.boss_dead)


if __name__ == "__main__":
    unittest.main()
