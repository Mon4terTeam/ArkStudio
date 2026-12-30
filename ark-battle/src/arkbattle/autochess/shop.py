"""Authoritative AutoChess shop, shared card pool, triple-merge, and equip-fusion engine.

Implements:
  - Shared operator & equip card pool draw/return
  - ``refresh_shop`` (1 gold unless free / miraShip / sandbox, respects frozen slots)
  - ``toggle_freeze`` (slot freeze persistence)
  - ``upgrade_shop`` (uses ``ShopLevelDataDict`` + per-round ``decay_upgrade_price``)
  - ``buy_chess`` -> 3-to-1 triple merge (and exact 2-to-1 rule for ``chess_char_2_18_a``
    or any ``upgradeNum == 2``) with tier+1 discovery choice offer, 2-to-1 equip golden
    merge (``upgradeNum == 2``), and 10->5 equip fusion (``canFuse`` + ``fuseWith`` ->
    ``fuseResult``)
  - ``sell_chess`` -> returns copies to pool, grants sell gold, triggers
    ``SERVER_CHESS_SOLD``
  - ``equip_item`` -> attaches/replaces equip, applies ``giveBondId`` & equip hooks
  - ``move_chess`` -> validates board deploy limit & recalculates bonds
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from arkbattle.autochess.bonds import (
    add_bond_layer,
    get_visi_buy_discount,
    has_mira_same_tier_guarantee,
    recalculate_bonds,
    roll_mira_free_refresh_proc,
)
from arkbattle.autochess.garrisons import (
    GarrisonEvent,
    compute_garrison_price_discount,
    dispatch_garrisons,
)
from arkbattle.autochess.state import (
    AutoChessMatch,
    ChessInst,
    EquipInst,
    ItemType,
    PlayerState,
    PositionType,
    SelfChoiceOffer,
    ShopSlot,
)


@dataclass
class MergeEvent:
    item_type: ItemType
    source_chess_id: str
    result_chess_id: str
    result_inst_id: int
    consumed_inst_ids: list[int]
    discovery_offer: SelfChoiceOffer | None = None


@dataclass
class FuseEvent:
    ingredient_a: str
    ingredient_b: str
    result_chess_id: str
    result_inst_id: int
    consumed_inst_ids: list[int]


@dataclass
class EquipEvent:
    ok: bool
    error: str = ""
    equip_inst_id: int = 0
    target_inst_id: int = 0
    replaced_equip_inst_id: int | None = None
    granted_bond_id: str | None = None


@dataclass
class ShopActionResult:
    ok: bool
    error: str = ""
    gold_delta: int = 0
    created_inst_id: int | None = None
    merges: list[MergeEvent] = field(default_factory=list)
    fusions: list[FuseEvent] = field(default_factory=list)
    discovery_offer: SelfChoiceOffer | None = None


# ---------------------------------------------------------------------------
# Pool & price helpers
# ---------------------------------------------------------------------------


def _effective_char_upgrade_num(catalog: Any, spec: Any) -> int:
    if spec is None or spec.upgrade_num <= 0:
        return 0
    sb = catalog.balance.sandbox
    if sb.enabled and sb.char_merge_count is not None:
        return max(2, min(int(spec.upgrade_num), int(sb.char_merge_count)))
    return int(spec.upgrade_num)


def take_from_pool(pool: dict[str, int], chess_id: str, count: int = 1) -> int:
    """Deduct up to ``count`` copies from shared pool; returns actual deducted count."""
    avail = pool.get(chess_id, 0)
    taken = min(max(0, count), max(0, avail))
    if chess_id in pool:
        pool[chess_id] = avail - taken
    return taken


def return_to_pool(
    pool: dict[str, int],
    chess_id: str,
    count: int = 1,
    *,
    max_count: int | None = None,
) -> int:
    """Return up to ``count`` copies to an existing shared pool entry (capped at ``max_count``)."""
    if count <= 0 or chess_id not in pool:
        return 0
    cur = pool[chess_id]
    target = cur + count
    if max_count is not None:
        target = min(max_count, target)
    delta = max(0, target - cur)
    pool[chess_id] = cur + delta
    return delta


def return_equip_to_pool(
    match: AutoChessMatch,
    player: PlayerState,
    eq: EquipInst,
) -> None:
    """Return ``eq``'s base copies (or both original fuse ingredients) to ``player.equip_pool``."""
    catalog = match.catalog
    fuse_ings = catalog.get_fuse_ingredients(eq.chess_id)
    if fuse_ings is not None:
        for ing_id in fuse_ings:
            ing_base = catalog.resolve_normal_chess_id(ing_id)
            return_to_pool(
                player.equip_pool,
                ing_base,
                1,
                max_count=catalog.get_equip_pool_initial_count(ing_base),
            )
        return

    base_id = catalog.resolve_normal_chess_id(eq.chess_id)
    base_spec = catalog.trap_chesses.get(base_id)
    if eq.is_golden and base_id != eq.chess_id:
        copies_to_return = base_spec.upgrade_num if (base_spec and base_spec.upgrade_num > 0) else 2
    else:
        copies_to_return = 1
    return_to_pool(
        player.equip_pool,
        base_id,
        copies_to_return,
        max_count=catalog.get_equip_pool_initial_count(base_id),
    )


def get_char_pool_remaining(
    match: AutoChessMatch,
    player: PlayerState | None,
    chess_id: str,
) -> int:
    """Return remaining copies of ``chess_id`` (uses ``player.diy_char_pool`` for DIY slots)."""
    if player is not None and chess_id in player.diy_char_pool:
        return player.diy_char_pool.get(chess_id, 0)
    return match.char_pool.get(chess_id, 0)


def get_char_bond_ids(
    match: AutoChessMatch,
    player: PlayerState | None,
    chess_id: str,
) -> tuple[str, ...]:
    """Return effective base bond IDs of ``chess_id`` (resolving per-player DIY bonds)."""
    if player is not None:
        diy_cfg = player.get_diy_slot(chess_id, match.catalog)
        if diy_cfg is not None:
            return diy_cfg.bond_ids
    cspec = match.catalog.char_chesses.get(chess_id)
    return cspec.bond_ids if cspec is not None else ()


