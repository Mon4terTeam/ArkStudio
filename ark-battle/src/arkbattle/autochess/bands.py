"""Authoritative engine for all 61 AutoChess Bands (策略) & 74 Band Skills (all 51 BAND_SKILL opcodes).

Covers:
  - ``init_player_band(match, player, band_id)``: sets HP from ``band.total_hp``,
    initializes ``PlayerSkillState`` (type/cost/avail/unlock/target filter), and
    registers client-executed battle effects into ``player.active_effects``.
  - ``check_skill_unlock(match, player)``: evaluates all 4 dynamic skill upgrade /
    unlock predicates (by round, shop level, cumulative gold spent, active bond count).
  - ``on_band_event(match, player, event_name, context=None)``: dispatches all
    passive band effects across 15 gameplay lifecycle events.
  - ``use_player_skill(match, player, target_type, int_params=())``: validates
    availability, cost, cooldown, unlock state, and target filters
    (``NO_TARGET``, ``COMMON_CHESS``, ``SHOP_SLOT``, ``MAP_TILE``,
    ``HAND_CHAR_CHESS``, ``HAND_EQUIP_CHESS``) and executes active skill opcodes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Sequence

from arkbattle.autochess.bonds import (
    add_bond_layer,
    get_chess_effective_bonds,
    recalculate_bonds,
)
from arkbattle.autochess.choices import (
    evaluate_conditional_choice_effects,
    generate_self_choice,
)
from arkbattle.autochess.effects import (
    apply_rule_overrides,
    get_band_param,
    on_prep_fin_equip_effects,
    on_round_start_equip_effects,
)
from arkbattle.autochess.garrisons import GarrisonEvent, dispatch_garrisons
from arkbattle.autochess.shop import (
    compute_char_buy_price,
    create_special_recruit_offer,
    equip_item,
    grant_char_chess,
    grant_equip_chess,
    refresh_shop,
    sell_chess,
)
from arkbattle.autochess.state import (
    AutoChessMatch,
    ChessInst,
    ItemType,
    PlayerSkillState,
    PlayerSkillTargetType,
    PlayerState,
    PositionType,
    SelfChoiceOffer,
    SkillAvailType,
    SkillType,
)

logger = logging.getLogger(__name__)


# Client-executed battle opcodes present in BAND_SKILL entries -> recorded in active_effects
CLIENT_BAND_OPCODES: frozenset[str] = frozenset(
    {
        "env_gbuff_new_with_verify",
        "env_gbuff_new",
        "auto_chess_effect_replace",
        "auto_chess_change_map",
        "auto_chess_battle_chess_upgrade",
        "auto_chess_battle_give_all_equip",
    }
)

# All 46 server-side BAND_SKILL opcodes in act3autochess V3_1
SERVER_BAND_OPCODES: frozenset[str] = frozenset(
    {
        "preparation_start_gain_chess_from_round",
        "prep_start_random_equip_in_round",
        "skill_mark_char_inst_tag",
        "skill_gain_bond_char",
        "skill_mark_pos_grow_use_cnt",
        "give_coin_in_round",
        "prep_finish_char_bond_add_layer",
        "prep_start_gain_chess_from_pool_in_round",
        "skill_cost_round_grow_reset_on_use",
        "skill_remove_gain_bond_char",
        "skill_take_shop_char",
        "buy_bond_char_cnt_gain_equip",
        "buy_bond_char_gain_coin",
        "coin_carry_over",
        "gain_band_skill_from_pool_in_prep",
        "gain_bond_char_per_round",
        "gain_bond_cnt_shop_up_discount",
        "n_round_refresh_cnt_gain_coin",
        "promote_char_extra_award",
        "promote_equip_extra_award",
        "refresh_shop_count_gain_coin_bond_char_chess",
        "round_buy_bond_char_price",
        "round_start_all_player_change_enemy_2",
        "sell_char_swap_shop_char",
        "shop_up_bond_refresh_once",
        "skill_act_bond_grow_garr_cnt",
        "skill_add_pos_effect_enemy",
        "skill_change_shop_equip",
        "skill_copy_char_with_equip",
        "skill_cost_grow_per_use",
        "skill_cost_reduce_on_buy_bond",
        "skill_drop_hp_to_low_gain_coin",
        "skill_gain_all_shop_char",
        "skill_gain_gold_cd_by_gold",
        "skill_garr_event_extra_exec",
        "skill_layer_limit_grow_round",
        "skill_mark_shop_equip_tag",
        "skill_next_equip_buy_discount",
        "skill_refresh_shop_board_char",
        "skill_refresh_shop_bond_char",
        "skill_refresh_shop_high_tier",
        "skill_sell_char_bond_layer",
        "skill_transform_char_same_tier",
        "skill_transform_char_up_tier",
        "skill_trigger_garr_event",
        "skill_upgrade_char",
    }
)

# Exact mapping for FlatBuffers-stripped string tags/items on band effects
_BAND_TAG_MAP: dict[str, str] = {
    "aceffect_band_101": "eff_band12",
    "aceffect_band_102": "eff_band14",
    "aceffect_band_37": "eff_band17",
    "aceffect_band_38": "eff_band18",
    "aceffect_band_107": "eff_band19",
    "aceffect_band_108": "eff_band19",
    "aceffect_band_109": "eff_band19",
    "aceffect_band_110": "eff_band19",
    "aceffect_band_91": "eff_band22",
    "aceffect_band_86": "eff_band24",
}

_BAND_GRANT_CHESS_MAP: dict[str, tuple[str, str]] = {
    # effect_id -> ("char" | "equip", chess_id)
    "aceffect_band_103": ("char", "chess_char_5_22_a"),   # 暴躁铁皮
    "aceffect_band_14": ("char", "chess_char_3_23_a"),    # 优等生
    "aceffect_band_104": ("equip", "chess_item_4_10_e_a"),  # 谢拉格不融冰
    "aceffect_band_13": ("equip", "chess_item_6_03_e_a"),   # 变形同构体
    "aceffect_band_18": ("equip", "chess_item_4_01_e_a"),   # 寻呼模块
    "aceffect_band_19": ("equip", "chess_item_5_02_e_a"),   # 信标
}

_TARGET_TYPE_STR_TO_INT: dict[str, int] = {
    "NO_TARGET": int(PlayerSkillTargetType.NO_TARGET),
    "COMMON_CHESS": int(PlayerSkillTargetType.COMMON_CHESS),
    "SHOP_SLOT": int(PlayerSkillTargetType.SHOP_SLOT),
    "HAND_CHAR_CHESS": int(PlayerSkillTargetType.HAND_CHAR_CHESS),
    "HAND_EQUIP_CHESS": int(PlayerSkillTargetType.HAND_EQUIP_CHESS),
    "MAP_TILE": int(PlayerSkillTargetType.MAP_TILE),
}


def get_supported_band_opcodes() -> frozenset[str]:
    """Return all 51 ``BAND_SKILL`` opcodes (46 server + 5 client-recorded)."""
    return SERVER_BAND_OPCODES | CLIENT_BAND_OPCODES


@dataclass
class BandSkillResult:
    ok: bool = True
    error: str = ""
    effect_id: str = ""
    gold_delta: int = 0
    hp_delta: int = 0
    executed_ops: list[str] = field(default_factory=list)
    chars_gained: list[str] = field(default_factory=list)
    equips_gained: list[str] = field(default_factory=list)
    bond_deltas: dict[str, int] = field(default_factory=dict)
    special_effects_added: list[dict[str, Any]] = field(default_factory=list)
    choice_offer: SelfChoiceOffer | None = None
    unhandled_ops: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _infer_band_bond(match: AutoChessMatch, effect_desc: str, bb_bond: str = "") -> str | None:
    if bb_bond and bb_bond in match.catalog.bonds:
        return bb_bond
    plain = re.sub(r"<[^>]+>", "", effect_desc or "")
    for name, bspec in match.catalog.bond_by_name.items():
        if f"【{name}】" in plain:
            return bspec.bond_id
    return None


def _pick_random_char(
    match: AutoChessMatch,
    *,
    bond_id: str | None = None,
    max_tier: int = 6,
    exact_tier: int | None = None,
    exclude_chess_id: str | None = None,
) -> str | None:
    cands: list[str] = []
    for cid, cs in match.catalog.char_shop_chesses.items():
        if cs.is_hidden:
            continue
        if match.char_pool and cid not in match.char_pool:
            continue
        if match.catalog.is_char_banned_by_bonds(cid, match.active_bond_ids):
            continue
        if exclude_chess_id and cid == exclude_chess_id:
            continue
        if exact_tier is not None and cs.chess_level != exact_tier:
            continue
        if exact_tier is None and cs.chess_level > max_tier:
            continue
        if bond_id is not None:
            cc = match.catalog.char_chesses.get(cid)
            if cc is None or bond_id not in cc.bond_ids:
                continue
        cands.append(cid)
    return match.rng.choice(cands) if cands else None


def _pick_random_equip(match: AutoChessMatch, *, max_tier: int = 6, exact_tier: int | None = None) -> str | None:
    cands: list[str] = []
    for tid, ts in match.catalog.trap_shop_chesses.items():
        if ts.hide_in_shop:
            continue
        if exact_tier is not None and ts.item_level != exact_tier:
            continue
        if exact_tier is None and ts.item_level > max_tier:
            continue
        cands.append(tid)
    return match.rng.choice(cands) if cands else None


def _build_skill_state(match: AutoChessMatch, band_id: str, effect_id: str) -> PlayerSkillState:
    sk = match.catalog.skills.get(effect_id)
    if sk is None:
        return PlayerSkillState(band_id=band_id, effect_id=effect_id, skill_type=int(SkillType.PASSIVE))
    avail_cnt = sk.skill_avail_count
    # For ROUND_RESET or ALL_LIMIT skills with default 0, allow 1 use unless specified
    if avail_cnt <= 0 and sk.skill_type == int(SkillType.ACTIVE):
        if sk.skill_avail_type in (int(SkillAvailType.ROUND_RESET), int(SkillAvailType.ALL_LIMIT)):
            avail_cnt = 1
    return PlayerSkillState(
        band_id=band_id,
        effect_id=sk.effect_id,
        skill_type=sk.skill_type,
        cost=sk.skill_cost,
        base_cost=sk.skill_cost,
        avail_type=sk.skill_avail_type,
        avail_count=avail_cnt,
        max_avail_count=avail_cnt,
        cooldown=0,
        unlocked=(sk.skill_type != int(SkillType.NONE)),
        used_this_round=0,
        total_used=0,
        target_type=sk.target_type,
        target_filter_type=sk.target_filter_type,
        unlock_type=sk.unlock_type,
        unlock_param=sk.unlock_param,
        unlock_effect_id=sk.unlock_effect_id,
    )


def _register_client_band_effects(match: AutoChessMatch, player: PlayerState, effect_id: str) -> None:
    """Register server-side flags from band effects.

    NOTE: Do NOT append ``player_skill.effect_id`` into ``player.active_effects`` —
    Unity's ``_GatherSkillRunes`` already executes ``player_skill_status.skill_id``,
    so echoing it in ``battle_special_effects`` causes 2x double-stacking.
    """
    eff = match.catalog.effects.get(effect_id)
    if eff is None:
        return
    if any(b.key == "coin_carry_over" for b in eff.buffs):
        player.band_coin_carry_over = True


def _remove_char_and_recycle(match: AutoChessMatch, player: PlayerState, unit: ChessInst) -> None:
    """Detach all attached equips back to EQUIP_DECK, return char copies to pool, and delete unit."""
    from arkbattle.autochess.shop import _next_free_equip_slot, return_to_pool

    for eq_id in list(unit.attached_equip_ids):
        eq = player.equips.get(eq_id)
        if eq is not None:
            eq.attached_to_inst_id = None
            eq.position_type = PositionType.EQUIP_DECK
            eq.slot_idx = _next_free_equip_slot(player)
    unit.attached_equip_ids.clear()

    base_id = match.catalog.resolve_normal_chess_id(unit.chess_id)
    base_spec = match.catalog.char_chesses.get(base_id)
    copies = (
        base_spec.upgrade_num
        if (unit.is_golden and base_spec and base_spec.upgrade_num > 0)
        else 1
    )
    return_to_pool(
        match.char_pool,
        base_id,
        copies,
        max_count=match.catalog.get_char_pool_initial_count(base_id, match.mode_id),
    )
    player.chesses.pop(unit.inst_id, None)


# ---------------------------------------------------------------------------
# Band Initialization, Skill Replacement & Unlock Progression
# ---------------------------------------------------------------------------


def init_player_band(
    match: AutoChessMatch,
    player: PlayerState,
    band_id: str,
) -> PlayerSkillState:
    """Initialize ``player`` with ``band_id`` (HP, ``PlayerSkillState``, client battle effects)."""
    band = match.catalog.bands.get(band_id)
    if band is None:
        raise KeyError(f"Unknown AutoChess band_id: {band_id}")

    player.band_id = band_id
    player.max_hp = band.total_hp
    player.hp = band.total_hp
    player.band_coin_carry_over = False
    player.band_state.setdefault("total_gold_spent", 0)
    player.band_state.setdefault("bond_buy_counts", {})
    player.band_state.setdefault("shop_up_discount_levels", [])
    player.band_state.setdefault("extra_prep_fin_inst_ids", [])
    if band_id == "band_random" or band.effect_id == "aceffect_band_72":
        player.band_state["band_random_active"] = True
    else:
        player.band_state.pop("band_random_active", None)

    skill_state = _build_skill_state(match, band_id, band.effect_id)
    player.player_skill = skill_state
    _register_client_band_effects(match, player, band.effect_id)

    on_band_event(match, player, "MATCH_START")
    return skill_state


def get_band_random_eligible_effect_ids(match: AutoChessMatch) -> list[str]:
    """Return sorted eligible base band effect IDs for ``band_random`` / ``BAND_CHOICE``.

    Includes both eligible passive combat bands (e.g. 阿米娅/大帝/卡莱莎) and active
    bands while strictly excluding all 23 ``band_random_exclude_effect_ids`` and any
    band disabled in ``match.mode_id``.
    """
    exclude_ids = match.catalog.balance.band_random_exclude_effect_ids
    eligible: list[str] = []
    seen: set[str] = set()
    for band in match.catalog.bands.values():
        eid = band.effect_id
        if not eid or eid in seen or eid in exclude_ids:
            continue
        if match.mode_id in band.inactive_mode_ids:
            continue
        if eid not in match.catalog.skills:
            continue
        seen.add(eid)
        eligible.append(eid)
    eligible.sort()
    return eligible


def replace_player_skill(
    match: AutoChessMatch,
    player: PlayerState,
    new_effect_id: str,
) -> PlayerSkillState:
    """Swap ``player.player_skill`` to ``new_effect_id`` (used by ``skill_change_1/2`` & ``equip_destory_skill_pool``).

    Always fully resets ``cooldown = 0``, ``used_this_round = 0``, ``total_used = 0``,
    ``avail_count = max_avail_count``, and ``cost = base_cost`` — even when rolling
    the exact same skill again.
    """
    old_sk = player.player_skill
    if old_sk is not None and old_sk.effect_id in player.active_effects:
        player.active_effects.remove(old_sk.effect_id)
    player.band_coin_carry_over = False

    # Clean up old band's persistent & per-round band_state while preserving
    # match-wide keys such as band_random_active and total_gold_spent.
    for stale_key in (
        "ducklord_config",
        "special_enemy_substitution_active",
        "round_duck_inst_ids",
        "round_duck_coin",
        "sargon_buy_count",
        "last_carried_gold",
        "round_kjerag_discount_used",
        "round_promote_char_award_used",
        "round_promote_equip_award_used",
        "round_sell_swap_used",
        "round_kazimierz_coin_gained",
        "round_siracusa_refresh_triggered",
        "round_refresh_coin_triggered",
    ):
        player.band_state.pop(stale_key, None)
    player.band_state["bond_buy_counts"] = {}
    player.band_state["shop_up_discount_levels"] = []

    sk_spec = match.catalog.skills.get(new_effect_id)
    band_id = sk_spec.band_id if sk_spec and sk_spec.band_id else player.band_id
    new_state = _build_skill_state(match, band_id, new_effect_id)
    new_state.cooldown = 0
    new_state.used_this_round = 0
    new_state.total_used = 0
    new_state.avail_count = new_state.max_avail_count
    new_state.cost = new_state.base_cost
    player.player_skill = new_state
    _register_client_band_effects(match, player, new_effect_id)

    # If the newly acquired skill has round_start_all_player_change_enemy_2 (Duck Lord),
    # initialize ducklord_config immediately for the current round.
    new_eff = match.catalog.effects.get(new_effect_id)
    if new_eff is not None:
        for buff in new_eff.buffs:
            if buff.key == "round_start_all_player_change_enemy_2":
                start_r = buff.bb_int("round", 5)
                min_c = max(0, buff.bb_int("min", 0))
                max_c = max(min_c, buff.bb_int("max", 2))
                coin_val = max(1, buff.bb_int("count", 1))
                active_now = match.round_num >= start_r
                player.band_state["ducklord_config"] = {
                    "active": active_now,
                    "min_round": start_r,
                    "min": min_c,
                    "max": max_c,
                    "coin": coin_val,
                }
                if active_now:
                    player.band_state["special_enemy_substitution_active"] = True
                break

    # Immediately evaluate unlock chains so mid/late-game rolls unlock by current round/shop level.
    check_skill_unlock(match, player)
    return player.player_skill if player.player_skill is not None else new_state


def _parse_unlock_params(raw_param: Any) -> list[str]:
    if raw_param is None:
        return []
    if isinstance(raw_param, (list, tuple)):
        return [str(x) for x in raw_param]
    return [str(raw_param)]


def get_skill_unlock_progress(match: AutoChessMatch, player: PlayerState) -> tuple[int, int]:
    """Return ``(unlock_cur_value, unlock_tar_value)`` for the player's next skill unlock tier."""
    sk = player.player_skill
    if sk is None or not sk.unlock_effect_id or not sk.unlock_type:
        return (0, 0)
    params = _parse_unlock_params(sk.unlock_param)
    utype = sk.unlock_type
    if utype == "band_skill_load_by_round" and params:
        tar = int(params[0])
        return (max(0, match.round_num), tar)
    if utype == "band_skill_load_by_shop_lv" and params:
        tar = int(params[0])
        return (max(0, player.shop_level), tar)
    if utype == "band_skill_load_by_coin_cost" and params:
        tar = int(params[0])
        return (max(0, int(player.band_state.get("total_gold_spent", 0))), tar)
    if utype == "band_skill_load_by_bond_act_count" and len(params) >= 2:
        bid = params[0]
        tar = int(params[1])
        bstate = player.bonds.get(bid)
        cur = bstate.count if bstate is not None else 0
        return (max(0, cur), tar)
    return (0, 0)


