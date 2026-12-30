"""Server-side AutoChess garrison event bus & data-driven blackboard interpreter.

Handles ALL 7 ``SERVER_*`` garrison trigger hooks:
  - ``SERVER_PREP_START``
  - ``SERVER_PREP_FIN``
  - ``SERVER_GAIN``
  - ``SERVER_CHESS_SOLD``
  - ``SERVER_BATTLE_FIN``
  - ``SERVER_PRICE``
  - ``SERVER_REFRESH_SHOP``

Implements data-driven handlers for all 32 ``SERVER_*`` ``effectType``s in
``act3autochess`` V3_1, with safe non-crashing logging for any unknown/future
``effectType``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Callable

from arkbattle.autochess.bonds import (
    add_bond_layer,
    convert_temp_bond_layer,
    get_chess_effective_bonds,
    get_invest_gain_multiplier,
)
from arkbattle.autochess.catalog import GarrisonSpec
from arkbattle.autochess.state import (
    AutoChessMatch,
    ChessInst,
    PlayerState,
    PositionType,
)

logger = logging.getLogger(__name__)


class GarrisonEvent:
    PREP_START = "SERVER_PREP_START"
    PREP_FIN = "SERVER_PREP_FIN"
    GAIN = "SERVER_GAIN"
    CHESS_SOLD = "SERVER_CHESS_SOLD"
    BATTLE_FIN = "SERVER_BATTLE_FIN"
    PRICE = "SERVER_PRICE"
    REFRESH_SHOP = "SERVER_REFRESH_SHOP"

    ALL: tuple[str, ...] = (
        PREP_START,
        PREP_FIN,
        GAIN,
        CHESS_SOLD,
        BATTLE_FIN,
        PRICE,
        REFRESH_SHOP,
    )


@dataclass
class GarrisonDispatchResult:
    event_type: str
    triggered_ids: list[str] = field(default_factory=list)
    bond_deltas: dict[str, int] = field(default_factory=dict)
    gold_next_round: int = 0
    free_refreshes_gained: int = 0
    equips_gained: list[str] = field(default_factory=list)
    chars_gained: list[str] = field(default_factory=list)
    unhandled_effect_types: list[str] = field(default_factory=list)


# Direction offsets for Unity GridPosition = (row, col)
# Disassembly-verified GridPosition..cctor & server.py:decode_pos (row = posCode >> 16, col = posCode & 0xFFFF):
# SharedConsts.Direction: 0=UP (+row), 1=RIGHT (+col), 2=DOWN (-row), 3=LEFT (-col)
_DIR_DELTAS: dict[int, tuple[int, int]] = {
    0: (1, 0),   # UP
    1: (0, 1),   # RIGHT
    2: (-1, 0),  # DOWN
    3: (0, -1),  # LEFT
}


def _find_neighbor_chesses(
    player: PlayerState,
    source: ChessInst,
    *,
    direction_mode: str = "front",
    steps: int = 1,
) -> list[ChessInst]:
    """Find board neighbors directly in front of or behind ``source`` up to ``steps`` tiles."""
    if source.position_type != PositionType.BOARD or source.grid_pos is None:
        return []
    dr, dc = _DIR_DELTAS.get(source.direction, (0, 1))
    if direction_mode == "back":
        dr, dc = -dr, -dc
    sr, sc = source.grid_pos
    pos_map = {
        c.grid_pos: c
        for c in player.chesses.values()
        if c.position_type == PositionType.BOARD and c.grid_pos is not None and c.inst_id != source.inst_id
    }
    found: list[ChessInst] = []
    for step in range(1, steps + 1):
        target = pos_map.get((sr + dr * step, sc + dc * step))
        if target is not None:
            found.append(target)
    return found


def _count_same_row_board_chars(player: PlayerState, source: ChessInst) -> int:
    """Count board chars sharing ``source``'s row (``grid_pos[0]`` in Unity ``(row, col)``)."""
    if source.position_type != PositionType.BOARD or source.grid_pos is None:
        return 0
    row = source.grid_pos[0]
    return sum(
        1
        for c in player.chesses.values()
        if c.position_type == PositionType.BOARD and c.grid_pos is not None and c.grid_pos[0] == row
    )