def list_available_shop_char_ids(
    match: AutoChessMatch,
    player: PlayerState | None = None,
    *,
    bond_id: str | None = None,
    max_tier: int = 6,
    exact_tier: int | None = None,
    exclude_chess_id: str | None = None,
) -> list[str]:
    """List eligible shop & per-player DIY operator chess IDs matching tier/bond/ban/pool rules."""
    catalog = match.catalog
    exclude_norm = catalog.resolve_normal_chess_id(exclude_chess_id) if exclude_chess_id else None
    cands: list[str] = []

    for cid, cs in catalog.char_shop_chesses.items():
        if cs.is_hidden or not cs.char_id:
            continue
        if exclude_norm and cid == exclude_norm:
            continue
        if match.char_pool and match.char_pool.get(cid, 0) <= 0:
            continue
        if catalog.is_char_banned_by_bonds(cid, match.active_bond_ids):
            continue
        if exact_tier is not None and cs.chess_level != exact_tier:
            continue
        if exact_tier is None and cs.chess_level > max_tier:
            continue
        if bond_id is not None and bond_id not in get_char_bond_ids(match, player, cid):
            continue
        cands.append(cid)

    if player is not None and player.diy_slots:
        for cid, diy_cfg in player.diy_slots.items():
            if exclude_norm and cid == exclude_norm:
                continue
            if player.diy_char_pool and player.diy_char_pool.get(cid, 0) <= 0:
                continue
            if catalog.is_bonds_banned(diy_cfg.bond_ids, match.active_bond_ids):
                continue
            if exact_tier is not None and diy_cfg.tier != exact_tier:
                continue
            if exact_tier is None and diy_cfg.tier > max_tier:
                continue
            if bond_id is not None and bond_id not in diy_cfg.bond_ids:
                continue
            if cid not in cands:
                cands.append(cid)

    return cands


def take_char_from_pool(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
    count: int = 1,
) -> int:
    """Deduct ``count`` copies from ``player.diy_char_pool`` (if DIY) else ``match.char_pool``."""
    base_id = match.catalog.resolve_normal_chess_id(chess_id)
    if base_id in player.diy_char_pool:
        return take_from_pool(player.diy_char_pool, base_id, count)
    return take_from_pool(match.char_pool, base_id, count)


def return_char_to_pool(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
    count: int = 1,
) -> int:
    """Return ``count`` copies to ``player.diy_char_pool`` (if DIY) else ``match.char_pool``."""
    base_id = match.catalog.resolve_normal_chess_id(chess_id)
    if base_id in player.diy_char_pool:
        tier = match.catalog.get_char_tier(base_id)
        diy_cap = int(match.catalog.balance.char_pool_copies_single.get(tier, 8 if tier == 5 else 5))
        return return_to_pool(player.diy_char_pool, base_id, count, max_count=diy_cap)
    return return_to_pool(
        match.char_pool,
        base_id,
        count,
        max_count=match.catalog.get_char_pool_initial_count(base_id, match.mode_id),
    )


def release_dead_player_pools(
    match: AutoChessMatch,
    player: PlayerState,
) -> None:
    """Return all operators owned by a dead player to their pool and clear their units & equips."""
    catalog = match.catalog
    for unit in list(player.chesses.values()):
        base_id = catalog.resolve_normal_chess_id(unit.chess_id)
        base_spec = catalog.char_chesses.get(base_id)
        copies = (
            _effective_char_upgrade_num(catalog, base_spec)
            if (unit.is_golden and base_spec and base_spec.upgrade_num > 0)
            else 1
        )
        return_char_to_pool(match, player, base_id, copies)
    player.chesses.clear()
    player.equips.clear()
    recalculate_bonds(match, player)


def _roll_weighted_tier(
    match: AutoChessMatch,
    odds_by_tier: dict[int, float],
    eligible_tiers: list[int],
) -> int:
    weights = [(t, w) for t in eligible_tiers if (w := max(0.0, float(odds_by_tier.get(t, 0.0)))) > 0.0]
    total = sum(w for _, w in weights)
    if total <= 0.0:
        return match.rng.choice(eligible_tiers)
    r = match.rng.random() * total
    acc = 0.0
    for tier, w in weights:
        acc += w
        if r < acc:
            return tier
    return weights[-1][0]


def _pick_from_char_pool_flat(
    match: AutoChessMatch,
    max_tier: int,
    *,
    min_tier: int = 1,
    bond_filter: str | None = None,
    already_shown_counts: dict[str, int] | None = None,
    player: PlayerState | None = None,
) -> str | None:
    """Flat pool-weighted uniform draw across all unbanned operators with ``min_tier <= tier <= max_tier``.

    Every eligible operator ``cid`` (including ``player``'s independent ``diy_char_pool``)
    has weight ``max(0, remaining(cid) - shown.get(cid, 0))``, yielding exact single-slot
    draw probability ``(A - B) / (C - D)``.
    """
    shown = already_shown_counts or {}
    candidates: list[tuple[str, int]] = []
    lo_t = max(1, min_tier)
    hi_t = max(lo_t, max_tier)
    for tier in range(lo_t, hi_t + 1):
        for spec in match.catalog.char_shop_by_tier.get(tier, ()):
            cid = spec.chess_id
            rem = get_char_pool_remaining(match, player, cid) - shown.get(cid, 0)
            if rem <= 0:
                continue
            if bond_filter is not None:
                if bond_filter not in get_char_bond_ids(match, player, cid):
                    continue
            candidates.append((cid, rem))

    if not candidates:
        return None
    total = sum(w for _, w in candidates)
    r = match.rng.randrange(total)
    acc = 0
    for cid, w in candidates:
        acc += w
        if r < acc:
            return cid
    return candidates[-1][0]


def compute_char_roll_probabilities(
    match: AutoChessMatch,
    shop_level: int,
    *,
    already_shown_counts: dict[str, int] | None = None,
    bond_filter: str | None = None,
    player: PlayerState | None = None,
) -> dict[str, float]:
    """Compute exact single-slot operator draw probabilities ``(A - B) / (C - D)`` in ``flat_pool`` mode."""
    shown = already_shown_counts or {}
    weights: dict[str, int] = {}
    for tier in range(1, max(1, shop_level) + 1):
        for spec in match.catalog.char_shop_by_tier.get(tier, ()):
            cid = spec.chess_id
            rem = get_char_pool_remaining(match, player, cid) - shown.get(cid, 0)
            if rem <= 0:
                continue
            if bond_filter is not None:
                if bond_filter not in get_char_bond_ids(match, player, cid):
                    continue
            weights[cid] = rem
    total = sum(weights.values())
    if total <= 0:
        return {}
    return {cid: w / total for cid, w in weights.items()}


def _pick_from_pool_by_tier(
    match: AutoChessMatch,
    pool: dict[str, int],
    tier_lookup: dict[int, list[Any]],
    tier: int,
    *,
    id_attr: str,
    bond_filter: str | None = None,
    already_shown_counts: dict[str, int] | None = None,
    exclude_golden_traps: bool = False,
    player: PlayerState | None = None,
) -> str | None:
    shown = already_shown_counts or {}
    candidates: list[tuple[str, int]] = []
    for spec in tier_lookup.get(tier, ()):
        cid = getattr(spec, id_attr)
        if exclude_golden_traps:
            tspec = match.catalog.trap_chesses.get(cid)
            if tspec is not None and tspec.is_golden:
                continue
        if id_attr == "chess_id" and player is not None and cid in player.diy_char_pool:
            rem = player.diy_char_pool.get(cid, 0) - shown.get(cid, 0)
        else:
            rem = pool.get(cid, 0) - shown.get(cid, 0)
        if rem <= 0:
            continue
        if bond_filter is not None:
            if bond_filter not in get_char_bond_ids(match, player, cid):
                continue
        candidates.append((cid, rem))

    if not candidates:
        return None
    total = sum(w for _, w in candidates)
    r = match.rng.randrange(total)
    acc = 0
    for cid, w in candidates:
        acc += w
        if r < acc:
            return cid
    return candidates[-1][0]


