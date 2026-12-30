"""Authoritative AutoChess bond recalculation & layer-reward subsystem (all 26 bonds).

Supports every ``ActiveCondition`` (``BOARD=0``, ``BOARD_AND_DECK=1``, ``DECK=2``,
``BOARD_ALL_CHESS=3``), every ``ActiveConditionTemplate``
(``count_threshold_upward``, ``count_threshold_downward``,
``count_threshold_upward_golden``), ``maniShip`` (+1 to active core/power bonds),
equip-granted bonds (``giveBondId`` / ``canGiveBond``), ``maxLayer`` clamping,
temporary vs permanent stacks (``ursusShip``), and all server-side layer-reward
bond effects (``bond_layer_added_reward_equip``, ``bond_layer_gain_coin``,
``bond_goods_disc_tier2``, ``bond_refresh_shop_next_free``,
``bond_layer_shop_same_tier``, ``bond_layer_char_garrison_bonus``,
``bond_activated_add_layer``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from arkbattle.autochess.catalog import BondSpec
from arkbattle.autochess.state import (
    AutoChessMatch,
    BondRuntimeState,
    ChessInst,
    PlayerState,
    PositionType,
)


# ActAutoChessBondActiveConditionType (dump.cs:159901)
COND_BOARD = 0
COND_BOARD_AND_DECK = 1
COND_DECK = 2
COND_BOARD_ALL_CHESS = 3


@dataclass
class BondLayerResult:
    bond_id: str
    requested_delta: int
    applied_delta: int
    new_layer: int
    new_temp_layer: int
    gold_rewarded: int = 0
    equips_rewarded: list[str] = field(default_factory=list)


def get_chess_effective_bonds(
    match: AutoChessMatch,
    player: PlayerState,
    chess: ChessInst,
) -> set[str]:
    """Return all bond IDs currently possessed by ``chess`` (native + mirror-equip granted + extra).

    Normal equips (``can_give_bond == False``) carry ``give_bond_id`` solely as metadata
    for ``变形同构体`` (``can_give_bond == True``) and MUST NOT grant that bond on their own.
    Only when the unit also carries an equip with ``can_give_bond == True`` are the
    ``give_bond_id`` values of its attached equips added to its effective bonds.
    """
    catalog = match.catalog
    bonds: set[str] = set()
    spec = catalog.char_chesses.get(chess.chess_id)
    if spec is not None:
        bonds.update(spec.bond_ids)
    diy_cfg = player.get_diy_slot(chess.chess_id, catalog)
    if diy_cfg is not None:
        bonds.update(diy_cfg.bond_ids)
    bonds.update(chess.extra_bond_ids)

    equip_bonds: list[str] = []
    has_mirror_equip = False
    for eq_inst_id in chess.attached_equip_ids:
        eq = player.equips.get(eq_inst_id)
        if eq is None:
            continue
        tspec = catalog.trap_chesses.get(eq.chess_id)
        if tspec is not None and tspec.can_give_bond:
            has_mirror_equip = True
        gb = eq.give_bond_id or (tspec.give_bond_id if tspec is not None else None)
        if gb:
            equip_bonds.append(gb)

    if has_mirror_equip and equip_bonds:
        bonds.update(equip_bonds)

    return bonds


def _evaluate_bond_activation(spec: BondSpec, count: int, threshold_delta: int = 0) -> bool:
    tmpl = spec.active_condition_template
    if tmpl == "count_threshold_downward":
        # e.g. soloShip: ActiveCount=1, ActiveParamList=['1', '2'] -> active when 1 <= count < 2
        low = int(spec.active_param_list[0]) if len(spec.active_param_list) >= 1 else spec.active_count
        high = int(spec.active_param_list[1]) if len(spec.active_param_list) >= 2 else (low + 1)
        return max(1, low + threshold_delta) <= count < max(2, high + threshold_delta)
    if tmpl == "count_threshold_upward_golden":
        threshold = int(spec.active_param_list[0]) if spec.active_param_list else spec.active_count
        return count >= max(1, threshold + threshold_delta)
    # Default: count_threshold_upward
    threshold = int(spec.active_param_list[0]) if spec.active_param_list else spec.active_count
    return count >= max(1, threshold + threshold_delta)


def _count_bond_units(
    match: AutoChessMatch,
    player: PlayerState,
    spec: BondSpec,
    chess_bond_cache: dict[int, set[str]],
) -> int:
    cond = spec.active_condition
    tmpl = spec.active_condition_template

    # suntShip: BOARD_ALL_CHESS + count_threshold_upward_golden counts ALL golden pieces on board
    if cond == COND_BOARD_ALL_CHESS and tmpl == "count_threshold_upward_golden":
        return sum(
            1
            for c in player.chesses.values()
            if c.position_type == PositionType.BOARD and c.is_golden
        )

    if cond == COND_BOARD_ALL_CHESS:
        return sum(
            1
            for c in player.chesses.values()
            if c.position_type == PositionType.BOARD and spec.bond_id in chess_bond_cache[c.inst_id]
        )

    # Distinct operator count by char_id (or normal chess_id)
    seen_chars: set[str] = set()
    for c in player.chesses.values():
        if cond == COND_BOARD and c.position_type != PositionType.BOARD:
            continue
        if cond == COND_DECK and c.position_type != PositionType.DECK:
            continue
        if cond == COND_BOARD_AND_DECK and c.position_type not in (PositionType.BOARD, PositionType.DECK):
            continue
        if spec.bond_id in chess_bond_cache[c.inst_id]:
            seen_chars.add(c.char_id or match.catalog.resolve_normal_chess_id(c.chess_id))
    return len(seen_chars)


def recalculate_bonds(
    match: AutoChessMatch,
    player: PlayerState,
    *,
    include_all_catalog_bonds: bool = False,
) -> dict[str, BondRuntimeState]:
    """Recalculate active flags and counts for all bonds on ``player``.

    Preserves accumulated ``layer``, ``temp_layer``, and ``rewarded_milestones``.
    """
    catalog = match.catalog
    chess_bond_cache: dict[int, set[str]] = {
        c.inst_id: get_chess_effective_bonds(match, player, c)
        for c in player.chesses.values()
    }

    # Banned bonds only filter the shop/card pool; any bond whose units are owned/deployed
    # in-match can still activate and stack normally (verified against official AutoChess rules).
    bond_ids = (
        list(catalog.bonds.keys())
        if include_all_catalog_bonds
        else list(catalog.get_mode_active_bonds(match.mode_id) or catalog.bonds.keys())
    )

    sb = catalog.balance.sandbox
    uncap_layers = bool(sb.enabled and sb.remove_bond_layer_cap)
    global_th_delta = int(sb.bond_threshold_delta) if (sb.enabled and sb.bond_threshold_delta) else 0

    # Ensure every tracked bond has a BondRuntimeState
    for bid in bond_ids:
        if bid not in player.bonds and bid in catalog.bonds:
            spec = catalog.bonds[bid]
            eff_max = 32767 if (uncap_layers and spec.max_layer > 0) else spec.max_layer
            player.bonds[bid] = BondRuntimeState(
                bond_id=bid,
                bond_identifier=spec.identifier,
                max_layer=eff_max,
            )

    # Pass 1: raw counts for every bond
    raw_counts: dict[str, int] = {}
    for bid in bond_ids:
        spec = catalog.bonds.get(bid)
        if spec is None:
            continue
        raw_counts[bid] = _count_bond_units(match, player, spec, chess_bond_cache)

    # Determine if maniShip (ActiveType == 2, "调和") is active
    mani_bonus = 0
    mani_spec = catalog.bonds.get("maniShip")
    if mani_spec is not None and "maniShip" in raw_counts:
        mani_th_delta = global_th_delta
        for ov in match.rule_overrides:
            deltas = getattr(ov, "bond_threshold_deltas", None)
            if isinstance(deltas, dict) and "maniShip" in deltas:
                mani_th_delta += int(deltas["maniShip"])
        mani_active = _evaluate_bond_activation(
            mani_spec,
            raw_counts["maniShip"],
            threshold_delta=mani_th_delta,
        )
        if mani_active:
            mani_eff = catalog.effects.get(mani_spec.effect_id)
            bonus = 1
            if mani_eff is not None:
                for b in mani_eff.buffs:
                    if b.key == "other_bond_add_trigger_cnt":
                        bonus = max(1, b.bb_int("count", 1))
            mani_bonus = bonus

    # Pass 2: apply maniShip (+1 to core/power bonds that have >= 1 member on board) and evaluate activation
    for bid in bond_ids:
        spec = catalog.bonds.get(bid)
        if spec is None:
            continue
        cnt = raw_counts.get(bid, 0)
        if mani_bonus > 0 and spec.is_power and cnt >= 1:
            cnt += mani_bonus
        th_delta = global_th_delta
        for ov in match.rule_overrides:
            deltas = getattr(ov, "bond_threshold_deltas", None)
            if isinstance(deltas, dict) and bid in deltas:
                th_delta += int(deltas[bid])
        state = player.bonds[bid]
        state.bond_identifier = spec.identifier
        state.max_layer = 32767 if (uncap_layers and spec.max_layer > 0) else spec.max_layer
        state.count = cnt
        state.active = _evaluate_bond_activation(spec, cnt, threshold_delta=th_delta)

    return player.bonds


def _draw_weighted_pool_item(match: AutoChessMatch, pool_name: str) -> str | None:
    entries = match.catalog.balance.named_reward_pools.get(pool_name)
    if not entries:
        return None
    weighted = [(item_id, w) for item_id, raw_w in entries if (w := max(0.0, float(raw_w))) > 0.0]
    if not weighted:
        return entries[0][0]
    total_w = sum(w for _, w in weighted)
    roll = match.rng.random() * total_w
    acc = 0.0
    for item_id, weight in weighted:
        acc += weight
        if roll < acc:
            return item_id
    return weighted[-1][0]


def _resolve_bond_reward_pool(bond_id: str, bb_pool_str: str) -> str:
    if bb_pool_str:
        return bb_pool_str
    if bond_id == "victoriaShip":
        return "pool_equip_vict"
    if bond_id == "kjeragShip":
        return "pool_equip_kjeragbond2"
    return "pool_equip_vict"


def add_bond_layer(
    match: AutoChessMatch,
    player: PlayerState,
    bond_id: str,
    delta: int,
    *,
    temporary: bool = False,
    require_active: bool = False,
) -> BondLayerResult:
    """Add ``delta`` stacks to ``bond_id``, clamp by ``maxLayer``, and execute server layer rewards."""
    catalog = match.catalog
    spec = catalog.bonds.get(bond_id)
    if spec is None:
        return BondLayerResult(bond_id=bond_id, requested_delta=delta, applied_delta=0, new_layer=0, new_temp_layer=0)

    sb = catalog.balance.sandbox
    uncap_layers = bool(sb.enabled and sb.remove_bond_layer_cap)
    eff_max = 32767 if (uncap_layers and spec.max_layer > 0) else spec.max_layer

    if bond_id not in player.bonds:
        player.bonds[bond_id] = BondRuntimeState(
            bond_id=bond_id,
            bond_identifier=spec.identifier,
            max_layer=eff_max,
        )
    bstate = player.bonds[bond_id]
    bstate.max_layer = eff_max

    if delta <= 0 or spec.no_stack:
        return BondLayerResult(
            bond_id=bond_id,
            requested_delta=delta,
            applied_delta=0,
            new_layer=bstate.layer,
            new_temp_layer=bstate.temp_layer,
        )
    mult = float(sb.bond_layer_multiplier) if (sb.enabled and sb.bond_layer_multiplier != 1.0) else 1.0
    if match.rule_overrides:
        for ov in match.rule_overrides:
            m_map = getattr(ov, "bond_layer_multipliers", None)
            if isinstance(m_map, dict):
                if bond_id in m_map:
                    mult *= float(m_map[bond_id])
                elif "*" in m_map:
                    mult *= float(m_map["*"])
    if mult != 1.0:
        delta = max(1, int(round(delta * mult)))
    if require_active and not bstate.active:
        return BondLayerResult(
            bond_id=bond_id,
            requested_delta=delta,
            applied_delta=0,
            new_layer=bstate.layer,
            new_temp_layer=bstate.temp_layer,
        )

    if temporary:
        before = bstate.temp_layer
        bstate.temp_layer = min(32767, bstate.temp_layer + delta)
        if bstate.max_layer > 0:
            max_temp = max(0, min(32767, bstate.max_layer) - bstate.layer)
            bstate.temp_layer = min(bstate.temp_layer, max_temp)
        applied = bstate.temp_layer - before
        return BondLayerResult(
            bond_id=bond_id,
            requested_delta=delta,
            applied_delta=applied,
            new_layer=bstate.layer,
            new_temp_layer=bstate.temp_layer,
        )

    before = bstate.layer
    bstate.layer = min(32767, bstate.layer + delta)
    if bstate.max_layer > 0:
        bstate.layer = min(bstate.layer, min(32767, bstate.max_layer))
    applied = bstate.layer - before

    result = BondLayerResult(
        bond_id=bond_id,
        requested_delta=delta,
        applied_delta=applied,
        new_layer=bstate.layer,
        new_temp_layer=bstate.temp_layer,
    )

    if applied <= 0:
        return result

    # Execute server-side layer-reward bond effects (bondeffect_victoria, kjerag, visi)
    # Per GameTipsList ("只有在盟约被激活时才会发挥作用"), bond milestone rewards require bstate.active.
    # Raw activity_table.json (V3_1 & V3_1_1) descriptions all use repeating "<每叠加N层>":
    #   - victoriaShip: <每叠加25层>获得1件带有随机效果的维式重锤
    #   - kjeragShip:   <每叠加100层>获得1件谢拉格不融冰
    #   - visiShip:     <每叠加10层>获得一次2资金
    eff = catalog.effects.get(spec.effect_id)
    if eff is not None and bstate.active:
        for buff in eff.buffs:
            if buff.key == "bond_layer_added_reward_equip":
                step = max(1, buff.bb_int("layer", 25))
                grant_cnt = max(1, buff.bb_int("count", 1))
                new_milestones = bstate.layer // step
                triggered = new_milestones - bstate.rewarded_milestones
                if triggered > 0:
                    bstate.rewarded_milestones = new_milestones
                    pool_name = _resolve_bond_reward_pool(bond_id, buff.bb_str("pool"))
                    from arkbattle.autochess.shop import grant_equip_chess

                    for _ in range(min(20, triggered * grant_cnt)):
                        eq_id = _draw_weighted_pool_item(match, pool_name)
                        if eq_id:
                            grant_equip_chess(match, player, eq_id, from_pool=False)
                            result.equips_rewarded.append(eq_id)
            elif buff.key == "bond_layer_gain_coin":
                step = max(1, buff.bb_int("layer", 10))
                coin_per = max(1, buff.bb_int("count", 2))
                new_milestones = bstate.layer // step
                triggered = new_milestones - bstate.rewarded_milestones
                if triggered > 0:
                    bstate.rewarded_milestones = new_milestones
                    gained = triggered * coin_per
                    player.gold += gained
                    result.gold_rewarded += gained

    return result


def clear_temp_bond_layers(player: PlayerState) -> None:
    """Reset temporary bond stacks (e.g. ``ursusShip``) at the start of a new round."""
    for bstate in player.bonds.values():
        bstate.temp_layer = 0


def convert_temp_bond_layer(
    player: PlayerState,
    bond_id: str,
    amount: int,
) -> int:
    """Convert up to ``amount`` temporary stacks (e.g. ``ursusShip``) into permanent stacks."""
    bstate = player.bonds.get(bond_id)
    if bstate is None or amount <= 0 or bstate.temp_layer <= 0:
        return 0
    converted = min(amount, bstate.temp_layer)
    bstate.temp_layer -= converted
    bstate.layer = min(32767, bstate.layer + converted)
    if bstate.max_layer > 0:
        bstate.layer = min(bstate.layer, min(32767, bstate.max_layer))
    return converted


# ---------------------------------------------------------------------------
# Bond-level server rule helpers queried by shop.py / garrisons.py / waves.py
# ---------------------------------------------------------------------------


def get_invest_gain_multiplier(match: AutoChessMatch, player: PlayerState) -> int:
    """Return ``SERVER_GAIN`` trigger multiplier from ``investShip`` (1, 2, or 3)."""
    bstate = player.bonds.get("investShip")
    if bstate is None or not bstate.active:
        return 1
    spec = match.catalog.bonds.get("investShip")
    if spec is None:
        return 2
    eff = match.catalog.effects.get(spec.effect_id)
    if eff is None:
        return 2
    mult = 1
    for buff in eff.buffs:
        if buff.key == "bond_layer_char_garrison_bonus":
            req_layer = buff.bb_int("layer", 0)
            cnt = buff.bb_int("count", 2)
            if bstate.layer >= req_layer:
                mult = max(mult, cnt)
    return mult


def get_visi_buy_discount(match: AutoChessMatch, player: PlayerState, chess_id: str) -> int:
    """Return buy-price discount from ``visiShip`` (80 layers -> -1, 150 layers -> -2)."""
    bstate = player.bonds.get("visiShip")
    if bstate is None or not bstate.active:
        return 0
    diy_cfg = player.get_diy_slot(chess_id, match.catalog)
    if diy_cfg is not None:
        bond_ids: tuple[str, ...] = diy_cfg.bond_ids
    else:
        cspec = match.catalog.char_chesses.get(chess_id)
        bond_ids = cspec.bond_ids if cspec is not None else ()
    if "visiShip" not in bond_ids:
        return 0
    discount = 0
    if bstate.layer >= 80:
        discount += 1
    if bstate.layer >= 150:
        discount += 1
    return discount


def roll_mira_free_refresh_proc(match: AutoChessMatch, player: PlayerState) -> bool:
    """Check ``miraShip`` ``bond_refresh_shop_next_free`` probability roll."""
    bstate = player.bonds.get("miraShip")
    if bstate is None or not bstate.active:
        return False
    spec = match.catalog.bonds.get("miraShip")
    eff = match.catalog.effects.get(spec.effect_id) if spec else None
    base_prob = 0.18
    per_layer = 0.0025
    if eff is not None:
        for buff in eff.buffs:
            if buff.key == "bond_refresh_shop_next_free":
                base_prob = buff.bb_float("baseprob", 0.18)
                per_layer = buff.bb_float("prob", 0.0025)
    prob = min(1.0, base_prob + bstate.layer * per_layer)
    if match.rng.random() < prob:
        player.free_refresh_count += 1
        return True
    return False


def has_mira_same_tier_guarantee(player: PlayerState) -> bool:
    """True if ``miraShip`` is active and reached >= 100 layers."""
    bstate = player.bonds.get("miraShip")
    return bool(bstate is not None and bstate.active and bstate.layer >= 100)


def apply_prep_end_bond_effects(match: AutoChessMatch, player: PlayerState) -> list[BondLayerResult]:
    """Apply server-side prep-end bond effects (e.g. ``deputShip`` ``bond_activated_add_layer``)."""
    results: list[BondLayerResult] = []
    deput = player.bonds.get("deputShip")
    if deput is not None and deput.active:
        spec = match.catalog.bonds.get("deputShip")
        eff = match.catalog.effects.get(spec.effect_id) if spec else None
        delta = 2
        if eff is not None:
            for buff in eff.buffs:
                if buff.key == "bond_activated_add_layer":
                    threshold = buff.bb_int("count", 3)
                    delta = buff.bb_int("more_layer", 4) if deput.count >= threshold else buff.bb_int("layer", 2)
        for bid, bstate in list(player.bonds.items()):
            if bid != "deputShip" and bstate.active and not match.catalog.bonds[bid].no_stack:
                results.append(add_bond_layer(match, player, bid, delta, require_active=True))
    return results