def _garrison_family_key(garrison_id: str) -> str:
    """Normalize ``garrison_50_a`` / ``garrison_50_b`` -> ``garrison_50`` for shared player counters."""
    return re.sub(r"_[ab]$", "", garrison_id)


def _garrison_requires_active(spec: GarrisonSpec) -> bool:
    """Check whether a bond-adding garrison requires target bonds to be active.

    Inspects the relevant clause of ``spec.description`` without eating literal ``<获得时>`` headers:
    - For ``SERVER_GAIN``: isolates the ``<获得时>`` clause (ignoring paired ``<战斗中>`` text such as
      ``garrison_238_a/b``); returns ``False`` if ``无需激活`` appears or ``已激活`` is absent.
    - For non-``SERVER_GAIN`` garrisons: returns ``False`` only if ``无需激活`` is explicitly stated,
      otherwise ``True`` (all 68/74 non-GAIN bond-adding garrisons in V3_1/V3_1_1 say ``已激活``).
    """
    plain = re.sub(r"</?>|<[@$][^>]*>", "", spec.description or "")
    if spec.event_type == GarrisonEvent.GAIN:
        seg = plain
        m = re.search(r"<获得时>([^\n]*)", plain)
        if m:
            seg = m.group(1)
        if "无需激活" in seg:
            return False
        return "已激活" in seg
    if "无需激活" in plain:
        return False
    return True


def _parse_random_equip_count_from_desc(desc: str) -> int:
    plain = re.sub(r"</?>|<[@$][^>]*>", "", desc or "")
    if "两件" in plain or "2件" in plain:
        return 2
    if "三件" in plain or "3件" in plain:
        return 3
    m = re.search(r"(\d+)\s*件", plain)
    if m:
        return max(1, int(m.group(1)))
    return 1


def _get_effective_sell_price(match: AutoChessMatch, chess: ChessInst) -> int:
    if chess.sell_price_override is not None:
        return chess.sell_price_override + chess.sell_price_bonus
    base = match.catalog.get_char_sell_price(chess.chess_id, is_golden=chess.is_golden)
    return base + chess.sell_price_bonus


def _target_bond_ids_for_garrison(
    match: AutoChessMatch,
    player: PlayerState,
    spec: GarrisonSpec,
    source: ChessInst,
) -> list[str]:
    if spec.inferred_bonds:
        return [b for b in spec.inferred_bonds if b in match.catalog.bonds]
    if spec.inferred_core_bonds_only:
        return [
            bid
            for bid, bstate in player.bonds.items()
            if bstate.active and bid in match.catalog.power_bond_ids
        ]
    if spec.inferred_sub_bonds_only:
        return [
            bid
            for bid, bstate in player.bonds.items()
            if bstate.active
            and bid in match.catalog.bonds
            and bid not in match.catalog.power_bond_ids
            and not match.catalog.bonds[bid].no_stack
        ]
    return sorted(get_chess_effective_bonds(match, player, source))


def _record_bond_add(
    match: AutoChessMatch,
    player: PlayerState,
    bond_id: str,
    delta: int,
    res: GarrisonDispatchResult,
    *,
    require_active: bool = True,
) -> None:
    if delta <= 0:
        return
    added = add_bond_layer(match, player, bond_id, delta, require_active=require_active)
    if added.applied_delta > 0:
        res.bond_deltas[bond_id] = res.bond_deltas.get(bond_id, 0) + added.applied_delta
    if added.equips_rewarded:
        res.equips_gained.extend(added.equips_rewarded)


def _pick_weighted_from_pool(match: AutoChessMatch, pool_name: str) -> str | None:
    entries = match.catalog.balance.named_reward_pools.get(pool_name)
    if not entries:
        return None
    weighted = [(item_id, w) for item_id, raw_w in entries if (w := max(0.0, float(raw_w))) > 0.0]
    if not weighted:
        return entries[0][0]
    total = sum(w for _, w in weighted)
    r = match.rng.random() * total
    acc = 0.0
    for item_id, w in weighted:
        acc += w
        if r < acc:
            return item_id
    return weighted[-1][0]