def compute_char_buy_price(match: AutoChessMatch, player: PlayerState, chess_id: str) -> int:
    from arkbattle.autochess.bands import get_band_buy_price_override

    override = get_band_buy_price_override(match, player, chess_id)
    if override is not None:
        return override
    base = match.catalog.get_char_buy_price(chess_id, is_golden=False)
    discount = compute_garrison_price_discount(match, player, chess_id)
    discount += get_visi_buy_discount(match, player, chess_id)
    return max(1, base - discount)


# ---------------------------------------------------------------------------
# Shop refresh / freeze / upgrade
# ---------------------------------------------------------------------------


def toggle_freeze(player: PlayerState, is_frozen: bool) -> bool:
    """Freeze or unfreeze all unsold slots in ``player.shop_slots``."""
    player.shop_frozen = bool(is_frozen)
    for slot in player.shop_slots:
        if not slot.sold:
            slot.is_frozen = player.shop_frozen
    return player.shop_frozen


def refresh_shop(
    match: AutoChessMatch,
    player: PlayerState,
    *,
    free: bool = False,
    is_round_auto: bool = False,
) -> list[ShopSlot]:
    """Roll new shop slots according to ``player.shop_level`` & ``shop_tier_odds``.

    - On ``is_round_auto=True``, if ``player.shop_frozen`` is set, preserves unsold
      frozen slots and clears the freeze flag for the new round.
    - On manual refresh, consumes ``free_refresh_count`` or deducts
      ``ConstData.ShopRefreshPrice`` (1 gold) unless ``free`` or sandbox
      ``infinite_refresh`` is enabled, increments ``round_refreshes``, triggers
      ``SERVER_REFRESH_SHOP`` garrisons, and rolls ``miraShip`` free-refresh proc.
    """
    catalog = match.catalog
    balance = catalog.balance
    lv_spec = catalog.get_shop_level_spec(match.mode_id, player.shop_level)

    kept_chars: list[ShopSlot] = []
    kept_equips: list[ShopSlot] = []
    if is_round_auto and player.shop_frozen and player.shop_slots:
        # Preserve frozen unsold slots across round boundary, clear freeze flag,
        # AND refill any missing char/equip slots up to current ShopLevelSpec counts!
        for slot in player.shop_slots:
            slot.is_frozen = False
            if not slot.sold:
                if slot.item_type == ItemType.CHAR:
                    slot.price = compute_char_buy_price(match, player, slot.chess_id)
                    kept_chars.append(slot)
                elif slot.item_type == ItemType.EQUIP:
                    kept_equips.append(slot)
        player.shop_frozen = False

    if not is_round_auto:
        sandbox_free = balance.sandbox.enabled and balance.sandbox.infinite_refresh
        if free or sandbox_free:
            cost = 0
        elif player.free_refresh_count > 0:
            player.free_refresh_count -= 1
            cost = 0
        else:
            sb = balance.sandbox
            cost = (
                max(0, int(sb.refresh_price_override))
                if (sb.enabled and sb.refresh_price_override is not None)
                else catalog.const_data.shop_refresh_price
            )
            if player.gold < cost:
                return player.shop_slots
            player.gold -= cost
            player.round_gold_spent += cost

        player.round_refreshes += 1
        player.shop_frozen = False

    new_chars: list[ShopSlot] = list(kept_chars)
    new_equips: list[ShopSlot] = list(kept_equips)
    shown_chars: dict[str, int] = {}
    for s in kept_chars:
        shown_chars[s.chess_id] = shown_chars.get(s.chess_id, 0) + 1
    shown_equips: dict[str, int] = {}
    for s in kept_equips:
        shown_equips[s.chess_id] = shown_equips.get(s.chess_id, 0) + 1

    char_odds = balance.shop_char_odds.get(player.shop_level, balance.shop_char_odds.get(1, {}))
    equip_odds = balance.shop_equip_odds.get(player.shop_level, balance.shop_equip_odds.get(1, {}))

    missing_chars = max(0, lv_spec.char_chess_count - len(kept_chars))
    missing_equips = max(0, lv_spec.item_count - len(kept_equips))

    # Determine guaranteed bond/tier char slots (e.g. Kjerag special refresh / miraShip 100)
    guaranteed_bonds: list[str] = []
    if missing_chars > 0 and player.special_refresh_bond_queue:
        b_id, b_cnt = player.special_refresh_bond_queue.pop(0)
        guaranteed_bonds.extend([b_id] * b_cnt)

    mira_same_tier = has_mira_same_tier_guarantee(player)

    for i in range(missing_chars):
        picked_id: str | None = None
        if guaranteed_bonds:
            req_bond = guaranteed_bonds.pop(0)
            picked_id = _pick_from_char_pool_flat(
                match,
                player.shop_level,
                bond_filter=req_bond,
                already_shown_counts=shown_chars,
                player=player,
            )

        if picked_id is None and i == 0 and mira_same_tier and not any(s.tier == player.shop_level for s in kept_chars):
            picked_id = _pick_from_char_pool_flat(
                match,
                player.shop_level,
                min_tier=player.shop_level,
                already_shown_counts=shown_chars,
                player=player,
            )

        if picked_id is None:
            if balance.char_roll_mode == "tier_first":
                avail_tiers = [
                    t
                    for t in range(1, player.shop_level + 1)
                    if any(
                        get_char_pool_remaining(match, player, s.chess_id) - shown_chars.get(s.chess_id, 0) > 0
                        for s in catalog.char_shop_by_tier.get(t, ())
                    )
                ]
                if avail_tiers:
                    rolled_tier = _roll_weighted_tier(match, char_odds, avail_tiers)
                    picked_id = _pick_from_pool_by_tier(
                        match,
                        match.char_pool,
                        catalog.char_shop_by_tier,
                        rolled_tier,
                        id_attr="chess_id",
                        already_shown_counts=shown_chars,
                        player=player,
                    )
            else:
                picked_id = _pick_from_char_pool_flat(
                    match,
                    player.shop_level,
                    already_shown_counts=shown_chars,
                    player=player,
                )

        if picked_id is not None:
            shown_chars[picked_id] = shown_chars.get(picked_id, 0) + 1
            tier = catalog.get_char_tier(picked_id)
            orig_price = catalog.get_char_buy_price(picked_id, is_golden=False)
            price = compute_char_buy_price(match, player, picked_id)
            new_chars.append(
                ShopSlot(
                    slot_id=0,
                    chess_id=picked_id,
                    item_type=ItemType.CHAR,
                    tier=tier,
                    price=price,
                    original_price=orig_price,
                )
            )

    # Roll missing equip slots from player's independent equip_pool (never rolling fused golden T6 equips)
    for _ in range(missing_equips):
        avail_eq_tiers = [
            t
            for t in range(1, player.shop_level + 1)
            if any(
                player.equip_pool.get(s.item_id, 0) - shown_equips.get(s.item_id, 0) > 0
                and not ((tspec := catalog.trap_chesses.get(s.item_id)) is not None and tspec.is_golden)
                for s in catalog.trap_shop_by_tier.get(t, ())
            )
        ]
        if not avail_eq_tiers:
            continue
        rolled_tier = _roll_weighted_tier(match, equip_odds, avail_eq_tiers)
        picked_eq = _pick_from_pool_by_tier(
            match,
            player.equip_pool,
            catalog.trap_shop_by_tier,
            rolled_tier,
            id_attr="item_id",
            already_shown_counts=shown_equips,
            exclude_golden_traps=True,
        )
        if picked_eq is not None:
            shown_equips[picked_eq] = shown_equips.get(picked_eq, 0) + 1
            price = catalog.get_trap_buy_price(picked_eq)
            new_equips.append(
                ShopSlot(
                    slot_id=0,
                    chess_id=picked_eq,
                    item_type=ItemType.EQUIP,
                    tier=rolled_tier,
                    price=price,
                    original_price=price,
                )
            )

    new_slots = new_chars + new_equips
    for idx, slot in enumerate(new_slots):
        slot.slot_id = idx

    player.shop_slots = new_slots

    if not is_round_auto:
        from arkbattle.autochess.bands import on_band_event

        dispatch_garrisons(match, player, GarrisonEvent.REFRESH_SHOP)
        roll_mira_free_refresh_proc(match, player)
        on_band_event(match, player, "REFRESH_SHOP", {"gold_spent": cost})

    return player.shop_slots


