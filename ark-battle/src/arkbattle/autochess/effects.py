"""Server-side AutoChess Equip / Magic opcodes (all 17 EQUIP server ops) & Rule Override hooks.

Implements:
  - ``EffectRuleOverride`` runtime modding/override hook system (bond thresholds,
    layer multipliers, garrison scaling, band passive parameter overrides,
    injected global client buffs, and custom event callbacks)
  - ``on_equip_attached`` (all on-attach & consumable ``EQUIP`` server opcodes)
  - ``use_magic`` (for ``UseMagicUp [351]`` consumable spells & temporary traps)
  - ``on_equip_destroyed`` (destroy/sell coin & char/skill-pool triggers)
  - ``on_round_start_equip_effects`` (held-round interest, ``gain_coin_when_round_start``,
    and ``equip_round_start_upgrade_char``)
  - ``on_prep_fin_equip_effects`` (``prep_end_act_bond``)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any, Callable

from arkbattle.autochess.bonds import (
    add_bond_layer,
    get_chess_effective_bonds,
    recalculate_bonds,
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

logger = logging.getLogger(__name__)


# All 17 server-side EQUIP opcodes in act3autochess V3_1
SERVER_EQUIP_OPCODES: frozenset[str] = frozenset(
    {
        "equip_destory_gain_random_coin",
        "equip_destory_first_bond_char",
        "equip_destory_gain_coin",
        "equip_destory_skill_pool",
        "equip_tier_recr_gift",
        "equip_use_deploy",
        "equip_use_main_bond",
        "gain_coin_when_round_start",
        "prep_end_act_bond",
        "use_equip_bond_layer",
        "use_equip_next_gold",
        "use_equip_reward_same_tier",
        "use_equip_spe_goods_equip",
        "use_equip_spe_goods_first_bond",
        "use_equip_take_shop",
        "equip_round_start_upgrade_char",
        "use_equip_upgrade_char",
    }
)

# Opcodes that consume/destroy the equip immediately upon attachment/use
CONSUMABLE_ON_ATTACH_OPS: frozenset[str] = frozenset(
    {
        "equip_destory_gain_random_coin",
        "equip_destory_first_bond_char",
        "equip_destory_gain_coin",
        "equip_destory_skill_pool",
        "equip_tier_recr_gift",
        "equip_use_deploy",
        "equip_use_main_bond",
        "gain_coin_when_round_start",
        "use_equip_bond_layer",
        "use_equip_next_gold",
        "use_equip_reward_same_tier",
        "use_equip_spe_goods_equip",
        "use_equip_spe_goods_first_bond",
        "use_equip_take_shop",
        "use_equip_upgrade_char",
    }
)

CLIENT_EQUIP_OPCODES: frozenset[str] = frozenset(
    {
        "env_gbuff_new_with_verify",
        "env_gbuff_new",
        "char_dynamic_ability_new",
    }
)


def get_supported_equip_opcodes() -> frozenset[str]:
    return SERVER_EQUIP_OPCODES


# ---------------------------------------------------------------------------
# Runtime Rule Override / Modding Hook System
# ---------------------------------------------------------------------------


@dataclass
class EffectRuleOverride:
    """Composable runtime rule modifier for custom scenarios, balance mods, or sandbox play."""

    name: str
    bond_threshold_deltas: dict[str, int] = field(default_factory=dict)
    bond_layer_multipliers: dict[str, float] = field(default_factory=dict)
    garrison_value_multipliers: dict[str, float] = field(default_factory=dict)
    band_param_overrides: dict[str, dict[str, float]] = field(default_factory=dict)
    injected_global_buffs: list[str] = field(default_factory=list)
    custom_hook: Callable[[AutoChessMatch, PlayerState, str, dict[str, Any]], None] | None = None


def register_rule_override(match: AutoChessMatch, override: EffectRuleOverride) -> None:
    """Register a runtime ``EffectRuleOverride`` onto ``match`` and inject any global buffs."""
    match.rule_overrides.append(override)
    for eff_id in override.injected_global_buffs:
        if eff_id not in match.global_effects:
            match.global_effects.append(eff_id)
        for player in match.players.values():
            if eff_id not in player.active_effects:
                player.active_effects.append(eff_id)


def clear_rule_overrides(match: AutoChessMatch) -> None:
    match.rule_overrides.clear()


def get_band_param(
    match: AutoChessMatch,
    effect_id: str,
    key: str,
    default: float,
) -> float:
    """Look up a possibly-overridden numeric parameter for a band/effect blackboard key."""
    val = default
    for ov in match.rule_overrides:
        if isinstance(ov, EffectRuleOverride):
            eff_ov = ov.band_param_overrides.get(effect_id)
            if eff_ov and key in eff_ov:
                val = float(eff_ov[key])
    return val


def get_bond_layer_multiplier(match: AutoChessMatch, bond_id: str) -> float:
    mult = 1.0
    for ov in match.rule_overrides:
        if isinstance(ov, EffectRuleOverride):
            if bond_id in ov.bond_layer_multipliers:
                mult *= ov.bond_layer_multipliers[bond_id]
            elif "*" in ov.bond_layer_multipliers:
                mult *= ov.bond_layer_multipliers["*"]
    return mult


def apply_rule_overrides(
    match: AutoChessMatch,
    player: PlayerState,
    event_name: str,
    context: dict[str, Any] | None = None,
) -> None:
    """Invoke custom hooks & apply injected global buffs from registered ``EffectRuleOverride``s."""
    ctx = context or {}
    for ov in match.rule_overrides:
        if not isinstance(ov, EffectRuleOverride):
            continue
        for eff_id in ov.injected_global_buffs:
            if eff_id not in player.active_effects:
                player.active_effects.append(eff_id)
        if ov.custom_hook is not None:
            ov.custom_hook(match, player, event_name, ctx)


# ---------------------------------------------------------------------------
# Equip / Magic execution results & helpers
# ---------------------------------------------------------------------------


@dataclass
class EquipEffectResult:
    ok: bool = True
    error: str = ""
    consumed_equip: bool = False
    consumed_target: bool = False
    gold_delta: int = 0
    next_round_gold_delta: int = 0
    equips_gained: list[str] = field(default_factory=list)
    chars_gained: list[str] = field(default_factory=list)
    bond_deltas: dict[str, int] = field(default_factory=dict)
    choice_offer: SelfChoiceOffer | None = None
    upgraded_char_inst_id: int | None = None
    executed_ops: list[str] = field(default_factory=list)
    unhandled_ops: list[str] = field(default_factory=list)


def _first_bond_of_char(
    match: AutoChessMatch,
    char_inst: ChessInst | None,
    player: PlayerState | None = None,
) -> str | None:
    if char_inst is None:
        return None
    spec = match.catalog.char_chesses.get(char_inst.chess_id)
    if spec and spec.bond_ids:
        return spec.bond_ids[0]
    if player is not None:
        diy_cfg = player.get_diy_slot(char_inst.chess_id, match.catalog)
        if diy_cfg is not None and diy_cfg.bond_ids:
            return diy_cfg.bond_ids[0]
    else:
        for p in match.players.values():
            diy_cfg = p.get_diy_slot(char_inst.chess_id, match.catalog)
            if diy_cfg is not None and diy_cfg.bond_ids:
                return diy_cfg.bond_ids[0]
    if char_inst.extra_bond_ids:
        return char_inst.extra_bond_ids[0]
    return None


def _pick_random_char_matching(
    match: AutoChessMatch,
    *,
    player: PlayerState | None = None,
    bond_id: str | None = None,
    exact_tier: int | None = None,
    max_tier: int = 6,
    exclude_chess_id: str | None = None,
) -> str | None:
    from arkbattle.autochess.shop import list_available_shop_char_ids

    cands = list_available_shop_char_ids(
        match,
        player,
        bond_id=bond_id,
        max_tier=max_tier,
        exact_tier=exact_tier,
        exclude_chess_id=exclude_chess_id,
    )
    if not cands:
        return None
    return match.rng.choice(cands)


def _promote_char_to_golden(
    match: AutoChessMatch,
    player: PlayerState,
    char_inst: ChessInst,
    *,
    exclude_equip_inst_id: int | None = None,
) -> bool:
    """Directly promote a non-golden ``ChessInst`` to its golden ``upgrade_chess_id`` via 博士投影.

    Destroys all OTHER attached equips on ``char_inst`` (returning their base copies / fuse
    ingredients to ``player.equip_pool``; never moves them to ``EQUIP_DECK`` and never fires
    attach-destroy rewards). Does NOT trigger triple-merge discovery or ``CHESS_MERGED``/二重奏.
    """
    if char_inst.is_golden:
        return False
    spec = match.catalog.char_chesses.get(char_inst.chess_id)
    if spec is None or not spec.upgrade_chess_id or spec.upgrade_chess_id not in match.catalog.char_chesses:
        return False
    for other_eq_id in list(char_inst.attached_equip_ids):
        if exclude_equip_inst_id is not None and other_eq_id == exclude_equip_inst_id:
            continue
        other_eq = player.equips.get(other_eq_id)
        if other_eq is not None:
            _destroy_equip_inst(match, player, other_eq)
        elif other_eq_id in char_inst.attached_equip_ids:
            char_inst.attached_equip_ids.remove(other_eq_id)
    char_inst.chess_id = spec.upgrade_chess_id
    char_inst.is_golden = True
    return True


def _destroy_equip_inst(match: AutoChessMatch, player: PlayerState, equip_inst: EquipInst) -> None:
    """Detach and remove ``equip_inst`` from ``player.equips``, returning copies/ingredients to ``player.equip_pool``."""
    from arkbattle.autochess.shop import return_equip_to_pool

    if equip_inst.attached_to_inst_id is not None:
        owner = player.chesses.get(equip_inst.attached_to_inst_id)
        if owner is not None and equip_inst.inst_id in owner.attached_equip_ids:
            owner.attached_equip_ids.remove(equip_inst.inst_id)
        equip_inst.attached_to_inst_id = None
    removed = player.equips.pop(equip_inst.inst_id, None)
    if removed is not None:
        return_equip_to_pool(match, player, removed)


def is_diy_char(match: AutoChessMatch, char_inst: ChessInst | None) -> bool:
    """True if ``char_inst`` is a DIY/custom operator (e.g. ``chess_char_5_diy1_a/b``)."""
    if char_inst is None:
        return False
    if "diy" in char_inst.chess_id.lower():
        return True
    base_id = match.catalog.resolve_normal_chess_id(char_inst.chess_id)
    return base_id in match.catalog.diy_chess


def can_attach_equip_to_char(
    match: AutoChessMatch,
    equip_inst: EquipInst,
    char_inst: ChessInst | None,
) -> tuple[bool, str]:
    """Validate target restrictions before attaching/using ``equip_inst`` on ``char_inst``."""
    if not equip_inst.effect_id:
        return True, ""
    eff = match.catalog.effects.get(equip_inst.effect_id)
    if eff is None:
        return True, ""
    if any(b.key == "equip_tier_recr_gift" for b in eff.buffs):
        if is_diy_char(match, char_inst):
            return False, "cannot_equip_diy_char"
    if any(b.key in ("use_equip_upgrade_char", "equip_round_start_upgrade_char") for b in eff.buffs):
        if char_inst is not None and char_inst.is_golden:
            return False, "already_golden"
    return True, ""


def is_consumable_equip(match: AutoChessMatch, equip_inst: EquipInst) -> bool:
    """True if ``equip_inst`` executes a one-shot consumable server op on attach/use."""
    if not equip_inst.effect_id:
        return False
    eff = match.catalog.effects.get(equip_inst.effect_id)
    if eff is None:
        return False
    return any(b.key in CONSUMABLE_ON_ATTACH_OPS for b in eff.buffs)


def _create_equip_choice_offer(
    match: AutoChessMatch,
    player: PlayerState,
    *,
    option_count: int = 3,
    select_count: int = 1,
    max_tier: int = 6,
    choice_event_id: str = "equip_spe_goods",
    offer_kind: str = "buff",
) -> SelfChoiceOffer:
    lv_spec = match.catalog.get_shop_level_spec(match.mode_id, player.shop_level)
    max_slots = max(1, lv_spec.char_chess_count + lv_spec.item_count)
    clamped_count = min(max(1, option_count), max_slots)
    cands = [
        tid
        for tid, ts in match.catalog.trap_shop_chesses.items()
        if not ts.hide_in_shop
        and ts.item_level <= max_tier
        and not ((tspec := match.catalog.trap_chesses.get(tid)) is not None and tspec.is_golden)
    ]
    match.rng.shuffle(cands)
    picked = cands[:clamped_count]
    options = [
        ShopSlot(
            slot_id=idx,
            chess_id=tid,
            item_type=ItemType.EQUIP,
            tier=match.catalog.get_trap_tier(tid),
            price=0,
            original_price=match.catalog.get_trap_buy_price(tid),
            is_special=True,
        )
        for idx, tid in enumerate(picked)
    ]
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


def _create_char_choice_offer(
    match: AutoChessMatch,
    player: PlayerState,
    candidates: list[str],
    *,
    option_count: int = 3,
    select_count: int = 1,
    choice_event_id: str = "char_spe_goods",
    offer_kind: str = "buff",
) -> SelfChoiceOffer:
    lv_spec = match.catalog.get_shop_level_spec(match.mode_id, player.shop_level)
    max_slots = max(1, lv_spec.char_chess_count + lv_spec.item_count)
    clamped_count = min(max(1, option_count), max_slots)
    pool = list(candidates)
    match.rng.shuffle(pool)
    picked = pool[:clamped_count]
    options = [
        ShopSlot(
            slot_id=idx,
            chess_id=cid,
            item_type=ItemType.CHAR,
            tier=match.catalog.get_char_tier(cid),
            price=0,
            original_price=match.catalog.get_char_buy_price(cid),
            is_special=True,
        )
        for idx, cid in enumerate(picked)
    ]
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
# Public Equip / Magic Lifecycle Functions
# ---------------------------------------------------------------------------


def on_equip_attached(
    match: AutoChessMatch,
    player: PlayerState,
    equip_inst: EquipInst,
    char_inst: ChessInst | None,
) -> EquipEffectResult:
    """Execute all server-side ``EQUIP`` opcodes triggered when ``equip_inst`` is attached/used."""
    from arkbattle.autochess.shop import grant_char_chess, refresh_shop

    res = EquipEffectResult(ok=True)
    allowed, reject_err = can_attach_equip_to_char(match, equip_inst, char_inst)
    if not allowed:
        return EquipEffectResult(ok=False, error=reject_err)
    if not equip_inst.effect_id:
        return res
    eff = match.catalog.effects.get(equip_inst.effect_id)
    if eff is None:
        return res

    should_consume_equip = False
    should_consume_target = False

    for buff in eff.buffs:
        op = buff.key
        if op in CLIENT_EQUIP_OPCODES:
            # Unity's _AppendEquipRunes already applies every attached equip directly;
            # never append normal equip effect_ids to player.active_effects.
            continue

        if op == "equip_destory_gain_random_coin":
            lo = buff.bb_int("min", 1)
            hi = buff.bb_int("max", lo)
            gained = match.rng.randint(min(lo, hi), max(lo, hi))
            player.gold += gained
            res.gold_delta += gained
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "equip_destory_gain_coin":
            base_val = buff.bb_int("value", 0)
            step = max(1, buff.bb_int("n", 1))
            delta = buff.bb_int("delta", 1)
            gained = base_val + (equip_inst.held_rounds // step) * delta
            player.gold += gained
            res.gold_delta += gained
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "equip_destory_first_bond_char":
            count = max(1, buff.bb_int("count", 1))
            first_bond = _first_bond_of_char(match, char_inst, player)
            for _ in range(count):
                cid = (
                    _pick_random_char_matching(match, player=player, bond_id=first_bond, max_tier=player.shop_level)
                    if first_bond is not None
                    else None
                )
                if cid is None:
                    cid = _pick_random_char_matching(match, player=player, max_tier=player.shop_level)
                if cid:
                    grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "equip_destory_skill_pool":
            from arkbattle.autochess.choices import generate_self_choice

            choice_id = buff.bb_str("choice_event") or "skill_change_1"
            res.choice_offer = generate_self_choice(match, player, choice_id, option_count=3)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "equip_tier_recr_gift":
            if is_diy_char(match, char_inst):
                return EquipEffectResult(ok=False, error="cannot_equip_diy_char")
            opt_cnt = max(1, buff.bb_int("refresh_cnt", 2))
            sel_cnt = max(1, buff.bb_int("choice_cnt", 1))
            tier = char_inst.tier if char_inst is not None else player.shop_level
            cands = [
                cid
                for cid, cs in match.catalog.char_shop_chesses.items()
                if not cs.is_hidden
                and cs.chess_level == tier
                and (not match.char_pool or cid in match.char_pool)
                and not match.catalog.is_char_banned_by_bonds(cid, match.active_bond_ids)
            ]
            res.choice_offer = _create_char_choice_offer(
                match,
                player,
                cands,
                option_count=opt_cnt,
                select_count=sel_cnt,
                choice_event_id=f"tier_recr_{equip_inst.effect_id}",
                offer_kind="buff",
            )
            if char_inst is not None:
                other_alive = [
                    p for p in match.players.values() if p.alive and p.uid_index != player.uid_index
                ]
                if len(other_alive) > 0:
                    player.band_state.setdefault("pending_beacon_gifts", []).append(
                        {
                            "chess_id": char_inst.chess_id,
                            "is_golden": char_inst.is_golden,
                            "bonds": sorted(get_chess_effective_bonds(match, player, char_inst)),
                        }
                    )
            should_consume_equip = True
            should_consume_target = char_inst is not None
            res.executed_ops.append(op)

        elif op == "equip_use_deploy":
            target_cap = buff.bb_int("count", 9)
            delta = max(1, target_cap - match.catalog.const_data.max_battle_chess_cnt)
            player.max_deploy_cnt = min(36, player.max_deploy_cnt + delta)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "equip_use_main_bond":
            first_bond = _first_bond_of_char(match, char_inst, player)
            if first_bond:
                player.special_refresh_bond_queue.append((first_bond, 3))
            refresh_shop(match, player, free=True, is_round_auto=True)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "gain_coin_when_round_start":
            inc = max(1, buff.bb_int("count", 1))
            player.round_coin_income_bonus += inc
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_bond_layer":
            delta = buff.bb_int("layer", 3)
            if char_inst is not None:
                for bid in sorted(get_chess_effective_bonds(match, player, char_inst)):
                    added = add_bond_layer(match, player, bid, delta, require_active=False)
                    if added.applied_delta > 0:
                        res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_next_gold":
            amt = max(1, buff.bb_int("count", 2))
            player.next_round_bonus_gold += amt
            res.next_round_gold_delta += amt
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_reward_same_tier":
            if char_inst is not None:
                base_id = match.catalog.resolve_normal_chess_id(char_inst.chess_id)
                owned_base = sum(
                    1 for c in player.chesses.values() if c.chess_id == base_id and not c.is_golden
                )
                if owned_base >= 2:
                    cid = base_id
                else:
                    cid = _pick_random_char_matching(match, exact_tier=char_inst.tier)
                if cid:
                    grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_spe_goods_equip":
            opt_cnt = max(1, buff.bb_int("option_count", 3))
            sel_cnt = max(1, buff.bb_int("select_count", 1))
            res.choice_offer = _create_equip_choice_offer(
                match,
                player,
                option_count=opt_cnt,
                select_count=sel_cnt,
                max_tier=player.shop_level,
                choice_event_id=equip_inst.effect_id,
                offer_kind="buff",
            )
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_spe_goods_first_bond":
            from arkbattle.autochess.shop import list_available_shop_char_ids

            opt_cnt = max(1, buff.bb_int("option_count", 3))
            sel_cnt = max(1, buff.bb_int("select_count", 1))
            first_bond = _first_bond_of_char(match, char_inst, player)
            self_normal_id = (
                match.catalog.resolve_normal_chess_id(char_inst.chess_id)
                if char_inst is not None
                else None
            )
            if first_bond is not None:
                cands = list_available_shop_char_ids(
                    match,
                    player,
                    bond_id=first_bond,
                    max_tier=player.shop_level,
                    exclude_chess_id=self_normal_id,
                )
                if not cands:
                    cands = list_available_shop_char_ids(
                        match,
                        player,
                        bond_id=first_bond,
                        max_tier=player.shop_level,
                    )
            else:
                cands = []
            res.choice_offer = _create_char_choice_offer(
                match,
                player,
                cands,
                option_count=opt_cnt,
                select_count=sel_cnt,
                choice_event_id=equip_inst.effect_id,
                offer_kind="buff",
            )
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_take_shop":
            count = max(1, buff.bb_int("count", 1))
            unsold_chars = [s for s in player.shop_slots if s.item_type == ItemType.CHAR and not s.sold]
            match.rng.shuffle(unsold_chars)
            for slot in unsold_chars[:count]:
                slot.sold = True
                grant_char_chess(match, player, slot.chess_id, from_pool=True, trigger_gain=True)
                res.chars_gained.append(slot.chess_id)
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op == "use_equip_upgrade_char":
            if char_inst is not None and _promote_char_to_golden(
                match,
                player,
                char_inst,
                exclude_equip_inst_id=equip_inst.inst_id,
            ):
                res.upgraded_char_inst_id = char_inst.inst_id
            should_consume_equip = True
            res.executed_ops.append(op)

        elif op in ("prep_end_act_bond", "equip_round_start_upgrade_char"):
            # Deferred trigger: stays attached until PREP_FIN or ROUND_START
            res.executed_ops.append(op)

        else:
            logger.info("Unhandled EQUIP opcode=%s (effect=%s)", op, equip_inst.effect_id)
            res.unhandled_ops.append(op)

    if should_consume_equip:
        _destroy_equip_inst(match, player, equip_inst)
        res.consumed_equip = True

    if should_consume_target and char_inst is not None and char_inst.inst_id in player.chesses:
        from arkbattle.autochess.shop import return_char_to_pool

        # Detach any remaining equips before destroying target char
        for eq_id in list(char_inst.attached_equip_ids):
            other_eq = player.equips.get(eq_id)
            if other_eq is not None:
                other_eq.attached_to_inst_id = None
                other_eq.position_type = PositionType.EQUIP_DECK
        base_id = match.catalog.resolve_normal_chess_id(char_inst.chess_id)
        base_spec = match.catalog.char_chesses.get(base_id)
        copies = (
            base_spec.upgrade_num
            if (char_inst.is_golden and base_spec and base_spec.upgrade_num > 0)
            else 1
        )
        return_char_to_pool(match, player, base_id, copies)
        del player.chesses[char_inst.inst_id]
        res.consumed_target = True

    recalculate_bonds(match, player)
    return res


def use_magic(
    match: AutoChessMatch,
    player: PlayerState,
    equip_inst_id: int,
    *,
    target_inst_id: int | None = None,
    grid_pos: tuple[int, int] | None = None,
) -> EquipEffectResult:
    """Execute ``UseMagicUp [351]`` on a consumable magic/spell or trap item."""
    eq = player.equips.get(equip_inst_id)
    if eq is None:
        return EquipEffectResult(ok=False, error=f"unknown_magic_equip:{equip_inst_id}")
    target_char = player.chesses.get(target_inst_id) if target_inst_id is not None else None
    if target_inst_id is not None and target_char is None:
        return EquipEffectResult(ok=False, error=f"unknown_target_char:{target_inst_id}")

    # Record tile placement if grid_pos provided for trap/magic items
    if grid_pos is not None and eq.effect_id:
        player.battle_special_effects.append(
            {"kind": "magic_tile", "effect_id": eq.effect_id, "chess_id": eq.chess_id, "grid_pos": grid_pos}
        )

    res = on_equip_attached(match, player, eq, target_char)
    # If a pure-magic item wasn't already destroyed by an on-attach op, consume it now
    if not res.consumed_equip and eq.inst_id in player.equips:
        tspec = match.catalog.trap_chesses.get(eq.chess_id)
        if tspec is not None and tspec.item_type == int(ItemType.MAGIC):
            _destroy_equip_inst(match, player, eq)
            res.consumed_equip = True
    return res


def _is_attach_only_destroy_desc(desc: str) -> bool:
    """True when an equip's Chinese desc specifies attach-time consumption (``装备时销毁``), not manual discard."""
    plain = desc or ""
    return (
        "装备时销毁" in plain
        or "装备时目标干员和本装备销毁" in plain
        or "装备后下个回合开始时销毁" in plain
    )