def check_skill_unlock(match: AutoChessMatch, player: PlayerState) -> bool:
    """Evaluate dynamic skill unlock/upgrade chains (by round, shop level, gold spent, or bond count)."""
    upgraded = False
    for _ in range(5):  # max chain depth (e.g. band_dance 107 -> 108 -> 109 -> 110)
        sk = player.player_skill
        if sk is None or not sk.unlock_effect_id or not sk.unlock_type:
            break
        params = _parse_unlock_params(sk.unlock_param)
        utype = sk.unlock_type
        met = False

        if utype == "band_skill_load_by_round" and params:
            met = match.round_num >= int(params[0])
        elif utype == "band_skill_load_by_shop_lv" and params:
            met = player.shop_level >= int(params[0])
        elif utype == "band_skill_load_by_coin_cost" and params:
            total_spent = int(player.band_state.get("total_gold_spent", 0))
            met = total_spent >= int(params[0])
        elif utype == "band_skill_load_by_bond_act_count" and len(params) >= 2:
            bid = params[0]
            req = int(params[1])
            bstate = player.bonds.get(bid)
            met = bool(bstate is not None and bstate.active and bstate.count >= req)

        if not met:
            break

        next_eid = sk.unlock_effect_id
        prev_used_round = sk.used_this_round
        prev_total_used = sk.total_used
        new_sk = _build_skill_state(match, sk.band_id, next_eid)
        new_sk.used_this_round = prev_used_round
        new_sk.total_used = prev_total_used
        player.player_skill = new_sk
        _register_client_band_effects(match, player, next_eid)
        upgraded = True

    return upgraded