def _pick_random_char_for_bond(
    match: AutoChessMatch,
    bond_id: str,
    *,
    player: PlayerState | None = None,
    max_tier: int = 6,
    exclude_normal_id: str | None = None,
) -> str | None:
    from arkbattle.autochess.shop import list_available_shop_char_ids

    candidates = list_available_shop_char_ids(
        match,
        player,
        bond_id=bond_id,
        max_tier=max_tier,
        exclude_chess_id=exclude_normal_id,
    )
    if not candidates:
        return None
    return match.rng.choice(candidates)


# ---------------------------------------------------------------------------
# Individual SERVER_* EffectType handlers
# ---------------------------------------------------------------------------

HandlerFn = Callable[
    [AutoChessMatch, PlayerState, ChessInst, GarrisonSpec, dict[str, Any], GarrisonDispatchResult],
    None,
]


def _h_add_bond(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = spec.bb_int("count", 1)
    require_active = _garrison_requires_active(spec)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, count, res, require_active=require_active)


def _h_add_bond_chess_all(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    """Add ``count`` layers to ALL bonds belonging to ``source`` (V3_1_1 ``SERVER_ADD_BOND_CHESS_ALL``)."""
    count = spec.bb_int("count", 1)
    require_active = _garrison_requires_active(spec)
    for bid in sorted(get_chess_effective_bonds(match, player, source)):
        _record_bond_add(match, player, bid, count, res, require_active=require_active)


def _h_gain_equip(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import grant_equip_chess

    eq_id = spec.inferred_equip_id
    if not eq_id:
        return
    count = max(1, spec.bb_int("count", 1))
    for _ in range(count):
        grant_equip_chess(match, player, eq_id, from_pool=False)
        res.equips_gained.append(eq_id)


def _uncap_bond_layers(match: AutoChessMatch) -> bool:
    sb = match.catalog.balance.sandbox
    return bool(sb.enabled and sb.remove_bond_layer_cap)


def _h_add_bond_method(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    method = spec.inferred_add_method or "deck_count"
    multi = spec.bb_int("multi", 1)
    max_cap = 0 if _uncap_bond_layers(match) else spec.bb_int("max", 0)
    targets = _target_bond_ids_for_garrison(match, player, spec, source)

    if method == "deck_count":
        factor = len(player.deck_chesses())
    elif method == "same_row_count":
        factor = _count_same_row_board_chars(player, source)
    elif method == "round_chars_gained":
        factor = player.round_chars_gained
    elif method == "shop_level":
        factor = player.shop_level
    elif method == "distinct_bond_tiers":
        primary_bond = targets[0] if targets else ""
        tiers = {
            c.tier
            for c in player.board_chesses()
            if primary_bond in get_chess_effective_bonds(match, player, c)
        }
        factor = len(tiers)
    else:
        factor = 1

    delta = factor * multi
    if max_cap > 0:
        delta = min(delta, max_cap)
    require_active = _garrison_requires_active(spec)
    for bid in targets:
        _record_bond_add(match, player, bid, delta, res, require_active=require_active)


def _h_add_bond_position(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = spec.bb_int("count", 1)
    dir_mode = spec.inferred_dir or "front"
    affected: list[ChessInst] = [source] + _find_neighbor_chesses(player, source, direction_mode=dir_mode, steps=1)
    bonds_to_boost: set[str] = set()
    for unit in affected:
        bonds_to_boost.update(get_chess_effective_bonds(match, player, unit))
    require_active = _garrison_requires_active(spec)
    for bid in sorted(bonds_to_boost):
        _record_bond_add(match, player, bid, count, res, require_active=require_active)


def _h_add_bond_activated_most_layer(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = spec.bb_int("count", 1)
    active_stackable = [
        b
        for b in player.bonds.values()
        if b.active and b.bond_id in match.catalog.bonds and not match.catalog.bonds[b.bond_id].no_stack
    ]
    if not active_stackable:
        return
    best = max(active_stackable, key=lambda b: (b.layer, -b.bond_identifier))
    _record_bond_add(match, player, best.bond_id, count, res, require_active=True)


def _h_pool_equip(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import grant_equip_chess

    pool_name = spec.inferred_pool or "pool_equip_vict_base"
    count = max(1, spec.bb_int("count", 1))
    if pool_name == "pool_equip_garrison_119":
        pool_entries = match.catalog.balance.named_reward_pools.get(pool_name) or []
        greyy_pool: dict[str, int] = player.band_state.setdefault(
            "greyy_equip_pool",
            {eq_id: 10 for eq_id, _ in pool_entries},
        )
        for _ in range(count):
            avail = [(eq_id, rem) for eq_id, rem in greyy_pool.items() if rem > 0]
            if not avail:
                break
            total = sum(rem for _, rem in avail)
            r = match.rng.randrange(total)
            acc = 0
            picked = avail[-1][0]
            for eq_id, rem in avail:
                acc += rem
                if r < acc:
                    picked = eq_id
                    break
            greyy_pool[picked] -= 1
            grant_equip_chess(match, player, picked, from_pool=False)
            res.equips_gained.append(picked)
        return

    for _ in range(count):
        eq_id = _pick_weighted_from_pool(match, pool_name)
        if eq_id:
            grant_equip_chess(match, player, eq_id, from_pool=False)
            res.equips_gained.append(eq_id)


def _h_add_activated_bond_by_alive_char(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    alive_cnt = int(ctx.get("alive_count", len(player.board_chesses())))
    per = spec.bb_int("count", 1)
    max_cap = 0 if _uncap_bond_layers(match) else spec.bb_int("max_count", 0)
    delta = alive_cnt * per
    if max_cap > 0:
        delta = min(delta, max_cap)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_most_bond(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import grant_char_chess

    check_cnt = spec.bb_int("check_count", 0)
    if check_cnt > 0 and _count_same_row_board_chars(player, source) < check_cnt:
        return
    if not player.bonds:
        return
    best = max(player.bonds.values(), key=lambda b: (b.count, b.layer, -b.bond_identifier))
    if best.count <= 0:
        return
    exclude = match.catalog.resolve_normal_chess_id(source.chess_id) if spec.event_type == GarrisonEvent.CHESS_SOLD else None
    picked = _pick_random_char_for_bond(
        match,
        best.bond_id,
        player=player,
        max_tier=player.shop_level,
        exclude_normal_id=exclude,
    )
    if picked:
        grant_char_chess(match, player, picked, from_pool=True, trigger_gain=True)
        res.chars_gained.append(picked)


def _h_add_refresh_cnt_multiplier_bond_layer(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    mult = spec.bb_int("multiplier", 1)
    max_cap = 0 if _uncap_bond_layers(match) else spec.bb_int("max_layer", 0)
    delta = player.round_refreshes * mult
    if max_cap > 0:
        delta = min(delta, max_cap)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_gain_random_equip(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import grant_equip_chess

    candidates = [
        tid
        for tid, ts in match.catalog.trap_shop_chesses.items()
        if not ts.hide_in_shop
        and ts.item_level <= player.shop_level
        and not ((tspec := match.catalog.trap_chesses.get(tid)) is not None and tspec.is_golden)
    ]
    if not candidates:
        return
    if "count" in spec.blackboard:
        grant_cnt = max(1, spec.bb_int("count", 1))
    else:
        desc_cnt = _parse_random_equip_count_from_desc(spec.description)
        cspec = match.catalog.char_chesses.get(source.chess_id)
        same_type_cnt = (
            sum(
                1
                for gid in cspec.garrison_ids
                if (g := match.catalog.garrisons.get(gid)) is not None
                and g.effect_type == "SERVER_GAIN_RANDOM_EQUIP"
                and g.event_type == spec.event_type
            )
            if cspec is not None
            else 1
        )
        # Note: golden chess_char_6_07_b carries BOTH garrison_158_b & garrison_159_b
        # sharing the combined UI desc "获得两件随机装备" -> 2 // 2 = 1 each -> 2 total (not 4!).
        grant_cnt = max(1, desc_cnt // same_type_cnt) if same_type_cnt >= 2 else desc_cnt
    for _ in range(grant_cnt):
        eq_id = match.rng.choice(candidates)
        grant_equip_chess(match, player, eq_id, from_pool=False)
        res.equips_gained.append(eq_id)


def _h_gain_bond_layer_by_refresh_cnt(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    req_cnt = spec.bb_int("refresh_cnt", 1)
    if player.round_refreshes != req_cnt:
        return
    delta = spec.bb_int("layer", 2)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_once_gold(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    amt = max(1, spec.bb_int("count", 1))
    player.next_round_bonus_gold += amt
    res.gold_next_round += amt


def _h_add_bond_round_coin_cost(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    unit_cost = max(1, spec.bb_int("count", 3))
    layer_per = spec.bb_int("layer", 2)
    max_cap = 0 if _uncap_bond_layers(match) else spec.bb_int("max", 0)
    delta = (player.round_gold_spent // unit_cost) * layer_per
    if max_cap > 0:
        delta = min(delta, max_cap)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_add_bond_in_hand(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = spec.bb_int("count", 1)
    for unit in player.deck_chesses():
        for bid in sorted(get_chess_effective_bonds(match, player, unit)):
            _record_bond_add(match, player, bid, count, res, require_active=True)


def _h_convert_temp_bond(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = spec.bb_int("count", 2)
    targets = _target_bond_ids_for_garrison(match, player, spec, source) or ["ursusShip"]
    for bid in targets:
        converted = convert_temp_bond_layer(player, bid, count)
        if converted > 0:
            res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + converted


def _h_convert_temp_bond_by_bond_char(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    per = spec.bb_int("count", 1)
    targets = _target_bond_ids_for_garrison(match, player, spec, source) or ["ursusShip"]
    target_bid = targets[0]
    char_cnt = sum(
        1 for c in player.board_chesses() if target_bid in get_chess_effective_bonds(match, player, c)
    )
    converted = convert_temp_bond_layer(player, target_bid, char_cnt * per)
    if converted > 0:
        res.bond_deltas[target_bid] = res.bond_deltas.get(target_bid, 0) + converted


def _h_self_sell_price_delta(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    inc = spec.bb_int("count", 1)
    max_bonus = spec.bb_int("max", 3)
    source.sell_price_bonus = min(max_bonus, source.sell_price_bonus + inc)


def _h_add_bond_position_count_sell_price(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    multi = spec.bb_int("multi", 1)
    dir_mode = spec.inferred_dir or "front"
    affected = [source] + _find_neighbor_chesses(player, source, direction_mode=dir_mode, steps=1)
    for unit in affected:
        delta = _get_effective_sell_price(match, unit) * multi
        for bid in sorted(get_chess_effective_bonds(match, player, unit)):
            _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_self_sell_price_fixed(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    price = spec.bb_int("price", 3)
    source.sell_price_override = price


def _h_add_bond_board_sell_price(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    multi = spec.bb_int("multi", 1)
    max_cap = 0 if _uncap_bond_layers(match) else spec.bb_int("max", 12)
    total_sell = sum(_get_effective_sell_price(match, c) for c in player.board_chesses())
    delta = total_sell * multi
    if max_cap > 0:
        delta = min(delta, max_cap)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=True)


def _h_add_bond_upgrade_layer(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    base = spec.bb_int("count", 1)
    step = spec.bb_int("delta_count", 1)
    max_extra = spec.bb_int("max_count", 11)
    family_key = _garrison_family_key(spec.garrison_id)
    prev = player.garrison_player_trigger_counts.get(family_key, 0)
    delta = base + (prev * step if _uncap_bond_layers(match) else min(max_extra, prev * step))
    player.garrison_player_trigger_counts[family_key] = prev + 1
    source.garrison_trigger_counts[spec.garrison_id] = prev + 1
    require_active = _garrison_requires_active(spec)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=require_active)


def _h_gain_special_refresh_bond_char(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = max(1, spec.bb_int("count", 1))
    targets = _target_bond_ids_for_garrison(match, player, spec, source)
    if targets:
        player.special_refresh_bond_queue.append((targets[0], count))


def _h_pool_char(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import grant_char_chess

    check_cnt = spec.bb_int("check_count", 0)
    if check_cnt > 0 and _count_same_row_board_chars(player, source) < check_cnt:
        return
    pool_name = spec.inferred_pool or "pool_chess_glady"
    entries = match.catalog.balance.named_reward_pools.get(pool_name) or []
    count = max(1, spec.bb_int("count", 1))
    for _ in range(count):
        eligible = [
            (cid, max(0.0, float(w)))
            for cid, w in entries
            if match.char_pool.get(cid, 0) > 0
        ]
        if not eligible:
            break
        positive = [(cid, w) for cid, w in eligible if w > 0.0]
        if not positive:
            cid = match.rng.choice([c for c, _ in eligible])
        else:
            total = sum(w for _, w in positive)
            r = match.rng.random() * total
            acc = 0.0
            cid = positive[-1][0]
            for cand_id, w in positive:
                acc += w
                if r < acc:
                    cid = cand_id
                    break
        grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
        res.chars_gained.append(cid)


def _h_gain_free_refresh_count(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    count = max(1, spec.bb_int("count", 1))
    player.free_refresh_count += count
    res.free_refreshes_gained += count


def _h_gain_free_refresh_upgrade_count(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    base = spec.bb_int("count", 1)
    n = max(1, spec.bb_int("n", 2))
    step = spec.bb_int("delta_count", 1)
    max_extra = spec.bb_int("max_count", 2)
    family_key = _garrison_family_key(spec.garrison_id)
    prev = player.garrison_player_trigger_counts.get(family_key, 0)
    gain = base + min(max_extra, (prev // n) * step)
    player.garrison_player_trigger_counts[family_key] = prev + 1
    source.garrison_trigger_counts[spec.garrison_id] = prev + 1
    player.free_refresh_count += gain
    res.free_refreshes_gained += gain


def _h_add_bond_board_equip_char(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    per = spec.bb_int("count", 2)
    filter_bond = spec.bb_str("filter_bond_id", "").strip()
    if filter_bond:
        equipped_cnt = sum(
            1
            for c in player.board_chesses()
            if c.attached_equip_ids and filter_bond in get_chess_effective_bonds(match, player, c)
        )
    else:
        equipped_cnt = sum(1 for c in player.board_chesses() if c.attached_equip_ids)
    delta = equipped_cnt * per
    require_active = _garrison_requires_active(spec)
    for bid in _target_bond_ids_for_garrison(match, player, spec, source):
        _record_bond_add(match, player, bid, delta, res, require_active=require_active)


def _h_upgrade_self_equip(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    for eq_inst_id in list(source.attached_equip_ids):
        eq = player.equips.get(eq_inst_id)
        if eq is None or eq.is_golden:
            continue
        tspec = match.catalog.trap_chesses.get(eq.chess_id)
        if tspec and tspec.upgrade_chess_id and tspec.upgrade_chess_id in match.catalog.trap_chesses:
            gold_spec = match.catalog.trap_chesses[tspec.upgrade_chess_id]
            eq.chess_id = gold_spec.chess_id
            eq.is_golden = True
            eq.effect_id = gold_spec.effect_id
            eq.give_bond_id = gold_spec.give_bond_id


def _h_sell_chess_gain_special_goods(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    from arkbattle.autochess.shop import create_special_recruit_offer

    tier = 5 if source.is_golden else 1
    create_special_recruit_offer(
        match,
        player,
        tier=tier,
        count=3,
        choice_event_id=f"sell_special_{spec.garrison_id}",
        offer_kind="buff",
    )


def _h_front_same_effect_prep_fin(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    if ctx.get("_depth", 0) >= 2:
        return
    neighbors = _find_neighbor_chesses(player, source, direction_mode="front", steps=1)
    if not neighbors:
        return
    front = neighbors[0]
    sub_ctx = dict(ctx, _depth=ctx.get("_depth", 0) + 1)
    for gid in player.get_chess_garrison_ids(front.chess_id, match.catalog, is_golden=front.is_golden):
        gspec = match.catalog.garrisons.get(gid)
        if gspec and gspec.event_type == GarrisonEvent.PREP_FIN and gspec.effect_type != "SERVER_FRONT_SAME_EFFECT_PREP_FIN":
            _execute_single_garrison(match, player, source, gspec, sub_ctx, res)


def _h_trigger_another(match: AutoChessMatch, player: PlayerState, source: ChessInst, spec: GarrisonSpec, ctx: dict[str, Any], res: GarrisonDispatchResult) -> None:
    if ctx.get("_depth", 0) >= 2:
        return
    steps = max(1, spec.bb_int("count", 1))
    neighbors = _find_neighbor_chesses(player, source, direction_mode="front", steps=steps)
    sub_ctx = dict(ctx, _depth=ctx.get("_depth", 0) + 1)
    for unit in neighbors:
        sub_res = dispatch_garrisons(match, player, GarrisonEvent.GAIN, source_chess=unit, context=sub_ctx)
        res.triggered_ids.extend(sub_res.triggered_ids)
        for bid, d in sub_res.bond_deltas.items():
            res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + d
        res.gold_next_round += sub_res.gold_next_round
        res.equips_gained.extend(sub_res.equips_gained)
        res.chars_gained.extend(sub_res.chars_gained)
        res.free_refreshes_gained += sub_res.free_refreshes_gained


_HANDLERS: dict[str, HandlerFn] = {
    "SERVER_ADD_BOND": _h_add_bond,
    "SERVER_ADD_BOND_CHESS_ALL": _h_add_bond_chess_all,
    "SERVER_GAIN_EQUIP": _h_gain_equip,
    "SERVER_ADD_BOND_METHOD": _h_add_bond_method,
    "SERVER_ADD_BOND_POSITION": _h_add_bond_position,
    "SERVER_ADD_BOND_ACTIVATED_MOST_LAYER": _h_add_bond_activated_most_layer,
    "SERVER_POOL_EQUIP": _h_pool_equip,
    "SERVER_ADD_ACTIVATED_BOND_BY_ALIVE_CHAR": _h_add_activated_bond_by_alive_char,
    "SERVER_MOST_BOND": _h_most_bond,
    "SERVER_ADD_REFRESH_CNT_MULTIPLIER_BOND_LAYER": _h_add_refresh_cnt_multiplier_bond_layer,
    "SERVER_GAIN_RANDOM_EQUIP": _h_gain_random_equip,
    "SERVER_GAIN_BOND_LAYER_BY_REFRESH_CNT": _h_gain_bond_layer_by_refresh_cnt,
    "SERVER_ONCE_GOLD": _h_once_gold,
    "SERVER_ADD_BOND_ROUND_COIN_COST": _h_add_bond_round_coin_cost,
    "SERVER_ADD_BOND_IN_HAND": _h_add_bond_in_hand,
    "SERVER_CONVERT_TEMP_BOND": _h_convert_temp_bond,
    "SERVER_CONVERT_TEMP_BOND_BY_BOND_CHAR": _h_convert_temp_bond_by_bond_char,
    "SERVER_SELF_SELL_PRICE_DELTA": _h_self_sell_price_delta,
    "SERVER_ADD_BOND_POSITION_COUNT_SELL_PRICE": _h_add_bond_position_count_sell_price,
    "SERVER_SELF_SELL_PRICE_FIXED": _h_self_sell_price_fixed,
    "SERVER_ADD_BOND_BOARD_SELL_PRICE": _h_add_bond_board_sell_price,
    "SERVER_ADD_BOND_UPGRADE_LAYER": _h_add_bond_upgrade_layer,
    "SERVER_GAIN_SPECIAL_REFRESH_BOND_CHAR": _h_gain_special_refresh_bond_char,
    "SERVER_POOL_CHAR": _h_pool_char,
    "SERVER_GAIN_FREE_REFRESH_COUNT": _h_gain_free_refresh_count,
    "SERVER_GAIN_FREE_REFRESH_UPGRADE_COUNT": _h_gain_free_refresh_upgrade_count,
    "SERVER_ADD_BOND_BOARD_EQUIP_CHAR": _h_add_bond_board_equip_char,
    "SERVER_UPGRADE_SELF_EQUIP": _h_upgrade_self_equip,
    "SERVER_SELL_CHESS_GAIN_SPECIAL_GOODS": _h_sell_chess_gain_special_goods,
    "SERVER_FRONT_SAME_EFFECT_PREP_FIN": _h_front_same_effect_prep_fin,
    "SERVER_TRIGGER_ANOTHER": _h_trigger_another,
    "SERVER_TRIGGER_FRONT_COUNT": _h_trigger_another,
}


def get_supported_effect_types() -> frozenset[str]:
    """Return all ``SERVER_*`` garrison ``effectType``s handled by the dispatcher."""
    return frozenset(_HANDLERS.keys()) | frozenset({"SERVER_CHESS_PRICE"})


def _execute_single_garrison(
    match: AutoChessMatch,
    player: PlayerState,
    source: ChessInst,
    spec: GarrisonSpec,
    ctx: dict[str, Any],
    res: GarrisonDispatchResult,
) -> None:
    et = spec.effect_type or ""
    handler = _HANDLERS.get(et)
    if handler is None:
        logger.info("Unhandled AutoChess garrison effectType=%s (id=%s)", et, spec.garrison_id)
        res.unhandled_effect_types.append(et)
        return
    handler(match, player, source, spec, ctx, res)
    res.triggered_ids.append(spec.garrison_id)


def compute_garrison_price_discount(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
) -> int:
    """Evaluate ``SERVER_PRICE`` garrisons attached to ``chess_id`` (returns discount delta)."""
    discount = 0
    for gid in player.get_chess_garrison_ids(chess_id, match.catalog):
        gspec = match.catalog.garrisons.get(gid)
        if gspec is None or gspec.event_type != GarrisonEvent.PRICE:
            continue
        if gspec.effect_type == "SERVER_CHESS_PRICE":
            discount += max(0, gspec.bb_int("price", 0))
    return discount


def dispatch_garrisons(
    match: AutoChessMatch,
    player: PlayerState,
    event_type: str,
    *,
    source_chess: ChessInst | None = None,
    context: dict[str, Any] | None = None,
) -> GarrisonDispatchResult:
    """Dispatch all eligible ``SERVER_*`` garrisons for ``event_type``.

    - For ``SERVER_GAIN`` and ``SERVER_CHESS_SOLD``, evaluates garrisons on
      ``source_chess`` (and respects ``investShip`` 2x/3x trigger multiplier for
      ``SERVER_GAIN``).
    - For board/round events (``SERVER_PREP_START``, ``SERVER_PREP_FIN``,
      ``SERVER_BATTLE_FIN``, ``SERVER_REFRESH_SHOP``), iterates over all owned
      chesses on ``BOARD`` (plus ``DECK`` if ``spec.works_in_deck``).
    """
    ctx = dict(context or {})
    res = GarrisonDispatchResult(event_type=event_type)

    if event_type in (GarrisonEvent.GAIN, GarrisonEvent.CHESS_SOLD):
        if source_chess is None:
            return res
        targets = [source_chess]
    elif source_chess is not None:
        targets = [source_chess]
    else:
        targets = list(player.chesses.values())

    repeat = (
        get_invest_gain_multiplier(match, player)
        if event_type == GarrisonEvent.GAIN
        else 1
    )

    for unit in targets:
        for gid in player.get_chess_garrison_ids(unit.chess_id, match.catalog, is_golden=unit.is_golden):
            gspec = match.catalog.garrisons.get(gid)
            if gspec is None or gspec.event_type != event_type:
                continue
            if event_type not in (GarrisonEvent.GAIN, GarrisonEvent.CHESS_SOLD):
                if unit.position_type != PositionType.BOARD and not gspec.works_in_deck:
                    continue
            times = 1 if gspec.effect_type == "SERVER_SELF_SELL_PRICE_FIXED" else repeat
            for _ in range(times):
                _execute_single_garrison(match, player, unit, gspec, ctx, res)

    return res