def decay_upgrade_price(player: PlayerState) -> int:
    """Decrement shop upgrade price by 1 each round (minimum 0) while below max level."""
    if player.shop_level < 6:
        player.upgrade_price = max(0, player.upgrade_price - 1)
    return player.upgrade_price


def upgrade_shop(match: AutoChessMatch, player: PlayerState) -> ShopActionResult:
    """Upgrade shop level (1..6) using ``ShopLevelDataDict``."""
    catalog = match.catalog
    mode_levels = catalog.shop_levels.get(match.mode_id) or catalog.shop_levels.get("mode_single_1") or {}
    max_lv = max(mode_levels.keys()) if mode_levels else 6
    if player.shop_level >= max_lv:
        return ShopActionResult(ok=False, error="shop_already_max_level")

    free_upg = catalog.balance.sandbox.enabled and catalog.balance.sandbox.free_upgrade
    cost = 0 if free_upg else player.upgrade_price
    if player.gold < cost:
        return ShopActionResult(ok=False, error="insufficient_gold")

    player.gold -= cost
    player.round_gold_spent += cost
    player.shop_level += 1
    next_spec = catalog.get_shop_level_spec(match.mode_id, player.shop_level)
    player.upgrade_price = next_spec.initial_upgrade_price
    from arkbattle.autochess.bands import on_band_event

    on_band_event(match, player, "UPGRADE_SHOP", {"gold_spent": cost, "shop_level": player.shop_level})
    return ShopActionResult(ok=True, gold_delta=-cost)


# ---------------------------------------------------------------------------
# Discovery / Special recruit offer helper
# ---------------------------------------------------------------------------


def create_special_recruit_offer(
    match: AutoChessMatch,
    player: PlayerState,
    *,
    tier: int,
    count: int = 3,
    choice_event_id: str = "golden_merge_discovery",
    offer_kind: str = "comb",
    select_count: int = 1,
) -> SelfChoiceOffer:
    """Create a free discovery offer of ``count`` units of ``tier`` (1..6)."""
    catalog = match.catalog
    clamped_tier = max(1, min(6, tier))
    options: list[ShopSlot] = []
    shown: dict[str, int] = {}

    for idx in range(count):
        cid = _pick_from_pool_by_tier(
            match,
            match.char_pool,
            catalog.char_shop_by_tier,
            clamped_tier,
            id_attr="chess_id",
            already_shown_counts=shown,
            player=player,
        )
        # Fallback if pool exhausted at target tier: pick any non-hidden unbanned char of that tier
        if cid is None:
            tier_specs = [
                s
                for s in catalog.char_shop_by_tier.get(clamped_tier, ())
                if not s.is_hidden
                and (s.chess_id in player.diy_slots or bool(s.char_id))
                and (not match.char_pool or s.chess_id in match.char_pool or s.chess_id in player.diy_char_pool)
                and not catalog.is_char_banned_by_bonds(s.chess_id, match.active_bond_ids)
            ]
            if tier_specs:
                cid = match.rng.choice(tier_specs).chess_id
        if cid is not None:
            shown[cid] = shown.get(cid, 0) + 1
            options.append(
                ShopSlot(
                    slot_id=idx,
                    chess_id=cid,
                    item_type=ItemType.CHAR,
                    tier=clamped_tier,
                    price=0,
                    original_price=catalog.get_char_buy_price(cid),
                    is_special=True,
                )
            )

    offer = SelfChoiceOffer(
        choice_id=f"choice_{match.next_inst_id()}",
        choice_event_id=choice_event_id,
        options=options,
        select_count=max(1, select_count),
        picked_count=0,
        offer_kind=offer_kind,
    )
    player.pending_choices.append(offer)
    if len(player.pending_choices) == 1 or not player.special_shop_slots:
        player.special_shop_slots = list(player.pending_choices[0].options)
    return offer


# ---------------------------------------------------------------------------
# Triple merge (3->1 / 2->1) & Equip golden merge (2->1) & 10->5 Equip fusion
# ---------------------------------------------------------------------------


def _next_free_deck_slot(player: PlayerState) -> int:
    used = {c.slot_idx for c in player.deck_chesses() if c.slot_idx >= 0}
    idx = 0
    while idx in used:
        idx += 1
    return idx


def _next_free_equip_slot(player: PlayerState) -> int:
    used = {e.slot_idx for e in player.unequipped_equips() if e.slot_idx >= 0}
    idx = 0
    while idx in used:
        idx += 1
    return idx


