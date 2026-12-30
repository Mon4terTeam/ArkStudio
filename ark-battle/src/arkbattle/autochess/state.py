"""Authoritative runtime state dataclasses for Arknights AutoChess matches.

All numeric enums mirror the official ``Torappu`` C# enum values verified from
``dump.cs`` so the wire codec / TCP server can serialize directly from these
structures without translation drift.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum, IntEnum
import random
from typing import Any, Mapping, Sequence

from arkbattle.autochess.catalog import (
    NO_BAN_BOND_IDS,
    AutoChessCatalog,
    is_char_banned_by_bonds,
)


# ---------------------------------------------------------------------------
# Protocol-aligned enums
# ---------------------------------------------------------------------------


class GameState(IntEnum):
    NONE = 0
    LOADING = 1
    SP_PREPARE = 2
    PREPARE = 3
    BATTLE = 4
    HELP_BATTLE = 5
    BOSS_BATTLE = 6
    SETTLE = 7
    END = 8
    PAUSE = 9
    BATTLE_WAITING = 100
    BOSS_PREPARE_WAITING = 101


class ItemType(IntEnum):
    CHAR = 0
    EQUIP = 1
    MAGIC = 2
    TOKEN = 3


class PositionType(str, Enum):
    BOARD = "BOARD"
    DECK = "DECK"
    EQUIP_DECK = "EQUIP_DECK"


class StepActionOp(IntEnum):
    ENEMY_KILLED = 1
    ENEMY_ESCAPED = 2
    COST_BOSS_HP = 3
    SUMMONED_ENEMY_ESCAPED = 4
    ENEMY_APPEAR = 5
    SUMMONED_ENEMY_APPEAR = 6
    ENEMY_FINISHED = 7
    BOSS_STATE_CHANGED = 8
    BATTLE_STATE_CHANGED = 9
    PLAYER_STATUS_CHANGED = 10
    CHAR_BATTLE_STATUS = 11
    ADD_BOND_LAYER = 12
    BOSS_DAMAGE_STATS = 20


class PlayerSkillTargetType(IntEnum):
    NO_TARGET = 0
    COMMON_CHESS = 1
    SHOP_SLOT = 2
    HAND_CHAR_CHESS = 3
    HAND_EQUIP_CHESS = 4
    MAP_TILE = 5


class SkillType(IntEnum):
    NONE = 0
    PASSIVE = 1
    ACTIVE = 2


class SkillAvailType(IntEnum):
    DEFAULT = 0
    ROUND_RESET = 1
    ALL_LIMIT = 2
    COOLDOWN = 3


class ChoiceType(IntEnum):
    EQUIP_FREE = 0
    BOUNTY_HUNT = 2
    SPECIAL_CHOICE = 3
    SPECIAL_BOUNTY = 4
    BAND_CHOICE = 5


# ---------------------------------------------------------------------------
# Unit / Equip / Shop / Bond / Effect runtime dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ChessInst:
    inst_id: int
    chess_id: str
    char_id: str
    is_golden: bool
    tier: int
    position_type: PositionType = PositionType.DECK
    grid_pos: tuple[int, int] | None = None
    slot_idx: int = -1
    direction: int = 0  # SharedConsts.Direction (0=UP, 1=RIGHT, 2=DOWN, 3=LEFT)
    attached_equip_ids: list[int] = field(default_factory=list)
    extra_bond_ids: list[str] = field(default_factory=list)
    sell_price_override: int | None = None
    sell_price_bonus: int = 0
    garrison_trigger_counts: dict[str, int] = field(default_factory=dict)
    bond_max_add: int = 0
    tags: list[str] = field(default_factory=list)
    hp_ratio: float = 1.0
    sp_ratio: float = 0.0
    respawn_ratio: float = 0.0


@dataclass
class EquipInst:
    inst_id: int
    chess_id: str
    is_golden: bool
    tier: int
    position_type: PositionType = PositionType.EQUIP_DECK
    slot_idx: int = -1
    attached_to_inst_id: int | None = None
    give_bond_id: str | None = None
    effect_id: str | None = None
    held_rounds: int = 0


@dataclass
class ShopSlot:
    slot_id: int
    chess_id: str
    item_type: ItemType
    tier: int
    price: int
    original_price: int
    sold: bool = False
    is_special: bool = False
    is_frozen: bool = False


@dataclass
class BondRuntimeState:
    bond_id: str
    bond_identifier: int = 0
    active: bool = False
    count: int = 0
    layer: int = 0
    temp_layer: int = 0
    max_layer: int = 0  # 0 means uncapped
    rewarded_milestones: int = 0

    @property
    def total_layer(self) -> int:
        raw = self.layer + self.temp_layer
        return min(raw, self.max_layer) if self.max_layer > 0 else raw


@dataclass
class EffectRuntimeState:
    inst_id: int
    effect_id: str
    effect_type: int = 0
    remaining_rounds: int = -1  # -1 = permanent
    counter: int = 0
    enemy_key: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class PlayerSkillState:
    band_id: str
    effect_id: str
    skill_type: int = 1  # 0=NONE, 1=PASSIVE, 2=ACTIVE
    cost: int = 0
    base_cost: int = 0
    avail_type: int = 0  # SkillAvailType (0=DEFAULT, 1=ROUND_RESET, 2=ALL_LIMIT, 3=COOLDOWN)
    avail_count: int = 0
    max_avail_count: int = 0
    cooldown: int = 0
    unlocked: bool = True
    used_this_round: int = 0
    total_used: int = 0
    target_type: str | None = None
    target_filter_type: str | None = None
    unlock_type: str | None = None
    unlock_param: str | None = None
    unlock_effect_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class SelfChoiceOffer:
    choice_id: str
    choice_event_id: str
    options: list[ShopSlot] = field(default_factory=list)
    choice_type: int = 0
    effect_options: list[dict[str, Any]] = field(default_factory=list)
    select_count: int = 1
    picked_count: int = 0
    offer_kind: str = "choice"  # "choice" (EffectChoiceInfoDict), "comb" (triple merge), "buff" (equip/sell special goods)


# ---------------------------------------------------------------------------
# Wave & 20Hz Boss lockstep dataclasses
# ---------------------------------------------------------------------------


@dataclass
class RoundEnemySpec:
    enemy_type: int
    enemy_key: str
    action_index: int
    count: int
    round_num: int
    inst_ids: list[int] = field(default_factory=list)


@dataclass
class RoundWavePlan:
    round_num: int
    level_id: str
    is_sp_prepare: bool = False
    is_boss_round: bool = False
    boss_id: str | None = None
    enemies: list[RoundEnemySpec] = field(default_factory=list)
    inst_id_to_enemy_key: dict[int, str] = field(default_factory=dict)
    enemy_key_to_inst_ids: dict[str, list[int]] = field(default_factory=dict)


@dataclass
class BossStepAction:
    operate: StepActionOp
    param_list: list[int] = field(default_factory=list)


@dataclass
class BossStepFrame:
    seq: int
    duration: int  # milliseconds (50ms = 20Hz)
    actions: list[BossStepAction] = field(default_factory=list)


@dataclass
class BossLockstepState:
    boss_id: str
    round_num: int
    max_hp: int
    cur_hp: int
    is_hidden_boss: bool = False
    frame_seq: int = 0
    step_duration_ms: int = 50  # 20.00 Hz (0.05s)
    pending_damage: int = 0
    confirmed_seq: int = 0
    timeout_seq: int = 3000  # 150s * 20Hz
    queued_actions: list[tuple[int, int, int, BossStepAction]] = field(default_factory=list)
    pending_confirm_seqs: dict[int, list[int]] = field(default_factory=dict)
    step_history: deque[BossStepFrame] = field(default_factory=lambda: deque(maxlen=4000))
    damage_by_player: dict[int, int] = field(default_factory=dict)
    # Per-chess cumulative Boss damage keyed by (wire_uid_index_1based, chess_identifier)
    damage_by_chess: dict[tuple[int, int], int] = field(default_factory=dict)
    damage_stats_dirty: bool = False
    damage_stats_last_emit_seq: int = -100
    finished: bool = False
    boss_dead: bool = False
    killed_enemy_count: int = 0
    escaped_enemy_count: int = 0
    team_hp: int = 0
    overtime_tick_acc: int = 0


# ---------------------------------------------------------------------------
# Player & Match aggregate roots
# ---------------------------------------------------------------------------


@dataclass
class DiySlotConfig:
    """Per-player pre-selected DIY operator bound to ``chess_char_{5|6}_diy{1..2}_a``."""

    slot_chess_id: str
    tier: int
    char_id: str
    bond_ids: tuple[str, ...]
    garrison_ids: tuple[str, ...] = ()
    golden_garrison_ids: tuple[str, ...] = ()
    skill_index: int = 0
    current_equip: str = ""
    potential_rank: int | None = None
    skin_id: str = ""
    tmpl_id: str = ""


@dataclass
class PlayerState:
    uid_index: int
    uid: str
    band_id: str
    hp: int
    max_hp: int
    gold: int = 0
    combat_earned_gold: int = 0
    next_round_bonus_gold: int = 0
    shop_level: int = 1
    upgrade_price: int = 5
    shop_frozen: bool = False
    free_refresh_count: int = 0
    special_refresh_bond_queue: list[tuple[str, int]] = field(default_factory=list)
    shop_slots: list[ShopSlot] = field(default_factory=list)
    special_shop_slots: list[ShopSlot] = field(default_factory=list)
    chesses: dict[int, ChessInst] = field(default_factory=dict)
    equips: dict[int, EquipInst] = field(default_factory=dict)
    bonds: dict[str, BondRuntimeState] = field(default_factory=dict)
    effects: list[EffectRuntimeState] = field(default_factory=list)
    active_bounties: list[EffectRuntimeState] = field(default_factory=list)
    player_skill: PlayerSkillState | None = None
    pending_choices: list[SelfChoiceOffer] = field(default_factory=list)
    max_deploy_cnt: int = 8
    ready: bool = False
    alive: bool = True
    win_streak: int = 0
    lose_streak: int = 0
    round_refreshes: int = 0
    round_gold_spent: int = 0
    round_chars_gained: int = 0
    round_chess_gained_counts: dict[int, int] = field(default_factory=dict)
    round_killed_enemies: list[int] = field(default_factory=list)
    round_escaped_enemies: list[int] = field(default_factory=list)
    last_hp_loss: int = 0
    last_battle_win: bool = True
    player_group: int = 0
    event_log: list[dict[str, Any]] = field(default_factory=list)
    active_effects: list[str] = field(default_factory=list)
    battle_special_effects: list[dict[str, Any]] = field(default_factory=list)
    next_char_golden_count: int = 0
    next_equip_golden_count: int = 0
    next_equip_discount_queue: list[int] = field(default_factory=list)
    round_coin_income_bonus: int = 0
    band_coin_carry_over: bool = False
    band_state: dict[str, Any] = field(default_factory=dict)
    garrison_player_trigger_counts: dict[str, int] = field(default_factory=dict)
    equip_pool: dict[str, int] = field(default_factory=dict)
    diy_slots: dict[str, DiySlotConfig] = field(default_factory=dict)
    diy_char_pool: dict[str, int] = field(default_factory=dict)

    def get_diy_slot(self, chess_id: str, catalog: AutoChessCatalog | None = None) -> DiySlotConfig | None:
        if chess_id in self.diy_slots:
            return self.diy_slots[chess_id]
        if catalog is not None:
            norm = catalog.resolve_normal_chess_id(chess_id)
            if norm in self.diy_slots:
                return self.diy_slots[norm]
        elif chess_id.endswith("_b"):
            norm = chess_id[:-2] + "_a"
            if norm in self.diy_slots:
                return self.diy_slots[norm]
        return None

    def get_chess_garrison_ids(
        self,
        chess_id: str,
        catalog: AutoChessCatalog,
        *,
        is_golden: bool | None = None,
    ) -> tuple[str, ...]:
        """Resolve effective garrison IDs for ``chess_id``, honoring per-player DIY custom garrisons."""
        cspec = catalog.char_chesses.get(chess_id)
        diy_cfg = self.get_diy_slot(chess_id, catalog)
        if diy_cfg is not None:
            gold = bool(is_golden) if is_golden is not None else bool(cspec.is_golden if cspec else chess_id.endswith("_b"))
            gids = diy_cfg.golden_garrison_ids if gold else diy_cfg.garrison_ids
            if gids:
                return gids
        return cspec.garrison_ids if cspec is not None else ()

    def board_chesses(self) -> list[ChessInst]:
        return [c for c in self.chesses.values() if c.position_type == PositionType.BOARD]

    def deck_chesses(self) -> list[ChessInst]:
        return [c for c in self.chesses.values() if c.position_type == PositionType.DECK]

    def unequipped_equips(self) -> list[EquipInst]:
        return [e for e in self.equips.values() if e.attached_to_inst_id is None]

    def deploy_count(self) -> int:
        return sum(1 for c in self.chesses.values() if c.position_type == PositionType.BOARD)


@dataclass
class AutoChessMatch:
    catalog: AutoChessCatalog
    mode_id: str
    stage_id: str
    seed: int
    rng: random.Random
    boss_id: str
    hidden_boss_id: str | None = None
    state: GameState = GameState.LOADING
    round_num: int = 0
    max_rounds: int = 14
    players: dict[int, PlayerState] = field(default_factory=dict)
    char_pool: dict[str, int] = field(default_factory=dict)
    equip_pool: dict[str, int] = field(default_factory=dict)
    active_bond_ids: set[str] = field(default_factory=set)
    banned_bond_ids: list[str] = field(default_factory=list)
    round_waves: dict[int, RoundWavePlan] = field(default_factory=dict)
    boss_lockstep: BossLockstepState | None = None
    global_effects: list[str] = field(default_factory=list)
    rule_overrides: list[Any] = field(default_factory=list)
    sp_prepare_offer: Any | None = None
    _next_inst_id: int = 1000

    def next_inst_id(self) -> int:
        """Strictly monotonic instance ID allocator for chesses, equips, effects, enemies."""
        self._next_inst_id += 1
        return self._next_inst_id

    @classmethod
    def create(
        cls,
        catalog: AutoChessCatalog,
        *,
        mode_id: str = "mode_single_1",
        stage_id: str | None = None,
        seed: int = 42,
        player_uids: tuple[str, ...] | list[str] = ("player_0",),
        band_ids: tuple[str, ...] | list[str] = ("band_amiya",),
        boss_id: str | None = None,
        hidden_boss_id: str | None = None,
        banned_bond_ids: Sequence[str] | None = None,
        diy_selections: Mapping[int, Sequence[Mapping[str, Any]]] | Sequence[Mapping[str, Any]] | None = None,
    ) -> AutoChessMatch:
        if mode_id not in catalog.modes:
            raise ValueError(f"Unknown mode_id '{mode_id}'. Valid examples: {list(catalog.modes)[:5]}")
        rng = random.Random(seed)
        mode_spec = catalog.modes[mode_id]
        max_rounds = catalog.get_max_rounds(mode_id)

        # Resolve stage
        if stage_id is None:
            eligible_stages = [s.stage_id for s in catalog.stages.values() if mode_id in s.modes]
            if not eligible_stages:
                eligible_stages = list(catalog.stages.keys())
            stage_id = rng.choice(eligible_stages)
        elif stage_id not in catalog.stages:
            raise ValueError(f"Unknown stage_id '{stage_id}'")

        # Resolve active / banned bonds
        active_bonds = set(catalog.get_mode_active_bonds(mode_id))
        banned_bonds = [b for b in mode_spec.inactive_bond_ids if b in catalog.bonds]
        if banned_bond_ids is not None:
            for b in banned_bond_ids:
                if catalog.is_bond_bannable(b):
                    active_bonds.discard(b)
                    if b not in banned_bonds:
                        banned_bonds.append(b)

        # Resolve boss_id (primary boss round) and hidden_boss_id (final round if distinct)
        primary_boss_round = 9 if max_rounds == 9 else (4 if max_rounds == 4 else min(14, max_rounds))
        primary_boss_entries = [
            e for e in catalog.get_round_entries(mode_id, primary_boss_round) if e.boss_id
        ]
        if boss_id is None:
            if primary_boss_entries:
                boss_id = rng.choice([e.boss_id for e in primary_boss_entries if e.boss_id])
            else:
                boss_id = next(iter(catalog.bosses.keys()))

        if hidden_boss_id is None and max_rounds >= 15:
            hidden_entries = [
                e for e in catalog.get_round_entries(mode_id, max_rounds) if e.boss_id
            ]
            if hidden_entries:
                hidden_boss_id = rng.choice([e.boss_id for e in hidden_entries if e.boss_id])

        # Initialize shared card pools (non-hidden shop units with real char_id, and non-hidden non-golden shop equips)
        char_pool: dict[str, int] = {}
        for cid, cshop in catalog.char_shop_chesses.items():
            if cshop.is_hidden or not cshop.char_id:
                continue
            if is_char_banned_by_bonds(catalog, cid, active_bonds):
                continue
            char_pool[cid] = catalog.get_char_pool_initial_count(cid, mode_id)

        base_equip_pool: dict[str, int] = {}
        for tid, tshop in catalog.trap_shop_chesses.items():
            if tshop.hide_in_shop:
                continue
            tspec = catalog.trap_chesses.get(tid)
            if tspec is not None and tspec.is_golden:
                continue
            base_equip_pool[tid] = catalog.get_equip_pool_initial_count(tid)

        # Initialize players
        sb = catalog.balance.sandbox
        start_lv = max(1, min(6, sb.start_shop_level)) if sb.enabled else 1
        shop_spec = catalog.get_shop_level_spec(mode_id, start_lv)
        uncap_bond_layers = bool(sb.enabled and sb.remove_bond_layer_cap)
        base_deploy_cnt = min(
            36,
            max(1, catalog.const_data.max_battle_chess_cnt + (sb.extra_deploy_limit if sb.enabled else 0)),
        )
        players: dict[int, PlayerState] = {}
        for idx, uid in enumerate(player_uids):
            b_id = band_ids[idx] if idx < len(band_ids) else band_ids[0]
            band = catalog.bands.get(b_id)
            hp = max(1, (band.total_hp if band is not None else 25) + (sb.bonus_hp if sb.enabled else 0))
            skill_state: PlayerSkillState | None = None
            if band is not None and band.effect_id in catalog.skills:
                sk = catalog.skills[band.effect_id]
                skill_state = PlayerSkillState(
                    band_id=b_id,
                    effect_id=sk.effect_id,
                    skill_type=sk.skill_type,
                    cost=sk.skill_cost,
                    base_cost=sk.skill_cost,
                    avail_type=sk.skill_avail_type,
                    avail_count=sk.skill_avail_count,
                    max_avail_count=sk.skill_avail_count,
                    unlocked=(sk.skill_type != 0),
                    target_type=sk.target_type,
                    target_filter_type=sk.target_filter_type,
                    unlock_type=sk.unlock_type,
                    unlock_param=sk.unlock_param,
                    unlock_effect_id=sk.unlock_effect_id,
                )

            bond_states: dict[str, BondRuntimeState] = {}
            for bid in active_bonds:
                bspec = catalog.bonds[bid]
                eff_max_layer = 32767 if (uncap_bond_layers and bspec.max_layer > 0) else bspec.max_layer
                bond_states[bid] = BondRuntimeState(
                    bond_id=bid,
                    bond_identifier=bspec.identifier,
                    active=False,
                    count=0,
                    layer=0,
                    temp_layer=0,
                    max_layer=eff_max_layer,
                )

            # Resolve per-player DIY selections (independent per-player pool, 5阶<=2 + 6阶<=2)
            raw_diy_list: Sequence[Mapping[str, Any]] = ()
            if isinstance(diy_selections, Mapping):
                raw_diy_list = diy_selections.get(idx) or ()
            elif diy_selections is not None and idx == 0:
                raw_diy_list = diy_selections

            player_diy_slots: dict[str, DiySlotConfig] = {}
            player_diy_pool: dict[str, int] = {}
            tier_used: dict[int, int] = {}
            seen_diy_chars: set[str] = set()
            for entry in raw_diy_list:
                if not isinstance(entry, Mapping):
                    continue
                char_id = str(entry.get("char_id") or "").strip()
                if not char_id or char_id in seen_diy_chars:
                    continue
                tier = int(entry.get("tier") or 6)
                limit = int(catalog.const_data.diy_char_limit_for_levels.get(tier, 2 if tier in (5, 6) else 0))
                if limit <= 0:
                    continue
                used = tier_used.get(tier, 0)
                if used >= limit:
                    continue
                avail_slots = catalog.get_diy_slot_ids_for_tier(tier)
                if used >= len(avail_slots):
                    continue
                bond_ids = catalog.resolve_diy_char_bonds(char_id)
                if catalog.is_bonds_banned(bond_ids, active_bonds):
                    continue
                g_norm, g_gold = catalog.resolve_diy_char_garrisons(char_id)
                slot_cid = avail_slots[used]
                tier_used[tier] = used + 1
                seen_diy_chars.add(char_id)
                pot_val = entry.get("potential_rank")
                player_diy_slots[slot_cid] = DiySlotConfig(
                    slot_chess_id=slot_cid,
                    tier=tier,
                    char_id=char_id,
                    bond_ids=bond_ids,
                    garrison_ids=g_norm,
                    golden_garrison_ids=g_gold,
                    skill_index=int(entry.get("skill_index", 0) or 0),
                    current_equip=str(entry.get("current_equip") or ""),
                    potential_rank=int(pot_val) if pot_val is not None else None,
                    skin_id=str(entry.get("skin_id") or ""),
                    tmpl_id=str(entry.get("tmpl_id") or ""),
                )
                player_diy_pool[slot_cid] = int(
                    catalog.balance.char_pool_copies_single.get(tier, 8 if tier == 5 else 5)
                )

            players[idx] = PlayerState(
                uid_index=idx,
                uid=uid,
                band_id=b_id,
                hp=hp,
                max_hp=hp,
                shop_level=start_lv,
                upgrade_price=shop_spec.initial_upgrade_price,
                bonds=bond_states,
                player_skill=skill_state,
                max_deploy_cnt=base_deploy_cnt,
                player_group=idx // 2,
                equip_pool=dict(base_equip_pool),
                diy_slots=player_diy_slots,
                diy_char_pool=player_diy_pool,
            )

        equip_pool = (
            players[0].equip_pool
            if 0 in players
            else (next(iter(players.values())).equip_pool if players else dict(base_equip_pool))
        )

        return cls(
            catalog=catalog,
            mode_id=mode_id,
            stage_id=stage_id,
            seed=seed,
            rng=rng,
            boss_id=boss_id,
            hidden_boss_id=hidden_boss_id,
            state=GameState.LOADING,
            round_num=0,
            max_rounds=max_rounds,
            players=players,
            char_pool=char_pool,
            equip_pool=equip_pool,
            active_bond_ids=active_bonds,
            banned_bond_ids=banned_bonds,
        )
