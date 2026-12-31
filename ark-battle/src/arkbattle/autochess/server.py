"""Authoritative asyncio TCP Battle Server for Arknights 2.8.01 AutoChess (`act3autochess`).

Bridges the disassembly-verified binary wire codec (`codec.py`) to the authoritative
AutoChess rules engine (`state.py`, `shop.py`, `bonds.py`, `garrisons.py`, `waves.py`,
`bands.py`, `effects.py`, `choices.py`) with a 20 Hz (50 ms) Boss lockstep loop.

Design:
  - ``AutoChessMatchController``: pure synchronous protocol-to-engine state machine
    (easy to unit-test and inspect deterministically).
  - ``AutoChessTcpServer``: ``asyncio`` TCP server handling Big-Endian framing via
    ``FrameBuffer``, RRP request-response pairing, HeartBeat, and 20 Hz Boss ticks.
  - ``AutoChessServerThread``: background event-loop thread wrapper so synchronous
    callers (``BattleSession``, ``AutoChessLauncher``, Web API) can start/stop/query
    the server on an ephemeral or explicit port with zero boilerplate.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
import logging
import secrets
import threading
import time
from typing import Any, Callable, Mapping, Sequence

from arkbattle.autochess.bands import (
    get_skill_unlock_progress,
    init_player_band,
    on_band_event,
    use_player_skill,
)
from arkbattle.autochess.bonds import add_bond_layer, recalculate_bonds
from arkbattle.autochess.catalog import AutoChessCatalog, get_ci
from arkbattle.autochess.choices import (
    SpPrepareState,
    pick_sp_prepare_choice,
    resolve_self_choice,
)
from arkbattle.autochess.codec import (
    ActionUp,
    AllStateSyncDn,
    AutoAutoChessBattleSpPreparationUpdateInfo,
    AutoChessBattleAllStateSyncData,
    AutoChessBattleBoardStatus,
    AutoChessBattleBossBattleGroupInfo,
    AutoChessBattleBossBattleInfo,
    AutoChessBattleBossEnemyUnitInfo,
    AutoChessBattleBossRoundInfo,
    AutoChessBattleCharBattleStatus,
    AutoChessBattleCharChess,
    AutoChessBattleChessBondInfo,
    AutoChessBattleChessCountInfo,
    AutoChessBattleChessPosUnitInfo,
    AutoChessBattleEffectEnemyInfo,
    AutoChessBattleEquipOrTrapChess,
    AutoChessBattleEscapedEnemyInfo,
    AutoChessBattleHelpBattleInfo,
    AutoChessBattleHelpBattlePlayerInfo,
    AutoChessBattlePlayerCardInfo,
    AutoChessBattlePlayerDeploymentInfo,
    AutoChessBattlePlayerLastBattleResult,
    AutoChessBattlePlayerRuntimeInfo,
    AutoChessBattlePlayerStaticInfo,
    AutoChessBattlePreparationRoundAnalytics,
    AutoChessBattlePreparationStatus,
    AutoChessBattleQuickViewContent,
    AutoChessBattleRoundEnemyInfo,
    AutoChessBattleSceneEndReasonType,
    AutoChessBattleSceneStatus,
    AutoChessBattleSelfBattleInfo,
    AutoChessBattleSelfChoiceInfo,
    AutoChessBattleSettleBossSettleRecordInfo,
    AutoChessBattleSettleInfo,
    AutoChessBattleShopGoodsType,
    AutoChessBattleSpecialEffect,
    AutoChessBattleSpPreparationInfo,
    AutoChessBattleSpPreparePlayer,
    AutoChessBattleSpPrepareSlot,
    AutoChessBattleSquadSlot,
    AutoChessBattleStepActionData,
    AutoChessBattleStepActionOperate,
    AutoChessBattleStepData,
    AutoChessBattleStoreGoodInfo,
    AutoChessBattleStoreInfo,
    AutoChessBroadcast,
    AutoChessChatData,
    AutoChessEffectProgressStatus,
    AutoChessEffectStatus,
    AutoChessGameStateType,
    AutoChessItemType,
    AutoChessPlayerConnectStateType,
    AutoChessPlayerGameStateType,
    AutoChessPlayerSkillStatus,
    AutoChessSelfBattleEnemyInfo,
    AutoChessSettleStateType,
    BannedUnit,
    BattleQuitUp,
    BossPlayerGroup,
    BroadcastDn,
    BroadcastUp,
    CancelObserveUp,
    ChangePositionDn,
    ChangePositionUp,
    ChangeStatusDn,
    ChatDn,
    ChatReqUp,
    CodecError,
    CommonJoinDn,
    CommonJoinUp,
    CommonProtocolRetCode,
    DeadAutoObDn,
    DeadAutoObUp,
    DestroyChessUp,
    Direction,
    FrameBuffer,
    HeartBeatDn,
    HeartBeatUp,
    HelpBattleEnemyEscapeUp,
    HelpBattleFinishUp,
    HelpBattleKillEnemyUp,
    HistoryDn,
    HistoryUp,
    LoadingReadyUp,
    MsgId,
    ObserveUp,
    PauseUp,
    PlayerKickDn,
    PlayerStatusDn,
    PreparationReadyUp,
    PreparationStatusDn,
    PreparationStatusResp,
    PreparationStatusRespRetCode,
    QuickViewDn,
    QuickViewUp,
    ResumeUp,
    SelfBattleAddBondUp,
    SelfBattleEnemyEscapeUp,
    SelfBattleFinishUp,
    SelfBattleInfoUp,
    SelfBattleKillEnemyUp,
    SelfChoicePickUp,
    SettleLikeDn,
    SettleLikeUp,
    ShopBuyChessUp,
    ShopFrozeDn,
    ShopFrozeUp,
    ShopRefreshUp,
    ShopUpgradeUp,
    SpPreparationPickDn,
    SpPreparationPickUp,
    StepDn,
    UseEquipUp,
    UseMagicUp,
    UsePlayerSkillUp,
    AutoChessBattlePreparationReadyType,
    decode_packet,
    encode_packet,
)
from arkbattle.autochess.effects import EffectRuleOverride, register_rule_override, use_magic
from arkbattle.autochess.shop import (
    buy_chess,
    equip_item,
    move_chess,
    refresh_shop,
    sell_chess,
    toggle_freeze,
    upgrade_shop,
)
from arkbattle.autochess.state import (
    AutoChessMatch,
    BossStepFrame,
    ChessInst,
    EquipInst,
    GameState,
    ItemType,
    PlayerState,
    PositionType,
    RoundEnemySpec,
    SkillAvailType,
)
from arkbattle.autochess.waves import (
    classify_enemy_leak_category,
    compute_leak_hp_damage,
    finish_prep_round,
    get_boss_history_since,
    get_ducklord_enemy_pool,
    ingest_round_enemies,
    on_help_battle_kill_enemy,
    on_kill_enemy,
    on_self_battle_finish,
    queue_boss_action,
    resolve_round_stage,
    roll_ducklord_replace_count,
    start_prep_round,
    step_boss_lockstep,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exact AutoChess posCode & wire-range clamping helpers
# ---------------------------------------------------------------------------


def encode_board_pos(row: int, col: int) -> int:
    """Pack `(row, col)` into `AutoChessMapAreaManager.TryConvertPosition` (`0x18214E370`) posCode.

    Assembly verified:
      row = posCode >> 16
      col = posCode & 0xFFFF
    """
    r = int(row) & 0xFFFF
    c = int(col) & 0xFFFF
    return (r << 16) | c


def encode_deck_pos(slot_idx: int) -> int:
    """Encode hand/bench slot index `0..N` as `posCode <= 0`: `0 -> 0`, `1 -> -1`, `2 -> -2`."""
    return -max(0, int(slot_idx))


def decode_pos(
    pos_code: int,
    *,
    is_equip: bool = False,
) -> tuple[PositionType, tuple[int, int] | None, int]:
    """Decode `AutoChessBattleChessPosUnitInfo.position` into `(PositionType, grid_pos, slot_idx)`.

    Matches `AutoChessMapAreaManager.TryConvertPosition` (`0x180C22520`):
      - `posCode <= 0`: deck/hand slot `-posCode`
      - `posCode > 0`:  board `GridPosition(row=posCode >> 16, col=posCode & 0xFFFF)`
    """
    pc = int(pos_code)
    if pc <= 0:
        pos_type = PositionType.EQUIP_DECK if is_equip else PositionType.DECK
        return pos_type, None, -pc
    row = (pc >> 16) & 0xFFFF
    col = pc & 0xFFFF
    return PositionType.BOARD, (row, col), -1


def _clamp_u8(val: int) -> int:
    return max(0, min(255, int(val)))


def _clamp_s8(val: int) -> int:
    return max(-128, min(127, int(val)))


def _clamp_i16(val: int) -> int:
    return max(-32768, min(32767, int(val)))


def _release_dead_player_pools_safe(match: AutoChessMatch, player: PlayerState) -> None:
    """Release a dead player's owned char/equip copies back to shared pools (guarded import)."""
    from arkbattle.autochess import shop as _shop_mod

    release_fn = getattr(_shop_mod, "release_dead_player_pools", None)
    if callable(release_fn):
        release_fn(match, player)


# ---------------------------------------------------------------------------
# Controller configuration & outbound packet tuple
# ---------------------------------------------------------------------------


@dataclass
class OutboundPacket:
    msg_id: MsgId
    msg: Any
    req_id: int | None = None
    target_uid_index: int | None = None
    broadcast: bool | None = None


DEFAULT_PLAYER_AVATAR_IDS: tuple[str, ...] = (
    "avatar_def_01",
    "avatar_def_02",
    "avatar_def_03",
    "avatar_def_04",
)


@dataclass
class AutoChessServerConfig:
    version_id: str | None = None
    mode_id: str = "mode_single_1"
    stage_id: str | None = None
    band_id: str = "band_amiya"
    boss_id: str | None = None
    hidden_boss_id: str | None = None
    seed: int = 42
    player_uid: str = "100001"
    player_uids: tuple[str, ...] | None = None
    band_ids: tuple[str, ...] | None = None
    nick_name: str = "Doctor"
    nick_names: tuple[str, ...] | None = None
    avatar_type: str = "ICON"
    avatar_id: str = "avatar_def_01"
    avatar_types: tuple[str, ...] | None = None
    avatar_ids: tuple[str, ...] | None = None
    scene_id: str = "local_ac_scene_1"
    server_token: str = "local_token"
    skin_id: str = "ac_n_initial"
    sync_timestamp: int = 1798588800
    enemy_types: list[str] | None = None
    prep_duration_sec: int = 600
    sp_prepare_duration_sec: int = 180
    battle_duration_sec: int = 300
    boss_duration_sec: int = 270
    balance_overrides: dict[str, Any] | None = None
    rule_overrides: list[EffectRuleOverride] = field(default_factory=list)
    squad_overrides: dict[str, dict[str, Any]] | None = None
    squad_overrides_by_player: dict[int, dict[str, dict[str, Any]]] | None = None
    banned_bond_ids: list[str] | None = None
    diy_selections: list[dict[str, Any]] | dict[int, list[dict[str, Any]]] | None = None
    default_potential_rank: int = 5
    default_cultivate_effect_id: str = "aceffect_char_4"
    boss_tick_interval_sec: float = 0.10  # 10.00 Hz * 3 frames/step (100ms // 33) = exact 30.00 FPS


# ---------------------------------------------------------------------------
# Authoritative Match Controller (pure synchronous state machine)
# ---------------------------------------------------------------------------