def _try_merge_chars(
    match: AutoChessMatch,
    player: PlayerState,
    base_chess_id: str,
    *,
    trigger_gain: bool = True,
) -> list[MergeEvent]:
    """Merge ``upgrade_num`` (3 standard, or 2 for ``chess_char_2_18_a``) copies into golden."""
    catalog = match.catalog
    spec = catalog.char_chesses.get(base_chess_id)
    if spec is None or spec.is_golden or spec.upgrade_num <= 0 or not spec.upgrade_chess_id:
        return []
    gold_id = spec.upgrade_chess_id
    if gold_id not in catalog.char_chesses:
        return []

    needed = _effective_char_upgrade_num(catalog, spec)
    if needed <= 0:
        return []
    merges: list[MergeEvent] = []
    while True:
        copies = [c for c in player.chesses.values() if c.chess_id == base_chess_id and not c.is_golden]
        if len(copies) < needed:
            break

        # Prefer keeping a BOARD copy as the survivor so grid_pos & direction stay intact
        copies.sort(key=lambda c: (0 if c.position_type == PositionType.BOARD else 1, c.inst_id))
        survivor = copies[0]
        consumed = copies[1:needed]

        # Collect attached equips across all merged copies
        all_eq_ids: list[int] = list(survivor.attached_equip_ids)
        for c in consumed:
            all_eq_ids.extend(c.attached_equip_ids)
            del player.chesses[c.inst_id]

        # Upgrade survivor in-place.
        # Per GameTipsList ("干员晋级后已配发装备会回收至整备区，需要重新配置"),
        # detach ALL equips from survivor and consumed copies back to EQUIP_DECK.
        survivor.chess_id = gold_id
        survivor.is_golden = True
        survivor.attached_equip_ids = []
        for eq_id in all_eq_ids:
            eq = player.equips.get(eq_id)
            if eq is None:
                continue
            eq.attached_to_inst_id = None
            eq.position_type = PositionType.EQUIP_DECK
            eq.slot_idx = _next_free_equip_slot(player)

        # Tier+1 discovery reward offer (clamped at T6, COMB special goods)
        discovery_tier = min(6, max(1, player.shop_level + 1))
        offer = create_special_recruit_offer(
            match,
            player,
            tier=discovery_tier,
            count=3,
            choice_event_id=f"triple_merge_{gold_id}",
            offer_kind="comb",
        )

        merges.append(
            MergeEvent(
                item_type=ItemType.CHAR,
                source_chess_id=base_chess_id,
                result_chess_id=gold_id,
                result_inst_id=survivor.inst_id,
                consumed_inst_ids=[c.inst_id for c in consumed],
                discovery_offer=offer,
            )
        )

        if trigger_gain:
            dispatch_garrisons(match, player, GarrisonEvent.GAIN, source_chess=survivor)

        from arkbattle.autochess.bands import on_band_event

        on_band_event(match, player, "CHESS_MERGED", {"result_chess_id": gold_id})

    return merges


def _detach_equip_from_owner(player: PlayerState, eq: EquipInst) -> None:
    if eq.attached_to_inst_id is not None:
        owner = player.chesses.get(eq.attached_to_inst_id)
        if owner is not None and eq.inst_id in owner.attached_equip_ids:
            owner.attached_equip_ids.remove(eq.inst_id)
        eq.attached_to_inst_id = None


def _try_fuse_equips(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
) -> list[FuseEvent]:
    """Execute 10->5 equip fusion (``canFuse`` + ``fuseWith`` -> ``fuseResult``)."""
    catalog = match.catalog
    spec = catalog.trap_chesses.get(chess_id)
    if spec is None or not spec.can_fuse or not spec.fuse_with or not spec.fuse_result:
        return []
    result_spec = catalog.trap_chesses.get(spec.fuse_result)
    if result_spec is None:
        return []

    fusions: list[FuseEvent] = []
    while True:
        list_a = [e for e in player.equips.values() if e.chess_id == chess_id]
        list_b = [e for e in player.equips.values() if e.chess_id == spec.fuse_with]
        if not list_a or not list_b:
            break

        # Prefer keeping attachment if one of the ingredients is attached
        ea = list_a[0]
        eb = list_b[0]
        keep_owner_id = ea.attached_to_inst_id if ea.attached_to_inst_id is not None else eb.attached_to_inst_id

        _detach_equip_from_owner(player, ea)
        _detach_equip_from_owner(player, eb)
        del player.equips[ea.inst_id]
        del player.equips[eb.inst_id]

        new_inst = EquipInst(
            inst_id=match.next_inst_id(),
            chess_id=result_spec.chess_id,
            is_golden=result_spec.is_golden,
            tier=catalog.get_trap_tier(result_spec.chess_id),
            position_type=PositionType.EQUIP_DECK,
            slot_idx=_next_free_equip_slot(player),
            attached_to_inst_id=None,
            give_bond_id=result_spec.give_bond_id,
            effect_id=result_spec.effect_id,
        )
        player.equips[new_inst.inst_id] = new_inst

        if keep_owner_id is not None and keep_owner_id in player.chesses:
            owner = player.chesses[keep_owner_id]
            cspec = catalog.char_chesses.get(owner.chess_id)
            max_slots = cspec.equip_slot_num if cspec else 2
            if len(owner.attached_equip_ids) < max_slots:
                owner.attached_equip_ids.append(new_inst.inst_id)
                new_inst.attached_to_inst_id = owner.inst_id
                new_inst.position_type = owner.position_type
                new_inst.slot_idx = -1

        fusions.append(
            FuseEvent(
                ingredient_a=chess_id,
                ingredient_b=spec.fuse_with,
                result_chess_id=result_spec.chess_id,
                result_inst_id=new_inst.inst_id,
                consumed_inst_ids=[ea.inst_id, eb.inst_id],
            )
        )

    return fusions


def _try_merge_equips(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
) -> list[MergeEvent]:
    """Execute 2-to-1 golden equip merge (``upgradeNum == 2``)."""
    catalog = match.catalog
    spec = catalog.trap_chesses.get(chess_id)
    if spec is None or spec.is_golden or spec.upgrade_num <= 0 or not spec.upgrade_chess_id:
        return []
    gold_spec = catalog.trap_chesses.get(spec.upgrade_chess_id)
    if gold_spec is None:
        return []

    merges: list[MergeEvent] = []
    while True:
        copies = [e for e in player.equips.values() if e.chess_id == chess_id and not e.is_golden]
        if len(copies) < spec.upgrade_num:
            break
        # Prefer keeping attached copy as survivor
        copies.sort(key=lambda e: (0 if e.attached_to_inst_id is not None else 1, e.inst_id))
        survivor = copies[0]
        consumed = copies[1 : spec.upgrade_num]
        for eq in consumed:
            _detach_equip_from_owner(player, eq)
            del player.equips[eq.inst_id]

        survivor.chess_id = gold_spec.chess_id
        survivor.is_golden = True
        survivor.effect_id = gold_spec.effect_id
        survivor.give_bond_id = gold_spec.give_bond_id

        merges.append(
            MergeEvent(
                item_type=ItemType.EQUIP,
                source_chess_id=chess_id,
                result_chess_id=gold_spec.chess_id,
                result_inst_id=survivor.inst_id,
                consumed_inst_ids=[e.inst_id for e in consumed],
            )
        )

        from arkbattle.autochess.bands import on_band_event

        on_band_event(match, player, "EQUIP_MERGED", {"result_chess_id": gold_spec.chess_id})

    return merges


# ---------------------------------------------------------------------------
# Public Grant / Buy / Sell / Equip / Move APIs
# ---------------------------------------------------------------------------


