"""Lean structural smoke tests for AutoChess Bands, Equip/Magic Effects, and Choice Events.

Intentionally focuses on version-independent opcode coverage and crash-free
initialization rather than volatile per-patch balance numbers.
"""

from __future__ import annotations

import unittest

from arkbattle.autochess.bands import get_supported_band_opcodes, init_player_band
from arkbattle.autochess.catalog import AutoChessCatalog
from arkbattle.autochess.choices import (
    apply_special_choice_effect,
    generate_sp_prepare_choices,
    get_supported_special_choice_opcodes,
    pick_sp_prepare_choice,
)
from arkbattle.autochess.effects import CLIENT_EQUIP_OPCODES, get_supported_equip_opcodes
from arkbattle.autochess.state import AutoChessMatch


class TestBandsEffectsChoicesSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = AutoChessCatalog.load()

    def test_all_band_equip_choice_opcodes_supported(self) -> None:
        band_ops = {b.key for eff in self.catalog.effects.values() if eff.effect_type == 12 for b in eff.buffs}
        equip_ops = {b.key for eff in self.catalog.effects.values() if eff.effect_type == 5 for b in eff.buffs}
        choice_ops = {b.key for eff in self.catalog.effects.values() if eff.effect_type == 10 for b in eff.buffs}

        self.assertEqual(band_ops - get_supported_band_opcodes(), set())
        self.assertEqual(equip_ops - (get_supported_equip_opcodes() | CLIENT_EQUIP_OPCODES), set())
        self.assertEqual(choice_ops - get_supported_special_choice_opcodes(), set())

    def test_all_bands_and_choices_initialize_cleanly(self) -> None:
        m = AutoChessMatch.create(self.catalog, mode_id="mode_single_20", seed=301)
        p = m.players[0]
        for band_id, band in self.catalog.bands.items():
            p.active_effects.clear()
            p.band_state.clear()
            sk = init_player_band(m, p, band_id)
            self.assertEqual(p.band_id, band_id)
            self.assertEqual(p.hp, band.total_hp)
            self.assertEqual(sk.effect_id, band.effect_id)
            self.assertNotIn(band.effect_id, p.active_effects)

        for eff in self.catalog.effects.values():
            if eff.effect_type == 10:
                res = apply_special_choice_effect(m, p, eff.effect_id)
                self.assertTrue(res.ok, f"Failed special choice {eff.effect_id}: {res.error}")

        for r in (3, 9, 11):
            sp = generate_sp_prepare_choices(m, r)
            self.assertEqual(len(sp.options), 6)
            pick = pick_sp_prepare_choice(m, p, 0)
            self.assertTrue(pick.ok, f"SP_PREPARE R{r} pick failed: {pick.error}")


if __name__ == "__main__":
    unittest.main()
