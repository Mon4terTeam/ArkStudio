"""Authoritative 15-round AutoChess wave planner, bounty engine, HP leak rules, and 20Hz Boss lockstep.

Covers:
  - Client ``roundEnemies`` ingestion (from ``LoadingReadyUp`` ID 303) with deterministic
    ``inst_id`` assignment per round/enemy
  - Round stage ID resolution (``01..07``, ``h01..h06``, ``h07_*``, ``h08_*``,
    ``escaped_single`` / ``escaped_multi``)
  - Round prep start / finish economy & garrison lifecycle transitions
  - Bounty rewards (``enemyRewardTypeDict`` + ``ENEMY_GAIN``:
    ``add_enemy_kill_gain_coin`` & ``add_enemy_selfbattle_win_gain_coin``)
  - Enemy leak HP damage clamped at ``ConstData.CostPlayerHpLimit`` (10)
  - 20Hz Boss Lockstep State tracker (``BossLockstepState``): queues client
    ``ActionUp (ID 341)`` actions, processes ``COST_BOSS_HP (3)`` immediately into
    the next ``StepDn (ID 348)`` ``BOSS_STATE_CHANGED (8)`` confirmation (latency = 1
    frame << 90-frame client rollback window), maintains replayable ring-buffer
    ``step_history`` for reconnect/resync (``HistoryUp/Dn 343/344``), and detects
    Boss death / timeout finish (``BATTLE_STATE_CHANGED (9)``).
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from arkbattle.autochess.bonds import (
    add_bond_layer,
    apply_prep_end_bond_effects,
    clear_temp_bond_layers,
    recalculate_bonds,
)
from arkbattle.autochess.catalog import get_ci
from arkbattle.autochess.garrisons import GarrisonEvent, dispatch_garrisons
from arkbattle.autochess.shop import (
    cleanup_round_start_overflow,
    decay_upgrade_price,
    refresh_shop,
)
from arkbattle.autochess.state import (
    AutoChessMatch,
    BossLockstepState,
    BossStepAction,
    BossStepFrame,
    EffectRuntimeState,
    GameState,
    PlayerState,
    RoundEnemySpec,
    RoundWavePlan,
    StepActionOp,
)


# ---------------------------------------------------------------------------
# Duck Lord (aceffect_band_16 "神秘顾客") exact replacement helpers
# ---------------------------------------------------------------------------

# Forensic verification from enemy_database.json + EnemyRewardTypeDict:
#   - *_2 variants (6000/11000/4500/13000 HP, 1 level, HideInHandbook=True) are
#     AutoChess-exclusive tuned replacements appended at the tail of EnemyRewardTypeDict
#     paired with round_start_all_player_change_enemy_2.
#   - Base variants (18000/30000/8000/50000 HP) serve as fallback if *_2 absent.
DUCKLORD_ENEMY_KEYS_V3: tuple[str, ...] = (
    "enemy_2001_duckmi_2",
    "enemy_2002_bearmi_2",
    "enemy_2034_sythef_2",
    "enemy_2085_skzjxd_2",
)
DUCKLORD_ENEMY_KEYS_BASE: tuple[str, ...] = (
    "enemy_2001_duckmi",
    "enemy_2002_bearmi",
    "enemy_2034_sythef",
    "enemy_2085_skzjxd",
)
DUCKLORD_COUNT_WEIGHTS: tuple[float, float, float] = (0.334, 0.333, 0.333)


def get_ducklord_enemy_pool(match: AutoChessMatch) -> tuple[str, ...]:
    """Return the 4 Duck Lord species IDs (25% uniform each) for ``aceffect_band_16``."""
    v3 = tuple(k for k in DUCKLORD_ENEMY_KEYS_V3 if k in match.catalog.enemy_rewards)
    if len(v3) == 4:
        return v3
    base = tuple(k for k in DUCKLORD_ENEMY_KEYS_BASE if k in match.catalog.enemy_rewards)
    return base if base else DUCKLORD_ENEMY_KEYS_BASE


def roll_ducklord_replace_count(
    rng: Any,
    *,
    min_count: int = 0,
    max_count: int = 2,
) -> int:
    """Roll match-wide Duck Lord slot replacement count ``K``.

    Standard ``[0, 2]`` uses exact weights ``[0.334, 0.333, 0.333]`` (0 gets 33.4%,
    1 and 2 each get 33.3%). Respects overridden ``[min_count, max_count]`` bounds.
    """
    lo = max(0, int(min_count))
    hi = max(lo, int(max_count))
    if lo == hi:
        return lo
    if lo == 0 and hi == 2:
        r = rng.random()
        if r < DUCKLORD_COUNT_WEIGHTS[0]:
            return 0
        if r < DUCKLORD_COUNT_WEIGHTS[0] + DUCKLORD_COUNT_WEIGHTS[1]:
            return 1
        return 2
    return int(rng.randint(lo, hi))


# ---------------------------------------------------------------------------
# Stage & Wave resolution + LoadingReadyUp ingestion
# ---------------------------------------------------------------------------


def resolve_help_battle_level(match: AutoChessMatch, *, is_multi: bool = False) -> str:
    """Return ``escaped_single`` or ``escaped_multi`` level ID."""
    const = match.catalog.const_data
    return const.escaped_multi_level_id if is_multi else const.escaped_single_level_id


def resolve_round_stage(
    match: AutoChessMatch,
    round_num: int,
    *,
    boss_id: str | None = None,
) -> RoundWavePlan:
    """Resolve the authoritative level ID and boss metadata for ``round_num``."""
    entries = match.catalog.get_round_entries(match.mode_id, round_num)
    if not entries:
        raise ValueError(f"No battle entries for mode={match.mode_id} round={round_num}")

    has_boss = any(e.boss_id is not None for e in entries)
    if has_boss:
        target_boss = boss_id
        if target_boss is None:
            is_hidden_round = (round_num >= 15 and match.hidden_boss_id is not None)
            target_boss = match.hidden_boss_id if is_hidden_round else match.boss_id
        chosen = next((e for e in entries if e.boss_id == target_boss), entries[0])
        return RoundWavePlan(
            round_num=round_num,
            level_id=chosen.level_id,
            is_sp_prepare=chosen.is_sp_prepare,
            is_boss_round=True,
            boss_id=chosen.boss_id,
        )

    chosen = entries[0]
    return RoundWavePlan(
        round_num=round_num,
        level_id=chosen.level_id,
        is_sp_prepare=chosen.is_sp_prepare,
        is_boss_round=False,
        boss_id=None,
    )


def ingest_round_enemies(
    match: AutoChessMatch,
    round_enemies: Sequence[Mapping[str, Any] | RoundEnemySpec],
) -> dict[int, RoundWavePlan]:
    """Ingest client-reported ``roundEnemies`` (from ``LoadingReadyUp``) and assign inst IDs.

    Ensures every round ``1..match.max_rounds`` has a resolved ``RoundWavePlan``
    stored in ``match.round_waves``.
    """
    # Ensure plans exist for all rounds in the mode
    for r in range(1, match.max_rounds + 1):
        if r not in match.round_waves:
            match.round_waves[r] = resolve_round_stage(match, r)

    # Sort deterministically by (round, action_index, enemy_key) before allocating inst_ids
    normalized: list[RoundEnemySpec] = []
    for item in round_enemies:
        if isinstance(item, RoundEnemySpec):
            normalized.append(
                RoundEnemySpec(
                    enemy_type=item.enemy_type,
                    enemy_key=item.enemy_key,
                    action_index=item.action_index,
                    count=item.count,
                    round_num=item.round_num,
                )
            )
        else:
            normalized.append(
                RoundEnemySpec(
                    enemy_type=int(get_ci(item, "enemyType", "enemy_type", default=0) or 0),
                    enemy_key=str(get_ci(item, "enemyKey", "enemy_key", default="") or ""),
                    action_index=int(get_ci(item, "actionIndex", "action_index", default=0) or 0),
                    count=int(get_ci(item, "count", default=1) or 1),
                    round_num=int(get_ci(item, "round", "round_num", default=1) or 1),
                )
            )

    normalized.sort(key=lambda e: (e.round_num, e.action_index, e.enemy_key))

    for spec in normalized:
        r = spec.round_num
        if r not in match.round_waves:
            match.round_waves[r] = resolve_round_stage(match, min(max(1, r), match.max_rounds))
        plan = match.round_waves[r]
        inst_ids: list[int] = []
        for _ in range(max(0, spec.count)):
            eid = match.next_inst_id()
            inst_ids.append(eid)
            plan.inst_id_to_enemy_key[eid] = spec.enemy_key
            plan.enemy_key_to_inst_ids.setdefault(spec.enemy_key, []).append(eid)
        spec.inst_ids = inst_ids
        plan.enemies.append(spec)

    return match.round_waves


# ---------------------------------------------------------------------------
# Round prep lifecycle & difficulty schedule
# ---------------------------------------------------------------------------


def get_round_difficulty_effects(match: AutoChessMatch, round_num: int) -> list[str]:
    """Return all ``aceffect_enemy_*`` buff IDs active at ``round_num`` for ``match.mode_id`` & catalog version."""
    sb = match.catalog.balance.sandbox
    if sb.enabled and sb.round_difficulty_curve:
        target_r: int | None = None
        if round_num in sb.round_difficulty_curve:
            target_r = round_num
        else:
            lower = [r for r in sb.round_difficulty_curve if r <= round_num]
            if lower:
                target_r = max(lower)
        if target_r is not None:
            return [f"aceffect_custom_diff_r{target_r}"]

    sched = match.catalog.balance.get_difficulty_schedule(
        match.mode_id,
        version_id=match.catalog.version_id,
    )
    if not sched:
        return []
    eff_map = sched.get("enemy_effects") or {}
    active: list[str] = []
    for r_str, eff_ids in sorted(eff_map.items(), key=lambda kv: int(kv[0])):
        if round_num >= int(r_str):
            for eid in eff_ids:
                # Guard: never emit an effect ID absent from the loaded version's EffectInfoDataDict
                if eid in match.catalog.effects:
                    active.append(eid)
    return active


def start_prep_round(match: AutoChessMatch, round_num: int) -> RoundWavePlan:
    """Advance ``match`` to ``round_num`` prep phase, grant income, refresh shop, and fire ``SERVER_PREP_START``."""
    if round_num not in match.round_waves:
        match.round_waves[round_num] = resolve_round_stage(match, round_num)
    plan = match.round_waves[round_num]

    match.round_num = round_num
    match.state = GameState.SP_PREPARE if plan.is_sp_prepare else GameState.PREPARE
    match.global_effects = get_round_difficulty_effects(match, round_num)
    if round_num <= 1:
        setattr(match, "last_boss_team_hp", None)

    balance = match.catalog.balance
    base_gold = balance.get_round_gold(match.mode_id, round_num)
    sandbox_bonus = balance.sandbox.bonus_gold if balance.sandbox.enabled else 0

    from arkbattle.autochess import effects as _effects_mod
    from arkbattle.autochess.bands import on_band_event

    _deliver_beacon = getattr(_effects_mod, "deliver_pending_beacon_gifts", None)

    for player in match.players.values():
        if not player.alive:
            continue

        carry_over = balance.effective_coin_carry_over() or player.band_coin_carry_over
        # Gold calculation: unspent prep gold resets to 0 unless coin_carry_over,
        # while combat-earned bounty gold & next_round_bonus_gold always carry into prep!
        preserved = player.gold if carry_over else player.combat_earned_gold
        streak_bonus = 0
        for th, bonus in sorted(balance.win_streak_bonus.items()):
            if player.win_streak >= th:
                streak_bonus = bonus

        player.gold = max(
            0,
            min(255, preserved + base_gold + player.next_round_bonus_gold + sandbox_bonus + streak_bonus),
        )
        player.combat_earned_gold = 0
        player.next_round_bonus_gold = 0

        # Reset round telemetry counters & transient per-round state
        player.round_refreshes = 0
        player.round_gold_spent = 0
        player.round_chars_gained = 0
        player.round_chess_gained_counts.clear()
        player.round_killed_enemies.clear()
        player.round_escaped_enemies.clear()
        player.ready = False

        # Clear temporary bond layers (e.g. ursusShip), reset per-unit bond_max_add,
        # expire unpicked comb/buff special offers, and trim overflow bench/equip slots.
        clear_temp_bond_layers(player)
        for ch in player.chesses.values():
            ch.bond_max_add = 0
        cleanup_round_start_overflow(match, player)
        player.band_state.pop("round_duck_inst_ids", None)
        player.band_state.pop("round_treasure_entries", None)

        # Decrement remaining rounds on time-limited bounties/effects and reset per-round counters
        active_b: list[EffectRuntimeState] = []
        for eff in player.active_bounties:
            if eff.remaining_rounds < 0:
                eff.extra["kills_remaining"] = max(1, eff.counter)
                eff.extra.pop("inst_ids", None)
                active_b.append(eff)
            elif eff.remaining_rounds > 1:
                eff.remaining_rounds -= 1
                eff.extra["kills_remaining"] = max(1, eff.counter)
                eff.extra.pop("inst_ids", None)
                active_b.append(eff)
        player.active_bounties = active_b

        if round_num > 1:
            decay_upgrade_price(player)

        on_band_event(match, player, "ROUND_START", {"round_num": round_num, "carried_gold": preserved})
        if callable(_deliver_beacon):
            _deliver_beacon(match, player)
        refresh_shop(match, player, free=True, is_round_auto=True)
        dispatch_garrisons(match, player, GarrisonEvent.PREP_START)
        on_band_event(match, player, "PREP_START", {"round_num": round_num, "carried_gold": preserved})
        recalculate_bonds(match, player)

    if plan.is_sp_prepare:
        from arkbattle.autochess.choices import generate_sp_prepare_choices

        generate_sp_prepare_choices(match, round_num)

    return plan


def finish_prep_round(match: AutoChessMatch) -> GameState:
    """Close prep phase: fire ``SERVER_PREP_FIN``, reset unspent gold, and enter combat / boss battle."""
    plan = match.round_waves.get(match.round_num) or resolve_round_stage(match, max(1, match.round_num))
    carry_over = match.catalog.balance.effective_coin_carry_over()

    from arkbattle.autochess.bands import on_band_event

    for player in match.players.values():
        if not player.alive:
            continue
        recalculate_bonds(match, player)
        dispatch_garrisons(match, player, GarrisonEvent.PREP_FIN)
        apply_prep_end_bond_effects(match, player)
        # on_band_event(PREP_FIN) unconditionally runs equip prep-fin and conditional choice effects
        on_band_event(match, player, "PREP_FIN")
        recalculate_bonds(match, player)
        if not (carry_over or player.band_coin_carry_over):
            player.gold = 0
        player.combat_earned_gold = 0

    if plan.is_boss_round and plan.boss_id:
        is_hidden = match.round_num >= 15
        match.boss_lockstep = init_boss_lockstep(
            match,
            plan.boss_id,
            match.round_num,
            is_hidden_boss=is_hidden,
        )
        match.state = GameState.BOSS_BATTLE
    else:
        match.boss_lockstep = None
        match.state = GameState.BATTLE

    return match.state


# ---------------------------------------------------------------------------
# Bounty system (enemyRewardTypeDict + ENEMY_GAIN) & Leak HP damage
# ---------------------------------------------------------------------------


def register_bounty(
    match: AutoChessMatch,
    player: PlayerState,
    effect_id: str,
    *,
    enemy_key: str | None = None,
    coin: int | None = None,
    count: int | None = None,
    remaining_rounds: int | None = None,
) -> EffectRuntimeState:
    """Register an ``ENEMY_GAIN`` bounty effect on ``player``."""
    spec = match.catalog.effects.get(effect_id)
    eff_coin = coin
    eff_count = count
    eff_rounds = remaining_rounds
    eff_key = enemy_key
    mode = "kill"

    if spec is not None:
        if eff_coin is None and spec.enemy_price > 0:
            eff_coin = spec.enemy_price
        for buff in spec.buffs:
            if buff.key == "add_enemy_kill_gain_coin":
                mode = "kill"
                if eff_coin is None:
                    eff_coin = buff.bb_int("coin", 2)
                if eff_count is None:
                    eff_count = buff.bb_int("count", 1)
                if eff_rounds is None:
                    eff_rounds = buff.bb_int("round", 1)
                if eff_key is None and buff.bb_str("enemy_id"):
                    eff_key = buff.bb_str("enemy_id")
                break
            elif buff.key in ("add_enemy_selfbattle_win_gain_coin", "next_battle_add_enemy_win_gain_coin"):
                mode = "selfbattle_win"
                if eff_coin is None:
                    eff_coin = buff.bb_int("coin", 2)
                if eff_count is None:
                    eff_count = buff.bb_int("count", 1)
                if eff_rounds is None:
                    eff_rounds = buff.bb_int("round", 1)
                if eff_key is None and buff.bb_str("enemy_id"):
                    eff_key = buff.bb_str("enemy_id")
                break

    if eff_key is None and spec is not None and spec.inferred_enemy_key:
        eff_key = spec.inferred_enemy_key
    if eff_key is None:
        eff_key = match.catalog.bounty_enemy_keys.get(effect_id)

    bounty = EffectRuntimeState(
        inst_id=match.next_inst_id(),
        effect_id=effect_id,
        effect_type=spec.effect_type if spec else 8,
        remaining_rounds=eff_rounds if eff_rounds is not None else 1,
        counter=eff_count if eff_count is not None else 1,
        enemy_key=eff_key,
        extra={
            "mode": mode,
            "coin": eff_coin if eff_coin is not None else 2,
            "kills_remaining": eff_count if eff_count is not None else 1,
        },
    )
    player.active_bounties.append(bounty)
    return bounty


def on_kill_enemy(
    match: AutoChessMatch,
    player: PlayerState,
    enemy_key: str,
    *,
    enemy_inst_id: int | None = None,
) -> int:
    """Process an enemy kill during combat, awarding bounty or Duck Lord substitution gold.

    Normal wave mobs award 0 gold on kill. Kill gold comes ONLY from:
      1. Matching active ``add_enemy_kill_gain_coin`` bounties on ``player.active_bounties``
         (matched strictly by tracked ``inst_ids`` when spawned, or by ``enemy_key`` otherwise).
      2. Duck Lord substituted enemies (``aceffect_band_16`` tracked per round in
         ``player.band_state["round_duck_inst_ids"]`` -> ``+1`` coin on kill).
    """
    if enemy_inst_id is not None:
        player.round_killed_enemies.append(enemy_inst_id)

    gold_gained = 0
    matched_bounty = False
    for bounty in player.active_bounties:
        if bounty.extra.get("mode") != "kill":
            continue
        rem = int(bounty.extra.get("kills_remaining", 0))
        if rem <= 0:
            continue
        tracked_inst_ids = bounty.extra.get("inst_ids")
        if tracked_inst_ids and enemy_inst_id is not None:
            if enemy_inst_id not in tracked_inst_ids:
                continue
        elif bounty.enemy_key is not None and bounty.enemy_key != enemy_key:
            continue
        coin = int(bounty.extra.get("coin", 1))
        gold_gained += coin
        bounty.extra["kills_remaining"] = rem - 1
        if tracked_inst_ids and enemy_inst_id is not None:
            bounty.extra["inst_ids"] = [iid for iid in tracked_inst_ids if iid != enemy_inst_id]
        matched_bounty = True
        break

    if not matched_bounty and enemy_inst_id is not None:
        duck_ids = player.band_state.get("round_duck_inst_ids")
        if isinstance(duck_ids, set) and enemy_inst_id in duck_ids:
            duck_ids.discard(enemy_inst_id)
            gold_gained += max(1, int(player.band_state.get("round_duck_coin", 1)))

    if gold_gained > 0:
        player.gold += gold_gained
        player.combat_earned_gold += gold_gained
    from arkbattle.autochess.bands import on_band_event

    on_band_event(match, player, "ENEMY_KILLED", {"enemy_key": enemy_key, "enemy_inst_id": enemy_inst_id, "gold_gained": gold_gained})
    return gold_gained


def on_help_battle_kill_enemy(
    match: AutoChessMatch,
    killer: PlayerState,
    enemy_inst_id: int,
    *,
    enemy_key: str = "",
    owner_player: PlayerState | None = None,
) -> int:
    """Award kill gold to ``killer`` during ``HELP_BATTLE`` if ``enemy_inst_id`` is a Duck Lord or bounty enemy.

    Matches against ALL players' active bounties and ``round_duck_inst_ids`` from the current round,
    so a teammate rescuing another player's leaked bounty/Duck Lord receives the kill gold ("资金归击杀者").
    """
    plan = match.round_waves.get(match.round_num)
    ekey = enemy_key or (plan.inst_id_to_enemy_key.get(enemy_inst_id, "") if plan else "")

    gold_gained = 0
    matched = False

    # 1. Check all players' active kill bounties (strict inst_id match first)
    for owner in match.players.values():
        for bounty in owner.active_bounties:
            if bounty.extra.get("mode") != "kill":
                continue
            rem = int(bounty.extra.get("kills_remaining", 0))
            if rem <= 0:
                continue
            tracked_inst_ids = bounty.extra.get("inst_ids")
            if tracked_inst_ids and enemy_inst_id in tracked_inst_ids:
                coin = int(bounty.extra.get("coin", 1))
                gold_gained += coin
                bounty.extra["kills_remaining"] = rem - 1
                bounty.extra["inst_ids"] = [iid for iid in tracked_inst_ids if iid != enemy_inst_id]
                matched = True
                break
        if matched:
            break

    # 1b. Fallback by owner + enemy_key if inst_ids was not populated (e.g. direct unit test)
    if not matched and owner_player is not None and ekey:
        for bounty in owner_player.active_bounties:
            if bounty.extra.get("mode") != "kill":
                continue
            rem = int(bounty.extra.get("kills_remaining", 0))
            if rem <= 0:
                continue
            if not bounty.extra.get("inst_ids") and bounty.enemy_key == ekey:
                coin = int(bounty.extra.get("coin", 1))
                gold_gained += coin
                bounty.extra["kills_remaining"] = rem - 1
                matched = True
                break

    # 2. Check all players' Duck Lord substituted enemies from this round
    if not matched:
        for owner in match.players.values():
            duck_ids = owner.band_state.get("round_duck_inst_ids")
            if isinstance(duck_ids, set) and enemy_inst_id in duck_ids:
                duck_ids.discard(enemy_inst_id)
                gold_gained += max(1, int(owner.band_state.get("round_duck_coin", 1)))
                matched = True
                break

    if gold_gained > 0:
        killer.gold += gold_gained
        killer.combat_earned_gold += gold_gained

    from arkbattle.autochess.bands import on_band_event

    on_band_event(
        match,
        killer,
        "ENEMY_KILLED",
        {
            "enemy_key": ekey,
            "enemy_inst_id": enemy_inst_id,
            "gold_gained": gold_gained,
            "is_help_battle": True,
        },
    )
    return gold_gained


def classify_enemy_leak_category(match: AutoChessMatch, enemy_key: str) -> str:
    """Classify an escaped enemy key into ``token`` / ``boss`` / ``special`` / ``elite`` / ``normal``."""
    const = match.catalog.const_data
    if enemy_key in (const.template_enemy_token, const.template_enemy_token_fly, "enemy_9038_achest"):
        return "token"
    if enemy_key in match.catalog.bosses or "_acstmk" in enemy_key or "_achunt" in enemy_key or "_acduml" in enemy_key:
        return "boss"
    if enemy_key in (const.template_enemy_special, const.template_enemy_special_fly):
        return "special"
    if enemy_key in (const.template_enemy_elite, const.template_enemy_elite_fly):
        return "elite"
    if enemy_key in (const.template_enemy_normal, const.template_enemy_normal_fly):
        return "normal"

    attr = match.catalog.random_enemy_attrs.get(enemy_key)
    if isinstance(attr, Mapping):
        lv = int(get_ci(attr, "Level", "level", default=0) or 0)
        if lv >= 2:
            return "special"
        if lv == 1:
            return "elite"
    return "normal"


def compute_leak_hp_damage(
    match: AutoChessMatch,
    leaked_enemies: Sequence[str],
) -> int:
    """Compute player HP damage from leaked enemies, clamped by ``ConstData.CostPlayerHpLimit``."""
    balance = match.catalog.balance
    if balance.sandbox.enabled and balance.sandbox.god_mode_no_hp_loss:
        return 0
    weights = balance.leak_hp_weights
    raw = 0
    for ek in leaked_enemies:
        cat = classify_enemy_leak_category(match, ek)
        raw += weights.get(cat, 1)
    cap = min(match.catalog.const_data.cost_player_hp_limit, balance.leak_hp_cap)
    return min(raw, cap)


def on_self_battle_finish(
    match: AutoChessMatch,
    player: PlayerState,
    *,
    win: bool,
    leaked_enemies: Sequence[str] = (),
    alive_char_count: int | None = None,
    escaped_inst_ids: Sequence[int] = (),
    defer_leak_hp: bool = False,
) -> dict[str, Any]:
    """Finalize a round's SelfBattle: apply leak HP loss (unless deferred for multiplayer HELP_BATTLE),
    win bounties, treasure survival, and ``SERVER_BATTLE_FIN``."""
    if defer_leak_hp:
        hp_loss = 0
        player.last_hp_loss = 0
    else:
        hp_loss = compute_leak_hp_damage(match, leaked_enemies)
        player.hp = max(0, player.hp - hp_loss)
        player.last_hp_loss = hp_loss
        player.alive = player.hp > 0

    non_token_leaks = [
        ek for ek in leaked_enemies if classify_enemy_leak_category(match, ek) != "token"
    ]
    effective_win = bool(win and len(non_token_leaks) == 0 and player.alive)
    player.last_battle_win = effective_win
    if effective_win:
        player.win_streak += 1
        player.lose_streak = 0
    else:
        player.lose_streak += 1
        player.win_streak = 0

    bounty_gold = 0
    if effective_win:
        for bounty in player.active_bounties:
            if bounty.extra.get("mode") == "selfbattle_win":
                coin = int(bounty.extra.get("coin", 2))
                bounty_gold += coin
        if bounty_gold > 0:
            player.gold += bounty_gold
            player.combat_earned_gold += bounty_gold

    # Settle surviving 模拟宝藏 (enemy_9038_achest, enemy_alive reward)
    treasure_gold = 0
    treasure_entries = list(player.band_state.pop("round_treasure_entries", []))
    if treasure_entries:
        gone_ids = (
            set(player.round_killed_enemies)
            | set(player.round_escaped_enemies)
            | {int(x) for x in escaped_inst_ids}
        )
        for tr in treasure_entries:
            tr_inst_id = int(tr.get("inst_id", -1))
            if tr_inst_id >= 0 and tr_inst_id not in gone_ids:
                treasure_gold += max(0, int(tr.get("coin", 1)))
        if treasure_gold > 0:
            player.gold += treasure_gold
            player.combat_earned_gold += treasure_gold

    alive_cnt = alive_char_count if alive_char_count is not None else len(player.board_chesses())
    garrison_res = dispatch_garrisons(
        match,
        player,
        GarrisonEvent.BATTLE_FIN,
        context={"alive_count": alive_cnt, "win": effective_win},
    )
    from arkbattle.autochess.bands import on_band_event

    on_band_event(match, player, "BATTLE_FIN", {"alive_count": alive_cnt, "win": effective_win, "hp_loss": hp_loss})
    if hp_loss > 0:
        on_band_event(match, player, "PLAYER_HP_LOST", {"hp_loss": hp_loss})
    recalculate_bonds(match, player)

    return {
        "hp_loss": hp_loss,
        "remaining_hp": player.hp,
        "alive": player.alive,
        "win": effective_win,
        "bounty_gold": bounty_gold,
        "treasure_gold": treasure_gold,
        "win_streak": player.win_streak,
        "needs_help_battle": len(non_token_leaks) > 0 and player.alive,
        "garrisons_triggered": garrison_res.triggered_ids,
    }


# ---------------------------------------------------------------------------
# 20Hz Boss Lockstep State Tracker (ID 341 ActionUp -> ID 348 StepDn)
# ---------------------------------------------------------------------------


def _sync_boss_team_hp_to_players(match: AutoChessMatch, ls: BossLockstepState) -> None:
    """Persist ``ls.team_hp`` for R14 -> R15 carry-over without splitting loss across multiplayer players.

    User Rule #3 ("到隐秘只有团队血量了，不存在摊回"):
      - Always record ``match.last_boss_team_hp = max(0, ls.team_hp)`` so R15 Hidden Boss
        continues directly from the remaining team HP.
      - If ``ls.team_hp <= 0`` (team wipe), set ``hp = 0`` and ``alive = False`` for all alive players.
      - In solo (1 alive player), sync ``p0.hp`` cleanly to ``ls.team_hp``.
      - In multiplayer (>1 alive players) with ``ls.team_hp > 0``, do NOT split team HP loss
        back onto individual player HPs.
    """
    remaining = max(0, int(ls.team_hp))
    setattr(match, "last_boss_team_hp", remaining)
    alive_players = [p for p in match.players.values() if p.alive]
    if not alive_players:
        return
    if remaining <= 0:
        for p in alive_players:
            p.hp = 0
            p.alive = False
        return
    if len(alive_players) == 1:
        p0 = alive_players[0]
        p0.hp = max(0, min(p0.max_hp, remaining))
        p0.alive = p0.hp > 0
        return


def init_boss_lockstep(
    match: AutoChessMatch,
    boss_id: str,
    round_num: int,
    *,
    is_hidden_boss: bool = False,
    step_duration_ms: int = 100,
) -> BossLockstepState:
    """Create a fresh 10Hz (100ms = 3 logical frames/step -> exact 30.0 FPS) ``BossLockstepState``.

    Disassembly-verified (`ServerStepModeHelper._ApplyStepSetting` @ `0x182BC01C0`):
    `m_stride = step.GetDuration() / (int)(Time.fixedDeltaTime * 1000)` where denominator is `33`.
    Sending `100ms` every `0.10s` yields `m_stride = 3`, driving `BattleController.ManualFrameTick`
    at exact 30.0 FPS (`10 * 3 = 30`).

    Multiplayer scaling (`boss-stages.json` `"生命值标注": "*人数"`): Boss HP scales linearly with
    alive player count (`base_hp * alive_cnt`: 1P=1x, 2P=2x, 3P=3x, 4P=4x), then applies `sandbox.boss_hp_scale`.
    Normal boss combat lasts exact `120` seconds (`timeout_seq = 120 * steps_per_sec = 1200` at 10Hz),
    followed by overtime `-1 team_hp / sec` drain.
    """
    alive_players = [p for p in match.players.values() if p.alive]
    alive_cnt = max(1, len(alive_players))
    base_hp = match.catalog.get_boss_hp(boss_id, match.mode_id)
    sb = match.catalog.balance.sandbox
    if sb.enabled:
        if boss_id in sb.boss_hp_overrides:
            base_hp = int(sb.boss_hp_overrides[boss_id])
        elif is_hidden_boss and sb.hidden_boss_hp_override is not None:
            base_hp = int(sb.hidden_boss_hp_override)
        elif not is_hidden_boss and sb.boss_hp_override is not None:
            base_hp = int(sb.boss_hp_override)
    max_hp = base_hp * alive_cnt if alive_cnt > 1 else base_hp
    if sb.enabled:
        eff_scale = (
            sb.hidden_boss_hp_scale
            if (is_hidden_boss and sb.hidden_boss_hp_scale is not None)
            else sb.boss_hp_scale
        )
        if eff_scale != 1.0:
            max_hp = int(round(max_hp * eff_scale))
    max_hp = min(2_147_483_647, max(1, max_hp))
    normal_battle_sec = 120
    steps_per_sec = max(1, round(1000 / max(1, step_duration_ms)))
    saved_team_hp = getattr(match, "last_boss_team_hp", None)
    if is_hidden_boss and saved_team_hp is not None:
        team_hp = max(0, int(saved_team_hp))
    else:
        team_hp = sum(p.hp for p in alive_players)
        setattr(match, "last_boss_team_hp", team_hp)
    return BossLockstepState(
        boss_id=boss_id,
        round_num=round_num,
        max_hp=max_hp,
        cur_hp=max_hp,
        is_hidden_boss=is_hidden_boss,
        frame_seq=0,
        step_duration_ms=step_duration_ms,
        pending_damage=0,
        confirmed_seq=0,
        timeout_seq=normal_battle_sec * steps_per_sec,
        team_hp=team_hp,
        overtime_tick_acc=0,
    )


def queue_boss_action(
    lockstep: BossLockstepState,
    client_seq: int,
    uid_index: int,
    operate: int | StepActionOp,
    param_list: Sequence[int],
    *,
    player_group: int = 0,
) -> None:
    """Enqueue an incoming ``ActionUp (ID 341)`` action for the next 20Hz lockstep tick."""
    op = StepActionOp(int(operate))
    action = BossStepAction(operate=op, param_list=[int(x) for x in param_list])
    lockstep.queued_actions.append((int(client_seq), int(uid_index), int(player_group), action))
    if op == StepActionOp.COST_BOSS_HP and action.param_list:
        lockstep.pending_damage += max(0, action.param_list[0])


def step_boss_lockstep(
    match: AutoChessMatch,
    lockstep: BossLockstepState | None = None,
) -> BossStepFrame:
    """Advance the Boss Lockstep by 1 frame and return the ``StepDn`` frame.

    Disassembly-verified (`AutoChessBattleServer._DoRev` @ `0x1829E3113`):
    the client's `m_receivedStep` starts at `0` (and resets to `0` on state change
    into `BOSS_BATTLE`), strictly requiring `step.seq == m_receivedStep` (`0, 1, 2, ...`).

    Boss Battle Rules (User Rule #7):
      - Leaking an enemy (``ENEMY_ESCAPED`` / ``SUMMONED_ENEMY_ESCAPED``) deducts 1 ``team_hp``.
      - Reaching ``timeout_seq`` starts overtime: deducts 1 ``team_hp`` every 1000ms until Boss dies
        or ``team_hp`` reaches 0.
      - ``BATTLE_STATE_CHANGED`` emits ``[team_hp, battleProcess]`` (``100`` on finish, ``0..99`` in progress).
    """
    ls = lockstep or match.boss_lockstep
    if ls is None:
        raise RuntimeError("No active BossLockstepState on match")

    seq = ls.frame_seq
    ls.frame_seq += 1
    out_actions: list[BossStepAction] = []

    if ls.finished:
        frame = BossStepFrame(seq=seq, duration=ls.step_duration_ms, actions=out_actions)
        ls.step_history.append(frame)
        return frame

    sb = match.catalog.balance.sandbox
    god_mode = bool(sb.enabled and sb.god_mode_no_hp_loss)

    # Drain incoming actions queued since last tick
    pending_batch = ls.queued_actions
    ls.queued_actions = []

    hp_changed_groups: dict[int, list[int]] = {}
    team_hp_changed = False
    for client_seq, uid_index, player_group, action in pending_batch:
        op = action.operate
        if op == StepActionOp.COST_BOSS_HP:
            dmg = max(0, action.param_list[0]) if action.param_list else 0
            if dmg > 0:
                ls.cur_hp = max(0, ls.cur_hp - dmg)
                ls.pending_damage = max(0, ls.pending_damage - dmg)
                ls.damage_by_player[uid_index] = ls.damage_by_player.get(uid_index, 0) + dmg
                # Disassembly-verified AutoChessStepModeManager._OnBossEnemyTakeDamage (0x180C399F0):
                # param_list = [damage, attackerInstId, damageSrc, killedByPlayerWireIndex]
                attacker_inst_id = int(action.param_list[1]) if len(action.param_list) >= 2 else 0
                owner_wire_idx = (
                    int(action.param_list[3])
                    if len(action.param_list) >= 4 and int(action.param_list[3]) > 0
                    else (uid_index + 1)
                )
                if attacker_inst_id > 0:
                    owner_p = match.players.get(owner_wire_idx - 1) or match.players.get(uid_index)
                    chess_obj = owner_p.chesses.get(attacker_inst_id) if owner_p is not None else None
                    resolved_wire_idx = (
                        (owner_p.uid_index + 1)
                        if (owner_p is not None and chess_obj is not None)
                        else owner_wire_idx
                    )
                    if chess_obj is None:
                        for p_cand in match.players.values():
                            if attacker_inst_id in p_cand.chesses:
                                chess_obj = p_cand.chesses[attacker_inst_id]
                                resolved_wire_idx = p_cand.uid_index + 1
                                break
                    if chess_obj is not None:
                        cspec = match.catalog.char_chesses.get(chess_obj.chess_id)
                        chess_ident = cspec.identifier if cspec is not None else 0
                        if chess_ident > 0:
                            stat_key = (resolved_wire_idx, chess_ident)
                            ls.damage_by_chess[stat_key] = ls.damage_by_chess.get(stat_key, 0) + dmg
                            ls.damage_stats_dirty = True
            hp_changed_groups.setdefault(player_group, []).append(client_seq)
        elif op == StepActionOp.ENEMY_KILLED:
            ls.killed_enemy_count += 1
        elif op in (StepActionOp.ENEMY_ESCAPED, StepActionOp.SUMMONED_ENEMY_ESCAPED):
            ls.escaped_enemy_count += 1
            if not god_mode:
                ls.team_hp = max(0, ls.team_hp - 1)
                team_hp_changed = True
        elif op == StepActionOp.ADD_BOND_LAYER:
            # Disassembly-verified AutoChessStepModeManager.ReqAddBondStackCount (0x180C37AB0):
            # 5-int wire format: [owner_uid_index_1based, bond_identifier, is_temp, add_count, chess_inst_id]
            if len(action.param_list) >= 4:
                owner_wire_idx, bond_ident, is_temp, add_count = action.param_list[:4]
                owner_idx = owner_wire_idx - 1
                target_player = (
                    match.players[owner_idx]
                    if owner_idx in match.players
                    else match.players.get(uid_index)
                )
                if target_player is not None:
                    bspec = match.catalog.bond_by_identifier.get(bond_ident)
                    if bspec is not None:
                        add_bond_layer(
                            match,
                            target_player,
                            bspec.bond_id,
                            add_count,
                            temporary=bool(is_temp),
                            require_active=False,
                        )
            elif len(action.param_list) >= 2:
                # Legacy 2-int fallback for unit tests: [bond_identifier, delta]
                target_player = match.players.get(uid_index)
                if target_player is not None:
                    bspec = match.catalog.bond_by_identifier.get(action.param_list[0])
                    if bspec is not None:
                        add_bond_layer(
                            match,
                            target_player,
                            bspec.bond_id,
                            action.param_list[1],
                            require_active=False,
                        )

    # Emit BOSS_STATE_CHANGED confirmations for every group that reported damage
    for group_id, seqs in sorted(hp_changed_groups.items()):
        # Matches _ApplyBossStateChanged: [new_hp, player_group, *confirmed_client_seqs]
        out_actions.append(
            BossStepAction(
                operate=StepActionOp.BOSS_STATE_CHANGED,
                param_list=[ls.cur_hp, group_id, *seqs],
            )
        )
        ls.confirmed_seq = max(ls.confirmed_seq, max(seqs, default=seq))

    # Overtime drain after countdown reaches zero (1 team HP per 1000ms)
    if ls.cur_hp > 0 and ls.frame_seq >= ls.timeout_seq:
        ls.overtime_tick_acc += ls.step_duration_ms
        while ls.overtime_tick_acc >= 1000:
            ls.overtime_tick_acc -= 1000
            if not god_mode:
                ls.team_hp = max(0, ls.team_hp - 1)
                team_hp_changed = True

    # Check Boss death, team wipe, or mid-fight team HP update
    will_finish = ls.cur_hp <= 0 or ls.team_hp <= 0

    # Emit BOSS_DAMAGE_STATS (op=20) every 10 frames (~0.5s) when dirty, and on battle finish.
    # Disassembly-verified UpdateBossDamageList (0x180C34860) & LoadData (0x182A0B720):
    # flat 3-int tuples [wireUidIndex_1based, chessIdentifier, cumulativeDamage, ...]
    if ls.damage_by_chess and (
        (ls.damage_stats_dirty and (seq - ls.damage_stats_last_emit_seq >= 10 or will_finish))
        or (will_finish and ls.damage_stats_last_emit_seq < 0)
    ):
        ranked = sorted(
            ls.damage_by_chess.items(),
            key=lambda kv: (-kv[1], kv[0][0], kv[0][1]),
        )
        flat_stats: list[int] = []
        for (w_uid, c_ident), total_dmg in ranked:
            flat_stats.extend((int(w_uid), int(c_ident), int(total_dmg)))
        out_actions.append(
            BossStepAction(
                operate=StepActionOp.BOSS_DAMAGE_STATS,
                param_list=flat_stats,
            )
        )
        ls.damage_stats_dirty = False
        ls.damage_stats_last_emit_seq = seq

    if ls.cur_hp <= 0:
        ls.finished = True
        ls.boss_dead = True
        _sync_boss_team_hp_to_players(match, ls)
        out_actions.append(
            BossStepAction(
                operate=StepActionOp.BATTLE_STATE_CHANGED,
                param_list=[ls.team_hp, 100],  # [battleTeamHp, battleProcess]
            )
        )
    elif ls.team_hp <= 0:
        ls.finished = True
        ls.boss_dead = False
        _sync_boss_team_hp_to_players(match, ls)
        out_actions.append(
            BossStepAction(
                operate=StepActionOp.BATTLE_STATE_CHANGED,
                param_list=[0, 100],  # [battleTeamHp, battleProcess]
            )
        )
    elif team_hp_changed:
        progress_pct = min(99, int(100 * ls.frame_seq / max(1, ls.timeout_seq)))
        out_actions.append(
            BossStepAction(
                operate=StepActionOp.BATTLE_STATE_CHANGED,
                param_list=[ls.team_hp, progress_pct],
            )
        )

    frame = BossStepFrame(seq=seq, duration=ls.step_duration_ms, actions=out_actions)
    ls.step_history.append(frame)
    return frame


def get_boss_history_since(
    lockstep: BossLockstepState,
    from_seq: int,
) -> list[BossStepFrame]:
    """Return replayable ``StepDn`` frames with ``seq >= from_seq`` for ``HistoryUp/Dn``."""
    return [f for f in lockstep.step_history if f.seq >= from_seq]