def grant_char_chess(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
    *,
    from_pool: bool = True,
    trigger_gain: bool = True,
) -> tuple[ChessInst, list[MergeEvent]]:
    """Grant a char unit directly to ``player``, running ``SERVER_GAIN`` and triple merge."""
    catalog = match.catalog
    cspec = catalog.char_chesses.get(chess_id)
    if cspec is None:
        raise KeyError(f"Unknown char chess_id: {chess_id}")

    base_id = catalog.resolve_normal_chess_id(chess_id)
    if from_pool:
        take_char_from_pool(match, player, base_id, 1)

    diy_cfg = player.get_diy_slot(chess_id, catalog)
    resolved_char_id = diy_cfg.char_id if diy_cfg is not None else catalog.get_char_id(chess_id)

    inst = ChessInst(
        inst_id=match.next_inst_id(),
        chess_id=chess_id,
        char_id=resolved_char_id,
        is_golden=cspec.is_golden,
        tier=catalog.get_char_tier(chess_id),
        position_type=PositionType.DECK,
        slot_idx=_next_free_deck_slot(player),
    )
    player.chesses[inst.inst_id] = inst
    player.round_chars_gained += 1
    if cspec.identifier > 0:
        player.round_chess_gained_counts[cspec.identifier] = (
            player.round_chess_gained_counts.get(cspec.identifier, 0) + 1
        )

    # Recalculate before SERVER_GAIN so BOARD_AND_DECK bonds (investShip/visiShip/miraShip) activate
    recalculate_bonds(match, player)
    if trigger_gain:
        dispatch_garrisons(match, player, GarrisonEvent.GAIN, source_chess=inst)
        from arkbattle.autochess.bands import on_band_event

        on_band_event(match, player, "GAIN_CHESS", {"chess_id": chess_id, "item_type": ItemType.CHAR})

    merges = _try_merge_chars(match, player, base_id, trigger_gain=trigger_gain)
    recalculate_bonds(match, player)
    final_inst = player.chesses.get(merges[-1].result_inst_id, inst) if merges else inst
    return final_inst, merges


def grant_equip_chess(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
    *,
    from_pool: bool = True,
) -> tuple[EquipInst, list[MergeEvent], list[FuseEvent]]:
    """Grant an equip/trap item to ``player``, running 10->5 fusion and 2->1 golden merge."""
    catalog = match.catalog
    tspec = catalog.trap_chesses.get(chess_id)
    if tspec is None:
        raise KeyError(f"Unknown trap/equip chess_id: {chess_id}")

    base_id = catalog.resolve_normal_chess_id(chess_id)
    if from_pool:
        take_from_pool(player.equip_pool, base_id, 1)

    inst = EquipInst(
        inst_id=match.next_inst_id(),
        chess_id=chess_id,
        is_golden=tspec.is_golden,
        tier=catalog.get_trap_tier(chess_id),
        position_type=PositionType.EQUIP_DECK,
        slot_idx=_next_free_equip_slot(player),
        give_bond_id=tspec.give_bond_id,
        effect_id=tspec.effect_id,
    )
    player.equips[inst.inst_id] = inst

    # Run 10->5 fusion first (if fuse partner exists), then 2->1 golden merge
    fusions = _try_fuse_equips(match, player, chess_id)
    merges: list[MergeEvent] = []
    if not fusions:
        merges = _try_merge_equips(match, player, chess_id)

    recalculate_bonds(match, player)
    if fusions and fusions[-1].result_inst_id in player.equips:
        final_eq = player.equips[fusions[-1].result_inst_id]
    elif merges and merges[-1].result_inst_id in player.equips:
        final_eq = player.equips[merges[-1].result_inst_id]
    else:
        final_eq = inst
    return final_eq, merges, fusions


def _can_buy_into_deck(match: AutoChessMatch, player: PlayerState, slot: ShopSlot) -> bool:
    const = match.catalog.const_data
    if slot.item_type == ItemType.CHAR:
        if len(player.deck_chesses()) < const.max_deck_chess_cnt:
            return True
        # Allow buy when deck is full ONLY if it immediately triggers a golden merge
        spec = match.catalog.char_chesses.get(slot.chess_id)
        needed = _effective_char_upgrade_num(match.catalog, spec)
        if spec and not spec.is_golden and needed > 0:
            existing = sum(1 for c in player.chesses.values() if c.chess_id == slot.chess_id and not c.is_golden)
            return (existing + 1) >= needed
        return False
    else:
        if len(player.unequipped_equips()) < const.max_deck_equipment_chess_cnt:
            return True
        tspec = match.catalog.trap_chesses.get(slot.chess_id)
        if tspec:
            if tspec.can_fuse and tspec.fuse_with:
                if any(e.chess_id == tspec.fuse_with for e in player.equips.values()):
                    return True
            if not tspec.is_golden and tspec.upgrade_num > 0:
                existing = sum(1 for e in player.equips.values() if e.chess_id == slot.chess_id and not e.is_golden)
                if (existing + 1) >= tspec.upgrade_num:
                    return True
        return False


def buy_chess(
    match: AutoChessMatch,
    player: PlayerState,
    slot_id: int,
    *,
    is_special: bool = False,
) -> ShopActionResult:
    """Buy a char or equip from normal shop or special/discovery shop."""
    slots = player.special_shop_slots if is_special else player.shop_slots
    slot = next((s for s in slots if s.slot_id == slot_id), None)
    if slot is None:
        return ShopActionResult(ok=False, error=f"invalid_slot_id:{slot_id}")
    if slot.sold:
        return ShopActionResult(ok=False, error="slot_already_sold")
    cost = slot.price
    if not is_special and slot.item_type == ItemType.EQUIP and player.next_equip_discount_queue:
        disc = player.next_equip_discount_queue[0]
        cost = max(0, cost - disc)
    if player.gold < cost:
        return ShopActionResult(ok=False, error="insufficient_gold")
    if not _can_buy_into_deck(match, player, slot):
        return ShopActionResult(ok=False, error="deck_full")

    if not is_special and slot.item_type == ItemType.EQUIP and player.next_equip_discount_queue:
        player.next_equip_discount_queue.pop(0)

    player.gold -= cost
    player.round_gold_spent += cost
    slot.sold = True

    if is_special:
        # Advance multi-pick offers (e.g. 精锐一次性促销券 6选2) until picked_count >= select_count
        if player.pending_choices:
            front_offer = player.pending_choices[0]
            front_offer.picked_count += 1
            for opt in front_offer.options:
                if opt.slot_id == slot.slot_id:
                    opt.sold = True
            all_sold = bool(front_offer.options) and all(o.sold for o in front_offer.options)
            if front_offer.picked_count >= max(1, front_offer.select_count) or all_sold:
                player.pending_choices.pop(0)
                player.special_shop_slots = (
                    list(player.pending_choices[0].options) if player.pending_choices else []
                )
            else:
                player.special_shop_slots = list(front_offer.options)
        else:
            player.special_shop_slots = [s for s in player.special_shop_slots if not s.sold]

    from arkbattle.autochess.bands import on_band_event

    if slot.item_type == ItemType.CHAR:
        grant_cid = slot.chess_id
        if not is_special and player.next_char_golden_count > 0:
            gold_id = match.catalog.resolve_golden_chess_id(grant_cid)
            if gold_id and gold_id in match.catalog.char_chesses:
                grant_cid = gold_id
                player.next_char_golden_count -= 1
        inst, merges = grant_char_chess(match, player, grant_cid, from_pool=True, trigger_gain=True)
        on_band_event(
            match,
            player,
            "BUY_CHESS",
            {
                "chess_id": grant_cid,
                "gold_spent": cost,
                "item_type": ItemType.CHAR,
                "already_counted_gain": True,
            },
        )
        offer = merges[-1].discovery_offer if merges else None
        return ShopActionResult(
            ok=True,
            gold_delta=-cost,
            created_inst_id=inst.inst_id,
            merges=merges,
            discovery_offer=offer,
        )

    grant_eid = slot.chess_id
    if not is_special and player.next_equip_golden_count > 0:
        gold_eid = match.catalog.resolve_golden_chess_id(grant_eid)
        if gold_eid and gold_eid in match.catalog.trap_chesses:
            grant_eid = gold_eid
            player.next_equip_golden_count -= 1
    eq_inst, merges, fusions = grant_equip_chess(match, player, grant_eid, from_pool=True)
    on_band_event(match, player, "BUY_CHESS", {"chess_id": grant_eid, "gold_spent": cost, "item_type": ItemType.EQUIP})
    return ShopActionResult(
        ok=True,
        gold_delta=-cost,
        created_inst_id=eq_inst.inst_id,
        merges=merges,
        fusions=fusions,
    )