class AutoChessMatchController:
    """Protocol-to-engine bridge managing one local AutoChess match."""

    def __init__(
        self,
        catalog: AutoChessCatalog,
        config: AutoChessServerConfig | None = None,
    ) -> None:
        self.catalog = catalog
        self.config = config or AutoChessServerConfig()
        self._started_mono = time.monotonic()

        self.match = AutoChessMatch.create(
            catalog,
            mode_id=self.config.mode_id,
            stage_id=self.config.stage_id,
            seed=self.config.seed,
            player_uids=self.config.player_uids or (self.config.player_uid,),
            band_ids=self.config.band_ids or (self.config.band_id,),
            boss_id=self.config.boss_id,
            hidden_boss_id=self.config.hidden_boss_id,
            banned_bond_ids=self.config.banned_bond_ids,
            diy_selections=self.config.diy_selections,
        )
        # Initialize player band (sets exact HP, passive/active skill, and client battle effects)
        for player in self.match.players.values():
            init_player_band(self.match, player, player.band_id)
            recalculate_bonds(self.match, player)

        for ov in self.config.rule_overrides:
            register_rule_override(self.match, ov)

        self.enemy_types = self._resolve_enemy_types()
        self._refresh_seq: dict[int, int] = {idx: 0 for idx in self.match.players}
        self._connected_uids: dict[str, int] = {}
        self._online_uid_indices: set[int] = set()
        self._observing: dict[int, int] = {}  # observer_uid_index -> target_uid_index
        self._loading_ready: set[int] = set()
        self._phase_end_ts: int = self.now_ts() + self.config.prep_duration_sec
        self._paused_from_state: GameState | None = None
        self._paused_at_ts: int | None = None
        self._boss_records: list[AutoChessBattleSettleBossSettleRecordInfo] = []
        self._round_escaped: dict[int, list[AutoChessBattleEscapedEnemyInfo]] = {}
        self._round_self_finished: set[int] = set()
        self._round_help_finished: set[int] = set()
        self._round_help_participants: set[int] = set()
        self._round_help_defenders: list[int] = []
        self._round_leaked_by_player: dict[int, list[str]] = {}
        self._help_escaped_inst_ids: set[int] = set()
        self._help_escaped_infos: dict[int, AutoChessBattleEscapedEnemyInfo] = {}
        self._help_killed_inst_ids: set[int] = set()
        self._last_battle_hp_cost: dict[int, int] = {}
        self._raw_round_enemies: list[AutoChessBattleRoundEnemyInfo] = []
        self._round_self_battle_infos: dict[int, list[AutoChessBattleSelfBattleInfo]] = {}
        self._audit_log: deque[dict[str, Any]] = deque(maxlen=500)
        self._boss_finish_emitted: bool = False

    # ------------------------------------------------------------------
    # Time, logging & helper lookups
    # ------------------------------------------------------------------

    def now_ts(self) -> int:
        return int(self.config.sync_timestamp + int(time.monotonic() - self._started_mono))

    def _record_audit(self, direction: str, msg_id: int, summary: str, **extra: Any) -> None:
        entry: dict[str, Any] = {
            "ts": round(time.monotonic() - self._started_mono, 3),
            "dir": direction,
            "msg_id": int(msg_id),
            "state": self.match.state.name,
            "round": self.match.round_num,
            "summary": summary,
        }
        if extra:
            entry["extra"] = extra
        self._audit_log.append(entry)

    def get_audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        if limit <= 0:
            return list(self._audit_log)
        return list(self._audit_log)[-limit:]

    def _resolve_enemy_types(self) -> list[str]:
        if self.config.enemy_types:
            return list(self.config.enemy_types)
        raw_dict = self.catalog.special_enemy_random_types
        if raw_dict:
            candidates = [str(k) for k in raw_dict.keys() if str(k) != "SPECIAL"]
        else:
            candidates = ["FLY", "TIMES", "ELEMENT", "DOT", "INVISIBLE", "REFLECTION", "CRITIC", "REBORN"]
        if not candidates:
            candidates = ["FLY", "TIMES"]
        is_multi = len(self.match.players) > 1
        count = self.catalog.special_enemy_num if is_multi else self.catalog.special_enemy_num_single
        count = max(1, min(count, len(candidates)))
        picked = self.match.rng.sample(candidates, count)
        return picked

    def _resolve_uid_index(self, uid: str | None) -> int:
        if uid is not None and uid in self._connected_uids:
            return self._connected_uids[uid]
        if uid is not None:
            for idx, p in self.match.players.items():
                if p.uid == uid:
                    return idx
        return 0

    def _claim_slot_for_join(self, join_uid: str) -> int | None:
        """Bind ``join_uid`` to its pre-assigned slot, existing slot, or first unclaimed multiplayer slot."""
        if len(self.match.players) == 1:
            self.match.players[0].uid = join_uid
            return 0
        if join_uid in self._connected_uids:
            return self._connected_uids[join_uid]
        for idx, p in sorted(self.match.players.items()):
            if p.uid == join_uid:
                return idx
        claimed = set(self._connected_uids.values())
        for idx in sorted(self.match.players.keys()):
            if idx not in claimed:
                self.match.players[idx].uid = join_uid
                return idx
        return None

    def on_client_disconnect(self, client_uid: str | None) -> list[OutboundPacket]:
        if not client_uid or client_uid not in self._connected_uids:
            return []
        uid_index = self._connected_uids[client_uid]
        self._online_uid_indices.discard(uid_index)
        self._observing.pop(uid_index, None)
        self._record_audit("NET", MsgId.PLAYER_STATUS_DN, f"disconnect uid={client_uid} slot={uid_index}")
        if len(self.match.players) > 1:
            return [
                OutboundPacket(
                    MsgId.PLAYER_STATUS_DN,
                    PlayerStatusDn(player_status=self.build_runtime_players()),
                    broadcast=True,
                )
            ]
        return []

    def _observer_sync_packets(
        self,
        actor_uid_index: int,
        *,
        include_position: bool = False,
    ) -> list[OutboundPacket]:
        """Notify multiplayer observers and sidebars when ``actor_uid_index`` changes board/shop state."""
        if len(self.match.players) <= 1:
            return []
        player = self.match.players[actor_uid_index]
        pkts: list[OutboundPacket] = [
            OutboundPacket(
                MsgId.PLAYER_STATUS_DN,
                PlayerStatusDn(player_status=self.build_runtime_players()),
                broadcast=True,
            )
        ]
        observers = [obs for obs, tgt in self._observing.items() if tgt == actor_uid_index and obs != actor_uid_index]
        if observers:
            prep_msg = PreparationStatusDn(preparation_status=self.build_preparation_status(player))
            pos_msg = (
                ChangePositionDn(
                    board_status=AutoChessBattleBoardStatus(
                        uid_index=self._wire_uid_index(actor_uid_index),
                        positions=self._build_position_dtos(player),
                        updated_bonds=self._build_bond_dtos(player),
                    )
                )
                if include_position
                else None
            )
            for obs_idx in observers:
                if pos_msg is not None:
                    pkts.append(OutboundPacket(MsgId.CHANGE_POSITION_DN, pos_msg, target_uid_index=obs_idx))
                pkts.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, prep_msg, target_uid_index=obs_idx))
        return pkts

    def _get_chess_identifier(self, chess_id: str) -> int:
        cs = self.catalog.char_chesses.get(chess_id)
        if cs is not None:
            return cs.identifier
        ts = self.catalog.trap_chesses.get(chess_id)
        if ts is not None:
            return ts.identifier
        return 0

    def _wire_uid_index(self, internal_idx: int) -> int:
        """AutoChess wire player indices are 1-based (`EnsureScenePlayerData` rejects `<= 0`)."""
        return _clamp_u8(int(internal_idx) + 1)

    def _internal_uid_index(self, wire_idx: int) -> int:
        idx = int(wire_idx) - 1
        return idx if idx in self.match.players else 0

    def _boss_group_for_player(self, player: PlayerState) -> BossPlayerGroup:
        return (
            BossPlayerGroup.BOSS_PLAYER_GROUP_1
            if player.player_group == 0
            else BossPlayerGroup.BOSS_PLAYER_GROUP_2
        )

    def _compute_player_game_state(self, player: PlayerState) -> AutoChessPlayerGameStateType:
        st = self.match.state
        if st == GameState.LOADING:
            return (
                AutoChessPlayerGameStateType.LOADING_READY
                if player.uid_index in self._loading_ready
                else AutoChessPlayerGameStateType.LOADING_NOT_READY
            )
        if st in (GameState.SP_PREPARE, GameState.PREPARE):
            return (
                AutoChessPlayerGameStateType.PREPARATION_READY
                if player.ready
                else AutoChessPlayerGameStateType.PREPARATION_NOT_READY
            )
        if st == GameState.BATTLE:
            return (
                AutoChessPlayerGameStateType.BATTLE_COMPLETE
                if player.uid_index in self._round_self_finished
                else AutoChessPlayerGameStateType.BATTLE_NOT_COMPLETE
            )
        if st == GameState.HELP_BATTLE:
            return (
                AutoChessPlayerGameStateType.BATTLE_COMPLETE
                if player.uid_index in self._round_help_finished
                else AutoChessPlayerGameStateType.BATTLE_NOT_COMPLETE
            )
        if st == GameState.BOSS_BATTLE:
            return AutoChessPlayerGameStateType.BATTLE_NOT_COMPLETE
        return AutoChessPlayerGameStateType.BATTLE_COMPLETE

    @staticmethod
    def _is_in_special_recruit(player: PlayerState) -> bool:
        return bool(
            player.pending_choices
            and player.pending_choices[0].offer_kind in ("comb", "buff")
        )

    @staticmethod
    def _is_special_enemy_inst(player: PlayerState, enemy_inst_id: int) -> bool:
        duck_ids = player.band_state.get("round_duck_inst_ids")
        if isinstance(duck_ids, set) and enemy_inst_id in duck_ids:
            return True
        for b in player.active_bounties:
            tracked = b.extra.get("inst_ids")
            if tracked and enemy_inst_id in tracked:
                return True
        return False

    # ------------------------------------------------------------------
    # Wire DTO builders (100% aligned with codec.py)
    # ------------------------------------------------------------------

    def build_static_players(self) -> list[AutoChessBattlePlayerStaticInfo]:
        out: list[AutoChessBattlePlayerStaticInfo] = []
        default_squad_ov = self.config.squad_overrides or {}
        by_player_squad_ov = self.config.squad_overrides_by_player or {}

        for idx, player in sorted(self.match.players.items()):
            squad_ov = by_player_squad_ov.get(idx) if idx in by_player_squad_ov else default_squad_ov
            squad: list[AutoChessBattleSquadSlot] = []
            banned_ids_by_bond: dict[str, list[int]] = {
                bid: [] for bid in self.match.banned_bond_ids
            }
            for cid, cshop in sorted(self.catalog.char_shop_chesses.items()):
                cchess = self.catalog.char_chesses.get(cid)
                diy_cfg = player.diy_slots.get(cid)
                if diy_cfg is not None:
                    char_id = diy_cfg.char_id
                    tmpl_id = diy_cfg.tmpl_id
                    skill_idx = diy_cfg.skill_index
                    pot_rank = (
                        diy_cfg.potential_rank
                        if diy_cfg.potential_rank is not None
                        else self.config.default_potential_rank
                    )
                    equip_id = diy_cfg.current_equip
                    skin_id = diy_cfg.skin_id
                    slot_type = 3  # AutoChessCharType.DIY
                    bond_list = list(diy_cfg.bond_ids)
                    cultivate_id = self.config.default_cultivate_effect_id
                    is_banned = False
                else:
                    bond_list = list(cchess.bond_ids) if cchess else []
                    ov = squad_ov.get(cid) or squad_ov.get(cshop.char_id) or {}
                    char_id = str(ov.get("char_id") or cshop.char_id)
                    if not char_id:
                        continue
                    tmpl_id = str(ov.get("tmpl_id") or cshop.tmpl_id or "")
                    skill_idx = int(ov.get("skill_index", cshop.default_skill_index))
                    pot_rank = int(ov.get("potential_rank", self.config.default_potential_rank))
                    equip_id = str(
                        ov.get("current_equip")
                        if "current_equip" in ov
                        else (cshop.default_uni_equip_id or "")
                    )
                    skin_id = str(ov.get("skin_id") or "")
                    slot_type = int(ov.get("type", 3 if cid in self.catalog.diy_chess else 0))
                    if ov.get("bond_list"):
                        bond_list = [str(b) for b in ov["bond_list"]]
                    cultivate_id = (
                        str(ov["cultivate_effect_id"])
                        if "cultivate_effect_id" in ov
                        else self.config.default_cultivate_effect_id
                    )
                    is_banned = self.catalog.is_char_banned_by_bonds(cid, self.match.active_bond_ids)
                    if is_banned and cchess is not None and cchess.identifier > 0 and not cshop.is_hidden:
                        for b in bond_list:
                            if b in banned_ids_by_bond:
                                banned_ids_by_bond[b].append(cchess.identifier)

                squad.append(
                    AutoChessBattleSquadSlot(
                        chess_id=cid,
                        char_id=char_id,
                        tmpl_id=tmpl_id,
                        cultivate_effect_id=cultivate_id,
                        current_equip=equip_id,
                        skin_id=skin_id,
                        type=_clamp_u8(slot_type),
                        potential_rank=_clamp_s8(pot_rank),
                        skill_index=_clamp_s8(skill_idx),
                        bond_list=bond_list,
                        is_banned=is_banned,
                    )
                )

            banned_units = [
                BannedUnit(bond_id=bid, chess_identifier=ids)
                for bid, ids in banned_ids_by_bond.items()
            ]

            if self.config.nick_names and idx < len(self.config.nick_names) and self.config.nick_names[idx]:
                nick = str(self.config.nick_names[idx])
            elif len(self.match.players) > 1:
                nick = f"{self.config.nick_name} #{idx + 1}"
            else:
                nick = self.config.nick_name
            if self.config.avatar_types and idx < len(self.config.avatar_types) and self.config.avatar_types[idx]:
                av_type = str(self.config.avatar_types[idx]).strip() or "ICON"
            else:
                av_type = str(self.config.avatar_type or "ICON").strip() or "ICON"
            if self.config.avatar_ids and idx < len(self.config.avatar_ids) and self.config.avatar_ids[idx]:
                av_id = str(self.config.avatar_ids[idx]).strip()
            elif len(self.match.players) > 1:
                av_id = DEFAULT_PLAYER_AVATAR_IDS[idx % len(DEFAULT_PLAYER_AVATAR_IDS)]
            else:
                av_id = str(self.config.avatar_id or "avatar_def_01").strip() or "avatar_def_01"
            card = AutoChessBattlePlayerCardInfo(
                nick_name=nick,
                nick_number=f"{idx + 1:04d}",
                avatar_type=av_type,
                avatar_id=av_id,
                secretary="char_002_amiya",
                secretary_skin_id="char_002_amiya#1",
                secretary_skin_sp=False,
                level=120,
                name_card_skin="nc_rhodes_default",
                name_card_skin_tmpl=0,
            )
            out.append(
                AutoChessBattlePlayerStaticInfo(
                    uid=player.uid,
                    index=_clamp_s8(self._wire_uid_index(idx)),
                    squad=squad,
                    band_id=player.band_id,
                    card_info=card,
                    auto_chess_skin=self.config.skin_id,
                    banned_units=banned_units,
                )
            )
        return out

    def build_runtime_players(self) -> list[AutoChessBattlePlayerRuntimeInfo]:
        out: list[AutoChessBattlePlayerRuntimeInfo] = []
        ls = self.match.boss_lockstep
        is_multi = len(self.match.players) > 1
        for idx, p in sorted(self.match.players.items()):
            boss_dmg = ls.damage_by_player.get(idx, 0) if ls else 0
            conn = (
                AutoChessPlayerConnectStateType.ONLINE
                if (not is_multi or idx in self._online_uid_indices)
                else (
                    AutoChessPlayerConnectStateType.QUIT
                    if not p.alive
                    else AutoChessPlayerConnectStateType.MISS_CONN
                )
            )
            out.append(
                AutoChessBattlePlayerRuntimeInfo(
                    uid_index=self._wire_uid_index(idx),
                    game_finish=(not p.alive or self.match.state in (GameState.SETTLE, GameState.END)),
                    connect_state=conn,
                    shop_lv=_clamp_u8(p.shop_level),
                    hp=_clamp_i16(p.hp),
                    state=self._compute_player_game_state(p),
                    streak=_clamp_u8(p.win_streak),
                    hp_not_changed_streak=_clamp_u8(p.win_streak),
                    hp_changed_streak=_clamp_u8(p.lose_streak),
                    boss_damage=int(boss_dmg),
                )
            )
        return out

    def _build_char_chess_dtos(self, player: PlayerState) -> list[AutoChessBattleCharChess]:
        out: list[AutoChessBattleCharChess] = []
        for c in sorted(player.chesses.values(), key=lambda x: x.inst_id):
            if c.sell_price_override is not None:
                sell_price = c.sell_price_override + c.sell_price_bonus
            else:
                sell_price = (
                    self.catalog.get_char_sell_price(c.chess_id, is_golden=c.is_golden)
                    + c.sell_price_bonus
                )
            out.append(
                AutoChessBattleCharChess(
                    inst_id=c.inst_id,
                    equip_inst_ids=list(c.attached_equip_ids),
                    chess_identifier=_clamp_i16(self._get_chess_identifier(c.chess_id)),
                    bond_max_add=_clamp_i16(c.bond_max_add),
                    sold_price=_clamp_u8(sell_price),
                )
            )
        return out

    def _build_equip_and_trap_dtos(
        self, player: PlayerState
    ) -> tuple[list[AutoChessBattleEquipOrTrapChess], list[AutoChessBattleEquipOrTrapChess]]:
        equips: list[AutoChessBattleEquipOrTrapChess] = []
        traps: list[AutoChessBattleEquipOrTrapChess] = []
        for e in sorted(player.equips.values(), key=lambda x: x.inst_id):
            tspec = self.catalog.trap_chesses.get(e.chess_id)
            dto = AutoChessBattleEquipOrTrapChess(
                inst_id=e.inst_id,
                chess_identifier=_clamp_i16(tspec.identifier if tspec else 0),
            )
            if tspec is not None and tspec.item_type == int(ItemType.MAGIC):
                traps.append(dto)
            else:
                equips.append(dto)
        return equips, traps

    def _build_position_dtos(self, player: PlayerState) -> list[AutoChessBattleChessPosUnitInfo]:
        out: list[AutoChessBattleChessPosUnitInfo] = []
        for c in sorted(player.chesses.values(), key=lambda x: x.inst_id):
            if c.position_type == PositionType.BOARD and c.grid_pos is not None:
                pos_code = encode_board_pos(c.grid_pos[0], c.grid_pos[1])
                direction = Direction(c.direction) if c.direction in (0, 1, 2, 3) else Direction.UP
            else:
                pos_code = encode_deck_pos(max(0, c.slot_idx))
                direction = Direction.UP
            out.append(
                AutoChessBattleChessPosUnitInfo(
                    inst_id=c.inst_id,
                    position=pos_code,
                    direction=direction,
                    chess_type=AutoChessItemType.CHAR,
                )
            )
        for e in sorted(player.unequipped_equips(), key=lambda x: x.inst_id):
            tspec = self.catalog.trap_chesses.get(e.chess_id)
            ctype = (
                AutoChessItemType.MAGIC
                if (tspec is not None and tspec.item_type == int(ItemType.MAGIC))
                else AutoChessItemType.EQUIP
            )
            out.append(
                AutoChessBattleChessPosUnitInfo(
                    inst_id=e.inst_id,
                    position=encode_deck_pos(max(0, e.slot_idx)),
                    direction=Direction.UP,
                    chess_type=ctype,
                )
            )
        return out

    def _build_bond_dtos(self, player: PlayerState) -> list[AutoChessBattleChessBondInfo]:
        out: list[AutoChessBattleChessBondInfo] = []
        for bid, b in sorted(player.bonds.items(), key=lambda kv: kv[1].bond_identifier):
            if not b.active and b.count == 0 and b.layer == 0 and b.temp_layer == 0:
                continue
            out.append(
                AutoChessBattleChessBondInfo(
                    is_active=bool(b.active),
                    stack_persist_cnt=_clamp_i16(b.layer),
                    stack_tmp_cnt=_clamp_i16(b.temp_layer),
                    bond_identifier=_clamp_u8(b.bond_identifier),
                    char_cnt=_clamp_u8(b.count),
                )
            )
        return out

    def _build_self_choice_dto(self, player: PlayerState) -> AutoChessBattleSelfChoiceInfo | None:
        if not player.pending_choices:
            return None
        offer = player.pending_choices[0]
        # COMB (triple-merge) & BUFF (equip/sell special goods) render in store.goods with is_special_goods != NORMAL
        if offer.offer_kind in ("comb", "buff"):
            return None
        slots: list[AutoChessBattleSpPrepareSlot] = []
        if offer.effect_options:
            for e in offer.effect_options:
                if e.get("picked"):
                    continue
                unit_id = str(e.get("chess_id") or e.get("effect_id") or "")
                slots.append(
                    AutoChessBattleSpPrepareSlot(
                        unit_id=unit_id,
                        slot_id=_clamp_u8(e.get("slot_id", 0)),
                        price=_clamp_u8(e.get("price", 0)),
                    )
                )
        else:
            for s in offer.options:
                if s.sold:
                    continue
                slots.append(
                    AutoChessBattleSpPrepareSlot(
                        unit_id=s.chess_id,
                        slot_id=_clamp_u8(s.slot_id),
                        price=_clamp_u8(s.price),
                    )
                )
        return AutoChessBattleSelfChoiceInfo(options=slots, id=offer.choice_event_id)

    def _build_player_skill_status(self, player: PlayerState) -> AutoChessPlayerSkillStatus:
        sk = player.player_skill
        if sk is None:
            return AutoChessPlayerSkillStatus()
        is_active_btn = bool(sk.skill_type == 2 and sk.unlocked)
        avail_round = max(0, self.match.round_num + max(0, sk.cooldown))
        cur_val, tar_val = get_skill_unlock_progress(self.match, player)
        used_cnt = (
            sk.total_used
            if sk.avail_type == int(SkillAvailType.ALL_LIMIT)
            else sk.used_this_round
        )
        return AutoChessPlayerSkillStatus(
            skill_id=sk.effect_id,
            is_active=is_active_btn,
            cost=_clamp_u8(sk.cost),
            used_count=_clamp_u8(used_cnt),
            limited_count=_clamp_u8(sk.max_avail_count),
            available_round=_clamp_u8(avail_round),
            unlock_cur_value=int(cur_val),
            unlock_tar_value=int(tar_val),
        )

    def _build_effect_enemies(self, player: PlayerState) -> list[AutoChessBattleEffectEnemyInfo]:
        out: list[AutoChessBattleEffectEnemyInfo] = []
        for b in player.active_bounties:
            if b.enemy_key:
                out.append(
                    AutoChessBattleEffectEnemyInfo(
                        effect_inst_id=b.inst_id,
                        enemy_id=b.enemy_key,
                        count=_clamp_u8(int(b.extra.get("kills_remaining", b.counter or 1))),
                        fixed_position=0,
                        coin=_clamp_u8(int(b.extra.get("coin", 2))),
                    )
                )
        for sp in player.battle_special_effects:
            if sp.get("kind") == "pos_effect_enemy":
                pos = sp.get("grid_pos") or (0, 0)
                eff_inst_id = int(sp.get("effect_inst_id") or 0)
                if eff_inst_id == 0:
                    eff_inst_id = self.match.next_inst_id()
                    sp["effect_inst_id"] = eff_inst_id
                pos_code = int(sp.get("pos_code") or encode_board_pos(pos[0], pos[1]))
                out.append(
                    AutoChessBattleEffectEnemyInfo(
                        effect_inst_id=eff_inst_id,
                        enemy_id=str(sp.get("enemy_id") or "enemy_9038_achest"),
                        count=1,
                        fixed_position=pos_code,
                        coin=_clamp_u8(int(sp.get("coin", 1))),
                    )
                )
        return out

    def _compute_garrison_showtag_value(
        self,
        player: PlayerState,
        gid: str,
        *,
        shop_only: bool = False,
    ) -> int | None:
        gspec = self.catalog.garrisons.get(gid)
        sb = self.catalog.balance.sandbox
        uncap_layers = bool(sb.enabled and sb.remove_bond_layer_cap)
        if gid in ("garrison_50_a", "garrison_50_b"):
            base = gspec.bb_int("count", 1) if gspec else 1
            step = gspec.bb_int("delta_count", 1) if gspec else 1
            max_extra = gspec.bb_int("max_count", 11) if gspec else 11
            prev = player.garrison_player_trigger_counts.get("garrison_50", 0)
            return int(base + (prev * step if uncap_layers else min(max_extra, prev * step)))
        if gid in ("garrison_74_a", "garrison_74_b"):
            base = gspec.bb_int("count", 1) if gspec else 1
            n = max(1, gspec.bb_int("n", 2) if gspec else 2)
            step = gspec.bb_int("delta_count", 1) if gspec else 1
            max_extra = gspec.bb_int("max_count", 2) if gspec else 2
            prev = player.garrison_player_trigger_counts.get("garrison_74", 0)
            return int(base + min(max_extra, (prev // n) * step))
        if shop_only:
            return None
        if gid in ("garrison_121_a", "garrison_121_b"):
            return int(player.round_gold_spent)
        if gid in (
            "garrison_125_a",
            "garrison_125_b",
            "garrison_128_a",
            "garrison_128_b",
            "garrison_36_a",
            "garrison_36_b",
        ):
            return int(player.round_chars_gained)
        if gid in ("garrison_91_a", "garrison_91_b", "garrison_236_a", "garrison_236_b"):
            return int(player.round_refreshes)
        return None

    def _build_effect_progress_statuses(self, player: PlayerState) -> list[AutoChessEffectProgressStatus]:
        """Build `AutoChessEffectProgressStatus` entries matching Unity `TryGetEffectStatus` (`0x180C4CE90`).

        - `inst_type = 0` (`BOND_SKILL`): band skill `{@tag}` counters read by `_FetchShowTagStatus` (`0x182A633C2`)
        - `inst_type = 2` (`GARRISON`): 16 `{showtag_value_1}` garrisons on owned chars
        - `inst_type = 3` (`EQUIP`): per-equip counters (e.g. 定期存折 `eff_acarm129`/`eff_acgarm129`)
        - `inst_type = 4` (`SHOP`): upgrade-on-gain `{showtag_value_1}` garrisons (`garrison_50_a/b`, `garrison_74_a/b`) in shop slots
        """
        statuses: list[AutoChessEffectProgressStatus] = []

        # 1. Equip progress counters (e.g. 定期存折 equip_destory_gain_coin)
        for eq in sorted(player.equips.values(), key=lambda x: x.inst_id):
            if not eq.effect_id:
                continue
            eff = self.catalog.effects.get(eq.effect_id)
            if eff is None:
                continue
            for buff in eff.buffs:
                if buff.key == "equip_destory_gain_coin":
                    base_val = buff.bb_int("value", 0)
                    step = max(1, buff.bb_int("n", 1))
                    delta = buff.bb_int("delta", 1)
                    cur_coin = base_val + (eq.held_rounds // step) * delta
                    statuses.append(
                        AutoChessEffectProgressStatus(
                            inst_id=eq.inst_id,
                            inst_type=3,  # BattleEffectStatusType.EQUIP
                            tag="single",
                            values=[int(cur_coin)],
                        )
                    )
                    break

        # 2. Band skill `{@tag}` counters (BattleEffectStatusType.BOND_SKILL = 0)
        sk = player.player_skill
        if sk is not None:
            bs = player.band_state
            eff = self.catalog.effects.get(sk.effect_id)
            pair: tuple[int, int] | None = None
            if sk.effect_id == "aceffect_band_20":
                tar = 3
                if eff:
                    for b in eff.buffs:
                        if b.key == "buy_bond_char_gain_coin":
                            tar = max(1, b.bb_int("max_count", 3))
                pair = (int(bs.get("round_kazimierz_coin_gained", 0)), tar)
            elif sk.effect_id == "aceffect_band_65":
                pair = (1 if bs.get("round_refresh_coin_triggered") else 0, 1)
            elif sk.effect_id == "aceffect_band_66":
                tar = 3
                if eff:
                    for b in eff.buffs:
                        if b.key == "buy_bond_char_cnt_gain_equip":
                            tar = max(1, b.bb_int("count", 3))
                pair = (int(bs.get("bond_buy_counts", {}).get("victoriaShip", 0)), tar)
            elif sk.effect_id == "aceffect_band_69":
                tar = 3
                if eff:
                    for b in eff.buffs:
                        if b.key == "gain_bond_cnt_shop_up_discount":
                            tar = max(1, b.bb_int("count", 3))
                pair = (int(bs.get("bond_buy_counts", {}).get("sargonShip", 0)), tar)
            elif sk.effect_id == "aceffect_band_76":
                pair = (1 if bs.get("round_promote_char_award_used") else 0, 1)
            elif sk.effect_id == "aceffect_band_81":
                pair = (1 if bs.get("round_kjerag_discount_used") else 0, 1)
            elif sk.effect_id == "aceffect_band_82":
                tar = 4
                if eff:
                    for b in eff.buffs:
                        if b.key == "refresh_shop_count_gain_coin_bond_char_chess":
                            tar = max(1, b.bb_int("refresh_count", 4))
                pair = (min(player.round_refreshes, tar), tar)
            elif sk.effect_id == "aceffect_band_98":
                pair = (1 if bs.get("round_sell_swap_used") else 0, 1)

            if pair is not None:
                statuses.append(
                    AutoChessEffectProgressStatus(
                        inst_id=0,
                        inst_type=0,  # BattleEffectStatusType.BOND_SKILL
                        tag="value_target",
                        values=[int(pair[0]), int(pair[1])],
                    )
                )

        # 3. Owned char `{showtag_value_1}` garrisons (BattleEffectStatusType.GARRISON = 2)
        for ch in sorted(player.chesses.values(), key=lambda x: x.inst_id):
            for gid in player.get_chess_garrison_ids(ch.chess_id, self.catalog, is_golden=ch.is_golden):
                val = self._compute_garrison_showtag_value(player, gid, shop_only=False)
                if val is not None:
                    statuses.append(
                        AutoChessEffectProgressStatus(
                            inst_id=ch.inst_id,
                            inst_type=2,  # BattleEffectStatusType.GARRISON
                            tag="single",
                            values=[val],
                        )
                    )
                    break

        # 4. Unsold shop char slots carrying garrison_50_a/b or garrison_74_a/b (BattleEffectStatusType.SHOP = 4)
        front_offer = player.pending_choices[0] if player.pending_choices else None
        shop_slots = (
            front_offer.options
            if (front_offer is not None and front_offer.offer_kind in ("comb", "buff"))
            else player.shop_slots
        )
        for slot in shop_slots:
            if slot.sold or slot.item_type != ItemType.CHAR:
                continue
            for gid in player.get_chess_garrison_ids(slot.chess_id, self.catalog):
                val = self._compute_garrison_showtag_value(player, gid, shop_only=True)
                if val is not None:
                    statuses.append(
                        AutoChessEffectProgressStatus(
                            inst_id=slot.slot_id,
                            inst_type=4,  # BattleEffectStatusType.SHOP
                            tag="single",
                            values=[val],
                        )
                    )
                    break

        return statuses

    def _build_battle_special_effects(self, player: PlayerState) -> list[AutoChessBattleSpecialEffect]:
        """Serialize parameterized `battle_special_effects` + `active_effects`, strictly deduped by `(effect_id, effect_param)`."""
        out: list[AutoChessBattleSpecialEffect] = []
        seen_pairs: set[tuple[str, int]] = set()
        emitted_param_ids: set[str] = set()
        own_skill_id = player.player_skill.effect_id if player.player_skill is not None else ""

        for sp in player.battle_special_effects:
            kind = sp.get("kind")
            if kind == "pos_effect_enemy":
                # Delivered via effect_enemies + SelfBattleInfo.enemy_infos, not battle_special_effects
                continue
            eid = str(sp.get("effect_id") or sp.get("tag") or "")
            if not eid:
                continue
            if "effect_param" in sp:
                param = int(sp["effect_param"])
            elif kind == "magic_tile" and sp.get("grid_pos") is not None:
                gp = sp["grid_pos"]
                param = encode_board_pos(gp[0], gp[1])
            elif "pos_code" in sp:
                param = int(sp["pos_code"])
            elif "inst_id" in sp:
                param = int(sp["inst_id"])
            else:
                param = 0
            key = (eid, param)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            out.append(AutoChessBattleSpecialEffect(effect_id=eid, effect_param=param))
            if param != 0:
                emitted_param_ids.add(eid)

        for eid in player.active_effects:
            if not eid or eid in emitted_param_ids:
                continue
            if own_skill_id and eid == own_skill_id:
                continue
            key = (eid, 0)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            out.append(AutoChessBattleSpecialEffect(effect_id=eid, effect_param=0))
        return out

    def build_preparation_status(self, player: PlayerState) -> AutoChessBattlePreparationStatus:
        balance = self.catalog.balance
        sb = balance.sandbox
        sandbox_inf = sb.enabled and sb.infinite_refresh
        if sandbox_inf:
            refresh_price = 0
        elif sb.enabled and sb.refresh_price_override is not None:
            refresh_price = max(0, int(sb.refresh_price_override))
        else:
            refresh_price = self.catalog.const_data.shop_refresh_price

        front_offer = player.pending_choices[0] if player.pending_choices else None
        if front_offer is not None and front_offer.offer_kind in ("comb", "buff"):
            player.special_shop_slots = list(front_offer.options)
            goods_type = (
                AutoChessBattleShopGoodsType.COMB
                if front_offer.offer_kind == "comb"
                else AutoChessBattleShopGoodsType.BUFF
            )
            source_slots = front_offer.options
        else:
            goods_type = AutoChessBattleShopGoodsType.NORMAL
            source_slots = player.shop_slots

        goods = [
            AutoChessBattleStoreGoodInfo(
                slot_id=_clamp_u8(slot.slot_id),
                price=_clamp_u8(slot.price),
                chess_identifier=_clamp_i16(self._get_chess_identifier(slot.chess_id)),
                is_frozen=bool(slot.is_frozen),
            )
            for slot in source_slots
            if not slot.sold
        ]
        eff_upgrade_price = (
            0
            if (sb.enabled and sb.free_upgrade and player.shop_level < 6)
            else player.upgrade_price
        )
        store = AutoChessBattleStoreInfo(
            level=_clamp_u8(player.shop_level),
            coin=_clamp_u8(player.gold),
            upgrade_price=_clamp_u8(eff_upgrade_price),
            refresh_price=_clamp_u8(refresh_price),
            is_special_goods=goods_type,
            free_refresh_cnt=_clamp_s8(player.free_refresh_count),
            special_refresh=bool(player.special_refresh_bond_queue),
            goods=goods,
            refresh_seq=_clamp_u8(self._refresh_seq.get(player.uid_index, 0) & 0xFF),
        )
        equips, traps = self._build_equip_and_trap_dtos(player)
        chess_gained = [
            AutoChessBattleChessCountInfo(
                chess_identifier=_clamp_i16(cid_num),
                count=_clamp_u8(cnt),
            )
            for cid_num, cnt in sorted(player.round_chess_gained_counts.items())
            if cnt > 0
        ]
        return AutoChessBattlePreparationStatus(
            uid_index=self._wire_uid_index(player.uid_index),
            hp=_clamp_i16(player.hp),
            round=_clamp_u8(max(1, self.match.round_num)),
            store=store,
            char_chess=self._build_char_chess_dtos(player),
            equip_chess=equips,
            trap_chess=traps,
            positions=self._build_position_dtos(player),
            bonds=self._build_bond_dtos(player),
            self_choice=self._build_self_choice_dto(player),
            max_deployment_cnt=_clamp_u8(player.max_deploy_cnt),
            effect_enemies=self._build_effect_enemies(player),
            round_analytics=AutoChessBattlePreparationRoundAnalytics(
                chess_gained=chess_gained,
                coin_cost=_clamp_u8(player.round_gold_spent),
            ),
            effect_status=AutoChessEffectStatus(
                progress_statuses=self._build_effect_progress_statuses(player)
            ),
            battle_special_effects=self._build_battle_special_effects(player),
            player_skill_status=self._build_player_skill_status(player),
        )

    def build_deployment_info(self, player: PlayerState) -> AutoChessBattlePlayerDeploymentInfo:
        equips, traps = self._build_equip_and_trap_dtos(player)
        return AutoChessBattlePlayerDeploymentInfo(
            uid_index=self._wire_uid_index(player.uid_index),
            char_chess=self._build_char_chess_dtos(player),
            equip_chess=equips,
            trap_chess=traps,
            positions=self._build_position_dtos(player),
            bonds=self._build_bond_dtos(player),
        )

    def _build_sp_prepare_info(self) -> AutoChessBattleSpPreparationInfo | None:
        sp: SpPrepareState | None = self.match.sp_prepare_offer
        if sp is None:
            return None
        opts = [
            AutoChessBattleSpPrepareSlot(
                unit_id=str(o.chess_id or o.effect_id or ""),
                slot_id=_clamp_u8(o.slot_id),
                price=_clamp_u8(o.price),
            )
            for o in sp.options
        ]
        queue: list[AutoChessBattleSpPreparePlayer] = []
        order = list(sp.queue_order) if getattr(sp, "queue_order", None) else sorted(self.match.players.keys())
        for idx in order:
            if idx not in self.match.players:
                continue
            picked_slot = -1
            for o in sp.options:
                if o.picked_by == idx:
                    picked_slot = o.slot_id
                    break
            queue.append(AutoChessBattleSpPreparePlayer(uid_index=self._wire_uid_index(idx), choice=_clamp_s8(picked_slot)))
        curr_idx = 0
        for q_i, qp in enumerate(queue):
            if qp.choice < 0:
                curr_idx = q_i
                break
        is_coop = len([p for p in self.match.players.values() if p.alive]) > 1
        return AutoChessBattleSpPreparationInfo(
            options=opts,
            players_queue=queue,
            sp_id=sp.choice_event_id,
            fin_ts=self._phase_end_ts,
            curr_queue_index=_clamp_s8(curr_idx),
            is_coop_selection=is_coop,
        )

    def _build_boss_round_detail(self) -> AutoChessBattleBossRoundInfo | None:
        plan = self.match.round_waves.get(self.match.round_num)
        if plan is None or not plan.is_boss_round or not plan.boss_id:
            return None
        ls = self.match.boss_lockstep
        # Disassembly-verified (DataConverter.Refresh @ 0x180BEFAF0):
        # BossRoundInfo.hp maps directly to BossRoundInfo.playerTotalHp (team's combined HP).
        saved_team_hp = getattr(self.match, "last_boss_team_hp", None)
        if ls is not None:
            team_hp = ls.team_hp
        elif self.match.round_num >= 15 and saved_team_hp is not None:
            team_hp = max(0, int(saved_team_hp))
        else:
            team_hp = sum(p.hp for p in self.match.players.values() if p.alive)
        groups: dict[BossPlayerGroup, list[int]] = {}
        for idx, p in sorted(self.match.players.items()):
            g = self._boss_group_for_player(p)
            groups.setdefault(g, []).append(self._wire_uid_index(idx))
        group_infos = [
            AutoChessBattleBossBattleGroupInfo(group=g, players=plist)
            for g, plist in sorted(groups.items(), key=lambda kv: int(kv[0]))
        ]
        return AutoChessBattleBossRoundInfo(
            is_hidden_boss=(self.match.round_num >= 15),
            boss_id=plan.boss_id,
            hp=_clamp_i16(team_hp),
            group_infos=group_infos,
        )

    def _build_boss_battle_info(
        self,
        *,
        for_group: BossPlayerGroup | None = None,
    ) -> AutoChessBattleBossBattleInfo | None:
        ls = self.match.boss_lockstep
        plan = self.match.round_waves.get(self.match.round_num)
        if ls is None or plan is None:
            return None
        target_group = for_group if for_group is not None else BossPlayerGroup.BOSS_PLAYER_GROUP_1
        enemy_group: list[AutoChessBattleBossEnemyUnitInfo] = []
        total_enemy_cnt = 0
        for e in plan.enemies:
            total_enemy_cnt += len(e.inst_ids)
            enemy_group.append(
                AutoChessBattleBossEnemyUnitInfo(
                    player_group=target_group,
                    enemy_id=e.enemy_key,
                    action_index=_clamp_s8(e.action_index),
                    effect_inst_id=0,
                    inst_id_list=list(e.inst_ids),
                )
            )
        group_players = [
            p
            for _, p in sorted(self.match.players.items())
            if self._boss_group_for_player(p) == target_group
        ]
        if not group_players:
            group_players = [p for _, p in sorted(self.match.players.items())]
        deployments = [self.build_deployment_info(p) for p in group_players]
        return AutoChessBattleBossBattleInfo(
            group=target_group,
            boss_hp=int(ls.cur_hp),
            enemy_count=_clamp_i16(total_enemy_cnt),
            enemy_group=enemy_group,
            players=deployments,
        )

    def _build_self_battle_infos(self) -> list[AutoChessBattleSelfBattleInfo]:
        plan = self.match.round_waves.get(self.match.round_num)
        if plan is None:
            return []
        if self.match.round_num in self._round_self_battle_infos:
            return self._round_self_battle_infos[self.match.round_num]

        # Check if any alive player activates Duck Lord substitution (aceffect_band_16) on non-Boss R5+ rounds
        duck_cfg: dict[str, Any] | None = None
        if not plan.is_boss_round:
            for p in self.match.players.values():
                if not p.alive:
                    continue
                cfg = p.band_state.get("ducklord_config")
                if isinstance(cfg, dict) and cfg.get("active") and self.match.round_num >= int(cfg.get("min_round", 5)):
                    duck_cfg = cfg
                    break

        duck_pool = get_ducklord_enemy_pool(self.match)
        # Uniform match-wide count K in {0, 1, 2} (weights [0.334, 0.333, 0.333]), shared by ALL alive players
        duck_replace_k = 0
        duck_coin_val = 1
        if duck_cfg is not None:
            duck_replace_k = roll_ducklord_replace_count(
                self.match.rng,
                min_count=int(duck_cfg.get("min", 0)),
                max_count=int(duck_cfg.get("max", 2)),
            )
            duck_coin_val = max(1, int(duck_cfg.get("coin", 1)))

        result: list[AutoChessBattleSelfBattleInfo] = []
        for pos_idx, (idx, player) in enumerate(sorted(self.match.players.items())):
            # Always reset per-round generated enemy trackers so rebuilding SelfBattleInfo
            # (e.g. Ready -> Unready -> Ready) never duplicates entries.
            player.band_state["round_duck_inst_ids"] = set()
            player.band_state["round_treasure_entries"] = []

            player_enemy_infos: list[AutoChessSelfBattleEnemyInfo] = []
            for e in plan.enemies:
                if pos_idx == 0:
                    p_inst_ids = list(e.inst_ids)
                else:
                    # Each multiplayer participant needs globally unique enemy inst_ids so
                    # cross-player HELP_BATTLE (联防) escaped/killed tracking never collides.
                    p_inst_ids = [self.match.next_inst_id() for _ in e.inst_ids]
                    for nid in p_inst_ids:
                        plan.inst_id_to_enemy_key[nid] = e.enemy_key
                player_enemy_infos.append(
                    AutoChessSelfBattleEnemyInfo(
                        enemy_id=e.enemy_key,
                        action_index=_clamp_s8(e.action_index),
                        effect_inst_id=0,
                        inst_id_list=p_inst_ids,
                    )
                )

            # 1. Duck Lord (aceffect_band_16) exact last-K slot replacement (1 slot -> 1 bottom-lane Duck Lord).
            # Disassembly-verified (AutoChessLevelEnemyManager._GenerateActionFromEnemyInfo @ 0x180C1F5C0,
            # _GetSpEnemyActionData @ 0x180C205F0, DataConverter.Refresh @ 0x180BEE3B0):
            #   - Passing action_index >= 0 copies originActionDatas[action_index].routeIndex verbatim
            #     (which would send a ground Duck Lord onto a flying or top-lane route!).
            #   - Removing the last K normal slots sorted ascending by action_index and emitting
            #     action_index = -1 (effect_inst_id = 0) sets SelfEnemyInfo.isSpecial = True and routes via
            #     _GetSpEnemyActionData -> ConstData.templateEnemyNormal (enemy_1422_lrsldr = act[0],
            #     route[0] WALK bottom lane row=0, col=8 -> col=0).
            if duck_cfg is not None and player.alive:
                duck_ids: set[int] = player.band_state.setdefault("round_duck_inst_ids", set())
                player.band_state["round_duck_coin"] = duck_coin_val
                if duck_replace_k > 0:
                    normal_indexed = [
                        (pos, ei)
                        for pos, ei in enumerate(player_enemy_infos)
                        if ei.effect_inst_id == 0
                        and ei.action_index >= 0
                        and ei.inst_id_list
                        and ei.enemy_id not in duck_pool
                        and classify_enemy_leak_category(self.match, ei.enemy_id) != "boss"
                    ]
                    normal_indexed.sort(key=lambda pair: (pair[1].action_index, pair[0]))
                    actual_k = min(duck_replace_k, len(normal_indexed))
                    if actual_k > 0:
                        chosen_species = self.match.rng.choice(duck_pool)
                        drop_positions = {pos for pos, _ in normal_indexed[-actual_k:]}
                        player_enemy_infos = [
                            ei for pos, ei in enumerate(player_enemy_infos) if pos not in drop_positions
                        ]
                        new_duck_ids: list[int] = []
                        for _ in range(actual_k):
                            nid = self.match.next_inst_id()
                            new_duck_ids.append(nid)
                            duck_ids.add(nid)
                            plan.inst_id_to_enemy_key[nid] = chosen_species
                        player_enemy_infos.append(
                            AutoChessSelfBattleEnemyInfo(
                                enemy_id=chosen_species,
                                action_index=-1,
                                effect_inst_id=0,
                                inst_id_list=new_duck_ids,
                            )
                        )

            # 2. Append active bounty enemies (action_index=-1 triggers Unity _GetSpEnemyActionData)
            for b in player.active_bounties:
                if not b.enemy_key:
                    continue
                cnt = max(1, int(b.extra.get("kills_remaining", b.counter or 1)))
                new_ids = [self.match.next_inst_id() for _ in range(cnt)]
                b.extra["inst_ids"] = list(new_ids)
                for nid in new_ids:
                    plan.inst_id_to_enemy_key[nid] = b.enemy_key
                player_enemy_infos.append(
                    AutoChessSelfBattleEnemyInfo(
                        enemy_id=b.enemy_key,
                        action_index=-1,
                        effect_inst_id=b.inst_id,
                        inst_id_list=new_ids,
                    )
                )

            # 3. Append pos_effect_enemy (模拟宝藏 enemy_9038_achest) linked via effect_inst_id
            treasure_entries = player.band_state["round_treasure_entries"]
            seen_treasure_eff_ids: set[int] = set()
            for sp in player.battle_special_effects:
                if sp.get("kind") != "pos_effect_enemy":
                    continue
                ekey = str(sp.get("enemy_id") or "enemy_9038_achest")
                eff_inst_id = int(sp.get("effect_inst_id") or 0)
                if eff_inst_id == 0:
                    eff_inst_id = self.match.next_inst_id()
                    sp["effect_inst_id"] = eff_inst_id
                if eff_inst_id in seen_treasure_eff_ids:
                    continue
                seen_treasure_eff_ids.add(eff_inst_id)
                nid = self.match.next_inst_id()
                plan.inst_id_to_enemy_key[nid] = ekey
                treasure_entries.append(
                    {
                        "inst_id": nid,
                        "effect_inst_id": eff_inst_id,
                        "enemy_id": ekey,
                        "coin": int(sp.get("coin", 1)),
                    }
                )
                player_enemy_infos.append(
                    AutoChessSelfBattleEnemyInfo(
                        enemy_id=ekey,
                        action_index=-1,
                        effect_inst_id=eff_inst_id,
                        inst_id_list=[nid],
                    )
                )

            result.append(
                AutoChessBattleSelfBattleInfo(
                    player_index=self._wire_uid_index(idx),
                    enemy_infos=player_enemy_infos,
                )
            )

        self._round_self_battle_infos[self.match.round_num] = result
        return result

    def build_scene_status(self, *, for_uid_index: int | None = None) -> AutoChessBattleSceneStatus:
        st = self.match.state
        prep_list = [
            self.build_preparation_status(p)
            for _, p in sorted(self.match.players.items())
        ]
        sp_info = self._build_sp_prepare_info() if st == GameState.SP_PREPARE else None
        boss_round = self._build_boss_round_detail() if st in (GameState.SP_PREPARE, GameState.PREPARE, GameState.BOSS_BATTLE) else None
        self_battles = self._build_self_battle_infos() if st == GameState.BATTLE else []
        for_group = (
            self._boss_group_for_player(self.match.players[for_uid_index])
            if (for_uid_index is not None and for_uid_index in self.match.players)
            else None
        )
        boss_battle = self._build_boss_battle_info(for_group=for_group) if st == GameState.BOSS_BATTLE else None

        help_info: AutoChessBattleHelpBattleInfo | None = None
        if st == GameState.HELP_BATTLE:
            all_esc = [
                e
                for lst in self._round_escaped.values()
                for e in lst
                if not e.is_token and classify_enemy_leak_category(self.match, e.enemy_id) != "token"
            ]
            defender_ids = (
                list(self._round_help_defenders)
                if self._round_help_defenders
                else [idx for idx, p in sorted(self.match.players.items()) if p.alive][:2]
            )
            help_players = [
                AutoChessBattleHelpBattlePlayerInfo(
                    deployment=self.build_deployment_info(self.match.players[idx]),
                    char_battle_status_list=[
                        AutoChessBattleCharBattleStatus(
                            inst_id=c.inst_id,
                            hp_ratio=_clamp_u8(int(round(c.hp_ratio * 100))),
                            sp_ratio=_clamp_u8(int(round(c.sp_ratio * 100))),
                            respawn_ratio=_clamp_u8(int(round(c.respawn_ratio * 100))),
                        )
                        for c in self.match.players[idx].board_chesses()
                    ],
                )
                for idx in defender_ids
                if idx in self.match.players and self.match.players[idx].alive
            ]
            help_info = AutoChessBattleHelpBattleInfo(
                escaped_enemies=all_esc,
                players=help_players,
            )

        last_res = [
            AutoChessBattlePlayerLastBattleResult(
                uid_index=self._wire_uid_index(idx),
                hp_cost=_clamp_i16(cost),
            )
            for idx, cost in sorted(self._last_battle_hp_cost.items())
        ]

        settle_info: AutoChessBattleSettleInfo | None = None
        if st in (GameState.SETTLE, GameState.END):
            any_alive = any(p.alive for p in self.match.players.values())
            won = bool(any_alive and (any(r.is_dead for r in self._boss_records) or self.match.round_num >= self.match.max_rounds))
            settle_info = AutoChessBattleSettleInfo(
                settle_state=AutoChessSettleStateType.SUCCESS if won else AutoChessSettleStateType.FAILED,
                boss_records=list(self._boss_records),
            )

        global_fx = [
            AutoChessBattleSpecialEffect(effect_id=eid, effect_param=0)
            for eid in self.match.global_effects
        ]

        ob_wire = -1
        if for_uid_index is not None and for_uid_index in self._observing:
            ob_wire = self._wire_uid_index(self._observing[for_uid_index])

        return AutoChessBattleSceneStatus(
            ob_uid_index=ob_wire,
            state=AutoChessGameStateType(int(st)),
            round=_clamp_u8(max(1, self.match.round_num)),
            force_end_ts=self._phase_end_ts,
            runtime_players=self.build_runtime_players(),
            round_enemies=list(self._raw_round_enemies),
            special_preparation=sp_info,
            preparation_status=prep_list,
            boss_round_detail=boss_round,
            self_battle_infos=self_battles,
            help_battle_info=help_info,
            boss_battle_info=boss_battle,
            last_battle_result=last_res,
            settle_battle_result=settle_info,
            global_battle_effects=global_fx,
        )

    def build_all_state_sync(self, uid_index: int = 0) -> AllStateSyncDn:
        return AllStateSyncDn(
            all_state_sync_data=AutoChessBattleAllStateSyncData(
                mode_id=self.match.mode_id,
                stage_id=self.match.stage_id,
                boss_id=self.match.boss_id,
                hidden_boss_id=self.match.hidden_boss_id or "",
                stage_seed=int(self.match.seed),
                uid_index=self._wire_uid_index(uid_index),
                banned_bonds=list(self.match.banned_bond_ids),
                static_players=self.build_static_players(),
                scene_detail=self.build_scene_status(for_uid_index=uid_index),
                enemy_types=list(self.enemy_types),
            )
        )

    # ------------------------------------------------------------------
    # Client message dispatcher (ALL inbound MsgIds)
    # ------------------------------------------------------------------

    def handle_message(
        self,
        msg_id: int,
        msg: Any,
        *,
        req_id: int | None = None,
        client_uid: str | None = None,
    ) -> list[OutboundPacket]:
        mid = MsgId(int(msg_id))
        uid_index = self._resolve_uid_index(client_uid)
        player = self.match.players[uid_index]
        out: list[OutboundPacket] = []

        if mid == MsgId.HEART_BEAT:
            assert isinstance(msg, HeartBeatUp)
            out.append(OutboundPacket(MsgId.HEART_BEAT_RET, HeartBeatDn(seq=msg.seq, time=msg.time)))
            return out

        if mid == MsgId.COMMON_JOIN_UP:
            assert isinstance(msg, CommonJoinUp)
            join_uid = msg.uid or self.config.player_uid
            expected_token = str(self.config.server_token or "")
            if expected_token and not secrets.compare_digest(str(msg.svr_token or ""), expected_token):
                self._record_audit("C->S", mid, f"join rejected (invalid_token) uid={join_uid}")
                out.append(
                    OutboundPacket(
                        MsgId.COMMON_JOIN_DN,
                        CommonJoinDn(
                            svr_time=self.now_ts(),
                            ret_code=CommonProtocolRetCode.SCENE_JOIN_FAILED,
                            reason="invalid_token",
                        ),
                    )
                )
                return out
            claimed_idx = self._claim_slot_for_join(join_uid)
            if claimed_idx is None:
                self._record_audit("C->S", mid, f"join rejected (room_full) uid={join_uid}")
                out.append(
                    OutboundPacket(
                        MsgId.COMMON_JOIN_DN,
                        CommonJoinDn(
                            svr_time=self.now_ts(),
                            ret_code=CommonProtocolRetCode.TEAM_FULL,
                            reason="room_full",
                        ),
                    )
                )
                return out
            uid_index = claimed_idx
            self._connected_uids[join_uid] = uid_index
            self._online_uid_indices.add(uid_index)
            self._record_audit("C->S", mid, f"join uid={join_uid} slot={uid_index} svr_id={msg.svr_id}")
            out.append(
                OutboundPacket(
                    MsgId.COMMON_JOIN_DN,
                    CommonJoinDn(
                        svr_time=self.now_ts(),
                        ret_code=CommonProtocolRetCode.OK,
                        reason="",
                    ),
                    target_uid_index=uid_index,
                )
            )
            out.append(
                OutboundPacket(
                    MsgId.ALL_STATE_SYNC_DN,
                    self.build_all_state_sync(uid_index),
                    target_uid_index=uid_index,
                )
            )
            if len(self.match.players) > 1:
                out.append(
                    OutboundPacket(
                        MsgId.PLAYER_STATUS_DN,
                        PlayerStatusDn(player_status=self.build_runtime_players()),
                        broadcast=True,
                    )
                )
            self._record_audit("S->C", MsgId.ALL_STATE_SYNC_DN, f"sync slot={uid_index} stage={self.match.stage_id} mode={self.match.mode_id}")
            return out

        if mid == MsgId.LOADING_READY_UP:
            assert isinstance(msg, LoadingReadyUp)
            self._loading_ready.add(uid_index)
            incoming_raw = list(msg.round_enemies)
            specs: list[RoundEnemySpec] = []
            if incoming_raw and (incoming_raw != self._raw_round_enemies or not self.match.round_waves):
                self._raw_round_enemies = incoming_raw
                specs = [
                    RoundEnemySpec(
                        enemy_type=e.enemy_type,
                        enemy_key=e.enemy_key,
                        action_index=e.action_index,
                        count=e.count,
                        round_num=e.round,
                    )
                    for e in incoming_raw
                ]
                ingest_round_enemies(self.match, specs)
            total_players = len(self.match.players)
            total_enemy_units = sum(s.count for s in specs)
            self._record_audit("C->S", mid, f"loading_ready p={uid_index} ready={len(self._loading_ready)}/{total_players} enemies={len(specs)} total={total_enemy_units}")
            if self.match.state == GameState.LOADING:
                if len(self._loading_ready) >= total_players:
                    self._enter_round_prep(1)
                    out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status()), broadcast=True))
                    self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"enter R1 {self.match.state.name}")
                else:
                    out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players()), broadcast=True))
            return out

        if mid == MsgId.SP_PREPARATION_PICK_UP:
            assert isinstance(msg, SpPreparationPickUp)
            res = pick_sp_prepare_choice(self.match, player, msg.slot_id)
            self._record_audit("C->S", mid, f"sp_pick p={uid_index} slot={msg.slot_id} ok={res.ok} eff={res.effect_id or res.chess_id}")
            sp: SpPrepareState | None = self.match.sp_prepare_offer
            next_q_idx = 0
            if sp is not None:
                order = list(sp.queue_order) if getattr(sp, "queue_order", None) else sorted(self.match.players.keys())
                next_q_idx = len(order)
                for q_i, q_uid in enumerate(order):
                    if q_uid not in sp.picked_players:
                        next_q_idx = q_i
                        break
            out.append(
                OutboundPacket(
                    MsgId.SP_PREPARATION_PICK_DN,
                    SpPreparationPickDn(
                        update_info=AutoAutoChessBattleSpPreparationUpdateInfo(
                            player_choice=AutoChessBattleSpPreparePlayer(
                                uid_index=self._wire_uid_index(uid_index),
                                choice=_clamp_s8(msg.slot_id if res.ok else -1),
                            ),
                            fin_ts=self._phase_end_ts,
                            curr_queue_index=_clamp_s8(next_q_idx),
                        )
                    ),
                    broadcast=True,
                )
            )
            alive_ids = {idx for idx, p in self.match.players.items() if p.alive}
            if sp is not None and alive_ids.issubset(sp.picked_players):
                self.match.state = GameState.PREPARE
                self.match.sp_prepare_offer = None
                self._phase_end_ts = self.now_ts() + self.config.prep_duration_sec
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status()), broadcast=True))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"R{self.match.round_num} SP_PREPARE -> PREPARE")
            else:
                out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
                out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.SHOP_REFRESH_UP:
            if self._is_in_special_recruit(player):
                self._record_audit("C->S", mid, "shop_refresh rejected: special_recruit_active")
                out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
                return out
            refresh_shop(self.match, player, free=False, is_round_auto=False)
            self._refresh_seq[uid_index] = (self._refresh_seq.get(uid_index, 0) + 1) & 0xFF
            self._record_audit("C->S", mid, f"shop_refresh gold={player.gold} free_rem={player.free_refresh_count}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
            return out

        if mid == MsgId.SHOP_BUY_CHESS_UP:
            assert isinstance(msg, ShopBuyChessUp)
            if msg.is_special and player.pending_choices:
                front_offer = player.pending_choices[0]
                if front_offer.offer_kind in ("comb", "buff"):
                    player.special_shop_slots = list(front_offer.options)
            res = buy_chess(self.match, player, msg.slot_id, is_special=msg.is_special)
            self._record_audit("C->S", mid, f"buy slot={msg.slot_id} sp={msg.is_special} ok={res.ok} err={res.error} gold={player.gold}")
            code = PreparationStatusRespRetCode.SUC if res.ok else PreparationStatusRespRetCode.FAIL
            out.append(
                OutboundPacket(
                    MsgId.PREPARATION_STATUS_RESP,
                    PreparationStatusResp(
                        code=code,
                        preparation_status=self.build_preparation_status(player),
                    ),
                    req_id=req_id if req_id is not None else 0,
                    target_uid_index=uid_index,
                )
            )
            out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.SHOP_FROZE_UP:
            assert isinstance(msg, ShopFrozeUp)
            if self._is_in_special_recruit(player):
                self._record_audit("C->S", mid, f"shop_freeze={msg.is_frozen} rejected: special_recruit_active")
                out.append(OutboundPacket(MsgId.SHOP_FROZE_DN, ShopFrozeDn(uid_idx=_clamp_s8(self._wire_uid_index(uid_index)), is_frozen=player.shop_frozen)))
                out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
                return out
            toggle_freeze(player, msg.is_frozen)
            self._record_audit("C->S", mid, f"shop_freeze={msg.is_frozen}")
            out.append(OutboundPacket(MsgId.SHOP_FROZE_DN, ShopFrozeDn(uid_idx=_clamp_s8(self._wire_uid_index(uid_index)), is_frozen=player.shop_frozen)))
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
            return out

        if mid == MsgId.SHOP_UPGRADE_UP:
            ok = upgrade_shop(self.match, player)
            self._record_audit("C->S", mid, f"shop_upgrade ok={ok} lv={player.shop_level} gold={player.gold}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
            out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
            return out

        if mid == MsgId.USE_EQUIP_UP:
            assert isinstance(msg, UseEquipUp)
            replaced = msg.unload_inst_id if (msg.is_change_equip and msg.unload_inst_id != 0) else None
            ev = equip_item(
                self.match,
                player,
                msg.equip_chess_inst_id,
                msg.char_chess_inst_id,
                replaced_equip_inst_id=replaced,
            )
            self._record_audit("C->S", mid, f"use_equip eq={msg.equip_chess_inst_id} -> char={msg.char_chess_inst_id} ok={ev.ok} err={ev.error}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
            out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.DESTROY_CHESS_UP:
            assert isinstance(msg, DestroyChessUp)
            res = sell_chess(self.match, player, msg.chess_inst_id)
            self._record_audit("C->S", mid, f"sell inst={msg.chess_inst_id} ok={res.ok} delta={res.gold_delta} gold={player.gold}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
            out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.CHANGE_POSITION_UP:
            assert isinstance(msg, ChangePositionUp)
            self._apply_position_updates(player, msg.unit_position_info)
            recalculate_bonds(self.match, player)
            self._record_audit("C->S", mid, f"change_pos units={len(msg.unit_position_info)} deployed={player.deploy_count()}")
            out.append(
                OutboundPacket(
                    MsgId.CHANGE_POSITION_DN,
                    ChangePositionDn(
                        board_status=AutoChessBattleBoardStatus(
                            uid_index=self._wire_uid_index(uid_index),
                            positions=self._build_position_dtos(player),
                            updated_bonds=self._build_bond_dtos(player),
                        )
                    ),
                    target_uid_index=uid_index,
                )
            )
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
            out.extend(self._observer_sync_packets(uid_index, include_position=True))
            return out

        if mid == MsgId.SELF_CHOICE_PICK_UP:
            assert isinstance(msg, SelfChoicePickUp)
            res = resolve_self_choice(self.match, player, msg.slot_id)
            self._record_audit("C->S", mid, f"self_choice slot={msg.slot_id} ok={res.ok} err={res.error}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
            out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.USE_MAGIC_UP:
            assert isinstance(msg, UseMagicUp)
            magic_grid_pos: tuple[int, int] | None = None
            raw_pos = getattr(msg, "position", None)
            if raw_pos is not None:
                pos_type, gpos, _ = decode_pos(int(raw_pos), is_equip=True)
                if pos_type == PositionType.BOARD:
                    magic_grid_pos = gpos
            if msg.unit_position_info:
                for u in msg.unit_position_info:
                    if u.inst_id == msg.inst_id:
                        pos_type, gpos, _ = decode_pos(u.position, is_equip=True)
                        if pos_type == PositionType.BOARD:
                            magic_grid_pos = gpos
                self._apply_position_updates(player, msg.unit_position_info)
            res = use_magic(self.match, player, msg.inst_id, grid_pos=magic_grid_pos)
            self._record_audit("C->S", mid, f"use_magic inst={msg.inst_id} pos={magic_grid_pos} ok={res.ok} err={res.error}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player)), target_uid_index=uid_index))
            out.extend(self._observer_sync_packets(uid_index))
            return out

        if mid == MsgId.USE_PLAYER_SKILL_UP:
            assert isinstance(msg, UsePlayerSkillUp)
            sk = player.player_skill
            sk_spec = self.catalog.skills.get(sk.effect_id) if sk is not None else None
            if (
                self._is_in_special_recruit(player)
                and sk_spec is not None
                and getattr(sk_spec, "is_unusable_at_special_recruit", False)
            ):
                self._record_audit("C->S", mid, f"use_skill rejected: unusable_at_special_recruit skill={sk.effect_id}")
                out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
                out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
                return out
            res = use_player_skill(self.match, player, msg.target_type, msg.int_params)
            self._record_audit("C->S", mid, f"use_skill target={msg.target_type} params={msg.int_params} ok={res.ok} err={res.error}")
            out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
            out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
            return out

        if mid == MsgId.PREPARATION_READY_UP:
            assert isinstance(msg, PreparationReadyUp)
            player.ready = (msg.ready_type == AutoChessBattlePreparationReadyType.READY)
            self._record_audit("C->S", mid, f"prep_ready={player.ready}")
            out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
            alive_players = [p for p in self.match.players.values() if p.alive]
            if alive_players and all(p.ready for p in alive_players) and self.match.state == GameState.PREPARE:
                self._round_escaped.clear()
                self._round_self_finished.clear()
                self._round_help_finished.clear()
                self._round_help_participants.clear()
                self._round_help_defenders.clear()
                self._round_leaked_by_player.clear()
                self._help_escaped_inst_ids.clear()
                self._help_escaped_infos.clear()
                self._help_killed_inst_ids.clear()
                self._round_self_battle_infos.pop(self.match.round_num, None)
                self._boss_finish_emitted = False
                next_state = finish_prep_round(self.match)
                if next_state == GameState.BOSS_BATTLE:
                    t_info = self.catalog.get_turn_info(self.match.mode_id, self.match.round_num)
                    reduce_sec = t_info.boss_turn_hp_reduce_time if t_info.boss_turn_hp_reduce_time > 0 else 150
                    dur = 120 + reduce_sec
                else:
                    dur = self.config.battle_duration_sec
                self._phase_end_ts = self.now_ts() + dur
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"R{self.match.round_num} PREPARE -> {next_state.name}")
            return out

        if mid == MsgId.SELF_BATTLE_KILL_ENEMY_UP:
            assert isinstance(msg, SelfBattleKillEnemyUp)
            plan = self.match.round_waves.get(self.match.round_num)
            eid = msg.record.enemy_inst_id
            ekey = plan.inst_id_to_enemy_key.get(eid, "") if plan else ""
            gained = on_kill_enemy(self.match, player, ekey, enemy_inst_id=eid)
            self._record_audit("C->S", mid, f"kill inst={eid} key={ekey} gold+={gained}")
            if gained > 0:
                out.append(OutboundPacket(MsgId.PREPARATION_STATUS_DN, PreparationStatusDn(preparation_status=self.build_preparation_status(player))))
            return out

        if mid == MsgId.SELF_BATTLE_ENEMY_ESCAPE_UP:
            assert isinstance(msg, SelfBattleEnemyEscapeUp)
            plan = self.match.round_waves.get(self.match.round_num)
            ekey = plan.inst_id_to_enemy_key.get(msg.enemy_inst_id, "") if plan else ""
            player.round_escaped_enemies.append(msg.enemy_inst_id)
            esc_list = self._round_escaped.setdefault(uid_index, [])
            if not any(e.enemy_inst_id == msg.enemy_inst_id for e in esc_list):
                esc_list.append(
                    AutoChessBattleEscapedEnemyInfo(
                        owner_player_index=self._wire_uid_index(uid_index),
                        enemy_id=ekey,
                        enemy_inst_id=msg.enemy_inst_id,
                        is_token=msg.is_token,
                        is_special=self._is_special_enemy_inst(player, msg.enemy_inst_id),
                    )
                )
            self._record_audit("C->S", mid, f"escape inst={msg.enemy_inst_id} key={ekey} token={msg.is_token}")
            return out

        if mid == MsgId.SELF_BATTLE_ADD_BOND_UP:
            assert isinstance(msg, SelfBattleAddBondUp)
            for info in msg.bond_add_infos:
                bspec = self.catalog.bond_by_identifier.get(info.bond_identifier)
                if bspec is not None:
                    add_bond_layer(
                        self.match,
                        player,
                        bspec.bond_id,
                        info.add_count,
                        temporary=info.is_temp,
                        require_active=False,
                    )
            self._record_audit("C->S", mid, f"battle_add_bond count={len(msg.bond_add_infos)}")
            return out

        if mid == MsgId.SELF_BATTLE_INFO_UP:
            assert isinstance(msg, SelfBattleInfoUp)
            for st_item in msg.char_battle_status_list:
                ch = player.chesses.get(st_item.inst_id)
                if ch is not None:
                    ch.hp_ratio = st_item.hp_ratio / 100.0
                    ch.sp_ratio = st_item.sp_ratio / 100.0
                    ch.respawn_ratio = st_item.respawn_ratio / 100.0
            return out

        if mid == MsgId.SELF_BATTLE_FINISH_UP:
            assert isinstance(msg, SelfBattleFinishUp)
            if self.match.state != GameState.BATTLE or (msg.round > 0 and msg.round != self.match.round_num):
                self._record_audit("C->S", mid, f"self_battle_finish ignored stale p={uid_index} msg_R={msg.round} cur={self.match.state.name}/R{self.match.round_num}")
                return out
            if uid_index in self._round_self_finished:
                out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
                return out

            plan = self.match.round_waves.get(self.match.round_num)
            esc_list = self._round_escaped.setdefault(uid_index, [])
            recorded_esc_ids = {e.enemy_inst_id for e in esc_list}
            token_inst_ids = set(msg.escaped_token_inst_ids) | {
                e.enemy_inst_id for e in esc_list if e.is_token
            }
            leaked_keys: list[str] = []
            for eid in msg.escaped_inst_ids:
                if eid in token_inst_ids:
                    leaked_keys.append(self.catalog.const_data.template_enemy_token)
                else:
                    ekey = plan.inst_id_to_enemy_key.get(eid, "enemy_normal") if plan else "enemy_normal"
                    leaked_keys.append(ekey)
                    if eid not in recorded_esc_ids:
                        is_tok_cat = classify_enemy_leak_category(self.match, ekey) == "token"
                        esc_list.append(
                            AutoChessBattleEscapedEnemyInfo(
                                owner_player_index=self._wire_uid_index(uid_index),
                                enemy_id=ekey,
                                enemy_inst_id=eid,
                                is_token=is_tok_cat,
                                is_special=self._is_special_enemy_inst(player, eid),
                            )
                        )
                        recorded_esc_ids.add(eid)

            for st_item in msg.char_battle_status_list:
                ch = player.chesses.get(st_item.inst_id)
                if ch is not None:
                    ch.hp_ratio = st_item.hp_ratio / 100.0
                    ch.sp_ratio = st_item.sp_ratio / 100.0
                    ch.respawn_ratio = st_item.respawn_ratio / 100.0
            alive_chars = sum(1 for st_item in msg.char_battle_status_list if st_item.hp_ratio > 0)
            non_token_leaks = [
                k for k in leaked_keys if classify_enemy_leak_category(self.match, k) != "token"
            ]

            alive_players = [p for p in self.match.players.values() if p.alive]
            is_multi_alive = len(alive_players) > 1

            # Solo (1 alive player): deduct leak HP immediately and advance/settle
            if not is_multi_alive:
                was_alive = player.alive
                fin_res = on_self_battle_finish(
                    self.match,
                    player,
                    win=(len(non_token_leaks) == 0),
                    leaked_enemies=leaked_keys,
                    alive_char_count=alive_chars if msg.char_battle_status_list else None,
                    escaped_inst_ids=msg.escaped_inst_ids,
                    defer_leak_hp=False,
                )
                self._round_self_finished.add(uid_index)
                self._last_battle_hp_cost = {uid_index: int(fin_res["hp_loss"])}
                if was_alive and not player.alive:
                    _release_dead_player_pools_safe(self.match, player)
                self._record_audit(
                    "C->S",
                    mid,
                    f"self_battle_finish R{msg.round} leaks={len(leaked_keys)} hp_loss={fin_res['hp_loss']} hp={player.hp}",
                )
                if not player.alive or self.match.round_num >= self.match.max_rounds:
                    self.match.state = GameState.SETTLE
                    self._phase_end_ts = self.now_ts() + 60
                    out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                    self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"SETTLE alive={player.alive}")
                else:
                    self._enter_round_prep(self.match.round_num + 1)
                    out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                    self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"advance -> R{self.match.round_num} {self.match.state.name}")
                return out

            # Multiplayer (>1 alive players): defer leak HP until HELP_BATTLE resolves, and wait for barrier
            fin_res = on_self_battle_finish(
                self.match,
                player,
                win=(len(non_token_leaks) == 0),
                leaked_enemies=leaked_keys,
                alive_char_count=alive_chars if msg.char_battle_status_list else None,
                escaped_inst_ids=msg.escaped_inst_ids,
                defer_leak_hp=True,
            )
            self._round_leaked_by_player[uid_index] = list(leaked_keys)
            self._round_self_finished.add(uid_index)
            self._record_audit(
                "C->S",
                mid,
                f"self_battle_finish(multi) p={uid_index} R{msg.round} leaks={len(non_token_leaks)} done={len(self._round_self_finished)}/{len(alive_players)}",
            )

            alive_ids = {p.uid_index for p in alive_players}
            if not alive_ids.issubset(self._round_self_finished):
                out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
                return out

            # Barrier reached: check whether HELP_BATTLE is needed
            non_token_escaped = [
                e
                for lst in self._round_escaped.values()
                for e in lst
                if not e.is_token and classify_enemy_leak_category(self.match, e.enemy_id) != "token"
            ]
            leaker_ids = {self._internal_uid_index(e.owner_player_index) for e in non_token_escaped}
            perfect_clear_ids = alive_ids - leaker_ids

            if non_token_escaped and len(perfect_clear_ids) > 0:
                self.match.state = GameState.HELP_BATTLE
                self._round_help_finished.clear()
                # Up to 2 perfect-clear teammates randomly selected & ordered into front/back defense zones
                perfect_list = sorted(perfect_clear_ids)
                selected_defenders = self.match.rng.sample(perfect_list, min(2, len(perfect_list)))
                self._round_help_defenders = list(selected_defenders)
                self._round_help_participants = set(selected_defenders)
                self._help_escaped_inst_ids.clear()
                self._help_escaped_infos.clear()
                self._help_killed_inst_ids.clear()
                self._phase_end_ts = self.now_ts() + self.config.battle_duration_sec
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit(
                    "S->C",
                    MsgId.CHANGE_STATUS_DN,
                    f"R{self.match.round_num} BATTLE -> HELP_BATTLE escaped={len(non_token_escaped)} defenders={selected_defenders}",
                )
                return out

            # No HELP_BATTLE (either zero leaks across room or every alive player leaked):
            # settle deferred leak HP directly now
            self._last_battle_hp_cost = {}
            for p_idx in sorted(alive_ids):
                p_obj = self.match.players[p_idx]
                p_leaks = self._round_leaked_by_player.get(p_idx, ())
                hp_loss = compute_leak_hp_damage(self.match, p_leaks)
                was_alive = p_obj.alive
                if hp_loss > 0:
                    p_obj.hp = max(0, p_obj.hp - hp_loss)
                    p_obj.last_hp_loss = hp_loss
                    p_obj.alive = p_obj.hp > 0
                    on_band_event(self.match, p_obj, "PLAYER_HP_LOST", {"hp_loss": hp_loss})
                    if was_alive and not p_obj.alive:
                        _release_dead_player_pools_safe(self.match, p_obj)
                self._last_battle_hp_cost[p_idx] = hp_loss

            any_alive = any(p.alive for p in self.match.players.values())
            if not any_alive or self.match.round_num >= self.match.max_rounds:
                self.match.state = GameState.SETTLE
                self._phase_end_ts = self.now_ts() + 60
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"SETTLE any_alive={any_alive}")
            else:
                self._enter_round_prep(self.match.round_num + 1)
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"advance -> R{self.match.round_num} {self.match.state.name}")
            return out

        if mid == MsgId.HELP_BATTLE_KILL_ENEMY_UP:
            assert isinstance(msg, HelpBattleKillEnemyUp)
            if msg.enemy_inst_id in self._help_killed_inst_ids:
                return out
            self._help_killed_inst_ids.add(msg.enemy_inst_id)

            killer = player
            if msg.killed_by_player > 0:
                cand_idx = msg.killed_by_player - 1
                if cand_idx in self.match.players:
                    killer = self.match.players[cand_idx]

            esc_lookup = {
                e.enemy_inst_id: e for lst in self._round_escaped.values() for e in lst
            }
            esc_info = esc_lookup.get(msg.enemy_inst_id)
            owner_p = (
                self.match.players.get(self._internal_uid_index(esc_info.owner_player_index))
                if esc_info is not None
                else None
            )
            ekey = esc_info.enemy_id if esc_info is not None else ""
            gained = on_help_battle_kill_enemy(
                self.match,
                killer,
                msg.enemy_inst_id,
                enemy_key=ekey,
                owner_player=owner_p,
            )
            self._record_audit(
                "C->S",
                mid,
                f"help_kill inst={msg.enemy_inst_id} killer={killer.uid_index} gold+={gained}",
            )
            if gained > 0:
                out.append(
                    OutboundPacket(
                        MsgId.PREPARATION_STATUS_DN,
                        PreparationStatusDn(preparation_status=self.build_preparation_status(killer)),
                        target_uid_index=killer.uid_index,
                    )
                )
            return out

        if mid == MsgId.HELP_BATTLE_ENEMY_ESCAPE_UP:
            assert isinstance(msg, HelpBattleEnemyEscapeUp)
            if not msg.is_token:
                self._help_escaped_inst_ids.add(msg.enemy_inst_id)
                for lst in self._round_escaped.values():
                    for e in lst:
                        if e.enemy_inst_id == msg.enemy_inst_id:
                            self._help_escaped_infos[msg.enemy_inst_id] = e
                            break
            self._record_audit("C->S", mid, f"help_escape inst={msg.enemy_inst_id} token={msg.is_token}")
            return out

        if mid == MsgId.HELP_BATTLE_FINISH_UP:
            assert isinstance(msg, HelpBattleFinishUp)
            if self.match.state != GameState.HELP_BATTLE or (msg.round > 0 and msg.round != self.match.round_num):
                self._record_audit("C->S", mid, f"help_battle_finish ignored stale p={uid_index} msg_R={msg.round} cur={self.match.state.name}/R{self.match.round_num}")
                return out
            if uid_index in self._round_help_finished:
                out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
                return out

            esc_lookup = {
                e.enemy_inst_id: e for lst in self._round_escaped.values() for e in lst
            }
            # Credit any uncredited kill_infos included in HelpBattleFinishUp
            for ki in msg.kill_infos:
                keid = ki.killed_enemy_info.enemy_inst_id
                if keid in self._help_killed_inst_ids:
                    continue
                self._help_killed_inst_ids.add(keid)
                killer = player
                if ki.killed_by_player > 0 and (ki.killed_by_player - 1) in self.match.players:
                    killer = self.match.players[ki.killed_by_player - 1]
                owner_p = self.match.players.get(
                    self._internal_uid_index(ki.killed_enemy_info.owner_player_index)
                )
                on_help_battle_kill_enemy(
                    self.match,
                    killer,
                    keid,
                    enemy_key=ki.killed_enemy_info.enemy_id,
                    owner_player=owner_p,
                )

            # Record any still-escaped non-token enemies reported on HelpBattleFinishUp
            for esc_e in msg.escaped_enemies:
                if esc_e.is_token or classify_enemy_leak_category(self.match, esc_e.enemy_id) == "token":
                    continue
                self._help_escaped_inst_ids.add(esc_e.enemy_inst_id)
                self._help_escaped_infos[esc_e.enemy_inst_id] = esc_e

            self._round_help_finished.add(uid_index)
            expected = self._round_help_participants or {
                idx for idx, p in self.match.players.items() if p.alive
            }
            self._record_audit(
                "C->S",
                mid,
                f"help_battle_finish p={uid_index} R{msg.round} done={len(self._round_help_finished)}/{len(expected)}",
            )
            if not expected.issubset(self._round_help_finished):
                out.append(OutboundPacket(MsgId.PLAYER_STATUS_DN, PlayerStatusDn(player_status=self.build_runtime_players())))
                return out

            # All participating players finished HELP_BATTLE: deduct 1 HP per still-escaped non-token enemy
            # from its owner_player_index (capped at CostPlayerHpLimit = 10 per player per round)
            escaped_counts: dict[int, int] = {}
            for eid in sorted(self._help_escaped_inst_ids):
                info = self._help_escaped_infos.get(eid) or esc_lookup.get(eid)
                if info is None or info.is_token:
                    continue
                if classify_enemy_leak_category(self.match, info.enemy_id) == "token":
                    continue
                owner_idx = self._internal_uid_index(info.owner_player_index)
                escaped_counts[owner_idx] = escaped_counts.get(owner_idx, 0) + 1

            bal = self.catalog.balance
            god_mode = bool(bal.sandbox.enabled and bal.sandbox.god_mode_no_hp_loss)
            hp_cap = min(self.catalog.const_data.cost_player_hp_limit, bal.leak_hp_cap)
            self._last_battle_hp_cost = {}
            for p_idx in sorted(self.match.players.keys()):
                p_obj = self.match.players[p_idx]
                raw_cnt = escaped_counts.get(p_idx, 0)
                hp_loss = 0 if god_mode else min(raw_cnt, hp_cap)
                was_alive = p_obj.alive
                if p_obj.alive and hp_loss > 0:
                    p_obj.hp = max(0, p_obj.hp - hp_loss)
                    p_obj.last_hp_loss = hp_loss
                    p_obj.alive = p_obj.hp > 0
                    on_band_event(self.match, p_obj, "PLAYER_HP_LOST", {"hp_loss": hp_loss})
                    if was_alive and not p_obj.alive:
                        _release_dead_player_pools_safe(self.match, p_obj)
                self._last_battle_hp_cost[p_idx] = hp_loss

            any_alive = any(p.alive for p in self.match.players.values())
            if not any_alive or self.match.round_num >= self.match.max_rounds:
                self.match.state = GameState.SETTLE
                self._phase_end_ts = self.now_ts() + 60
            else:
                self._enter_round_prep(self.match.round_num + 1)
            out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
            return out

        if mid == MsgId.ACTION_UP:
            assert isinstance(msg, ActionUp)
            ls = self.match.boss_lockstep
            if ls is not None:
                group_val = int(self._boss_group_for_player(player))
                for act in msg.actions:
                    queue_boss_action(
                        ls,
                        msg.seq,
                        self._internal_uid_index(msg.uid_index),
                        int(act.operate),
                        act.param_list,
                        player_group=group_val,
                    )
                self._record_audit("C->S", mid, f"boss_action seq={msg.seq} ops={[int(a.operate) for a in msg.actions]}")
            return out

        if mid == MsgId.HISTORY_UP:
            assert isinstance(msg, HistoryUp)
            ls = self.match.boss_lockstep
            steps: list[AutoChessBattleStepData] = []
            if ls is not None:
                for f in get_boss_history_since(ls, msg.seq):
                    steps.append(self._to_wire_step(f))
            out.append(OutboundPacket(MsgId.HISTORY_DN, HistoryDn(steps=steps)))
            return out

        if mid == MsgId.PAUSE_UP:
            if self.match.state != GameState.PAUSE:
                self._paused_from_state = self.match.state
                self._paused_at_ts = self.now_ts()
                self.match.state = GameState.PAUSE
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
            return out

        if mid == MsgId.RESUME_UP:
            if self.match.state == GameState.PAUSE and self._paused_from_state is not None:
                if self._paused_at_ts is not None:
                    self._phase_end_ts += max(0, self.now_ts() - self._paused_at_ts)
                    self._paused_at_ts = None
                self.match.state = self._paused_from_state
                self._paused_from_state = None
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
            return out

        if mid == MsgId.QUICK_VIEW_UP:
            contents = [
                AutoChessBattleQuickViewContent(
                    uid_index=_clamp_s8(self._wire_uid_index(idx)),
                    char_chess=self._build_char_chess_dtos(p),
                    equip_chess=self._build_equip_and_trap_dtos(p)[0],
                    bonds=self._build_bond_dtos(p),
                )
                for idx, p in sorted(self.match.players.items())
            ]
            out.append(OutboundPacket(MsgId.QUICK_VIEW_DN, QuickViewDn(view_contents=contents)))
            return out

        if mid == MsgId.DEAD_AUTO_OB_UP:
            alive_teammates = [
                idx for idx, p in sorted(self.match.players.items()) if p.alive and idx != uid_index
            ]
            target_idx = alive_teammates[0] if alive_teammates else uid_index
            target_player = self.match.players[target_idx]
            if target_idx != uid_index:
                self._observing[uid_index] = target_idx
            out.append(
                OutboundPacket(
                    MsgId.DEAD_AUTO_OB_DN,
                    DeadAutoObDn(
                        ob_index=self._wire_uid_index(target_idx),
                        state=AutoChessGameStateType(int(self.match.state)),
                        preparation=self.build_preparation_status(target_player),
                    ),
                    req_id=req_id if req_id is not None else 0,
                    target_uid_index=uid_index,
                )
            )
            return out

        if mid == MsgId.OBSERVE_UP:
            assert isinstance(msg, ObserveUp)
            target_idx = self._internal_uid_index(msg.ob_index)
            if target_idx in self.match.players:
                self._observing[uid_index] = target_idx
                target_player = self.match.players[target_idx]
                self._record_audit("C->S", mid, f"observe p={uid_index} -> target={target_idx}")
                out.append(
                    OutboundPacket(
                        MsgId.PREPARATION_STATUS_DN,
                        PreparationStatusDn(preparation_status=self.build_preparation_status(target_player)),
                        target_uid_index=uid_index,
                    )
                )
            return out

        if mid == MsgId.CANCEL_OBSERVE_UP:
            self._observing.pop(uid_index, None)
            self._record_audit("C->S", mid, f"cancel_observe p={uid_index}")
            return out

        if mid == MsgId.SETTLE_LIKE_UP:
            assert isinstance(msg, SettleLikeUp)
            out.append(OutboundPacket(MsgId.SETTLE_LIKE_DN, SettleLikeDn(uid=msg.uid)))
            return out

        if mid == MsgId.CHAT_REQ:
            assert isinstance(msg, ChatReqUp)
            out.append(
                OutboundPacket(
                    MsgId.CHAT_DN,
                    ChatDn(body=AutoChessChatData(uid=player.uid, emoji_group=msg.emoji_group, emoji_id=msg.emoji_id)),
                )
            )
            return out

        if mid == MsgId.BROADCAST_UP:
            assert isinstance(msg, BroadcastUp)
            b_code = self.catalog.broadcast_id_codes.get(msg.broadcast_id, 0)
            if b_code == 0 and isinstance(msg.broadcast_id, str) and msg.broadcast_id.isdigit():
                b_code = int(msg.broadcast_id)
            raw_int_params = getattr(msg, "int_params", None)
            int_params = [int(x) for x in raw_int_params] if raw_int_params else []
            out.append(
                OutboundPacket(
                    MsgId.BROADCAST_DN,
                    BroadcastDn(
                        body=AutoChessBroadcast(
                            u_idx=_clamp_u8(msg.u_idx),
                            broadcast_id_code=_clamp_i16(b_code),
                            str_params=list(msg.str_params),
                            int_params=int_params,
                        )
                    ),
                )
            )
            return out

        if mid == MsgId.QUIT_UP:
            self._record_audit("C->S", mid, f"quit_up p={uid_index}")
            other_alive = [p for idx, p in self.match.players.items() if idx != uid_index and p.alive]
            if not other_alive:
                self.match.state = GameState.END
                out.append(
                    OutboundPacket(
                        MsgId.PLAYER_KICK_DN,
                        PlayerKickDn(reason=AutoChessBattleSceneEndReasonType.SCENE_END_QUITE),
                        broadcast=True,
                    )
                )
                return out
            # Multiplayer: only mark the quitting player eliminated so teammates continue cleanly
            player.alive = False
            player.hp = 0
            self._online_uid_indices.discard(uid_index)
            self._observing.pop(uid_index, None)
            _release_dead_player_pools_safe(self.match, player)
            out.append(
                OutboundPacket(
                    MsgId.PLAYER_KICK_DN,
                    PlayerKickDn(reason=AutoChessBattleSceneEndReasonType.SCENE_END_QUITE),
                    target_uid_index=uid_index,
                )
            )
            out.append(
                OutboundPacket(
                    MsgId.PLAYER_STATUS_DN,
                    PlayerStatusDn(player_status=self.build_runtime_players()),
                    broadcast=True,
                )
            )
            # Release any multiplayer barrier the quitter was blocking
            if self.match.state == GameState.PREPARE and all(p.ready for p in other_alive):
                next_state = finish_prep_round(self.match)
                self._phase_end_ts = self.now_ts() + self.config.battle_duration_sec
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status()), broadcast=True))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"quit unblocked PREPARE -> {next_state.name}")
            elif self.match.state == GameState.SP_PREPARE and self.match.sp_prepare_offer is not None:
                rem_ids = {p.uid_index for p in other_alive}
                if rem_ids.issubset(self.match.sp_prepare_offer.picked_players):
                    self.match.state = GameState.PREPARE
                    self.match.sp_prepare_offer = None
                    self._phase_end_ts = self.now_ts() + self.config.prep_duration_sec
                    out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status()), broadcast=True))
            return out

        logger.warning("Unhandled inbound AutoChess msg_id=%s", mid)
        return out

    # ------------------------------------------------------------------
    # 20Hz Boss lockstep ticker
    # ------------------------------------------------------------------

    def tick_boss_frame(self) -> list[OutboundPacket]:
        """Advance the 20Hz Boss lockstep by 1 frame if `match.state == BOSS_BATTLE`."""
        if self.match.state != GameState.BOSS_BATTLE or self.match.boss_lockstep is None:
            return []
        frame = step_boss_lockstep(self.match)
        out: list[OutboundPacket] = [
            OutboundPacket(MsgId.STEP_DN, StepDn(step_data=self._to_wire_step(frame)))
        ]
        ls = self.match.boss_lockstep
        if ls.finished and not self._boss_finish_emitted:
            self._boss_finish_emitted = True
            self._boss_records.append(
                AutoChessBattleSettleBossSettleRecordInfo(
                    boss_id=ls.boss_id,
                    is_dead=ls.boss_dead,
                    is_hidden_boss=ls.is_hidden_boss,
                )
            )
            self._record_audit(
                "S->C",
                MsgId.STEP_DN,
                f"boss_finished boss={ls.boss_id} dead={ls.boss_dead} seq={ls.frame_seq}",
            )
            # If primary boss slain and a hidden boss round exists, advance to hidden boss prep; else SETTLE
            if ls.boss_dead and self.match.round_num < self.match.max_rounds:
                self._enter_round_prep(self.match.round_num + 1)
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"advance hidden boss R{self.match.round_num}")
            else:
                self.match.state = GameState.SETTLE
                self._phase_end_ts = self.now_ts() + 60
                out.append(OutboundPacket(MsgId.CHANGE_STATUS_DN, ChangeStatusDn(scene_status=self.build_scene_status())))
                self._record_audit("S->C", MsgId.CHANGE_STATUS_DN, f"SETTLE boss_dead={ls.boss_dead}")
        return out

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _enter_round_prep(self, round_num: int) -> None:
        self._round_self_battle_infos.pop(round_num, None)
        self._round_escaped.clear()
        self._round_self_finished.clear()
        self._round_help_finished.clear()
        self._round_help_participants.clear()
        self._round_help_defenders.clear()
        self._round_leaked_by_player.clear()
        self._help_escaped_inst_ids.clear()
        self._help_escaped_infos.clear()
        self._help_killed_inst_ids.clear()
        plan = start_prep_round(self.match, round_num)
        for idx in self.match.players:
            self._refresh_seq[idx] = (self._refresh_seq.get(idx, 0) + 1) & 0xFF
        dur = self.config.sp_prepare_duration_sec if plan.is_sp_prepare else self.config.prep_duration_sec
        self._phase_end_ts = self.now_ts() + dur

    def _apply_position_updates(
        self,
        player: PlayerState,
        units: Sequence[AutoChessBattleChessPosUnitInfo],
    ) -> None:
        # Apply deck moves first so swaps (board <-> deck) never fail deploy_count limit transiently
        deck_moves: list[tuple[AutoChessBattleChessPosUnitInfo, PositionType, tuple[int, int] | None, int]] = []
        board_moves: list[tuple[AutoChessBattleChessPosUnitInfo, PositionType, tuple[int, int] | None, int]] = []
        for u in units:
            is_equip = u.chess_type in (AutoChessItemType.EQUIP, AutoChessItemType.MAGIC)
            pos_type, grid_pos, slot_idx = decode_pos(u.position, is_equip=is_equip)
            if pos_type == PositionType.BOARD:
                board_moves.append((u, pos_type, grid_pos, slot_idx))
            else:
                deck_moves.append((u, pos_type, grid_pos, slot_idx))

        for u, pos_type, grid_pos, slot_idx in (*deck_moves, *board_moves):
            if u.inst_id in player.chesses:
                move_chess(
                    self.match,
                    player,
                    u.inst_id,
                    pos_type,
                    grid_pos=grid_pos,
                    slot_idx=slot_idx,
                    direction=int(u.direction),
                )
            elif u.inst_id in player.equips:
                eq = player.equips[u.inst_id]
                eq.position_type = pos_type
                eq.slot_idx = slot_idx

    @staticmethod
    def _to_wire_step(frame: BossStepFrame) -> AutoChessBattleStepData:
        return AutoChessBattleStepData(
            seq=frame.seq,
            duration=frame.duration,
            actions=[
                AutoChessBattleStepActionData(
                    operate=AutoChessBattleStepActionOperate(int(a.operate)),
                    param_list=list(a.param_list),
                )
                for a in frame.actions
            ],
        )


