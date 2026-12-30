"""Authoritative handler for all 95 ``EffectChoiceInfoDict`` events, ``SP_PREPARE`` drafts, and ``SelfChoice``.

Covers all 5 ``ChoiceType`` groups in ``act3autochess`` V3_1:
  - ``EQUIP_FREE (0)`` (18 events): free/paid equipment supply choices
  - ``BOUNTY_HUNT (2)`` (62 events): ``ENEMY_GAIN`` bounty selection -> ``waves.register_bounty``
  - ``SPECIAL_CHOICE (3)`` (12 events): all 31 ``BUFF_GAIN`` effects across all 14
    ``global_special_choice_*`` / ``single_special_choice_*`` + paired client battle opcodes
  - ``SPECIAL_BOUNTY (4)`` (1 event): ``hunter_band_1`` high-value bounty selection
  - ``BAND_CHOICE (5)`` (2 events): ``skill_change_1`` / ``skill_change_2`` active skill swap
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Sequence

from arkbattle.autochess.bonds import add_bond_layer, recalculate_bonds
from arkbattle.autochess.catalog import SpPrepareGroupSpec, is_single_player_mode
from arkbattle.autochess.shop import (
    buy_chess,
    grant_char_chess,
    grant_equip_chess,
)
from arkbattle.autochess.state import (
    AutoChessMatch,
    ChoiceType,
    EffectRuntimeState,
    ItemType,
    PlayerState,
    SelfChoiceOffer,
    ShopSlot,
    SkillType,
)
from arkbattle.autochess.waves import register_bounty

logger = logging.getLogger(__name__)


SPECIAL_CHOICE_OPCODES: frozenset[str] = frozenset(
    {
        "global_special_choice_bond_addlayer",
        "single_special_choice_gain_bond_chess",
        "global_special_choice_all_activated",
        "global_special_choice_gain_coin",
        "global_special_choice_gain_equip",
        "global_special_choice_prep_finish_bench_at_least",
        "global_special_choice_prep_finish_bench_at_most",
        "global_special_choice_prep_finish_same_row_at_least",
        "global_special_choice_refresh_free",
        "single_special_choice_gloden_char_chess",
        "single_special_choice_gloden_equip_chess",
        # Paired client-executed battle opcodes
        "env_gbuff_new",
        "env_gbuff_new_with_verify",
        "char_respawntime_mul",
    }
)


def get_supported_special_choice_opcodes() -> frozenset[str]:
    return SPECIAL_CHOICE_OPCODES


@dataclass
class SpPrepareOption:
    slot_id: int
    choice_type: int
    choice_event_id: str
    effect_id: str | None = None
    chess_id: str | None = None
    item_type: ItemType = ItemType.EQUIP
    price: int = 0
    picked_by: int | None = None
    name: str = ""
    desc: str = ""


@dataclass
class SpPrepareState:
    round_num: int
    choice_event_id: str
    choice_type: int
    options: list[SpPrepareOption] = field(default_factory=list)
    picked_players: set[int] = field(default_factory=set)
    queue_order: list[int] = field(default_factory=list)


@dataclass
class ChoicePickResult:
    ok: bool = True
    error: str = ""
    choice_event_id: str = ""
    choice_type: int = 0
    effect_id: str | None = None
    chess_id: str | None = None
    gold_delta: int = 0
    free_refreshes_gained: int = 0
    chars_gained: list[str] = field(default_factory=list)
    equips_gained: list[str] = field(default_factory=list)
    bond_deltas: dict[str, int] = field(default_factory=dict)
    active_effects_added: list[str] = field(default_factory=list)
    executed_ops: list[str] = field(default_factory=list)
    unhandled_ops: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers for parsing Chinese descriptions when FlatBuffers strips ValueStr
# ---------------------------------------------------------------------------


def _infer_bonds_from_desc(match: AutoChessMatch, desc: str, bb_str_val: str = "") -> list[str]:
    bonds: list[str] = []
    if bb_str_val:
        for part in re.split(r"[,;|/]", bb_str_val):
            part = part.strip()
            if part and part in match.catalog.bonds:
                bonds.append(part)
    if bonds:
        return bonds
    plain = re.sub(r"<[^>]+>", "", desc or "")
    for name, bspec in match.catalog.bond_by_name.items():
        if f"【{name}】" in plain:
            bonds.append(bspec.bond_id)
    return bonds


def _pick_random_char_for_bond(match: AutoChessMatch, bond_id: str | None, max_tier: int) -> str | None:
    cands: list[str] = []
    for cid, cs in match.catalog.char_shop_chesses.items():
        if cs.is_hidden or cs.chess_level > max_tier:
            continue
        if match.char_pool and cid not in match.char_pool:
            continue
        if match.catalog.is_char_banned_by_bonds(cid, match.active_bond_ids):
            continue
        if bond_id is not None:
            cc = match.catalog.char_chesses.get(cid)
            if cc is None or bond_id not in cc.bond_ids:
                continue
        cands.append(cid)
    return match.rng.choice(cands) if cands else None


def _pick_random_equip(match: AutoChessMatch, *, max_tier: int = 1, exact_tier: int | None = None) -> str | None:
    cands: list[str] = []
    for tid, ts in match.catalog.trap_shop_chesses.items():
        if ts.hide_in_shop:
            continue
        tspec = match.catalog.trap_chesses.get(tid)
        if tspec is not None and tspec.is_golden:
            continue
        if exact_tier is not None and ts.item_level != exact_tier:
            continue
        if exact_tier is None and ts.item_level > max_tier:
            continue
        cands.append(tid)
    return match.rng.choice(cands) if cands else None


def _pick_choice_event_id_by_prefix(match: AutoChessMatch, prefixes: Sequence[str]) -> str:
    choices = match.catalog.choices
    want_single = is_single_player_mode(match.mode_id)
    for pref in prefixes:
        all_pref = sorted(cid for cid in choices if cid.startswith(pref) and not cid.endswith("_tr"))
        if not all_pref:
            continue
        mode_filtered = [cid for cid in all_pref if cid.endswith("_s") == want_single]
        cands = mode_filtered or all_pref
        return match.rng.choice(cands)
    return next(iter(choices.keys()))


def _roll_r11_sp_category(match: AutoChessMatch) -> str:
    weights_map = match.catalog.balance.sp_prepare_pools.r11_type_sample_weights
    ordered = ("equip_supply", "bounty_elite", "buff_select")
    entries = [(cat, max(0.0, float(weights_map.get(cat, 0.0)))) for cat in ordered]
    total = sum(w for _, w in entries)
    if total <= 0.0:
        return match.rng.choice(ordered)
    r = match.rng.random() * total
    acc = 0.0
    for cat, w in entries:
        acc += w
        if r < acc:
            return cat
    return entries[-1][0]


def _sample_weighted_sp_group(
    match: AutoChessMatch,
    groups: Sequence[SpPrepareGroupSpec],
) -> tuple[str, ...] | None:
    """Sample a whole 6-card SP_PREPARE group weighted by its empirical ``weight``."""
    weighted = [(g.ids, max(0.0, float(g.weight))) for g in groups if g.ids]
    if not weighted:
        return None
    total = sum(w for _, w in weighted)
    if total <= 0.0:
        return match.rng.choice([ids for ids, _ in weighted])
    r = match.rng.random() * total
    acc = 0.0
    for ids, w in weighted:
        acc += w
        if r < acc:
            return ids
    return weighted[-1][0]


def _resolve_sp_prepare_event_and_pool(
    match: AutoChessMatch,
    round_num: int,
    choice_event_id: str | None = None,
) -> tuple[str, tuple[str, ...] | None]:
    """Resolve ``(choice_event_id, exact_allowed_ids)`` for a special-prep round.

    Applies exact empirically weighted 6-card groups (falling back to flat pools) for
    R3 (40 normal bounty groups), R9 (156 boss bounty groups), and R11 (weighted
    67:40:15 among 66 equip supply groups / 24 elite bounty groups / 15 buff groups).
    """
    pools = match.catalog.balance.sp_prepare_pools

    if choice_event_id is None:
        if round_num == 3:
            cid = _pick_choice_event_id_by_prefix(match, ("enemy_initial_",))
            picked = _sample_weighted_sp_group(match, pools.r3_bounty_normal_groups)
            return cid, (picked or pools.r3_bounty_normal or None)
        if round_num == 9:
            cid = _pick_choice_event_id_by_prefix(match, ("bossInitial_",))
            picked = _sample_weighted_sp_group(match, pools.r9_bounty_boss_groups)
            return cid, (picked or pools.r9_bounty_boss or None)
        if round_num == 11:
            cat = _roll_r11_sp_category(match)
            if cat == "equip_supply":
                cid = _pick_choice_event_id_by_prefix(match, ("equip_free_", "artifact_paid_"))
                picked = _sample_weighted_sp_group(match, pools.r11_equip_supply_groups)
                return cid, (picked or pools.r11_equip_supply or None)
            if cat == "bounty_elite":
                cid = _pick_choice_event_id_by_prefix(match, ("bounty_hunter_",))
                picked = _sample_weighted_sp_group(match, pools.r11_bounty_elite_groups)
                return cid, (picked or pools.r11_bounty_elite or None)
            cid = _pick_choice_event_id_by_prefix(match, ("hardbuff_select_", "buff_select_"))
            picked = _sample_weighted_sp_group(match, pools.r11_buff_select_groups)
            return cid, (picked or pools.r11_buff_select or None)
        return _select_default_sp_choice_event(match, round_num), None

    spec = match.catalog.choices.get(choice_event_id)
    c_type = spec.choice_type if spec is not None else int(ChoiceType.EQUIP_FREE)
    if round_num == 3 and c_type == int(ChoiceType.BOUNTY_HUNT):
        picked = _sample_weighted_sp_group(match, pools.r3_bounty_normal_groups)
        return choice_event_id, (picked or pools.r3_bounty_normal or None)
    if round_num == 9 and c_type == int(ChoiceType.BOUNTY_HUNT):
        picked = _sample_weighted_sp_group(match, pools.r9_bounty_boss_groups)
        return choice_event_id, (picked or pools.r9_bounty_boss or None)
    if round_num == 11:
        if c_type == int(ChoiceType.EQUIP_FREE):
            picked = _sample_weighted_sp_group(match, pools.r11_equip_supply_groups)
            return choice_event_id, (picked or pools.r11_equip_supply or None)
        if c_type == int(ChoiceType.BOUNTY_HUNT):
            picked = _sample_weighted_sp_group(match, pools.r11_bounty_elite_groups)
            return choice_event_id, (picked or pools.r11_bounty_elite or None)
        if c_type == int(ChoiceType.SPECIAL_CHOICE):
            picked = _sample_weighted_sp_group(match, pools.r11_buff_select_groups)
            return choice_event_id, (picked or pools.r11_buff_select or None)
    return choice_event_id, None


def _select_default_sp_choice_event(match: AutoChessMatch, round_num: int) -> str:
    """Select an appropriate ``EffectChoiceInfoDict`` ID for a special-prep round."""
    # Round schedule: early rounds lean bounty/equip, mid/late rounds mix buff_select & bounty
    if round_num <= 2:
        preferred_prefix = ("enemy_initial_", "equip_free_")
    elif round_num == 3:
        preferred_prefix = ("enemy_initial_",)
    elif round_num in (4, 6):
        preferred_prefix = ("buff_select_", "equip_free_", "enemy_initial_")
    elif round_num == 9:
        preferred_prefix = ("bossInitial_",)
    elif round_num in (7, 10):
        preferred_prefix = ("buff_select_", "hardbuff_select_", "enemy_initial_")
    else:
        preferred_prefix = ("hardbuff_select_", "buff_select_", "equip_free_")

    return _pick_choice_event_id_by_prefix(match, preferred_prefix)


# ---------------------------------------------------------------------------
# Special Choice Effect Executor (all 14 BUFF_GAIN opcodes)
# ---------------------------------------------------------------------------


def apply_special_choice_effect(
    match: AutoChessMatch,
    picker: PlayerState,
    effect_id: str,
) -> ChoicePickResult:
    """Execute any of the 31 ``BUFF_GAIN`` (``EffectType == 10``) effects across all 14 opcodes."""
    res = ChoicePickResult(
        ok=True,
        choice_type=int(ChoiceType.SPECIAL_CHOICE),
        effect_id=effect_id,
    )
    eff = match.catalog.effects.get(effect_id)
    if eff is None:
        return ChoicePickResult(ok=False, error=f"unknown_effect_id:{effect_id}")

    alive_players = [p for p in match.players.values() if p.alive] or [picker]
    is_conditional_client_buff = any(
        b.key
        in (
            "global_special_choice_prep_finish_bench_at_least",
            "global_special_choice_prep_finish_bench_at_most",
            "global_special_choice_prep_finish_same_row_at_least",
        )
        for b in eff.buffs
    )

    for buff in eff.buffs:
        op = buff.key
        if op == "global_special_choice_bond_addlayer":
            delta = max(1, buff.bb_int("count", 15))
            bonds = _infer_bonds_from_desc(match, eff.effect_desc, buff.bb_str("bond_list"))
            for p in alive_players:
                for bid in bonds:
                    added = add_bond_layer(match, p, bid, delta, require_active=False)
                    if p.uid_index == picker.uid_index and added.applied_delta > 0:
                        res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
            res.executed_ops.append(op)

        elif op == "single_special_choice_gain_bond_chess":
            count = max(1, buff.bb_int("count", 1))
            bonds = _infer_bonds_from_desc(match, eff.effect_desc, buff.bb_str("bond"))
            target_bond = bonds[0] if bonds else None
            for _ in range(count):
                cid = _pick_random_char_for_bond(match, target_bond, picker.shop_level)
                if cid is None:
                    cid = _pick_random_char_for_bond(match, None, picker.shop_level)
                if cid:
                    grant_char_chess(match, picker, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            res.executed_ops.append(op)

        elif op == "global_special_choice_gain_coin":
            amt = max(1, buff.bb_int("count", 1))
            for p in alive_players:
                p.gold += amt
            res.gold_delta += amt
            res.executed_ops.append(op)

        elif op == "global_special_choice_gain_equip":
            count = max(1, buff.bb_int("count", 2))
            for p in alive_players:
                for _ in range(count):
                    tid = _pick_random_equip(match, exact_tier=1)
                    if tid:
                        grant_equip_chess(match, p, tid, from_pool=False)
                        if p.uid_index == picker.uid_index:
                            res.equips_gained.append(tid)
            res.executed_ops.append(op)

        elif op == "global_special_choice_refresh_free":
            count = max(1, buff.bb_int("count", 2))
            for p in alive_players:
                p.free_refresh_count += count
            res.free_refreshes_gained += count
            res.executed_ops.append(op)

        elif op == "single_special_choice_gloden_char_chess":
            count = max(1, buff.bb_int("count", 1))
            picker.next_char_golden_count += count
            res.executed_ops.append(op)

        elif op == "single_special_choice_gloden_equip_chess":
            count = max(1, buff.bb_int("count", 1))
            picker.next_equip_golden_count += count
            res.executed_ops.append(op)

        elif op == "global_special_choice_all_activated":
            for p in alive_players:
                if effect_id not in p.active_effects:
                    p.active_effects.append(effect_id)
            if effect_id not in res.active_effects_added:
                res.active_effects_added.append(effect_id)
            res.executed_ops.append(op)

        elif op in (
            "global_special_choice_prep_finish_bench_at_least",
            "global_special_choice_prep_finish_bench_at_most",
            "global_special_choice_prep_finish_same_row_at_least",
        ):
            threshold = buff.bb_int("count", 0)
            for p in alive_players:
                p.effects.append(
                    EffectRuntimeState(
                        inst_id=match.next_inst_id(),
                        effect_id=effect_id,
                        effect_type=eff.effect_type,
                        remaining_rounds=-1,
                        counter=threshold,
                        extra={"condition_op": op, "threshold": threshold},
                    )
                )
            res.executed_ops.append(op)

        elif op in ("env_gbuff_new", "env_gbuff_new_with_verify", "char_respawntime_mul"):
            # Client-executed battle opcode; if unconditional, add directly to active_effects
            if not is_conditional_client_buff:
                for p in alive_players:
                    if effect_id not in p.active_effects:
                        p.active_effects.append(effect_id)
                if effect_id not in res.active_effects_added:
                    res.active_effects_added.append(effect_id)
            res.executed_ops.append(op)

        else:
            logger.info("Unhandled special choice opcode=%s (effect=%s)", op, effect_id)
            res.unhandled_ops.append(op)

    for p in alive_players:
        recalculate_bonds(match, p)
    return res


def evaluate_conditional_choice_effects(match: AutoChessMatch, player: PlayerState) -> list[str]:
    """Evaluate conditional ``BUFF_GAIN`` prep-finish conditions and toggle ``player.active_effects``."""
    activated: list[str] = []
    deck_cnt = len(player.deck_chesses())
    row_counts: dict[int, int] = {}
    for c in player.board_chesses():
        if c.grid_pos is not None:
            row = c.grid_pos[0]
            row_counts[row] = row_counts.get(row, 0) + 1
    max_row_cnt = max(row_counts.values(), default=0)

    for eff_rt in player.effects:
        cond_op = eff_rt.extra.get("condition_op")
        if not cond_op:
            continue
        th = int(eff_rt.extra.get("threshold", 0))
        met = False
        if cond_op == "global_special_choice_prep_finish_bench_at_least":
            met = deck_cnt >= th
        elif cond_op == "global_special_choice_prep_finish_bench_at_most":
            met = deck_cnt <= th
        elif cond_op == "global_special_choice_prep_finish_same_row_at_least":
            met = max_row_cnt >= th

        if met:
            if eff_rt.effect_id not in player.active_effects:
                player.active_effects.append(eff_rt.effect_id)
            activated.append(eff_rt.effect_id)
        else:
            if eff_rt.effect_id in player.active_effects:
                player.active_effects.remove(eff_rt.effect_id)
    return activated


# ---------------------------------------------------------------------------
# Option builders for all 5 ChoiceTypes (all 95 EffectChoiceInfoDict events)
# ---------------------------------------------------------------------------


def _build_options_for_choice_event(
    match: AutoChessMatch,
    choice_event_id: str,
    *,
    option_count: int = 3,
    max_tier: int = 6,
    exact_tier: int | None = None,
    bond_id: str | None = None,
    allowed_ids: Sequence[str] | None = None,
) -> tuple[int, list[SpPrepareOption]]:
    spec = match.catalog.choices.get(choice_event_id)
    c_type = spec.choice_type if spec is not None else int(ChoiceType.EQUIP_FREE)
    options: list[SpPrepareOption] = []

    if c_type == int(ChoiceType.EQUIP_FREE):
        # All ChoiceType.EQUIP_FREE events (including artifact_paid_1..5) state
        # "无需消耗资金，获得装备补给。" in EffectChoiceInfoDict -> price is always 0.
        if allowed_ids:
            cands = [tid for tid in allowed_ids if tid in match.catalog.trap_chesses]
        else:
            cands = [
                tid
                for tid, ts in match.catalog.trap_shop_chesses.items()
                if not ts.hide_in_shop
                and not ((tspec := match.catalog.trap_chesses.get(tid)) is not None and tspec.is_golden)
                and (
                    (exact_tier is not None and ts.item_level == exact_tier)
                    or (exact_tier is None and ts.item_level <= max_tier)
                )
            ]
        match.rng.shuffle(cands)
        for idx, tid in enumerate(cands[:option_count]):
            tspec = match.catalog.trap_chesses[tid]
            options.append(
                SpPrepareOption(
                    slot_id=idx,
                    choice_type=c_type,
                    choice_event_id=choice_event_id,
                    effect_id=tspec.effect_id,
                    chess_id=tid,
                    item_type=ItemType.EQUIP,
                    price=0,
                    name=tspec.effect_name,
                )
            )

    elif c_type in (int(ChoiceType.BOUNTY_HUNT), int(ChoiceType.SPECIAL_BOUNTY)):
        if allowed_ids:
            bounties = [
                match.catalog.enemy_gain_effects[eid]
                for eid in allowed_ids
                if eid in match.catalog.enemy_gain_effects
            ]
        else:
            bounties = sorted(match.catalog.enemy_gain_effects.values(), key=lambda e: e.effect_id)
            if c_type == int(ChoiceType.SPECIAL_BOUNTY):
                high = [e for e in bounties if e.enemy_price >= 3]
                if high:
                    bounties = high
        pool = list(bounties)
        match.rng.shuffle(pool)
        for idx, eff in enumerate(pool[:option_count]):
            options.append(
                SpPrepareOption(
                    slot_id=idx,
                    choice_type=c_type,
                    choice_event_id=choice_event_id,
                    effect_id=eff.effect_id,
                    price=0,
                    name=eff.effect_name,
                    desc=eff.effect_desc,
                )
            )

    elif c_type == int(ChoiceType.SPECIAL_CHOICE):
        if allowed_ids:
            buff_gains = [
                match.catalog.effects[eid]
                for eid in allowed_ids
                if eid in match.catalog.effects
            ]
        else:
            buff_gains = sorted(
                (e for e in match.catalog.effects.values() if e.effect_type == 10),
                key=lambda e: e.effect_id,
            )
        pool = list(buff_gains)
        match.rng.shuffle(pool)
        for idx, eff in enumerate(pool[:option_count]):
            options.append(
                SpPrepareOption(
                    slot_id=idx,
                    choice_type=c_type,
                    choice_event_id=choice_event_id,
                    effect_id=eff.effect_id,
                    price=0,
                    name=eff.effect_name,
                    desc=eff.effect_desc,
                )
            )

    elif c_type == int(ChoiceType.BAND_CHOICE):
        from arkbattle.autochess.bands import get_band_random_eligible_effect_ids

        eligible_eids = get_band_random_eligible_effect_ids(match)
        pool = [match.catalog.skills[eid] for eid in eligible_eids if eid in match.catalog.skills]
        match.rng.shuffle(pool)
        for idx, sk in enumerate(pool[:option_count]):
            eff = match.catalog.effects.get(sk.effect_id)
            options.append(
                SpPrepareOption(
                    slot_id=idx,
                    choice_type=c_type,
                    choice_event_id=choice_event_id,
                    effect_id=sk.effect_id,
                    price=0,
                    name=eff.effect_name if eff else sk.effect_id,
                    desc=sk.desc,
                )
            )

    else:
        # Fallback: char recruit choice
        cands = [
            cid
            for cid, cs in match.catalog.char_shop_chesses.items()
            if not cs.is_hidden
            and cs.chess_level <= max_tier
            and (not match.char_pool or cid in match.char_pool)
            and not match.catalog.is_char_banned_by_bonds(cid, match.active_bond_ids)
            and (bond_id is None or bond_id in match.catalog.char_chesses[cid].bond_ids)
        ]
        match.rng.shuffle(cands)
        for idx, cid in enumerate(cands[:option_count]):
            options.append(
                SpPrepareOption(
                    slot_id=idx,
                    choice_type=c_type,
                    choice_event_id=choice_event_id,
                    chess_id=cid,
                    item_type=ItemType.CHAR,
                    price=0,
                )
            )

    return c_type, options


def _apply_choice_option(
    match: AutoChessMatch,
    player: PlayerState,
    opt: SpPrepareOption,
) -> ChoicePickResult:
    if opt.price > 0:
        if player.gold < opt.price:
            return ChoicePickResult(ok=False, error="insufficient_gold", choice_event_id=opt.choice_event_id)
        player.gold -= opt.price
        player.round_gold_spent += opt.price

    c_type = opt.choice_type
    if c_type == int(ChoiceType.EQUIP_FREE) and opt.chess_id:
        grant_equip_chess(match, player, opt.chess_id, from_pool=False)
        return ChoicePickResult(
            ok=True,
            choice_event_id=opt.choice_event_id,
            choice_type=c_type,
            effect_id=opt.effect_id,
            chess_id=opt.chess_id,
            gold_delta=-opt.price,
            equips_gained=[opt.chess_id],
            executed_ops=["equip_free"],
        )

    if c_type in (int(ChoiceType.BOUNTY_HUNT), int(ChoiceType.SPECIAL_BOUNTY)) and opt.effect_id:
        register_bounty(match, player, opt.effect_id)
        return ChoicePickResult(
            ok=True,
            choice_event_id=opt.choice_event_id,
            choice_type=c_type,
            effect_id=opt.effect_id,
            executed_ops=["register_bounty"],
        )

    if c_type == int(ChoiceType.SPECIAL_CHOICE) and opt.effect_id:
        res = apply_special_choice_effect(match, player, opt.effect_id)
        res.choice_event_id = opt.choice_event_id
        return res

    if c_type == int(ChoiceType.BAND_CHOICE) and opt.effect_id:
        from arkbattle.autochess.bands import replace_player_skill

        replace_player_skill(match, player, opt.effect_id)
        return ChoicePickResult(
            ok=True,
            choice_event_id=opt.choice_event_id,
            choice_type=c_type,
            effect_id=opt.effect_id,
            executed_ops=["replace_player_skill"],
        )

    if opt.chess_id and opt.item_type == ItemType.CHAR:
        grant_char_chess(match, player, opt.chess_id, from_pool=True, trigger_gain=True)
        return ChoicePickResult(
            ok=True,
            choice_event_id=opt.choice_event_id,
            choice_type=c_type,
            chess_id=opt.chess_id,
            chars_gained=[opt.chess_id],
            executed_ops=["grant_char"],
        )

    return ChoicePickResult(ok=False, error="unresolvable_choice_option", choice_event_id=opt.choice_event_id)


# ---------------------------------------------------------------------------
# Public SP_PREPARE ([331]) & SelfChoice ([333]) APIs
# ---------------------------------------------------------------------------


def generate_sp_prepare_choices(
    match: AutoChessMatch,
    round_num: int,
    *,
    choice_event_id: str | None = None,
    option_count: int | None = None,
) -> SpPrepareState:
    """Build and attach the ``SP_PREPARE`` offer pool for ``round_num``."""
    cid, allowed_ids = _resolve_sp_prepare_event_and_pool(match, round_num, choice_event_id)
    if option_count is None:
        option_count = 6
    max_lv = max((p.shop_level for p in match.players.values()), default=1)
    c_type, options = _build_options_for_choice_event(
        match,
        cid,
        option_count=option_count,
        max_tier=max_lv,
        allowed_ids=allowed_ids,
    )
    queue_order = [p.uid_index for p in match.players.values() if p.alive]
    match.rng.shuffle(queue_order)
    sp_state = SpPrepareState(
        round_num=round_num,
        choice_event_id=cid,
        choice_type=c_type,
        options=options,
        queue_order=queue_order,
    )
    match.sp_prepare_offer = sp_state
    return sp_state


def pick_sp_prepare_choice(
    match: AutoChessMatch,
    player: PlayerState,
    slot_id: int,
) -> ChoicePickResult:
    """Resolve ``[331] SpPreparationPickUp`` for ``player``."""
    sp: SpPrepareState | None = match.sp_prepare_offer
    if sp is None:
        return ChoicePickResult(ok=False, error="no_active_sp_prepare")
    if player.uid_index in sp.picked_players:
        return ChoicePickResult(ok=False, error="already_picked_sp_prepare")
    opt = next((o for o in sp.options if o.slot_id == slot_id), None)
    if opt is None:
        return ChoicePickResult(ok=False, error=f"invalid_sp_slot_id:{slot_id}")
    if opt.picked_by is not None:
        return ChoicePickResult(ok=False, error="sp_slot_already_taken")

    res = _apply_choice_option(match, player, opt)
    if res.ok:
        opt.picked_by = player.uid_index
        sp.picked_players.add(player.uid_index)
    return res


def generate_self_choice(
    match: AutoChessMatch,
    player: PlayerState,
    choice_event_id: str,
    *,
    option_count: int = 3,
    tier: int | None = None,
    bond_id: str | None = None,
    select_count: int = 1,
) -> SelfChoiceOffer:
    """Generate a personal ``SelfChoiceOffer`` queued on ``player.pending_choices``."""
    c_type, sp_options = _build_options_for_choice_event(
        match,
        choice_event_id,
        option_count=option_count,
        max_tier=tier if tier is not None else player.shop_level,
        exact_tier=tier,
        bond_id=bond_id,
    )

    shop_slots: list[ShopSlot] = []
    effect_options: list[dict[str, Any]] = []
    for opt in sp_options:
        if opt.chess_id and c_type == int(ChoiceType.EQUIP_FREE):
            shop_slots.append(
                ShopSlot(
                    slot_id=opt.slot_id,
                    chess_id=opt.chess_id,
                    item_type=opt.item_type,
                    tier=match.catalog.get_trap_tier(opt.chess_id),
                    price=opt.price,
                    original_price=match.catalog.get_trap_buy_price(opt.chess_id),
                    is_special=True,
                )
            )
        effect_options.append(
            {
                "slot_id": opt.slot_id,
                "choice_type": opt.choice_type,
                "choice_event_id": opt.choice_event_id,
                "effect_id": opt.effect_id,
                "chess_id": opt.chess_id,
                "item_type": int(opt.item_type),
                "price": opt.price,
                "name": opt.name,
                "desc": opt.desc,
            }
        )

    offer = SelfChoiceOffer(
        choice_id=f"choice_{match.next_inst_id()}",
        choice_event_id=choice_event_id,
        options=shop_slots,
        choice_type=c_type,
        effect_options=effect_options,
        select_count=max(1, select_count),
        picked_count=0,
        offer_kind="choice",
    )
    player.pending_choices.append(offer)
    if shop_slots and not player.special_shop_slots:
        player.special_shop_slots = list(shop_slots)
    return offer


def resolve_self_choice(
    match: AutoChessMatch,
    player: PlayerState,
    slot_id: int,
) -> ChoicePickResult:
    """Unified resolver for ``[333] SelfChoicePickUp`` (triple-merge discovery, equip gifts, bounties, buffs, skill swaps)."""
    if not player.pending_choices:
        return ChoicePickResult(ok=False, error="no_pending_self_choice")

    offer = player.pending_choices[0]

    # Case 1: Effect / bounty / band-skill / equip_free offer built by generate_self_choice
    if offer.effect_options:
        entry = next((e for e in offer.effect_options if e["slot_id"] == slot_id), None)
        if entry is None:
            return ChoicePickResult(ok=False, error=f"invalid_self_choice_slot:{slot_id}")
        if entry.get("picked"):
            return ChoicePickResult(ok=False, error="choice_slot_already_picked")
        opt = SpPrepareOption(
            slot_id=entry["slot_id"],
            choice_type=entry["choice_type"],
            choice_event_id=entry["choice_event_id"],
            effect_id=entry.get("effect_id"),
            chess_id=entry.get("chess_id"),
            item_type=ItemType(entry.get("item_type", int(ItemType.EQUIP))),
            price=int(entry.get("price", 0)),
            name=str(entry.get("name", "")),
            desc=str(entry.get("desc", "")),
        )
        res = _apply_choice_option(match, player, opt)
        if res.ok:
            entry["picked"] = True
            offer.picked_count += 1
            for s in offer.options:
                if s.slot_id == slot_id:
                    s.sold = True
            all_picked = all(bool(e.get("picked")) for e in offer.effect_options)
            if offer.picked_count >= max(1, offer.select_count) or all_picked:
                player.pending_choices.pop(0)
                player.special_shop_slots = (
                    list(player.pending_choices[0].options) if player.pending_choices else []
                )
            else:
                player.special_shop_slots = list(offer.options)
        return res

    # Case 2: Standard shop-slot special offer (triple-merge tier+1 discovery, equip special goods, sell special recruit)
    # buy_chess(is_special=True) respects offer.select_count / offer.picked_count (e.g. 6选2)
    player.special_shop_slots = list(offer.options)
    slot = next((s for s in offer.options if s.slot_id == slot_id), None)
    if slot is None:
        return ChoicePickResult(ok=False, error=f"invalid_self_choice_slot:{slot_id}")

    buy_res = buy_chess(match, player, slot_id, is_special=True)
    if not buy_res.ok:
        return ChoicePickResult(ok=False, error=buy_res.error, choice_event_id=offer.choice_event_id)

    return ChoicePickResult(
        ok=True,
        choice_event_id=offer.choice_event_id,
        choice_type=offer.choice_type,
        chess_id=slot.chess_id,
        gold_delta=buy_res.gold_delta,
        chars_gained=[slot.chess_id] if slot.item_type == ItemType.CHAR else [],
        equips_gained=[slot.chess_id] if slot.item_type == ItemType.EQUIP else [],
        executed_ops=["self_choice_buy"],
    )