# ---------------------------------------------------------------------------
# Passive Band Event Dispatcher (15 gameplay lifecycle events)
# ---------------------------------------------------------------------------


def on_band_event(
    match: AutoChessMatch,
    player: PlayerState,
    event_name: str,
    context: dict[str, Any] | None = None,
) -> BandSkillResult:
    """Dispatch passive band effects & lifecycle triggers for ``event_name``.

    Supported events:
      ``MATCH_START``, ``ROUND_START``, ``PREP_START``, ``PREP_FIN``,
      ``BUY_CHESS``, ``SELL_CHESS``, ``REFRESH_SHOP``, ``UPGRADE_SHOP``,
      ``EQUIP_USED``, ``CHESS_MERGED``, ``EQUIP_MERGED``, ``BATTLE_FIN``,
      ``ENEMY_KILLED``, ``BOND_LAYER_ADDED``, ``PLAYER_HP_LOST``.
    """
    ctx = dict(context or {})
    sk = player.player_skill
    effect_id = sk.effect_id if sk is not None else ""
    res = BandSkillResult(ok=True, effect_id=effect_id)

    # Track cumulative gold spent for coin-cost unlocks (band_rich: 60 / 120)
    if "gold_spent" in ctx:
        player.band_state["total_gold_spent"] = int(player.band_state.get("total_gold_spent", 0)) + int(ctx["gold_spent"])

    # Round-boundary bookkeeping (cooldown tick, round-reset skill uses, equip timers)
    if event_name == "ROUND_START":
        if sk is not None:
            sk.used_this_round = 0
            if sk.cooldown > 0:
                sk.cooldown = max(0, sk.cooldown - 1)
        player.band_state["round_kjerag_discount_used"] = False
        player.band_state["round_promote_char_award_used"] = False
        player.band_state["round_promote_equip_award_used"] = False
        player.band_state["round_sell_swap_used"] = False
        player.band_state["round_kazimierz_coin_gained"] = 0
        player.band_state["round_siracusa_refresh_triggered"] = False
        player.band_state["round_refresh_coin_triggered"] = False
        player.battle_special_effects.clear()
        transient_tags = set(_BAND_TAG_MAP.values())
        player.active_effects = [eid for eid in player.active_effects if eid not in transient_tags]
        for ch in player.chesses.values():
            ch.tags = [t for t in ch.tags if t not in transient_tags]
            ch.bond_max_add = 0
        eq_res = on_round_start_equip_effects(match, player)
        res.gold_delta += eq_res.gold_delta

    # Always check dynamic unlock transitions
    check_skill_unlock(match, player)
    sk = player.player_skill

    # Persistent band_random (aceffect_band_72 "好多委托！") triggers EVERY prep round
    # even after player.player_skill has been replaced by a picked skill.
    random_offer_generated = False
    if event_name == "PREP_START" and player.band_state.get("band_random_active"):
        res.choice_offer = generate_self_choice(match, player, "skill_change_2", option_count=2)
        res.executed_ops.append("gain_band_skill_from_pool_in_prep")
        random_offer_generated = True

    # Apply PREP_FIN queued effects (band_protect teammate heal, equip prep-fin, conditional choices)
    # unconditionally even if player_skill was replaced or absent.
    if event_name == "PREP_FIN":
        pending_heals = list(player.band_state.pop("pending_protect_heals", []))
        for target_idx, heal_amt in pending_heals:
            teammate = match.players.get(target_idx)
            if teammate is not None and teammate.alive and heal_amt > 0:
                teammate.hp = min(teammate.max_hp, teammate.hp + heal_amt)
        on_prep_fin_equip_effects(match, player)
        evaluate_conditional_choice_effects(match, player)
        extra_ids: list[int] = list(player.band_state.pop("extra_prep_fin_inst_ids", []))
        for inst_id in extra_ids:
            unit = player.chesses.get(inst_id)
            if unit is not None:
                sub = dispatch_garrisons(match, player, GarrisonEvent.PREP_FIN, source_chess=unit)
                for bid, d in sub.bond_deltas.items():
                    res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + d

    if sk is None:
        apply_rule_overrides(match, player, event_name, ctx)
        return res

    effect_id = sk.effect_id
    res.effect_id = effect_id
    eff = match.catalog.effects.get(effect_id)

    # Also apply rule overrides
    apply_rule_overrides(match, player, event_name, ctx)

    if eff is None:
        return res

    # Iterate passive opcodes on the player's band effect
    for buff_idx, buff in enumerate(eff.buffs):
        op = buff.key

        if op in CLIENT_BAND_OPCODES:
            # Executed directly by Unity _GatherSkillRunes via player_skill_status.skill_id
            continue

        # --- ROUND_START / PREP_START opcodes ---
        if event_name in ("ROUND_START", "PREP_START"):
            if op == "give_coin_in_round" and event_name == "PREP_START":
                target_r = int(get_band_param(match, effect_id, "round", buff.bb_float("round", 0)))
                if match.round_num == target_r:
                    coin_val = int(get_band_param(match, effect_id, "coin", buff.bb_float("coin", 0)))
                    diff = coin_val - player.gold
                    player.gold = coin_val
                    res.gold_delta += diff
                    res.executed_ops.append(op)

            elif op == "coin_carry_over" and event_name == "PREP_START":
                player.band_coin_carry_over = True
                capital = int(get_band_param(match, effect_id, "capital", buff.bb_float("capital", 5)))
                interest = int(get_band_param(match, effect_id, "interest", buff.bb_float("interest", 1)))
                max_int = int(get_band_param(match, effect_id, "max", buff.bb_float("max", 1)))
                carried = int(ctx.get("carried_gold", player.band_state.get("last_carried_gold", 0)))
                if carried >= capital and capital > 0:
                    bonus = min(max_int, (carried // capital) * interest)
                    if bonus > 0:
                        player.gold += bonus
                        res.gold_delta += bonus
                res.executed_ops.append(op)

            elif op == "preparation_start_gain_chess_from_round" and event_name == "PREP_START":
                target_r = buff.bb_int("round", 0)
                if match.round_num == target_r:
                    count = max(1, buff.bb_int("count", 1))
                    bb_chess = buff.bb_str("chess")
                    grant_kind, grant_id = _BAND_GRANT_CHESS_MAP.get(effect_id, ("char", bb_chess))
                    # V3_1 vs V3_1_1: band_kjerag2 (aceffect_band_104) grants 谢拉格不融冰 in V3_1,
                    # and 耶拉 (chess_char_3_08_a) in V3_1_1.
                    if effect_id == "aceffect_band_104" and not bb_chess:
                        if "耶拉" in (eff.effect_desc or ""):
                            grant_kind, grant_id = ("char", "chess_char_3_08_a")
                        else:
                            grant_kind, grant_id = ("equip", "chess_item_4_10_e_a")
                    if bb_chess:
                        grant_kind = "equip" if bb_chess in match.catalog.trap_chesses else "char"
                        grant_id = bb_chess
                    if grant_id:
                        for _ in range(count):
                            if grant_kind == "equip" and grant_id in match.catalog.trap_chesses:
                                grant_equip_chess(match, player, grant_id, from_pool=False)
                                res.equips_gained.append(grant_id)
                            elif grant_id in match.catalog.char_chesses:
                                grant_char_chess(match, player, grant_id, from_pool=False, trigger_gain=True)
                                res.chars_gained.append(grant_id)
                    res.executed_ops.append(op)

            elif op == "prep_start_gain_chess_from_pool_in_round" and event_name == "PREP_START":
                target_r = buff.bb_int("round", 3)
                if match.round_num == target_r:
                    count = max(1, buff.bb_int("count", 1))
                    # aceffect_band_8: two entries at round 3 -> T2 and T4 random chars
                    pool_str = buff.bb_str("pool")
                    if "2" in pool_str:
                        tier = 2
                    elif "4" in pool_str:
                        tier = 4
                    else:
                        # Infer tier from occurrence index among pool buffs (0 -> T2, 1 -> T4)
                        pool_idx = sum(
                            1 for b in eff.buffs[:buff_idx] if b.key == "prep_start_gain_chess_from_pool_in_round"
                        )
                        tier = 2 if pool_idx == 0 else 4
                    for _ in range(count):
                        cid = _pick_random_char(match, exact_tier=tier)
                        if cid:
                            grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                            res.chars_gained.append(cid)
                    res.executed_ops.append(op)

            elif op == "prep_start_random_equip_in_round" and event_name == "PREP_START":
                target_r = buff.bb_int("round", 0)
                if match.round_num == target_r:
                    tid = _pick_random_equip(match, exact_tier=player.shop_level) or _pick_random_equip(
                        match, max_tier=player.shop_level
                    )
                    if tid:
                        grant_equip_chess(match, player, tid, from_pool=False)
                        res.equips_gained.append(tid)
                    res.executed_ops.append(op)

            elif op == "gain_bond_char_per_round" and event_name == "PREP_START":
                start_r = buff.bb_int("round", 4)
                step_r = max(1, buff.bb_int("preround", 2))
                if match.round_num >= start_r and (match.round_num - start_r) % step_r == 0:
                    count = max(1, buff.bb_int("count", 1))
                    bid = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                    for _ in range(count):
                        cid = _pick_random_char(match, bond_id=bid, max_tier=player.shop_level)
                        if cid:
                            grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                            res.chars_gained.append(cid)
                    res.executed_ops.append(op)

            elif op == "gain_band_skill_from_pool_in_prep" and event_name == "PREP_START":
                player.band_state["band_random_active"] = True
                if not random_offer_generated:
                    ceid = buff.bb_str("choice_event") or "skill_change_2"
                    res.choice_offer = generate_self_choice(match, player, ceid, option_count=2)
                    res.executed_ops.append(op)
                    random_offer_generated = True

            elif op == "round_start_all_player_change_enemy_2" and event_name == "ROUND_START":
                start_r = buff.bb_int("round", 5)
                min_c = max(0, buff.bb_int("min", 0))
                max_c = max(min_c, buff.bb_int("max", 2))
                coin_val = max(1, buff.bb_int("count", 1))
                active_now = match.round_num >= start_r
                player.band_state["ducklord_config"] = {
                    "active": active_now,
                    "min_round": start_r,
                    "min": min_c,
                    "max": max_c,
                    "coin": coin_val,
                }
                if active_now:
                    player.band_state["special_enemy_substitution_active"] = True
                res.executed_ops.append(op)

        # --- PREP_FIN opcodes ---
        elif event_name == "PREP_FIN":
            if op == "coin_carry_over":
                player.band_coin_carry_over = True
                player.band_state["last_carried_gold"] = player.gold
                res.executed_ops.append(op)

            elif op == "prep_finish_char_bond_add_layer":
                layer_add = max(1, int(get_band_param(match, effect_id, "layer", buff.bb_float("layer", 1))))
                by_tier: dict[int, list[ChessInst]] = {}
                for c in player.board_chesses():
                    by_tier.setdefault(c.tier, []).append(c)
                for units in by_tier.values():
                    chosen = match.rng.choice(units)
                    for bid in sorted(get_chess_effective_bonds(match, player, chosen)):
                        added = add_bond_layer(match, player, bid, layer_add, require_active=True)
                        if added.applied_delta > 0:
                            res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
                res.executed_ops.append(op)

            elif op == "skill_cost_round_grow_reset_on_use":
                delta = max(1, buff.bb_int("delta", 1))
                sk.cost = max(0, sk.cost - delta)
                res.executed_ops.append(op)

        # --- GAIN_CHESS opcodes (counts ALL char gains including non-buy gains) ---
        elif event_name == "GAIN_CHESS":
            gained_cid = ctx.get("chess_id")
            cspec = match.catalog.char_chesses.get(gained_cid) if gained_cid else None
            gained_bonds = set(cspec.bond_ids) if cspec else set()

            if op == "gain_bond_cnt_shop_up_discount" and gained_bonds:
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in gained_bonds:
                    need = max(1, buff.bb_int("count", 3))
                    disc = max(1, buff.bb_int("value", 3))
                    used_lvs: list[int] = player.band_state.setdefault("shop_up_discount_levels", [])
                    if player.shop_level not in used_lvs:
                        counts = player.band_state.setdefault("bond_buy_counts", {})
                        counts[target_b] = counts.get(target_b, 0) + 1
                        if counts[target_b] >= need:
                            counts[target_b] = 0
                            player.upgrade_price = max(0, player.upgrade_price - disc)
                            used_lvs.append(player.shop_level)
                    res.executed_ops.append(op)

        # --- BUY_CHESS opcodes ---
        elif event_name == "BUY_CHESS":
            bought_cid = ctx.get("chess_id")
            cspec = match.catalog.char_chesses.get(bought_cid) if bought_cid else None
            bought_bonds = set(cspec.bond_ids) if cspec else set()

            if op == "buy_bond_char_cnt_gain_equip" and bought_bonds:
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in bought_bonds:
                    need = max(1, buff.bb_int("count", 3))
                    grant_cnt = max(1, buff.bb_int("count2", 1))
                    counts: dict[str, int] = player.band_state.setdefault("bond_buy_counts", {})
                    counts[target_b] = counts.get(target_b, 0) + 1
                    if counts[target_b] >= need:
                        counts[target_b] -= need
                        for _ in range(grant_cnt):
                            tid = _pick_random_equip(match, max_tier=player.shop_level)
                            if tid:
                                grant_equip_chess(match, player, tid, from_pool=False)
                                res.equips_gained.append(tid)
                    res.executed_ops.append(op)

            elif op == "buy_bond_char_gain_coin" and bought_bonds:
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in bought_bonds:
                    per = max(1, buff.bb_int("count", 1))
                    cap = max(1, buff.bb_int("max_count", 3))
                    so_far = int(player.band_state.get("round_kazimierz_coin_gained", 0))
                    add = min(per, max(0, cap - so_far))
                    if add > 0:
                        player.next_round_bonus_gold += add
                        player.band_state["round_kazimierz_coin_gained"] = so_far + add
                        res.gold_delta += add
                    res.executed_ops.append(op)

            elif op == "gain_bond_cnt_shop_up_discount" and bought_bonds and not ctx.get("already_counted_gain"):
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in bought_bonds:
                    need = max(1, buff.bb_int("count", 3))
                    disc = max(1, buff.bb_int("value", 3))
                    used_lvs: list[int] = player.band_state.setdefault("shop_up_discount_levels", [])
                    if player.shop_level not in used_lvs:
                        counts = player.band_state.setdefault("bond_buy_counts", {})
                        counts[target_b] = counts.get(target_b, 0) + 1
                        if counts[target_b] >= need:
                            counts[target_b] = 0
                            player.upgrade_price = max(0, player.upgrade_price - disc)
                            used_lvs.append(player.shop_level)
                    res.executed_ops.append(op)

            elif op == "skill_cost_reduce_on_buy_bond" and bought_bonds:
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in bought_bonds:
                    dec = max(1, buff.bb_int("count", 1))
                    sk.cost = max(0, sk.cost - dec)
                    res.executed_ops.append(op)

            elif op == "round_buy_bond_char_price" and bought_bonds:
                target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                if target_b and target_b in bought_bonds and not player.band_state.get("round_kjerag_discount_used"):
                    player.band_state["round_kjerag_discount_used"] = True
                    res.executed_ops.append(op)

        # --- SELL_CHESS opcodes ---
        elif event_name == "SELL_CHESS":
            if op == "sell_char_swap_shop_char":
                is_golden = bool(ctx.get("is_golden", False))
                in_special_recruit = bool(
                    player.pending_choices
                    and player.pending_choices[0].offer_kind in ("comb", "buff")
                )
                if not is_golden and not in_special_recruit and not player.band_state.get("round_sell_swap_used"):
                    unsold = [s for s in player.shop_slots if s.item_type == ItemType.CHAR and not s.sold]
                    if unsold:
                        slot = match.rng.choice(unsold)
                        shop_old_cid = slot.chess_id
                        sold_base_cid = str(ctx.get("base_chess_id") or "")
                        if sold_base_cid and sold_base_cid in match.catalog.char_chesses:
                            slot.chess_id = sold_base_cid
                            slot.tier = match.catalog.get_char_tier(sold_base_cid)
                            slot.original_price = match.catalog.get_char_buy_price(sold_base_cid)
                            slot.price = compute_char_buy_price(match, player, sold_base_cid)
                            slot.sold = False
                        else:
                            slot.sold = True
                        grant_char_chess(match, player, shop_old_cid, from_pool=True, trigger_gain=True)
                        res.chars_gained.append(shop_old_cid)
                        player.band_state["round_sell_swap_used"] = True
                        hooks = ctx.get("hooks")
                        if isinstance(hooks, dict):
                            hooks["swapped"] = True
                        res.executed_ops.append(op)

        # --- REFRESH_SHOP opcodes ---
        elif event_name == "REFRESH_SHOP":
            if op == "n_round_refresh_cnt_gain_coin":
                req_cnt = max(1, buff.bb_int("refresh_count", 1))
                coin_val = max(1, buff.bb_int("coin", 1))
                if player.round_refreshes == req_cnt and not player.band_state.get("round_refresh_coin_triggered"):
                    player.gold += coin_val
                    res.gold_delta += coin_val
                    player.band_state["round_refresh_coin_triggered"] = True
                    res.executed_ops.append(op)

            elif op == "refresh_shop_count_gain_coin_bond_char_chess":
                req_cnt = max(1, buff.bb_int("refresh_count", 4))
                if player.round_refreshes >= req_cnt and not player.band_state.get("round_siracusa_refresh_triggered"):
                    target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
                    cid = _pick_random_char(match, bond_id=target_b, max_tier=player.shop_level)
                    if cid:
                        grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                        res.chars_gained.append(cid)
                    player.band_state["round_siracusa_refresh_triggered"] = True
                    res.executed_ops.append(op)

        # --- UPGRADE_SHOP opcodes ---
        elif event_name == "UPGRADE_SHOP":
            if op == "shop_up_bond_refresh_once":
                lv_str = buff.bb_str("lvlist")
                lv_targets: tuple[int, ...] = (2, 4, 6)
                if lv_str:
                    parsed = [int(x.strip()) for x in re.split(r"[,;|/]+", lv_str) if x.strip().isdigit()]
                    if parsed:
                        lv_targets = tuple(parsed)
                if player.shop_level in lv_targets:
                    target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond")) or "sargonShip"
                    cnt = buff.bb_int("cnt", 0)
                    if cnt <= 0:
                        lv_spec = match.catalog.get_shop_level_spec(match.mode_id, player.shop_level)
                        cnt = max(3, lv_spec.char_chess_count)
                    player.special_refresh_bond_queue.append((target_b, cnt))
                    player.free_refresh_count += 1
                    res.executed_ops.append(op)

        # --- CHESS_MERGED / EQUIP_MERGED opcodes ---
        elif event_name == "CHESS_MERGED":
            if op == "promote_char_extra_award":
                if not player.band_state.get("round_promote_char_award_used"):
                    player.band_state["round_promote_char_award_used"] = True
                    tier = min(6, player.shop_level + 1)
                    res.choice_offer = create_special_recruit_offer(
                        match, player, tier=tier, count=3, choice_event_id=f"band_extra_promote_{effect_id}"
                    )
                    res.executed_ops.append(op)

        elif event_name == "EQUIP_MERGED":
            if op == "promote_equip_extra_award":
                if not player.band_state.get("round_promote_equip_award_used"):
                    player.band_state["round_promote_equip_award_used"] = True
                    opt_cnt = max(1, buff.bb_int("count", 3))
                    res.choice_offer = generate_self_choice(
                        match,
                        player,
                        "equip_free_1",
                        option_count=opt_cnt,
                        tier=min(6, player.shop_level + 1),
                    )
                    res.executed_ops.append(op)

    return res


def get_band_buy_price_override(
    match: AutoChessMatch,
    player: PlayerState,
    chess_id: str,
) -> int | None:
    """Return fixed buy-price override if ``round_buy_bond_char_price`` applies (e.g. Kjerag first buy = 1)."""
    sk = player.player_skill
    if sk is None or player.band_state.get("round_kjerag_discount_used"):
        return None
    eff = match.catalog.effects.get(sk.effect_id)
    if eff is None:
        return None
    cspec = match.catalog.char_chesses.get(chess_id)
    if cspec is None:
        return None
    for buff in eff.buffs:
        if buff.key == "round_buy_bond_char_price":
            target_b = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
            if target_b and target_b in cspec.bond_ids:
                return max(0, buff.bb_int("price", 1))
    return None


# ---------------------------------------------------------------------------
# Active Player Skill Execution ([376] UsePlayerSkillUp)
# ---------------------------------------------------------------------------


def _decode_map_tile_params(params: Sequence[int]) -> tuple[tuple[int, int], int]:
    """Decode MAP_TILE ``int_params`` from either Unity `[posCode]` or legacy `[row, col]`."""
    if len(params) >= 2:
        row, col = int(params[0]), int(params[1])
        pos_code = ((row & 0xFFFF) << 16) | (col & 0xFFFF)
        return (row, col), pos_code
    if len(params) == 1:
        pos_code = int(params[0])
        row = (pos_code >> 16) & 0xFFFF
        col = pos_code & 0xFFFF
        return (row, col), pos_code
    return (0, 0), 0


def _resolve_target_chess(
    player: PlayerState,
    target_type: int,
    params: Sequence[int],
) -> ChessInst | None:
    """Resolve target ``ChessInst`` from Unity client ``int_params`` or legacy `[inst_id]`.

    Disassembly-verified:
      - ``COMMON_CHESS`` (`0x1812DC450`): Unity sends ``[chessType, instId]`` (2 ints)
      - ``HAND_CHAR_CHESS`` (`0x1812DC840`): Unity sends ``[posCode]`` (``<= 0`` -> deck slot ``-posCode``)
    """
    if not params:
        return None
    if target_type == int(PlayerSkillTargetType.COMMON_CHESS):
        if len(params) >= 2 and params[1] in player.chesses:
            return player.chesses[params[1]]
        return player.chesses.get(params[0])
    if target_type == int(PlayerSkillTargetType.HAND_CHAR_CHESS):
        if params[0] in player.chesses:
            return player.chesses[params[0]]
        if params[0] <= 0:
            slot_idx = -int(params[0])
            return next(
                (c for c in player.deck_chesses() if c.slot_idx == slot_idx),
                None,
            )
    return None


def _resolve_target_equip(player: PlayerState, params: Sequence[int]) -> Any | None:
    """Resolve target ``EquipInst`` from Unity `[posCode <= 0]` (`0x1812DCC20`) or legacy `[inst_id]`."""
    if not params:
        return None
    if params[0] in player.equips:
        return player.equips[params[0]]
    if params[0] <= 0:
        slot_idx = -int(params[0])
        return next((e for e in player.unequipped_equips() if e.slot_idx == slot_idx), None)
    return None


def _validate_skill_target(
    player: PlayerState,
    sk: PlayerSkillState,
    target_type: int,
    int_params: Sequence[int],
) -> tuple[bool, str]:
    expected_str = sk.target_type
    if expected_str and expected_str in _TARGET_TYPE_STR_TO_INT:
        expected_int = _TARGET_TYPE_STR_TO_INT[expected_str]
        if target_type != expected_int:
            return False, f"target_type_mismatch:expected={expected_str},got={target_type}"

    if target_type == int(PlayerSkillTargetType.NO_TARGET):
        return True, ""

    if target_type in (int(PlayerSkillTargetType.COMMON_CHESS), int(PlayerSkillTargetType.HAND_CHAR_CHESS)):
        if not int_params:
            return False, "missing_target_chess_inst_id"
        inst = _resolve_target_chess(player, target_type, int_params)
        if inst is None:
            return False, f"unknown_target_chess:{int_params}"
        if target_type == int(PlayerSkillTargetType.HAND_CHAR_CHESS) and inst.position_type != PositionType.DECK:
            return False, "target_must_be_in_deck"
        return True, ""

    if target_type == int(PlayerSkillTargetType.HAND_EQUIP_CHESS):
        if _resolve_target_equip(player, int_params) is None:
            return False, "unknown_target_equip"
        return True, ""

    if target_type == int(PlayerSkillTargetType.SHOP_SLOT):
        if not int_params:
            return False, "missing_shop_slot_id"
        slot = next((s for s in player.shop_slots if s.slot_id == int_params[0] and not s.sold), None)
        if slot is None:
            return False, f"invalid_or_sold_shop_slot:{int_params[0]}"
        if sk.target_filter_type == "CHAR" and slot.item_type != ItemType.CHAR:
            return False, "shop_slot_must_be_char"
        if sk.target_filter_type == "EQUIP" and slot.item_type != ItemType.EQUIP:
            return False, "shop_slot_must_be_equip"
        return True, ""

    if target_type == int(PlayerSkillTargetType.MAP_TILE):
        if len(int_params) < 1:
            return False, "missing_map_tile_xy"
        return True, ""

    return True, ""


def use_player_skill(
    match: AutoChessMatch,
    player: PlayerState,
    target_type: int | PlayerSkillTargetType,
    int_params: Sequence[int] = (),
) -> BandSkillResult:
    """Validate & execute ``[376] UsePlayerSkillUp`` for ``player``."""
    check_skill_unlock(match, player)
    sk = player.player_skill
    if sk is None:
        return BandSkillResult(ok=False, error="no_player_skill")
    if sk.skill_type != int(SkillType.ACTIVE):
        return BandSkillResult(ok=False, error="skill_not_active", effect_id=sk.effect_id)
    if not sk.unlocked:
        return BandSkillResult(ok=False, error="skill_locked", effect_id=sk.effect_id)
    if sk.cooldown > 0:
        return BandSkillResult(ok=False, error=f"skill_on_cooldown:{sk.cooldown}", effect_id=sk.effect_id)

    # Guard against skills marked unusable while a special-recruit offer is open
    if player.pending_choices and player.pending_choices[0].offer_kind in ("comb", "buff"):
        sk_spec = match.catalog.skills.get(sk.effect_id)
        if sk_spec is not None and getattr(sk_spec, "is_unusable_at_special_recruit", False):
            return BandSkillResult(
                ok=False, error="unusable_at_special_recruit", effect_id=sk.effect_id
            )

    # Check availability limits
    if sk.avail_type == int(SkillAvailType.ROUND_RESET) and sk.max_avail_count > 0:
        if sk.used_this_round >= sk.max_avail_count:
            return BandSkillResult(ok=False, error="skill_round_limit_reached", effect_id=sk.effect_id)
    elif sk.avail_type == int(SkillAvailType.ALL_LIMIT) and sk.max_avail_count > 0:
        if sk.total_used >= sk.max_avail_count:
            return BandSkillResult(ok=False, error="skill_match_limit_reached", effect_id=sk.effect_id)

    # Validate target
    tt_int = int(target_type)
    params = [int(x) for x in int_params]
    ok_target, target_err = _validate_skill_target(player, sk, tt_int, params)
    if not ok_target:
        return BandSkillResult(ok=False, error=target_err, effect_id=sk.effect_id)

    eff = match.catalog.effects.get(sk.effect_id)
    target_chess = (
        _resolve_target_chess(player, tt_int, params)
        if tt_int in (int(PlayerSkillTargetType.COMMON_CHESS), int(PlayerSkillTargetType.HAND_CHAR_CHESS)) and params
        else None
    )
    target_slot = (
        next((s for s in player.shop_slots if s.slot_id == params[0]), None)
        if tt_int == int(PlayerSkillTargetType.SHOP_SLOT) and params
        else None
    )

    # Reject skill_upgrade_char (至纯凝结) on already-golden targets BEFORE charging cost or avail_count
    if eff is not None and target_chess is not None:
        if any(b.key == "skill_upgrade_char" for b in eff.buffs) and target_chess.is_golden:
            return BandSkillResult(ok=False, error="already_golden", effect_id=sk.effect_id)

    # Validate & deduct gold cost
    cost = max(0, sk.cost)
    if player.gold < cost:
        return BandSkillResult(ok=False, error="insufficient_gold", effect_id=sk.effect_id)

    player.gold -= cost
    player.round_gold_spent += cost
    player.band_state["total_gold_spent"] = int(player.band_state.get("total_gold_spent", 0)) + cost

    sk.used_this_round += 1
    sk.total_used += 1
    if sk.avail_type == int(SkillAvailType.COOLDOWN) and sk.max_avail_count > 0:
        sk.cooldown = sk.max_avail_count

    res = BandSkillResult(ok=True, effect_id=sk.effect_id, gold_delta=-cost)
    if eff is None:
        return res

    for buff in eff.buffs:
        op = buff.key
        if op in CLIENT_BAND_OPCODES:
            # Executed directly by Unity _GatherSkillRunes via player_skill_status.skill_id
            continue

        if op == "skill_gain_bond_char":
            count = max(1, buff.bb_int("count", 1))
            bid = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
            for _ in range(count):
                cid = _pick_random_char(match, bond_id=bid, max_tier=player.shop_level)
                if cid:
                    grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            res.executed_ops.append(op)

        elif op == "skill_remove_gain_bond_char":
            bid = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond"))
            if buff.bb_int("in_shop", 0) >= 1 and target_slot is not None and target_slot.item_type == ItemType.CHAR:
                cid = _pick_random_char(
                    match,
                    bond_id=bid,
                    max_tier=target_slot.tier,
                    exclude_chess_id=target_slot.chess_id,
                ) or _pick_random_char(match, bond_id=bid, max_tier=target_slot.tier)
                if cid:
                    target_slot.chess_id = cid
                    target_slot.tier = match.catalog.get_char_tier(cid)
                    target_slot.price = match.catalog.get_char_buy_price(cid)
                    target_slot.original_price = target_slot.price
            elif target_chess is not None:
                max_t = target_chess.tier
                _remove_char_and_recycle(match, player, target_chess)
                cid = _pick_random_char(match, bond_id=bid, max_tier=max_t)
                if cid:
                    grant_char_chess(match, player, cid, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(cid)
            res.executed_ops.append(op)

        elif op == "skill_take_shop_char":
            count = max(1, buff.bb_int("count", 1))
            unsold = [s for s in player.shop_slots if s.item_type == ItemType.CHAR and not s.sold]
            match.rng.shuffle(unsold)
            for slot in unsold[:count]:
                slot.sold = True
                grant_char_chess(match, player, slot.chess_id, from_pool=True, trigger_gain=True)
                res.chars_gained.append(slot.chess_id)
            res.executed_ops.append(op)

        elif op == "skill_gain_all_shop_char":
            for slot in player.shop_slots:
                if slot.item_type == ItemType.CHAR and not slot.sold:
                    slot.sold = True
                    grant_char_chess(match, player, slot.chess_id, from_pool=True, trigger_gain=True)
                    res.chars_gained.append(slot.chess_id)
            res.executed_ops.append(op)

        elif op == "skill_copy_char_with_equip":
            if target_chess is not None:
                clone, _ = grant_char_chess(match, player, target_chess.chess_id, from_pool=False, trigger_gain=False)
                for eq_id in list(target_chess.attached_equip_ids):
                    orig_eq = player.equips.get(eq_id)
                    if orig_eq is not None:
                        eq_clone, _, _ = grant_equip_chess(match, player, orig_eq.chess_id, from_pool=False)
                        equip_item(match, player, eq_clone.inst_id, clone.inst_id)
                res.chars_gained.append(clone.chess_id)
            res.executed_ops.append(op)

        elif op == "skill_upgrade_char":
            if target_chess is not None and not target_chess.is_golden:
                spec = match.catalog.char_chesses.get(target_chess.chess_id)
                if spec and spec.upgrade_chess_id and spec.upgrade_chess_id in match.catalog.char_chesses:
                    target_chess.chess_id = spec.upgrade_chess_id
                    target_chess.is_golden = True
            res.executed_ops.append(op)

        elif op == "skill_transform_char_same_tier":
            if target_slot is not None and target_slot.item_type == ItemType.CHAR:
                new_cid = _pick_random_char(
                    match, exact_tier=target_slot.tier, exclude_chess_id=target_slot.chess_id
                )
                if new_cid:
                    target_slot.chess_id = new_cid
                    target_slot.price = match.catalog.get_char_buy_price(new_cid)
                    target_slot.original_price = target_slot.price
            res.executed_ops.append(op)

        elif op == "skill_transform_char_up_tier":
            if target_chess is not None:
                base_id = match.catalog.resolve_normal_chess_id(target_chess.chess_id)
                was_golden = target_chess.is_golden
                if target_chess.tier >= 6:
                    new_cid = _pick_random_char(
                        match, exact_tier=6, exclude_chess_id=base_id
                    ) or _pick_random_char(match, exact_tier=6)
                else:
                    next_tier = min(6, target_chess.tier + 1)
                    new_cid = _pick_random_char(match, exact_tier=next_tier)
                if new_cid:
                    grant_cid = new_cid
                    if was_golden:
                        new_spec = match.catalog.char_chesses.get(new_cid)
                        if (
                            new_spec is not None
                            and new_spec.upgrade_chess_id
                            and new_spec.upgrade_chess_id in match.catalog.char_chesses
                        ):
                            grant_cid = new_spec.upgrade_chess_id
                    pos = target_chess.position_type
                    gpos = target_chess.grid_pos
                    sidx = target_chess.slot_idx
                    direction = target_chess.direction
                    _remove_char_and_recycle(match, player, target_chess)
                    new_inst, merges = grant_char_chess(
                        match, player, grant_cid, from_pool=True, trigger_gain=True
                    )
                    if merges:
                        survivor = player.chesses.get(merges[-1].result_inst_id)
                        if survivor is not None and pos == PositionType.BOARD and survivor.position_type != PositionType.BOARD:
                            survivor.position_type = pos
                            survivor.grid_pos = gpos
                            survivor.slot_idx = -1
                            survivor.direction = direction
                    elif new_inst.inst_id in player.chesses:
                        new_inst.position_type = pos
                        if pos == PositionType.BOARD:
                            new_inst.grid_pos = gpos
                            new_inst.slot_idx = -1
                            new_inst.direction = direction
                        else:
                            new_inst.grid_pos = None
                            occupied_slots = {
                                c.slot_idx
                                for c in player.deck_chesses()
                                if c.inst_id != new_inst.inst_id and c.slot_idx >= 0
                            }
                            if sidx >= 0 and sidx not in occupied_slots:
                                new_inst.slot_idx = sidx
                    res.chars_gained.append(grant_cid)
            res.executed_ops.append(op)

        elif op == "skill_sell_char_bond_layer":
            if target_chess is not None:
                delta = target_chess.tier
                sell_res = sell_chess(match, player, target_chess.inst_id)
                res.gold_delta += sell_res.gold_delta
                for bid, bstate in list(player.bonds.items()):
                    if bstate.active and not match.catalog.bonds[bid].no_stack:
                        added = add_bond_layer(match, player, bid, delta, require_active=True)
                        if added.applied_delta > 0:
                            res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
            res.executed_ops.append(op)

        elif op == "skill_act_bond_grow_garr_cnt":
            if target_chess is not None:
                init_cnt = buff.bb_int("initial_count", 9)
                delta_c = buff.bb_int("delta_count", 0)
                max_c = buff.bb_int("max_count", init_cnt)
                amount = min(max_c, init_cnt + (sk.total_used - 1) * delta_c)
                for bid in sorted(get_chess_effective_bonds(match, player, target_chess)):
                    added = add_bond_layer(match, player, bid, amount, require_active=True)
                    if added.applied_delta > 0:
                        res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + added.applied_delta
            res.executed_ops.append(op)

        elif op == "skill_trigger_garr_event":
            if target_chess is not None:
                count = max(1, buff.bb_int("count", 1))
                for _ in range(count):
                    g_res = dispatch_garrisons(match, player, GarrisonEvent.GAIN, source_chess=target_chess)
                    for bid, d in g_res.bond_deltas.items():
                        res.bond_deltas[bid] = res.bond_deltas.get(bid, 0) + d
                    res.equips_gained.extend(g_res.equips_gained)
                    res.chars_gained.extend(g_res.chars_gained)
            res.executed_ops.append(op)

        elif op == "skill_garr_event_extra_exec":
            if target_chess is not None:
                extras: list[int] = player.band_state.setdefault("extra_prep_fin_inst_ids", [])
                extras.append(target_chess.inst_id)
                entry = {
                    "kind": "char_extra_prep_fin",
                    "inst_id": target_chess.inst_id,
                    "effect_id": sk.effect_id,
                    "effect_param": target_chess.inst_id,
                }
                player.battle_special_effects.append(entry)
                res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_layer_limit_grow_round":
            if target_chess is not None:
                bonus = max(1, match.round_num)
                target_chess.bond_max_add += bonus
                entry = {
                    "kind": "char_layer_limit_grow",
                    "inst_id": target_chess.inst_id,
                    "effect_id": sk.effect_id,
                    "effect_param": target_chess.inst_id,
                    "bonus": bonus,
                }
                player.battle_special_effects.append(entry)
                res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_mark_char_inst_tag":
            tag = buff.bb_str("tag") or _BAND_TAG_MAP.get(sk.effect_id, sk.effect_id)
            if target_chess is not None:
                if tag not in target_chess.tags:
                    target_chess.tags.append(tag)
                entry = {
                    "kind": "char_tag",
                    "inst_id": target_chess.inst_id,
                    "effect_id": tag,
                    "effect_param": target_chess.inst_id,
                    "tag": tag,
                }
                player.battle_special_effects.append(entry)
                res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_mark_pos_grow_use_cnt":
            tag = buff.bb_str("tag") or _BAND_TAG_MAP.get(sk.effect_id, "eff_band19")
            tile, pos_code = _decode_map_tile_params(params)
            entry = {
                "kind": "map_tile_tag",
                "grid_pos": tile,
                "pos_code": pos_code,
                "effect_id": tag,
                "effect_param": pos_code,
                "tag": tag,
            }
            player.battle_special_effects.append(entry)
            res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_mark_shop_equip_tag":
            tag = buff.bb_str("tag") or _BAND_TAG_MAP.get(sk.effect_id, "eff_band24")
            if target_slot is not None and target_slot.item_type == ItemType.EQUIP:
                target_slot.sold = True
                tspec = match.catalog.trap_chesses.get(target_slot.chess_id)
                equip_ident = tspec.identifier if tspec is not None else 0
                entry = {
                    "kind": "shop_equip_tag",
                    "chess_id": target_slot.chess_id,
                    "effect_id": tag,
                    "effect_param": equip_ident,
                    "tag": tag,
                }
                player.battle_special_effects.append(entry)
                res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_add_pos_effect_enemy":
            tile, pos_code = _decode_map_tile_params(params)
            coin_reward = max(1, buff.bb_int("coin", 1))
            eff_inst_id = match.next_inst_id()
            entry = {
                "kind": "pos_effect_enemy",
                "effect_inst_id": eff_inst_id,
                "grid_pos": tile,
                "pos_code": pos_code,
                "enemy_id": buff.bb_str("enemy_id") or "enemy_9038_achest",
                "coin": coin_reward,
            }
            player.battle_special_effects.append(entry)
            res.special_effects_added.append(entry)
            res.executed_ops.append(op)

        elif op == "skill_change_shop_equip":
            for slot in player.shop_slots:
                if slot.item_type == ItemType.EQUIP and not slot.sold:
                    new_tid = _pick_random_equip(match, max_tier=player.shop_level)
                    if new_tid:
                        slot.chess_id = new_tid
                        slot.tier = match.catalog.get_trap_tier(new_tid)
                        slot.price = match.catalog.get_trap_buy_price(new_tid)
                        slot.original_price = slot.price
            res.executed_ops.append(op)

        elif op == "skill_next_equip_buy_discount":
            times = max(1, buff.bb_int("times", 1))
            disc = max(1, buff.bb_int("count", 1))
            player.next_equip_discount_queue.extend([disc] * times)
            res.executed_ops.append(op)

        elif op == "skill_refresh_shop_board_char":
            refresh_shop(match, player, free=True, is_round_auto=True)
            board_base_ids = [match.catalog.resolve_normal_chess_id(c.chess_id) for c in player.board_chesses()]
            if board_base_ids:
                char_slots = [s for s in player.shop_slots if s.item_type == ItemType.CHAR]
                for slot in char_slots[: len(board_base_ids)]:
                    picked = match.rng.choice(board_base_ids)
                    slot.chess_id = picked
                    slot.tier = match.catalog.get_char_tier(picked)
                    slot.price = match.catalog.get_char_buy_price(picked)
                    slot.original_price = slot.price
            res.executed_ops.append(op)

        elif op == "skill_refresh_shop_bond_char":
            count = max(1, buff.bb_int("count", 1))
            bid = _infer_band_bond(match, eff.effect_desc, buff.bb_str("bond")) or "yanShip"
            player.special_refresh_bond_queue.append((bid, count))
            refresh_shop(match, player, free=True, is_round_auto=True)
            res.executed_ops.append(op)

        elif op == "skill_refresh_shop_high_tier":
            count = max(1, buff.bb_int("count", 1))
            lv_up = max(1, buff.bb_int("lv_up", 1))
            high_tier = min(6, player.shop_level + lv_up)
            refresh_shop(match, player, free=True, is_round_auto=True)
            char_slots = [s for s in player.shop_slots if s.item_type == ItemType.CHAR]
            for slot in char_slots[:count]:
                cid = _pick_random_char(match, exact_tier=high_tier)
                if cid:
                    slot.chess_id = cid
                    slot.tier = high_tier
                    slot.price = match.catalog.get_char_buy_price(cid)
                    slot.original_price = slot.price
            res.executed_ops.append(op)

        elif op == "skill_gain_gold_cd_by_gold":
            lo = max(1, buff.bb_int("mingold", 1))
            hi = max(lo, buff.bb_int("maxgold", 6))
            gained = match.rng.randint(lo, hi)
            player.gold += gained
            res.gold_delta += gained
            sk.cooldown = gained
            res.executed_ops.append(op)

        elif op == "skill_drop_hp_to_low_gain_coin":
            max_c = max(1, buff.bb_int("max_count", 10))
            other_alive = [p for p in match.players.values() if p.uid_index != player.uid_index and p.alive]
            if other_alive:
                lowest_teammate = min(other_alive, key=lambda p: (p.hp, p.uid_index))
                target_hp = min(player.hp, lowest_teammate.hp)
            else:
                lowest_teammate = None
                # Solo fallback: drop by up to min(max_c, hp - 1) if hp > 1
                target_hp = max(1, player.hp - min(max_c, max(0, player.hp - 1)))
            hp_lost = max(0, player.hp - target_hp)
            gained = min(max_c, hp_lost)
            player.hp -= hp_lost
            player.gold += gained
            res.hp_delta -= hp_lost
            res.gold_delta += gained
            # Desc: "在<休整期结束时>为该玩家回复等额目标生命值"
            if lowest_teammate is not None and hp_lost > 0:
                player.band_state.setdefault("pending_protect_heals", []).append(
                    (lowest_teammate.uid_index, hp_lost)
                )
            res.executed_ops.append(op)

        elif op == "skill_cost_grow_per_use":
            inc = max(1, buff.bb_int("count", 1))
            sk.cost += inc
            res.executed_ops.append(op)

        elif op in ("skill_cost_round_grow_reset_on_use", "skill_cost_reduce_on_buy_bond"):
            # Reset cost back to base_cost after use
            sk.cost = sk.base_cost
            res.executed_ops.append(op)

        else:
            logger.info("Unhandled BAND_SKILL active opcode=%s (effect=%s)", op, sk.effect_id)
            res.unhandled_ops.append(op)

    recalculate_bonds(match, player)
    check_skill_unlock(match, player)
    return res