def on_equip_destroyed(
    match: AutoChessMatch,
    player: PlayerState,
    equip_inst: EquipInst,
    *,
    target_char: ChessInst | None = None,
    manual_destroy: bool = False,
) -> EquipEffectResult:
    """Execute destroy-triggered server ``EQUIP`` opcodes when an equip is destroyed.

    When ``manual_destroy=True`` (e.g. player discards an equip via ``sell_equip`` /
    ``DestroyChessUp``), attach-only items whose Chinese description says ``装备时销毁``
    (all ``equip_destory_*`` items in V3_1 & V3_1_1) do NOT fire their on-attach reward.
    """
    from arkbattle.autochess.shop import grant_char_chess

    res = EquipEffectResult(ok=True)
    if not equip_inst.effect_id:
        return res
    eff = match.catalog.effects.get(equip_inst.effect_id)
    if eff is None:
        return res
    if manual_destroy and _is_attach_only_destroy_desc(eff.effect_desc):
        return res

    for buff in eff.buffs:
        op = buff.key
        if op == "equip_destory_gain_random_coin":
            lo = buff.bb_int("min", 1)
            hi = buff.bb_int("max", lo)
            gained = match.rng.randint(min(lo, hi), max(lo, hi))
            player.gold += gained
            res.gold_delta += gained
            res.executed_ops.append(op)
        elif op == "equip_destory_gain_coin":
            base_val = buff.bb_int("value", 0)
            step = max(1, buff.bb_int("n", 1))
            delta = buff.bb_int("delta", 1)
            gained = base_val + (equip_inst.held_rounds // step) * delta
            player.gold += gained
            res.gold_delta += gained
            res.executed_ops.append(op)
        elif op == "equip_destory_first_bond_char":
            count = max(1, buff.bb_int("count", 1))
            first_bond = _first_bond_of_char(match, target_char, player)
            for _ in range(count):
                cid = (
                    _pick_random_char_matching(match, player=player, bond_id=first_bond, max_tier=player.shop_level)
                    if first_bond is not None
                    else None
                )
                if cid is None:
                    cid = _pick_random_char_matching(match, player=player, max_tier=player.shop_level)
                if cid:
                    grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            res.executed_ops.append(op)
        elif op == "equip_destory_skill_pool":
            from arkbattle.autochess.choices import generate_self_choice

            choice_id = buff.bb_str("choice_event") or "skill_change_1"
            res.choice_offer = generate_self_choice(match, player, choice_id, option_count=3)
            res.executed_ops.append(op)

    return res


def deliver_pending_beacon_gifts(
    match: AutoChessMatch,
    player: PlayerState,
) -> list[dict[str, Any]]:
    """Deliver queued 信标 (``equip_tier_recr_gift``) gifts to eligible alive teammates.

    Selects alive teammates sorted by matching-bond unit count descending (ties broken
    randomly via ``match.rng``) and delivers the unit (preserving golden status) to the
    first teammate whose ``len(deck_chesses()) < catalog.const_data.max_deck_chess_cnt``.
    If all teammates' decks are full (or no alive teammates exist), drops the gift.
    """
    from arkbattle.autochess.shop import grant_char_chess

    pending = player.band_state.pop("pending_beacon_gifts", None)
    if not pending:
        return []

    catalog = match.catalog
    max_deck = catalog.const_data.max_deck_chess_cnt
    delivered: list[dict[str, Any]] = []

    for gift in pending:
        if not isinstance(gift, dict):
            continue
        chess_id = str(gift.get("chess_id") or "")
        is_golden = bool(gift.get("is_golden", False))
        gift_bonds = set(gift.get("bonds") or ())
        if not chess_id:
            continue
        cspec = catalog.char_chesses.get(chess_id)
        if is_golden and (cspec is None or not cspec.is_golden):
            gold_id = catalog.resolve_golden_chess_id(chess_id)
            if gold_id and gold_id in catalog.char_chesses:
                chess_id = gold_id
                cspec = catalog.char_chesses[chess_id]
        if cspec is None:
            continue

        other_alive = [
            p for p in match.players.values() if p.alive and p.uid_index != player.uid_index
        ]
        if not other_alive:
            continue

        # Randomize tie-break order first, then stable-sort descending by matching-bond unit count
        match.rng.shuffle(other_alive)

        def _matching_bond_unit_count(tm: PlayerState) -> int:
            if not gift_bonds:
                return 0
            return sum(
                1
                for u in tm.chesses.values()
                if bool(get_chess_effective_bonds(match, tm, u) & gift_bonds)
            )

        other_alive.sort(key=_matching_bond_unit_count, reverse=True)
        recipient = next(
            (tm for tm in other_alive if len(tm.deck_chesses()) < max_deck),
            None,
        )
        if recipient is None:
            continue

        inst, _ = grant_char_chess(match, recipient, chess_id, from_pool=False, trigger_gain=True)
        delivered.append(
            {
                "from_uid_index": player.uid_index,
                "to_uid_index": recipient.uid_index,
                "chess_id": inst.chess_id,
                "is_golden": inst.is_golden,
                "inst_id": inst.inst_id,
            }
        )

    return delivered


def on_round_start_equip_effects(
    match: AutoChessMatch,
    player: PlayerState,
) -> EquipEffectResult:
    """Process round-start equip timers, beacon gifts, ``gain_coin_when_round_start``, and ``equip_round_start_upgrade_char``."""
    res = EquipEffectResult(ok=True)

    # 0. Deliver any queued 信标 (equip_tier_recr_gift) gifts from the previous prep round
    delivered_gifts = deliver_pending_beacon_gifts(match, player)
    if delivered_gifts:
        res.executed_ops.append("equip_tier_recr_gift")

    # 1. Permanent per-round income granted by consumed gain_coin_when_round_start items
    if player.round_coin_income_bonus > 0:
        player.gold += player.round_coin_income_bonus
        res.gold_delta += player.round_coin_income_bonus
        res.executed_ops.append("gain_coin_when_round_start")

    # 2. Increment held_rounds on unconsumed equips & trigger delayed upgrades
    for eq in list(player.equips.values()):
        if eq.inst_id not in player.equips:
            continue
        eq.held_rounds += 1
        if not eq.effect_id:
            continue
        eff = match.catalog.effects.get(eq.effect_id)
        if eff is None:
            continue
        for buff in eff.buffs:
            if buff.key == "equip_round_start_upgrade_char" and eq.attached_to_inst_id is not None:
                owner = player.chesses.get(eq.attached_to_inst_id)
                if owner is not None and _promote_char_to_golden(
                    match,
                    player,
                    owner,
                    exclude_equip_inst_id=eq.inst_id,
                ):
                    res.upgraded_char_inst_id = owner.inst_id
                _destroy_equip_inst(match, player, eq)
                res.consumed_equip = True
                res.executed_ops.append("equip_round_start_upgrade_char")
                break

    recalculate_bonds(match, player)
    return res


def on_prep_fin_equip_effects(
    match: AutoChessMatch,
    player: PlayerState,
) -> EquipEffectResult:
    """Process prep-finish equip effects (``prep_end_act_bond``)."""
    res = EquipEffectResult(ok=True)
    for eq in list(player.equips.values()):
        if eq.attached_to_inst_id is None or not eq.effect_id:
            continue
        owner = player.chesses.get(eq.attached_to_inst_id)
        if owner is None:
            continue
        eff = match.catalog.effects.get(eq.effect_id)
        if eff is None:
            continue
        for buff in eff.buffs:
            if buff.key == "prep_end_act_bond":
                delta = max(1, buff.bb_int("count", 1))
                for bid in sorted(get_chess_effective_bonds(match, player, owner)):
                    added = add_bond_layer(match, player, bid, delta, require_active=True)
                    if added.applied_delta > 0:
                        res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
                res.executed_ops.append("prep_end_act_bond")
    return res