def pick_self_choice(
    match: AutoChessMatch,
    player: PlayerState,
    slot_id: int,
) -> ShopActionResult:
    """Pick an option from the active ``pending_choices`` / ``special_shop_slots``."""
    return buy_chess(match, player, slot_id, is_special=True)


def sell_equip(
    match: AutoChessMatch,
    player: PlayerState,
    inst_id: int,
) -> ShopActionResult:
    """Destroy an owned equip/trap item (0 base gold by default), returning copies to pool and firing destroy effects."""
    eq = player.equips.get(inst_id)
    if eq is None:
        return ShopActionResult(ok=False, error=f"unknown_equip_inst_id:{inst_id}")

    catalog = match.catalog
    prev_owner = player.chesses.get(eq.attached_to_inst_id) if eq.attached_to_inst_id is not None else None
    _detach_equip_from_owner(player, eq)
    del player.equips[inst_id]

    return_equip_to_pool(match, player, eq)

    base_refund = catalog.get_trap_sell_price(eq.chess_id)
    if base_refund > 0:
        player.gold += base_refund

    from arkbattle.autochess.effects import on_equip_destroyed

    destroy_res = on_equip_destroyed(
        match,
        player,
        eq,
        target_char=prev_owner,
        manual_destroy=True,
    )
    total_refund = base_refund + destroy_res.gold_delta
    recalculate_bonds(match, player)
    return ShopActionResult(
        ok=True,
        gold_delta=total_refund,
        discovery_offer=destroy_res.choice_offer,
    )


def sell_chess(
    match: AutoChessMatch,
    player: PlayerState,
    inst_id: int,
) -> ShopActionResult:
    """Sell an owned char or destroy an equip, returning copies to pool and firing hooks.

    Supports ``band_substitute`` (``sell_char_swap_shop_char``): passes a mutable ``hooks``
    dict in ``on_band_event(..., "SELL_CHESS", ...)`` and checks whether the band replaced
    the sale with a shop swap (suppressing gold refund and ``SERVER_CHESS_SOLD`` garrisons).
    """
    catalog = match.catalog

    # Case 1: Char unit
    if inst_id in player.chesses:
        unit = player.chesses[inst_id]
        base_id = catalog.resolve_normal_chess_id(unit.chess_id)
        base_spec = catalog.char_chesses.get(base_id)
        copies_to_return = (
            _effective_char_upgrade_num(catalog, base_spec)
            if (unit.is_golden and base_spec and base_spec.upgrade_num > 0)
            else 1
        )
        return_char_to_pool(match, player, base_id, copies_to_return)

        # Detach any attached equips back to EQUIP_DECK
        for eq_id in list(unit.attached_equip_ids):
            eq = player.equips.get(eq_id)
            if eq is not None:
                eq.attached_to_inst_id = None
                eq.position_type = PositionType.EQUIP_DECK
                eq.slot_idx = _next_free_equip_slot(player)
        unit.attached_equip_ids.clear()

        if unit.sell_price_override is not None:
            refund = unit.sell_price_override + unit.sell_price_bonus
        else:
            refund = catalog.get_char_sell_price(unit.chess_id, is_golden=unit.is_golden) + unit.sell_price_bonus

        # Remove unit before band hook so deck space is freed for band_substitute swaps;
        # bonds have not been recalculated yet so SERVER_CHESS_SOLD still sees pre-sell bonds.
        del player.chesses[inst_id]

        from arkbattle.autochess.bands import on_band_event

        hook_flags: dict[str, bool] = {}
        band_res = on_band_event(
            match,
            player,
            "SELL_CHESS",
            {
                "chess_id": unit.chess_id,
                "base_chess_id": base_id,
                "is_golden": unit.is_golden,
                "inst_id": inst_id,
                "refund": refund,
                "hooks": hook_flags,
            },
        )
        swapped = (
            "sell_char_swap_shop_char" in band_res.executed_ops
            or bool(hook_flags.get("swapped"))
        )

        actual_refund = 0 if (swapped and not hook_flags.get("allow_refund")) else refund
        if actual_refund > 0:
            player.gold += actual_refund

        if not swapped or hook_flags.get("trigger_sold_garrisons"):
            dispatch_garrisons(match, player, GarrisonEvent.CHESS_SOLD, source_chess=unit)

        recalculate_bonds(match, player)
        return ShopActionResult(ok=True, gold_delta=actual_refund)

    # Case 2: Equip / Trap item (destroy-only -> 0 base gold + destroy effects)
    if inst_id in player.equips:
        return sell_equip(match, player, inst_id)

    return ShopActionResult(ok=False, error=f"unknown_inst_id:{inst_id}")