# ---------------------------------------------------------------------------
# Asyncio TCP Server & Threaded Runner
# ---------------------------------------------------------------------------


class AutoChessTcpServer:
    """Asyncio TCP server speaking the exact 2.8.01 AutoChess binary wire protocol."""

    def __init__(
        self,
        controller: AutoChessMatchController,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.controller = controller
        self.host = host
        self.requested_port = int(port)
        self.bound_port: int = 0
        self._server: asyncio.AbstractServer | None = None
        self._clients: set[asyncio.StreamWriter] = set()
        self._client_uids: dict[asyncio.StreamWriter, str] = {}
        self._writer_by_uid_index: dict[int, asyncio.StreamWriter] = {}
        self._uid_index_by_writer: dict[asyncio.StreamWriter, int] = {}
        self._boss_task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    @property
    def address(self) -> str:
        return f"{self.host}:{self.bound_port}"

    async def start(self) -> int:
        self._stop_event = asyncio.Event()
        self._server = await asyncio.start_server(self._handle_client, self.host, self.requested_port)
        sock = self._server.sockets[0]
        self.bound_port = int(sock.getsockname()[1])
        self._boss_task = asyncio.create_task(self._boss_ticker_loop())
        logger.info("AutoChessTcpServer listening on %s", self.address)
        return self.bound_port

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._boss_task is not None:
            self._boss_task.cancel()
            try:
                await self._boss_task
            except asyncio.CancelledError:
                pass
            self._boss_task = None
        for writer in list(self._clients):
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        self._clients.clear()
        self._client_uids.clear()
        self._writer_by_uid_index.clear()
        self._uid_index_by_writer.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    def _drop_writer(self, writer: asyncio.StreamWriter) -> str | None:
        self._clients.discard(writer)
        uid = self._client_uids.pop(writer, None)
        uid_idx = self._uid_index_by_writer.pop(writer, None)
        if uid_idx is not None and self._writer_by_uid_index.get(uid_idx) is writer:
            self._writer_by_uid_index.pop(uid_idx, None)
        return uid

    async def broadcast(self, packets: Sequence[OutboundPacket]) -> None:
        if not packets or not self._clients:
            return
        # When broadcasting CHANGE_STATUS_DN in 3-4P BOSS_BATTLE, tailor each client's boss group cleanly
        need_per_client = (
            len(self.controller.match.players) > 2
            and self.controller.match.state == GameState.BOSS_BATTLE
            and any(p.msg_id == MsgId.CHANGE_STATUS_DN for p in packets)
        )
        dead: list[asyncio.StreamWriter] = []
        if not need_per_client:
            raw = b"".join(encode_packet(p.msg_id, p.msg, req_id=p.req_id) for p in packets)
            for writer in list(self._clients):
                try:
                    writer.write(raw)
                    await writer.drain()
                except Exception:
                    dead.append(writer)
        else:
            for writer in list(self._clients):
                u_idx = self._uid_index_by_writer.get(writer)
                chunks: list[bytes] = []
                for p in packets:
                    if p.msg_id == MsgId.CHANGE_STATUS_DN and u_idx is not None:
                        custom = ChangeStatusDn(scene_status=self.controller.build_scene_status(for_uid_index=u_idx))
                        chunks.append(encode_packet(p.msg_id, custom, req_id=p.req_id))
                    else:
                        chunks.append(encode_packet(p.msg_id, p.msg, req_id=p.req_id))
                try:
                    writer.write(b"".join(chunks))
                    await writer.drain()
                except Exception:
                    dead.append(writer)
        for w in dead:
            self._drop_writer(w)

    async def push_packets(self, packets: Sequence[OutboundPacket]) -> None:
        """Route server-initiated packets respecting target_uid_index vs broadcast."""
        if not packets or not self._clients:
            return
        for pkt in packets:
            if pkt.target_uid_index is not None:
                dst = self._writer_by_uid_index.get(pkt.target_uid_index)
                if dst is not None and dst in self._clients:
                    try:
                        await self._send_to(dst, [pkt])
                    except Exception:
                        self._drop_writer(dst)
            else:
                await self.broadcast([pkt])

    async def _send_to(self, writer: asyncio.StreamWriter, packets: Sequence[OutboundPacket]) -> None:
        if not packets:
            return
        raw = b"".join(encode_packet(p.msg_id, p.msg, req_id=p.req_id) for p in packets)
        writer.write(raw)
        await writer.drain()

    async def _dispatch_outbound(
        self,
        sender_writer: asyncio.StreamWriter,
        packets: Sequence[OutboundPacket],
    ) -> None:
        if not packets:
            return
        broadcast_mids = {
            MsgId.CHANGE_STATUS_DN,
            MsgId.PLAYER_STATUS_DN,
            MsgId.SP_PREPARATION_PICK_DN,
            MsgId.CHAT_DN,
            MsgId.BROADCAST_DN,
            MsgId.SETTLE_LIKE_DN,
        }
        for pkt in packets:
            if pkt.target_uid_index is not None:
                dst = self._writer_by_uid_index.get(pkt.target_uid_index)
                if dst is not None and dst in self._clients:
                    await self._send_to(dst, [pkt])
                elif self._uid_index_by_writer.get(sender_writer) == pkt.target_uid_index:
                    await self._send_to(sender_writer, [pkt])
            elif pkt.broadcast is True or (pkt.broadcast is None and pkt.msg_id in broadcast_mids):
                await self.broadcast([pkt])
            else:
                await self._send_to(sender_writer, [pkt])

    async def _boss_ticker_loop(self) -> None:
        interval = max(0.01, float(self.controller.config.boss_tick_interval_sec))
        while self._stop_event is not None and not self._stop_event.is_set():
            await asyncio.sleep(interval)
            if self.controller.match.state == GameState.BOSS_BATTLE and self._clients:
                pkts = self.controller.tick_boss_frame()
                if pkts:
                    await self.broadcast(pkts)

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        peer = writer.get_extra_info("peername")
        max_conns = max(8, len(self.controller.match.players) * 4)
        if len(self._clients) >= max_conns:
            logger.warning(
                "AutoChess TCP rejecting connection from %s (max_conns=%d reached)",
                peer,
                max_conns,
            )
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            return
        logger.info("AutoChess TCP client connected from %s", peer)
        self._clients.add(writer)
        fbuf = FrameBuffer()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(reader.read(65536), timeout=60.0)
                except asyncio.TimeoutError:
                    logger.info("AutoChess TCP client %s timed out after 60s idle", peer)
                    break
                if not chunk:
                    logger.info("AutoChess TCP client %s closed stream (EOF)", peer)
                    break
                logger.info("AutoChess TCP rx %d bytes from %s", len(chunk), peer)
                try:
                    fbuf.feed(chunk)
                    frames = fbuf.pop_frames()
                except CodecError as exc:
                    logger.warning("AutoChess TCP closing %s due to framing error: %s", peer, exc)
                    break
                for msg_id, payload in frames:
                    logger.info("AutoChess TCP frame msg_id=%d payload_len=%d", msg_id, len(payload))
                    try:
                        msg, req_id = decode_packet(msg_id, payload, strict=True)
                    except Exception as exc:
                        logger.exception("Failed to decode AutoChess packet msg_id=%s: %s", msg_id, exc)
                        continue
                    if msg_id == MsgId.COMMON_JOIN_UP and isinstance(msg, CommonJoinUp):
                        self._client_uids[writer] = msg.uid or self.controller.config.player_uid
                    uid = self._client_uids.get(writer)
                    try:
                        replies = self.controller.handle_message(msg_id, msg, req_id=req_id, client_uid=uid)
                    except Exception as exc:
                        logger.exception("Error handling AutoChess packet msg_id=%s: %s", msg_id, exc)
                        continue
                    if msg_id == MsgId.COMMON_JOIN_UP and uid and uid in self.controller._connected_uids:
                        u_idx = self.controller._connected_uids[uid]
                        self._writer_by_uid_index[u_idx] = writer
                        self._uid_index_by_writer[writer] = u_idx
                    if replies:
                        logger.info(
                            "AutoChess TCP tx %s",
                            [(int(r.msg_id), r.req_id, r.target_uid_index, r.broadcast) for r in replies],
                        )
                        await self._dispatch_outbound(writer, replies)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("AutoChess client disconnected (%s)", exc)
        finally:
            dropped_uid = self._drop_writer(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            if dropped_uid:
                disc_pkts = self.controller.on_client_disconnect(dropped_uid)
                if disc_pkts and self._clients:
                    try:
                        await self.broadcast(disc_pkts)
                    except Exception:
                        pass


class AutoChessServerThread:
    """Thread-safe wrapper running ``AutoChessTcpServer`` on a dedicated asyncio thread."""

    def __init__(
        self,
        catalog: AutoChessCatalog,
        config: AutoChessServerConfig | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self.controller = AutoChessMatchController(catalog, config)
        self.tcp_server = AutoChessTcpServer(self.controller, host=host, port=port)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready_evt = threading.Event()
        self._start_err: BaseException | None = None

    @property
    def port(self) -> int:
        return self.tcp_server.bound_port

    @property
    def address(self) -> str:
        return self.tcp_server.address

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, timeout: float = 10.0) -> str:
        if self.running:
            return self.address
        self._ready_evt.clear()
        self._start_err = None

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            try:
                loop.run_until_complete(self.tcp_server.start())
            except BaseException as exc:
                self._start_err = exc
                self._ready_evt.set()
                return
            self._ready_evt.set()
            try:
                loop.run_forever()
            finally:
                try:
                    loop.run_until_complete(self.tcp_server.stop())
                except Exception:
                    pass
                loop.close()

        self._thread = threading.Thread(target=_runner, name="ark-autochess-server", daemon=True)
        self._thread.start()
        if not self._ready_evt.wait(timeout=timeout):
            raise TimeoutError("Timed out starting AutoChessServerThread")
        if self._start_err is not None:
            raise RuntimeError(f"AutoChessServerThread failed to start: {self._start_err}") from self._start_err
        return self.address

    def stop(self, timeout: float = 5.0) -> None:
        loop = self._loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        self._loop = None

    def push_sync(self, packets: Sequence[OutboundPacket]) -> None:
        """Send/broadcast server-initiated packets to connected clients from any thread."""
        loop = self._loop
        if loop is not None and loop.is_running():
            fut = asyncio.run_coroutine_threadsafe(self.tcp_server.push_packets(packets), loop)
            fut.result(timeout=5.0)

    def __enter__(self) -> AutoChessServerThread:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
