"""Deterministic lockstep state machine & TCP relay server for Arknights 2.8.01 Co-op.

Architecture (strictly separated for future centralized multi-room / pack-sync servers):
  1. ``CooperateMatchSession``: pure single-room lockstep state machine (ZERO sockets,
     ZERO threads). Manages seat/side assignment for arbitrary ``N >= 1`` players,
     ``SceneJoin``/``SceneReady`` barrier, deterministic step advancement, action buffering,
     step history, ``GameCheck`` desync detection, map marks, pause, settle, and open
     ``metadata: dict[str, Any]`` (e.g., ``pack_ids``, ``custom_map``, room info).
  2. ``CooperateRelayServer``: thin stdlib ``socket`` + ``threading`` TCP transport binding
     a single ``CooperateMatchSession``.

Disassembly-verified 2.8.01 runtime notes (`GameAssembly.dll`):
  - ``HeartBeat (1)`` -> ``HeartBeatRet (2)``: echoes client's raw ``Stopwatch.ElapsedTicks``
    so ``ServerHeartBeat.ProcHeartBeatRet`` (`0x182BBE940`) computes accurate RTT ping.
  - ``SceneJoinRet.NewPlayer.index``: directly cast to ``MultiStageTargetPos`` / ``PlayerSide``
    (`0x182DC8A36` -> `0x182CB7C55` -> `0x182CB5325` -> `0x180C9E54F`) with NO ``+1`` offset,
    so player seats map to ``1=SIDE_A``, ``2=SIDE_B``, ..., ``N``.
  - ``StepData.check_seq``: ``>= 0`` triggers client ``GameCheck`` (`0x182CB61EC`);
    non-check steps MUST send ``NO_CHECK_SEQ (-1)``.
  - 2x speed (``PlayerOperator.SPEED_UP = 4``): verified in ``BattlePhase.FixedUpdate``
    (`0x182CB5540`) & ``CooperateGameMode._RefreshSpeed`` (`0x180CA6610`) — at 2x speed
    Unity doubles ``FixedUpdate`` to 60Hz and runs ``2 * m_stride`` frames per step in the
    same ``step_duration_ms`` wall time, so server step cadence stays constant.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import logging
import secrets
import socket
import threading
import time
from typing import Any

from arkbattle.cooperate.codec import (
    BattlePlayerStatus,
    Card,
    CodecError,
    FrameBuffer,
    GameAction,
    GameActionHistory,
    GameActionHistoryRet,
    GameActionRet,
    GameCheck,
    GameCheckRet,
    GameMapMark,
    GameMapMarkRet,
    GameMarkData,
    GamePause,
    GamePauseRet,
    GamePlayerStatus,
    GamePlayerStatusRet,
    GameSettle,
    GameSettleRet,
    GameStepRet,
    GeneralRetCode,
    HeartBeat,
    HeartBeatRet,
    MsgId,
    NewPlayer,
    NO_CHECK_SEQ,
    PlayerOprtData,
    PlayerOperator,
    SceneEnd,
    SceneEndReason,
    SceneEndRet,
    SceneJoin,
    SceneJoinRet,
    SceneQuitDn,
    SceneQuitUp,
    SceneReady,
    SceneReadyRet,
    StepData,
    _ProtocolMessage,
    decode_packet,
    encode_message,
)

logger = logging.getLogger(__name__)

_MAX_HISTORY_CHUNK = 65535
_MAX_RECENT_OPS = 200
_MAX_CHECK_HISTORY = 512


@dataclass
class CooperateCardSpec:
    """Operator card specification serialized into `SceneJoinRet.NewPlayer.squad`."""

    char_id: str
    inst_id: int = 0
    char_inst_id: int = 0
    level: int = 90
    phase: int = 2
    favor_point: int = 25570
    potential_rank: int = 0
    skill_index: int = 0
    skill_level: int = 7
    spec_skill_level: int = 3
    skin_id: str = ""
    equip_id: str = ""
    equip_level: int = 0
    tmpl_id: str = ""

    def to_wire_card(self, fallback_inst_id: int) -> Card:
        inst = self.inst_id if self.inst_id > 0 else fallback_inst_id
        char_inst = self.char_inst_id if self.char_inst_id > 0 else inst
        return Card(
            inst_id=inst,
            char_inst_id=char_inst,
            char_id=self.char_id,
            level=self.level,
            phase=self.phase,
            favor_point=self.favor_point,
            potential_rank=self.potential_rank,
            skill_index=self.skill_index,
            skill_level=self.skill_level,
            spec_skill_level=self.spec_skill_level,
            skin_id=self.skin_id,
            equip_id=self.equip_id,
            equip_level=self.equip_level,
            tmpl_id=self.tmpl_id,
        )


@dataclass
class CooperateRelayConfig:
    """Configuration for `CooperateMatchSession` and `CooperateRelayServer`."""

    stage_id: str = "act31side_08"
    seed: int = 123456
    scene_id: str = "coop_scene_1"
    server_token: str = ""
    player_uids: tuple[str, ...] = ("100001", "100002")
    player_squads: dict[str, list[CooperateCardSpec | Card]] = field(default_factory=dict)
    player_buffs: dict[str, str] = field(default_factory=dict)
    reverse: bool = False
    step_duration_ms: int = 66
    check_interval_steps: int = 15
    force_end_ttl_sec: int = 3600
    metadata: dict[str, Any] = field(default_factory=dict)
    host: str = "127.0.0.1"
    port: int = 0


@dataclass(frozen=True)
class OutboundPacket:
    """Transport-agnostic outbound packet emitted by `CooperateMatchSession`.

    Routing rules for transports:
      - ``reply_to_sender=True``: unicast directly to the connection that triggered the call.
      - ``target_uids is not None``: send to each connected uid in ``target_uids``.
      - ``target_uids is None``: broadcast to all connected room members excluding ``exclude_uids``.
    """

    msg_id: MsgId
    msg: _ProtocolMessage
    target_uids: tuple[str, ...] | None = None
    exclude_uids: tuple[str, ...] = ()
    reply_to_sender: bool = False

    def encode(self) -> bytes:
        return encode_message(self.msg)


# ---------------------------------------------------------------------------
# Pure Single-Room Lockstep State Machine (zero socket/thread coupling)
# ---------------------------------------------------------------------------


class CooperateMatchSession:
    """Pure single-room deterministic lockstep state machine for `N >= 1` co-op players.

    Holds zero sockets and spawns zero threads so it can be unit-tested deterministically
    or hosted inside either `CooperateRelayServer` (single room) or a future centralized
    multi-room server managing many concurrent `CooperateMatchSession` instances.
    """

    def __init__(
        self,
        config: CooperateRelayConfig | None = None,
        *,
        create_ts: int | None = None,
    ) -> None:
        self.config = config or CooperateRelayConfig()
        uids = tuple(self.config.player_uids)
        if not uids:
            raise ValueError("CooperateRelayConfig.player_uids must contain at least one uid")
        if len(uids) > 127:
            raise ValueError(f"player_uids length {len(uids)} exceeds sbyte seat limit (127)")
        if len(set(uids)) != len(uids):
            raise ValueError(f"CooperateRelayConfig.player_uids contains duplicates: {uids!r}")
        if self.config.step_duration_ms <= 0:
            raise ValueError(f"step_duration_ms must be positive: {self.config.step_duration_ms}")

        # Open room metadata bag (pack_ids, custom_map, room info, etc.)
        self.metadata: dict[str, Any] = dict(self.config.metadata)

        # Seat mapping: uid -> PlayerSide (1=SIDE_A, 2=SIDE_B, ..., N)
        self._uid_to_side: dict[str, int] = {uid: idx + 1 for idx, uid in enumerate(uids)}
        self._lock = threading.Lock()

        self._create_ts: int = int(time.time()) if create_ts is None else int(create_ts)
        self._start_ts: int = 0
        self._connected_uids: set[str] = set()
        self._ready_uids: set[str] = set()
        self._ended_uids: set[str] = set()
        self._quit_uids: set[str] = set()
        self._speed_up_uids: set[str] = set()
        self._started: bool = False
        self._ended: bool = False

        self._step_index: int = 0
        self._pending_ops: list[PlayerOprtData] = []
        self._history: list[StepData] = []
        self._total_ops_relayed: int = 0
        self._recent_ops: deque[dict[str, Any]] = deque(maxlen=_MAX_RECENT_OPS)

        self._pending_checks: dict[int, dict[str, tuple[int, int]]] = {}
        self._checks_total: int = 0
        self._checks_matched: int = 0
        self._checks_mismatched: int = 0
        self._last_check: dict[str, Any] | None = None
        self._check_history: deque[dict[str, Any]] = deque(maxlen=_MAX_CHECK_HISTORY)

        self._settles: dict[str, dict[str, Any]] = {}

    @property
    def scene_id(self) -> str:
        return self.config.scene_id

    @property
    def started(self) -> bool:
        with self._lock:
            return self._started

    @property
    def ended(self) -> bool:
        with self._lock:
            return self._ended

    @property
    def step_index(self) -> int:
        with self._lock:
            return self._step_index

    def get_side(self, uid: str) -> int | None:
        return self._uid_to_side.get(uid)

    def get_history(self, from_seq: int = 0) -> list[StepData]:
        with self._lock:
            start = max(0, int(from_seq))
            return list(self._history[start:]) if start < len(self._history) else []

    def get_status(self, *, address: str = "") -> dict[str, Any]:
        with self._lock:
            expected = set(self.config.player_uids)
            return {
                "address": address,
                "stage_id": self.config.stage_id,
                "scene_id": self.config.scene_id,
                "seed": self.config.seed,
                "expected_uids": list(self.config.player_uids),
                "connected_uids": sorted(self._connected_uids),
                "ready_uids": sorted(self._ready_uids),
                "started": self._started,
                "ended": self._ended,
                "step_index": self._step_index,
                "step_duration_ms": self.config.step_duration_ms,
                "total_ops_relayed": self._total_ops_relayed,
                "checks_total": self._checks_total,
                "checks_matched": self._checks_matched,
                "checks_mismatched": self._checks_mismatched,
                "last_check": dict(self._last_check) if self._last_check is not None else None,
                "check_history": [dict(c) for c in self._check_history],
                "settles": {uid: dict(rep) for uid, rep in self._settles.items()},
                "recent_ops": list(self._recent_ops),
                "speed_up_uids": sorted(self._speed_up_uids),
                "both_speed_up": bool(expected) and expected <= self._speed_up_uids,
                "metadata": dict(self.metadata),
            }

    # ------------------------------------------------------------------
    # Pure Protocol Transition Handlers
    # ------------------------------------------------------------------

    def handle_heartbeat(self, msg: HeartBeat) -> list[OutboundPacket]:
        """Echo exact client Stopwatch ticks (`msg.time`) for RTT ping computation."""
        return [
            OutboundPacket(
                MsgId.HEART_BEAT_RET,
                HeartBeatRet(seq=msg.seq, time=msg.time),
                reply_to_sender=True,
            )
        ]

    def handle_join(
        self,
        msg: SceneJoin,
        *,
        now_ts: int | None = None,
    ) -> tuple[bool, int, list[OutboundPacket]]:
        """Process `SceneJoin (101)`. Returns `(accepted, assigned_side, outbound_packets)`."""
        now = int(time.time()) if now_ts is None else int(now_ts)
        expected_token = str(self.config.server_token or "")
        if expected_token and not secrets.compare_digest(str(msg.token or ""), expected_token):
            return (
                False,
                0,
                [
                    OutboundPacket(
                        MsgId.SCENE_JOIN_RET,
                        SceneJoinRet(
                            code=int(GeneralRetCode.SCENE_JOIN_FAILED),
                            now_ts=now,
                            create_ts=self._create_ts,
                            force_end_ts=self._create_ts + self.config.force_end_ttl_sec,
                        ),
                        reply_to_sender=True,
                    )
                ],
            )

        side = self._uid_to_side.get(msg.uid)
        if side is None:
            return (
                False,
                0,
                [
                    OutboundPacket(
                        MsgId.SCENE_JOIN_RET,
                        SceneJoinRet(
                            code=int(GeneralRetCode.SCENE_JOIN_FAILED),
                            now_ts=now,
                            create_ts=self._create_ts,
                            force_end_ts=self._create_ts + self.config.force_end_ttl_sec,
                        ),
                        reply_to_sender=True,
                    )
                ],
            )

        notify_reconnect = False
        with self._lock:
            self._connected_uids.add(msg.uid)
            self._quit_uids.discard(msg.uid)
            create_ts = self._create_ts
            if self._started and not self._ended:
                notify_reconnect = True

        out: list[OutboundPacket] = [
            OutboundPacket(
                MsgId.SCENE_JOIN_RET,
                SceneJoinRet(
                    code=int(GeneralRetCode.OK),
                    now_ts=now,
                    create_ts=create_ts,
                    force_end_ts=create_ts + self.config.force_end_ttl_sec,
                    new_token=expected_token or msg.token,
                    stage_id=self.config.stage_id,
                    stage_seed=self.config.seed,
                    reverse=self.config.reverse,
                    players=self._build_wire_players(),
                ),
                reply_to_sender=True,
            )
        ]
        if notify_reconnect:
            out.append(
                OutboundPacket(
                    MsgId.GAME_PLAYER_STATUS_RET,
                    GamePlayerStatusRet(uid=msg.uid, status=int(BattlePlayerStatus.NORMAL)),
                    exclude_uids=(msg.uid,),
                )
            )
        return True, side, out

    def handle_disconnect(self, uid: str) -> list[OutboundPacket]:
        """Record player disconnect and emit `GamePlayerStatusRet(OFFLINE)` to peers if active."""
        with self._lock:
            self._connected_uids.discard(uid)
            should_notify = self._started and not self._ended and uid not in self._quit_uids
        if not should_notify:
            return []
        return [
            OutboundPacket(
                MsgId.GAME_PLAYER_STATUS_RET,
                GamePlayerStatusRet(uid=uid, status=int(BattlePlayerStatus.OFFLINE)),
                exclude_uids=(uid,),
            )
        ]

    def handle_message(
        self,
        uid: str | None,
        msg_id: int,
        msg: Any,
        *,
        now_ts: int | None = None,
    ) -> list[OutboundPacket]:
        """Dispatch any non-Join `BattleProtocol` message from `uid`."""
        if msg_id == MsgId.HEART_BEAT:
            assert isinstance(msg, HeartBeat)
            return self.handle_heartbeat(msg)

        if uid is None:
            return []
        side = self._uid_to_side.get(uid)
        if side is None:
            return []

        if msg_id == MsgId.SCENE_READY:
            assert isinstance(msg, SceneReady)
            return self._on_scene_ready(uid, now_ts=now_ts)

        if msg_id == MsgId.SCENE_QUIT_UP:
            assert isinstance(msg, SceneQuitUp)
            return self._on_scene_quit(uid)

        if msg_id == MsgId.GAME_ACTION:
            assert isinstance(msg, GameAction)
            return self._on_game_action(uid, side, msg)

        if msg_id == MsgId.GAME_CHECK:
            assert isinstance(msg, GameCheck)
            return self._on_game_check(uid, msg)

        if msg_id == MsgId.GAME_ACTION_HISTORY:
            assert isinstance(msg, GameActionHistory)
            return self._on_game_action_history(msg)

        if msg_id == MsgId.GAME_MAP_MARK:
            assert isinstance(msg, GameMapMark)
            return self._on_game_map_mark(side, msg)

        if msg_id == MsgId.GAME_PAUSE:
            assert isinstance(msg, GamePause)
            return self._on_game_pause(uid, msg)

        if msg_id == MsgId.GAME_SETTLE:
            assert isinstance(msg, GameSettle)
            return self._on_game_settle(uid, side, msg, now_ts=now_ts)

        if msg_id == MsgId.SCENE_END:
            assert isinstance(msg, SceneEnd)
            return self._on_scene_end(uid)

        if msg_id == MsgId.GAME_PLAYER_STATUS:
            assert isinstance(msg, GamePlayerStatus)
            return self._on_game_player_status()

        return []

    def advance_step(self) -> list[OutboundPacket]:
        """Advance lockstep clock by one step and return the broadcast `GameStepRet` packet.

        Returns an empty list if the match has not started or has already ended.
        """
        with self._lock:
            if not self._started or self._ended:
                return []
            idx = self._step_index
            self._step_index += 1
            ops = list(self._pending_ops)
            self._pending_ops.clear()

            check_interval = self.config.check_interval_steps
            if check_interval > 0 and idx > 0 and (idx % check_interval == 0):
                check_seq = idx
            else:
                check_seq = NO_CHECK_SEQ

            step = StepData(
                index=idx,
                duration=self.config.step_duration_ms,
                oprts=ops,
                check_seq=check_seq,
            )
            self._history.append(step)

        return [OutboundPacket(MsgId.GAME_STEP_RET, GameStepRet(step=step))]

    # ------------------------------------------------------------------
    # Internal Per-Message State Transitions
    # ------------------------------------------------------------------

    def _build_wire_players(self) -> list[NewPlayer]:
        players: list[NewPlayer] = []
        next_inst_id = 1
        for idx, uid in enumerate(self.config.player_uids):
            side = idx + 1  # Disassembly-verified: 1=SIDE_A (POS_1), 2=SIDE_B (POS_2), ...
            raw_cards = self.config.player_squads.get(uid, ())
            wire_cards: list[Card] = []
            for spec in raw_cards:
                if isinstance(spec, Card):
                    wire_cards.append(spec)
                else:
                    wire_cards.append(spec.to_wire_card(next_inst_id))
                next_inst_id += 1
            players.append(
                NewPlayer(
                    uid=uid,
                    index=side,
                    squad=wire_cards,
                    buff_id=self.config.player_buffs.get(uid, ""),
                    fail=0,
                )
            )
        return players

    def _on_scene_ready(self, uid: str, *, now_ts: int | None = None) -> list[OutboundPacket]:
        now = int(time.time()) if now_ts is None else int(now_ts)
        with self._lock:
            self._ready_uids.add(uid)
            if not self._started and set(self.config.player_uids) <= self._ready_uids:
                self._started = True
                self._start_ts = now
        return [OutboundPacket(MsgId.SCENE_READY_RET, SceneReadyRet(), reply_to_sender=True)]

    def _on_scene_quit(self, uid: str) -> list[OutboundPacket]:
        with self._lock:
            self._quit_uids.add(uid)
        return [
            OutboundPacket(MsgId.SCENE_QUIT_DN, SceneQuitDn(), reply_to_sender=True),
            OutboundPacket(
                MsgId.GAME_PLAYER_STATUS_RET,
                GamePlayerStatusRet(uid=uid, status=int(BattlePlayerStatus.CANCEL)),
                exclude_uids=(uid,),
            ),
        ]

    def _on_game_action(self, uid: str, side: int, msg: GameAction) -> list[OutboundPacket]:
        with self._lock:
            for op in msg.oprts:
                sanitized = PlayerOprtData(
                    side=side,
                    oprt=int(op.oprt),
                    int_params=list(op.int_params),
                    str_params=list(op.str_params),
                )
                if int(sanitized.oprt) == int(PlayerOperator.SPEED_UP):
                    if sanitized.int_params and sanitized.status in (0, 1):
                        if sanitized.status != 0:
                            self._speed_up_uids.add(uid)
                        else:
                            self._speed_up_uids.discard(uid)
                    else:
                        if uid in self._speed_up_uids:
                            self._speed_up_uids.remove(uid)
                        else:
                            self._speed_up_uids.add(uid)

                self._pending_ops.append(sanitized)
                self._total_ops_relayed += 1
                summary = sanitized.to_summary()
                summary["uid"] = uid
                summary["queued_at_step"] = self._step_index
                self._recent_ops.append(summary)

        return [OutboundPacket(MsgId.GAME_ACTION_RET, GameActionRet(), reply_to_sender=True)]

    def _on_game_check(self, uid: str, msg: GameCheck) -> list[OutboundPacket]:
        fail_seq: int | None = None
        with self._lock:
            bucket = self._pending_checks.setdefault(msg.seq, {})
            bucket[uid] = (msg.checksum & 0xFFFFFFFF, int(msg.hp))

            if all(p_uid in bucket for p_uid in self.config.player_uids):
                reports = self._pending_checks.pop(msg.seq)
                unique_states = {reports[p_uid] for p_uid in self.config.player_uids}
                matched = len(unique_states) == 1
                self._checks_total += 1
                if matched:
                    self._checks_matched += 1
                    fail_seq = 0
                else:
                    self._checks_mismatched += 1
                    fail_seq = msg.seq

                entry: dict[str, Any] = {
                    "seq": msg.seq,
                    "matched": matched,
                    "fail_seq": fail_seq,
                    "reports": {
                        p_uid: {"checksum": reports[p_uid][0], "hp": reports[p_uid][1]}
                        for p_uid in self.config.player_uids
                    },
                    "ts": time.time(),
                }
                self._last_check = entry
                self._check_history.append(entry)

        if fail_seq is None:
            return []
        return [OutboundPacket(MsgId.GAME_CHECK_RET, GameCheckRet(fail_seq=fail_seq))]

    def _on_game_action_history(self, msg: GameActionHistory) -> list[OutboundPacket]:
        steps = self.get_history(int(msg.from_seq))
        if not steps:
            return [
                OutboundPacket(
                    MsgId.GAME_ACTION_HISTORY_RET,
                    GameActionHistoryRet(steps=[]),
                    reply_to_sender=True,
                )
            ]
        return [
            OutboundPacket(
                MsgId.GAME_ACTION_HISTORY_RET,
                GameActionHistoryRet(steps=steps[offset : offset + _MAX_HISTORY_CHUNK]),
                reply_to_sender=True,
            )
            for offset in range(0, len(steps), _MAX_HISTORY_CHUNK)
        ]

    def _on_game_map_mark(self, side: int, msg: GameMapMark) -> list[OutboundPacket]:
        out_mark = GameMarkData(
            opr=int(msg.mark.opr),
            int_params=list(msg.mark.int_params),
            str_params=list(msg.mark.str_params),
            side=side,
        )
        return [OutboundPacket(MsgId.GAME_MAP_MARK_RET, GameMapMarkRet(mark=out_mark))]

    def _on_game_pause(self, uid: str, msg: GamePause) -> list[OutboundPacket]:
        return [OutboundPacket(MsgId.GAME_PAUSE_RET, GamePauseRet(uid=uid, opr=msg.opr))]

    def _on_game_settle(
        self,
        uid: str,
        side: int,
        msg: GameSettle,
        *,
        now_ts: int | None = None,
    ) -> list[OutboundPacket]:
        now = int(time.time()) if now_ts is None else int(now_ts)
        with self._lock:
            self._settles[uid] = {
                "uid": uid,
                "side": side,
                "oprt": int(msg.oprt),
                "checksum": msg.checksum & 0xFFFFFFFF,
                "hp": int(msg.hp),
                "kill_cnt": int(msg.kill_cnt),
                "result_info": msg.result_info,
                "battle_stats": msg.battle_stats,
                "ts": now,
            }
            start_ts = self._start_ts or self._create_ts

        return [
            OutboundPacket(
                MsgId.GAME_SETTLE_RET,
                GameSettleRet(
                    result=int(msg.oprt),
                    has_settle=True,
                    start_ts=start_ts,
                    end_ts=now,
                ),
                reply_to_sender=True,
            )
        ]

    def _on_scene_end(self, uid: str) -> list[OutboundPacket]:
        with self._lock:
            self._ended_uids.add(uid)
            if set(self.config.player_uids) <= self._ended_uids:
                self._ended = True
        return [
            OutboundPacket(
                MsgId.SCENE_END_RET,
                SceneEndRet(reason=int(SceneEndReason.GAME_END_OK)),
                reply_to_sender=True,
            )
        ]

    def _on_game_player_status(self) -> list[OutboundPacket]:
        with self._lock:
            statuses: list[tuple[str, int]] = []
            for p_uid in self.config.player_uids:
                if p_uid in self._quit_uids:
                    st = int(BattlePlayerStatus.CANCEL)
                elif p_uid in self._connected_uids:
                    st = int(BattlePlayerStatus.NORMAL)
                else:
                    st = int(BattlePlayerStatus.OFFLINE)
                statuses.append((p_uid, st))

        return [
            OutboundPacket(
                MsgId.GAME_PLAYER_STATUS_RET,
                GamePlayerStatusRet(uid=p_uid, status=st),
                reply_to_sender=True,
            )
            for p_uid, st in statuses
        ]


# ---------------------------------------------------------------------------
# Thin Single-Room TCP Relay Transport
# ---------------------------------------------------------------------------


class _ClientConn:
    """Per-TCP-connection socket wrapper with serialized writes."""

    def __init__(self, sock: socket.socket, peer: tuple[str, int]) -> None:
        self.sock = sock
        self.peer = peer
        self.uid: str | None = None
        self.side: int = 0
        self.frame_buffer = FrameBuffer()
        self._send_lock = threading.Lock()
        self.closed = False

    def send_bytes(self, data: bytes) -> bool:
        with self._send_lock:
            if self.closed:
                return False
            try:
                self.sock.sendall(data)
                return True
            except OSError:
                self.closed = True
                return False

    def close(self) -> None:
        with self._send_lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass


class CooperateRelayServer:
    """Thin thread-safe TCP transport binding a single `CooperateMatchSession`."""

    def __init__(
        self,
        config: CooperateRelayConfig | None = None,
        *,
        session: CooperateMatchSession | None = None,
    ) -> None:
        if session is not None:
            self.session = session
            self.config = config or session.config
        else:
            self.config = config or CooperateRelayConfig()
            self.session = CooperateMatchSession(self.config)

        self._conn_lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._start_evt = threading.Event()

        self._listen_sock: socket.socket | None = None
        self._bound_host: str = self.config.host
        self._bound_port: int = self.config.port

        self._accept_thread: threading.Thread | None = None
        self._ticker_thread: threading.Thread | None = None
        self._client_threads: set[threading.Thread] = set()
        self._all_conns: set[_ClientConn] = set()
        self._clients_by_uid: dict[str, _ClientConn] = {}

    @property
    def port(self) -> int:
        return self._bound_port

    @property
    def address(self) -> str:
        return f"{self._bound_host}:{self._bound_port}"

    @property
    def running(self) -> bool:
        return (
            not self._stop_evt.is_set()
            and self._accept_thread is not None
            and self._accept_thread.is_alive()
        )

    def start(self) -> str:
        """Bind TCP socket, spawn accept & step ticker threads, return `'host:port'`."""
        if self.running:
            return self.address

        self._stop_evt.clear()
        if self.session.started:
            self._start_evt.set()
        else:
            self._start_evt.clear()

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((self.config.host, self.config.port))
            sock.listen(16)
            sock.settimeout(0.5)
            bound_host, bound_port = sock.getsockname()[:2]
        except BaseException:
            sock.close()
            raise

        self._listen_sock = sock
        self._bound_host = bound_host
        self._bound_port = bound_port

        self._accept_thread = threading.Thread(
            target=self._accept_loop,
            name=f"ark-coop-accept-{bound_port}",
            daemon=True,
        )
        self._ticker_thread = threading.Thread(
            target=self._ticker_loop,
            name=f"ark-coop-ticker-{bound_port}",
            daemon=True,
        )
        self._accept_thread.start()
        self._ticker_thread.start()
        return self.address

    def stop(self, timeout: float = 5.0) -> None:
        """Gracefully close all sockets and join accept, ticker, and client threads."""
        self._stop_evt.set()
        self._start_evt.set()

        listen_sock = self._listen_sock
        self._listen_sock = None
        if listen_sock is not None:
            try:
                listen_sock.close()
            except OSError:
                pass

        with self._conn_lock:
            conns = list(self._all_conns)
            client_threads = list(self._client_threads)

        for conn in conns:
            conn.close()

        deadline = time.monotonic() + max(0.1, timeout)
        for thread in (self._accept_thread, self._ticker_thread, *client_threads):
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                rem = max(0.05, deadline - time.monotonic())
                thread.join(timeout=rem)

        self._accept_thread = None
        self._ticker_thread = None
        with self._conn_lock:
            self._clients_by_uid.clear()
            self._all_conns.clear()
            self._client_threads.clear()

    def __enter__(self) -> CooperateRelayServer:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def get_status(self) -> dict[str, Any]:
        return self.session.get_status(address=self.address)

    # ------------------------------------------------------------------
    # Transport Loops & Outbound Dispatch
    # ------------------------------------------------------------------

    def _accept_loop(self) -> None:
        sock = self._listen_sock
        if sock is None:
            return
        while not self._stop_evt.is_set():
            try:
                client_sock, peer = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                client_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                client_sock.settimeout(0.5)
            except OSError:
                client_sock.close()
                continue

            conn = _ClientConn(client_sock, peer)
            t = threading.Thread(
                target=self._client_loop,
                args=(conn,),
                name=f"ark-coop-client-{peer[0]}:{peer[1]}",
                daemon=True,
            )
            with self._conn_lock:
                self._all_conns.add(conn)
                self._client_threads.add(t)
            t.start()

    def _client_loop(self, conn: _ClientConn) -> None:
        try:
            while not self._stop_evt.is_set() and not conn.closed:
                try:
                    chunk = conn.sock.recv(65536)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break

                try:
                    conn.frame_buffer.feed(chunk)
                    frames = conn.frame_buffer.pop_frames()
                except CodecError as exc:
                    logger.warning("Codec framing error from %s: %s", conn.peer, exc)
                    break

                for msg_id, payload in frames:
                    try:
                        msg = decode_packet(msg_id, payload, strict=True)
                    except CodecError as exc:
                        logger.warning(
                            "Decode error msg_id=%s from %s (uid=%s): %s",
                            msg_id,
                            conn.peer,
                            conn.uid,
                            exc,
                        )
                        continue
                    self._dispatch_frame(conn, msg_id, msg)
        finally:
            conn.close()
            self._on_disconnect(conn)
            with self._conn_lock:
                self._all_conns.discard(conn)
                self._client_threads.discard(threading.current_thread())

    def _dispatch_frame(self, conn: _ClientConn, msg_id: int, msg: Any) -> None:
        if msg_id == MsgId.SCENE_JOIN:
            assert isinstance(msg, SceneJoin)
            accepted, side, packets = self.session.handle_join(msg)
            old_conn: _ClientConn | None = None
            if accepted:
                with self._conn_lock:
                    old_conn = self._clients_by_uid.get(msg.uid)
                    conn.uid = msg.uid
                    conn.side = side
                    self._clients_by_uid[msg.uid] = conn
                if old_conn is not None and old_conn is not conn:
                    old_conn.close()
            self._deliver(packets, sender=conn)
            return

        packets = self.session.handle_message(conn.uid, msg_id, msg)
        self._deliver(packets, sender=conn)
        if self.session.started:
            self._start_evt.set()

    def _on_disconnect(self, conn: _ClientConn) -> None:
        uid: str | None = None
        with self._conn_lock:
            if conn.uid is not None and self._clients_by_uid.get(conn.uid) is conn:
                del self._clients_by_uid[conn.uid]
                uid = conn.uid
        if uid is not None:
            packets = self.session.handle_disconnect(uid)
            self._deliver(packets, sender=None)

    def _ticker_loop(self) -> None:
        while not self._stop_evt.is_set():
            if self._start_evt.wait(timeout=0.25):
                break
        if self._stop_evt.is_set():
            return

        interval_sec = self.config.step_duration_ms / 1000.0
        next_tick = time.monotonic()

        while not self._stop_evt.is_set():
            now = time.monotonic()
            sleep_s = next_tick - now
            if sleep_s > 0.0:
                if self._stop_evt.wait(timeout=sleep_s):
                    break

            if self.session.ended:
                break

            packets = self.session.advance_step()
            if packets:
                self._deliver(packets, sender=None)

            next_tick += interval_sec
            after = time.monotonic()
            if after - next_tick > interval_sec * 5:
                next_tick = after + interval_sec

    def _deliver(self, packets: list[OutboundPacket], *, sender: _ClientConn | None) -> None:
        for pkt in packets:
            raw = pkt.encode()
            if pkt.reply_to_sender:
                if sender is not None:
                    sender.send_bytes(raw)
                continue

            with self._conn_lock:
                if pkt.target_uids is not None:
                    targets = [
                        self._clients_by_uid[u]
                        for u in pkt.target_uids
                        if u in self._clients_by_uid
                    ]
                else:
                    excluded = set(pkt.exclude_uids)
                    targets = [
                        c for u, c in self._clients_by_uid.items() if u not in excluded
                    ]

            for target in targets:
                target.send_bytes(raw)