def equip_item(
    match: AutoChessMatch,
    player: PlayerState,
    equip_inst_id: int,
    target_inst_id: int,
    replaced_equip_inst_id: int | None = None,
) -> EquipEvent:
    """Attach an equip to ``target_inst_id``, applying ``giveBondId`` and server equip hooks.

    Consumable equips (``is_consumable_equip == True``, i.e. "装备时销毁") bypass the
    ``equip_slots_full`` check so they can be used on 2/2 full-equip operators.
    """
    from arkbattle.autochess.bands import on_band_event
    from arkbattle.autochess.effects import (
        can_attach_equip_to_char,
        is_consumable_equip,
        on_equip_attached,
    )

    catalog = match.catalog
    eq = player.equips.get(equip_inst_id)
    if eq is None:
        return EquipEvent(ok=False, error=f"unknown_equip:{equip_inst_id}")
    target = player.chesses.get(target_inst_id)
    if target is None:
        return EquipEvent(ok=False, error=f"unknown_target:{target_inst_id}")

    allowed, reject_err = can_attach_equip_to_char(match, eq, target)
    if not allowed:
        return EquipEvent(ok=False, error=reject_err)

    if eq.attached_to_inst_id == target_inst_id:
        return EquipEvent(ok=True, equip_inst_id=equip_inst_id, target_inst_id=target_inst_id, granted_bond_id=eq.give_bond_id)

    # Check consumable equips ("装备时销毁") BEFORE enforcing equip_slots_full!
    if is_consumable_equip(match, eq):
        _detach_equip_from_owner(player, eq)
        eff_res = on_equip_attached(match, player, eq, target)
        if not eff_res.ok:
            return EquipEvent(ok=False, error=eff_res.error)
        on_band_event(match, player, "EQUIP_USED", {"equip_chess_id": eq.chess_id, "target_inst_id": target.inst_id})
        recalculate_bonds(match, player)
        return EquipEvent(
            ok=True,
            equip_inst_id=eq.inst_id,
            target_inst_id=target.inst_id,
            replaced_equip_inst_id=None,
            granted_bond_id=None,
        )

    cspec = catalog.char_chesses.get(target.chess_id)
    max_slots = cspec.equip_slot_num if cspec else 2

    # Detach from previous owner if moving
    _detach_equip_from_owner(player, eq)

    # Handle explicit or needed replacement
    actual_replaced: int | None = None
    if replaced_equip_inst_id is not None:
        if replaced_equip_inst_id not in target.attached_equip_ids:
            return EquipEvent(ok=False, error=f"replaced_equip_not_on_target:{replaced_equip_inst_id}")
        old_eq = player.equips.get(replaced_equip_inst_id)
        if old_eq is not None:
            _detach_equip_from_owner(player, old_eq)
            old_eq.position_type = PositionType.EQUIP_DECK
            old_eq.slot_idx = _next_free_equip_slot(player)
        actual_replaced = replaced_equip_inst_id
    elif len(target.attached_equip_ids) >= max_slots:
        return EquipEvent(ok=False, error="equip_slots_full")

    target.attached_equip_ids.append(eq.inst_id)
    eq.attached_to_inst_id = target.inst_id
    eq.position_type = target.position_type
    eq.slot_idx = -1

    # Server-side on-equip effect hooks (all 17 EQUIP server opcodes + band hook)
    on_equip_attached(match, player, eq, target)
    on_band_event(match, player, "EQUIP_USED", {"equip_chess_id": eq.chess_id, "target_inst_id": target.inst_id})

    recalculate_bonds(match, player)
    return EquipEvent(
        ok=True,
        equip_inst_id=eq.inst_id,
        target_inst_id=target.inst_id,
        replaced_equip_inst_id=actual_replaced,
        granted_bond_id=eq.give_bond_id,
    )


def cleanup_round_start_overflow(
    match: AutoChessMatch,
    player: PlayerState,
) -> dict[str, list[Any]]:
    """Clear expired ``comb``/``buff`` special offers and trim overflow deck chars/equips at round start.

    Per ``GameTipsList``:
      - "晋级的特殊奖励无法被刷新、冻结，也不会保留至下一回合"
      - "处于临时整备区的调度资源，在进入下一回合后会自动销毁"
    """
    catalog = match.catalog
    const = catalog.const_data

    # 1. Clear unpicked comb/buff offers from pending_choices and resync special_shop_slots
    expired_offers: list[str] = []
    kept_offers: list[SelfChoiceOffer] = []
    for offer in player.pending_choices:
        if offer.offer_kind in ("comb", "buff"):
            expired_offers.append(offer.choice_id)
        else:
            kept_offers.append(offer)
    player.pending_choices = kept_offers
    player.special_shop_slots = (
        list(player.pending_choices[0].options) if player.pending_choices else []
    )

    # 2. Trim overflow deck units above MaxDeckChessCnt (return copies to shared char_pool)
    trimmed_chars: list[str] = []
    deck_chars = sorted(
        player.deck_chesses(),
        key=lambda c: (c.slot_idx if c.slot_idx >= 0 else 999999, c.inst_id),
    )
    while len(deck_chars) > const.max_deck_chess_cnt:
        overflow_unit = deck_chars.pop()
        for eq_id in list(overflow_unit.attached_equip_ids):
            eq = player.equips.get(eq_id)
            if eq is not None:
                eq.attached_to_inst_id = None
                eq.position_type = PositionType.EQUIP_DECK
                eq.slot_idx = _next_free_equip_slot(player)
        overflow_unit.attached_equip_ids.clear()
        base_id = catalog.resolve_normal_chess_id(overflow_unit.chess_id)
        base_spec = catalog.char_chesses.get(base_id)
        copies = (
            _effective_char_upgrade_num(catalog, base_spec)
            if (overflow_unit.is_golden and base_spec and base_spec.upgrade_num > 0)
            else 1
        )
        return_char_to_pool(match, player, base_id, copies)
        player.chesses.pop(overflow_unit.inst_id, None)
        trimmed_chars.append(overflow_unit.chess_id)

    # 3. Trim overflow unequipped equips above MaxDeckEquipmentChessCnt (return copies to player.equip_pool)
    trimmed_equips: list[str] = []
    deck_equips = sorted(
        player.unequipped_equips(),
        key=lambda e: (e.slot_idx if e.slot_idx >= 0 else 999999, e.inst_id),
    )
    while len(deck_equips) > const.max_deck_equipment_chess_cnt:
        overflow_eq = deck_equips.pop()
        return_equip_to_pool(match, player, overflow_eq)
        player.equips.pop(overflow_eq.inst_id, None)
        trimmed_equips.append(overflow_eq.chess_id)

    if trimmed_chars or trimmed_equips:
        recalculate_bonds(match, player)

    return {
        "expired_offers": expired_offers,
        "trimmed_chars": trimmed_chars,
        "trimmed_equips": trimmed_equips,
    }


def move_chess(
    match: AutoChessMatch,
    player: PlayerState,
    inst_id: int,
    position_type: PositionType,
    *,
    grid_pos: tuple[int, int] | None = None,
    slot_idx: int = -1,
    direction: int = 0,
) -> bool:
    """Move a char chess between BOARD and DECK, enforcing ``max_deploy_cnt``."""
    unit = player.chesses.get(inst_id)
    if unit is None:
        return False

    if position_type == PositionType.BOARD:
        if unit.position_type != PositionType.BOARD and player.deploy_count() >= player.max_deploy_cnt:
            return False
        unit.position_type = PositionType.BOARD
        unit.grid_pos = grid_pos if grid_pos is not None else (0, 0)
        unit.slot_idx = -1
        unit.direction = direction
    else:
        if unit.position_type != PositionType.DECK and len(player.deck_chesses()) >= match.catalog.const_data.max_deck_chess_cnt:
            return False
        unit.position_type = PositionType.DECK
        unit.grid_pos = None
        unit.slot_idx = slot_idx if slot_idx >= 0 else _next_free_deck_slot(player)

    for eq_id in unit.attached_equip_ids:
        eq = player.equips.get(eq_id)
        if eq is not None:
            eq.position_type = unit.position_type

    recalculate_bonds(match, player)
    return True
