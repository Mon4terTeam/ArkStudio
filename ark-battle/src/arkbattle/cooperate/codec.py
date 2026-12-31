"""Disassembly-verified Big-Endian binary wire codec for Arknights 2.8.01 Co-op (`BattleProtocol`).

Matches the exact runtime wire layout of `GameAssembly.dll` (`MultiProtocolSuite` +
`BattleProtocol` + `GeneralProtocol` + `SystemProtocol`):

  - Framing:  `ServerNetMsgSerializer` (`HEAD_SIZE = 8`):
              `[uint32_be payload_len][uint32_be msg_id][payload]`
  - Primitives: `Torappu.DataStream.ByteArray` (Big-Endian) + `DataStreamUtil`:
      * `bool`      : `uint8` (0 or 1)
      * `string2`   : `uint16_be byte_len` + UTF-8 bytes
      * `List2<T>`  : `uint16_be count` + `T * count`
  - Critical disassembly-verified wire rules (`GameAssembly.dll` 2.8.01):
      * `HeartBeat` (1) / `HeartBeatRet` (2): `time` is the client's raw
        `Stopwatch.ElapsedTicks` (`int64`). `ServerHeartBeat.ProcHeartBeatRet`
        (`0x182BBE940`) computes `ping = _Ticks2Ms(_GetTicks() - ret.time)`,
        so the server MUST echo back the exact `seq` and `time` sent by the client.
      * `SceneJoinRet.NewPlayer.index` (`0x182DC6D40` -> `0x182DC8A36` ->
        `0x182CB7C55` -> `0x182CB5325` -> `0x180C9E54F`): read as `sbyte` and
        assigned directly (with NO `+1` offset) to `UserInfo.pos`
        (`MultiStageTargetPos`: `POS_1 = 1`, `POS_2 = 2`) and then directly to
        `MultiplayerSquadData.playerSide` / `GameModeMeta.playerSide`
        (`PlayerSide`: `SIDE_A = 1`, `SIDE_B = 2`).
      * `SceneJoinRet.Card.Read` (`0x182DBA6D0`): 14 fields in exact wire order
        where `tmpl_id` is serialized LAST (differs from C# field declaration order).
      * `StepData.ReadFrom` (`0x182CC21E0`) & `BattlePhase._ApplyStepSetting`
        (`0x182CB6170`): `duration` is in ms (`m_stride = duration / (int)(fixedDeltaTime * 1000)`
        = `66 / 33 = 2`), and `if (step.checkSeq >= 0)` triggers `GameCheck`!
        Non-check steps MUST send `check_seq = -1` (`NO_CHECK_SEQ`).
      * `SceneQuitUp` (105) and `SceneQuitDn` (106): empty 0-byte payloads.
      * `GameMapMark` (119, C->S) omits `side`; `GameMapMarkRet` (120, S->C)
        prepends `uint8 side` before the exact same `opr` + param lists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, ClassVar, TypeVar

from arkbattle.net_wire import (
    HEAD_SIZE,
    MAX_FRAME_PAYLOAD,
    ByteArrayReader,
    ByteArrayWriter,
    CodecError,
    FrameBuffer,
    WireStruct,
    _WireStruct,
    encode_frame,
    try_decode_frame,
)

T = TypeVar("T")

NO_CHECK_SEQ = -1


# ---------------------------------------------------------------------------
# Enums (exact values verified against analysis/il2cpp/dump.cs)
# ---------------------------------------------------------------------------


class MsgId(IntEnum):
    # SystemProtocol
    HEART_BEAT = 1
    HEART_BEAT_RET = 2
    # GeneralProtocol
    MSG_NOTIFY = 3
    MSG_NOTIFY_RET = 4
    # BattleProtocol
    SCENE_JOIN = 101
    SCENE_JOIN_RET = 102
    SCENE_READY = 103
    SCENE_READY_RET = 104
    SCENE_QUIT_UP = 105
    SCENE_QUIT_DN = 106
    GAME_SETTLE = 107
    GAME_SETTLE_RET = 108
    SCENE_END = 109
    SCENE_END_RET = 110
    GAME_ACTION = 111
    GAME_ACTION_RET = 112
    GAME_STEP = 113
    GAME_STEP_RET = 114
    GAME_CHECK = 115
    GAME_CHECK_RET = 116
    GAME_ACTION_HISTORY = 117
    GAME_ACTION_HISTORY_RET = 118
    GAME_MAP_MARK = 119
    GAME_MAP_MARK_RET = 120
    GAME_PAUSE = 211
    GAME_PAUSE_RET = 212
    GAME_PLAYER_STATUS = 215
    GAME_PLAYER_STATUS_RET = 216


class GeneralRetCode(IntEnum):
    """Mirrors `GeneralProtocol.RetCode`."""

    OK = 0
    SCENE_NOT_EXIST = 101
    SCENE_JOIN_FAILED = 102
    TEAM_NOT_EXIST = 601
    TEAM_JOIN_FAILED = 602
    TEAM_SCENE_START_FAILED = 603
    TEAM_FULL = 604
    TEAM_SCENE_START_FAILED_FULL = 605
    CLIENT_NET_LOST = 901


class PlayerSide(IntEnum):
    """Mirrors `Torappu.PlayerSide`."""

    INVALID = -1
    DEFAULT = 0
    SIDE_A = 1
    SIDE_B = 2
    SIDE_C = 3
    SIDE_D = 4


class MultiStageTargetPos(IntEnum):
    """Mirrors `Torappu.Multiplayer.MultiStageTargetPos`."""

    POS_RANDOM = 0
    POS_1 = 1
    POS_2 = 2
    POS_ENUM = 3


class PlayerOperator(IntEnum):
    """Mirrors `Torappu.Multiplayer.PlayerOperator`."""

    CHARACTER = 0
    ONLINE = 1
    COST = 2
    SKIP_RESTING = 3
    SPEED_UP = 4
    PAUSE = 5
    SYS_SET_STRIDE = 1000
    SYS_REPORT = 1001


class CharacterAction(IntEnum):
    """Mirrors `Torappu.Multiplayer.CharacterAction`."""

    SPAWN = 0
    WITHDRAW = 1
    SKILL = 2
    CHEAT = 6


class PlayerOnlineParam(IntEnum):
    """Mirrors `Torappu.Multiplayer.PlayerOnlineParam`."""

    ONLINE = 0
    OFFLINE = 1
    TIME_OUT = 2
    QUIT = 3


class PlayerMarkType(IntEnum):
    """Mirrors `Torappu.Multiplayer.PlayerMarkType`."""

    PIN = 0
    DUMMY_DRAG = 1
    EMOJI = 2


class PinType(IntEnum):
    """Mirrors `Torappu.Multiplayer.PinType`."""

    ATTENTION = 0
    WITHDRAW = 1
    ENEMY = 2
    BOAT_ENEMY = 3
    BOAT_ITEM = 4


class GamePauseParam(IntEnum):
    """Mirrors `Torappu.Multiplayer.GamePauseParam`."""

    NONE = 0
    ASK = 1
    STOP = 2
    CANCEL = 3
    REFUSE = 4
    SYS_START_PAUSE = 100
    SYS_STOP_PAUSE = 101


class BattlePlayerStatus(IntEnum):
    """Mirrors `Torappu.Multiplayer.BattlePlayerStatus`."""

    NORMAL = 0
    CANCEL = 1
    OFFLINE = 2


class SceneEndReason(IntEnum):
    """Mirrors `BattleProtocol.SceneEndReason`."""

    GAME_END_OK = 0
    PREPARE_TIMEOUT = 1
    SETTLE_TIMEOUT = 2
    ALL_PLAYER_LEAVE = 3
    TIME_LIMIT = 4
    FATAL_INCONSISTENT = 5
    ALL_LEAVE_TIME_LIMIT = 6
    SERVER_STOP = 9


class Direction(IntEnum):
    """Mirrors `Torappu.SharedConsts.Direction`."""

    UP = 0
    RIGHT = 1
    DOWN = 2
    LEFT = 3
    INVALID = 4


# ---------------------------------------------------------------------------
# Base classes for protocol messages (reuses shared WireStruct from net_wire)
# ---------------------------------------------------------------------------


class _ProtocolMessage(_WireStruct):
    MSG_ID: ClassVar[MsgId]


class _EmptyMessage(_ProtocolMessage):
    def write(self, w: ByteArrayWriter) -> None:
        pass

    @classmethod
    def read(cls: type[T], r: ByteArrayReader) -> T:
        return cls()


# ---------------------------------------------------------------------------
# Nested DTOs (exact 2.8.01 wire order verified against GameAssembly.dll)
# ---------------------------------------------------------------------------


@dataclass
class Card(_WireStruct):
    """`BattleProtocol.SceneJoinRet.Card` (`Read` @ `0x182DBA6D0`).

    EXACT 14-field wire order (differs from C# field order: `tmpl_id` is LAST!):
      1. `i32 inst_id`, 2. `i32 char_inst_id`, 3. `str2 char_id`, 4. `i32 level`,
      5. `i32 phase`, 6. `i32 favor_point`, 7. `i32 potential_rank`,
      8. `i32 skill_index`, 9. `i32 skill_level`, 10. `i32 spec_skill_level`,
      11. `str2 skin_id`, 12. `str2 equip_id`, 13. `i32 equip_level`,
      14. `str2 tmpl_id`.
    """

    inst_id: int = 0
    char_inst_id: int = 0
    char_id: str = ""
    level: int = 1
    phase: int = 0
    favor_point: int = 0
    potential_rank: int = 0
    skill_index: int = 0
    skill_level: int = 1
    spec_skill_level: int = 0
    skin_id: str = ""
    equip_id: str = ""
    equip_level: int = 0
    tmpl_id: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_int32(self.char_inst_id)
        w.write_string2(self.char_id)
        w.write_int32(self.level)
        w.write_int32(self.phase)
        w.write_int32(self.favor_point)
        w.write_int32(self.potential_rank)
        w.write_int32(self.skill_index)
        w.write_int32(self.skill_level)
        w.write_int32(self.spec_skill_level)
        w.write_string2(self.skin_id)
        w.write_string2(self.equip_id)
        w.write_int32(self.equip_level)
        w.write_string2(self.tmpl_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> Card:
        return cls(
            inst_id=r.read_int32(),
            char_inst_id=r.read_int32(),
            char_id=r.read_string2(),
            level=r.read_int32(),
            phase=r.read_int32(),
            favor_point=r.read_int32(),
            potential_rank=r.read_int32(),
            skill_index=r.read_int32(),
            skill_level=r.read_int32(),
            spec_skill_level=r.read_int32(),
            skin_id=r.read_string2(),
            equip_id=r.read_string2(),
            equip_level=r.read_int32(),
            tmpl_id=r.read_string2(),
        )


@dataclass
class NewPlayer(_WireStruct):
    """`BattleProtocol.SceneJoinRet.NewPlayer` (`Read` @ `0x182DC6D40`).

    Note: `index` (`sbyte`) is copied verbatim (no `+1`) into `UserInfo.pos`
    (`MultiStageTargetPos`) and then into `PlayerSide`:
      `1` = `PlayerSide.SIDE_A` (`POS_1`), `2` = `PlayerSide.SIDE_B` (`POS_2`).
    """

    uid: str = ""
    index: int = int(PlayerSide.SIDE_A)  # sbyte: 1=SIDE_A, 2=SIDE_B
    squad: list[Card] = field(default_factory=list)
    buff_id: str = ""
    fail: int = 0

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_sbyte(self.index)
        w.write_obj_list2(self.squad)
        w.write_string2(self.buff_id)
        w.write_int32(self.fail)

    @classmethod
    def read(cls, r: ByteArrayReader) -> NewPlayer:
        return cls(
            uid=r.read_string2(),
            index=r.read_sbyte(),
            squad=r.read_obj_list2(Card),
            buff_id=r.read_string2(),
            fail=r.read_int32(),
        )


@dataclass
class PlayerOprtData(_WireStruct):
    """`Torappu.Multiplayer.PlayerOprtData` (`ReadFrom` @ `0x182CBDF70`, `WriteTo` @ `0x182CBE1E0`).

    Wire layout:
      `u8 side`, `u8 oprt`, `u16 int_cnt`, `i32 * int_cnt`, `u16 str_cnt`, `str2 * str_cnt`.

    Conventions:
      - `oprt == PlayerOperator.CHARACTER (0)`:
        `int_params = [action, dir, row, col, uid]` (len 5), `str_params = [char_id]` (len 1).
      - All other `oprt` (`ONLINE=1`, `COST=2`, `SKIP_RESTING=3`, `SPEED_UP=4`, `PAUSE=5`):
        `int_params = [status]` (len 1), `str_params = []` (len 0).
    """

    side: int = int(PlayerSide.SIDE_A)
    oprt: int = int(PlayerOperator.CHARACTER)
    int_params: list[int] = field(default_factory=list)
    str_params: list[str] = field(default_factory=list)

    @classmethod
    def character(
        cls,
        *,
        side: int,
        action: int,
        direction: int = int(Direction.RIGHT),
        row: int = 0,
        col: int = 0,
        char_uid: int = 0,
        char_id: str = "",
    ) -> PlayerOprtData:
        return cls(
            side=int(side),
            oprt=int(PlayerOperator.CHARACTER),
            int_params=[int(action), int(direction), int(row), int(col), int(char_uid)],
            str_params=[char_id],
        )

    @classmethod
    def simple(cls, *, side: int, oprt: int, status: int = 0) -> PlayerOprtData:
        return cls(
            side=int(side),
            oprt=int(oprt),
            int_params=[int(status)],
            str_params=[],
        )

    @property
    def action(self) -> int:
        return self.int_params[0] if len(self.int_params) > 0 else 0

    @property
    def direction(self) -> int:
        return self.int_params[1] if len(self.int_params) > 1 else 0

    @property
    def row(self) -> int:
        return self.int_params[2] if len(self.int_params) > 2 else 0

    @property
    def col(self) -> int:
        return self.int_params[3] if len(self.int_params) > 3 else 0

    @property
    def char_uid(self) -> int:
        return (self.int_params[4] & 0xFFFFFFFF) if len(self.int_params) > 4 else 0

    @property
    def char_id(self) -> str:
        return self.str_params[0] if len(self.str_params) > 0 else ""

    @property
    def status(self) -> int:
        return self.int_params[0] if len(self.int_params) > 0 else 0

    def to_summary(self) -> dict[str, Any]:
        if int(self.oprt) == int(PlayerOperator.CHARACTER):
            return {
                "side": int(self.side),
                "oprt": int(self.oprt),
                "action": self.action,
                "dir": self.direction,
                "row": self.row,
                "col": self.col,
                "char_uid": self.char_uid,
                "char_id": self.char_id,
            }
        return {
            "side": int(self.side),
            "oprt": int(self.oprt),
            "status": self.status,
            "int_params": list(self.int_params),
            "str_params": list(self.str_params),
        }

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(int(self.side) & 0xFF)
        w.write_byte(int(self.oprt) & 0xFF)
        w.write_int32_bits_list2(self.int_params)
        w.write_str2_list2(self.str_params)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PlayerOprtData:
        side = r.read_byte()
        oprt = r.read_byte()
        int_params = r.read_int32_list2()
        str_params = r.read_str2_list2()
        return cls(side=side, oprt=oprt, int_params=int_params, str_params=str_params)


@dataclass
class StepData(_WireStruct):
    """`Torappu.Multiplayer.StepData` (`ReadFrom` @ `0x182CC21E0`).

    Wire layout:
      `u32 index`, `u32 duration` (ms), `List2<PlayerOprtData> oprts`, `i32 check_seq`.
    CRITICAL: `check_seq >= 0` triggers client `GameCheck` (`0x182CB61EC`);
    non-check steps MUST use `check_seq = NO_CHECK_SEQ (-1)`.
    """

    index: int = 0
    duration: int = 66
    oprts: list[PlayerOprtData] = field(default_factory=list)
    check_seq: int = NO_CHECK_SEQ

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.index)
        w.write_uint32(self.duration)
        w.write_obj_list2(self.oprts)
        w.write_int32(self.check_seq)

    @classmethod
    def read(cls, r: ByteArrayReader) -> StepData:
        return cls(
            index=r.read_uint32(),
            duration=r.read_uint32(),
            oprts=r.read_obj_list2(PlayerOprtData),
            check_seq=r.read_int32(),
        )


@dataclass
class GameMarkData:
    """`Torappu.Multiplayer.GameMarkData` (`WriteTo` @ `0x182CB8B80`, `ReadFrom` @ `0x182CB8790`).

    C->S (`GameMapMark = 119`) omits `side`:
      `u8 opr`, `u16 int_cnt`, `i32 * int_cnt`, `u16 str_cnt`, `str2 * str_cnt`.
    S->C (`GameMapMarkRet = 120`) prepends `u8 side` before the exact C->S bytes.

    Conventions:
      - `PIN (0)`:        `int_params = [pin_type, row, col]`, `str_params = []`
      - `DUMMY_DRAG (1)`: `int_params = [dir, row, col, char_uid]`, `str_params = [char_id]`
      - `EMOJI (2)`:      `int_params = []`, `str_params = [emoji_group, emoji_id]`
    """

    opr: int = int(PlayerMarkType.PIN)
    int_params: list[int] = field(default_factory=list)
    str_params: list[str] = field(default_factory=list)
    side: int = int(PlayerSide.DEFAULT)

    @classmethod
    def pin(cls, *, pin_type: int, row: int, col: int, side: int = 0) -> GameMarkData:
        return cls(
            opr=int(PlayerMarkType.PIN),
            int_params=[int(pin_type), int(row), int(col)],
            str_params=[],
            side=int(side),
        )

    @classmethod
    def dummy_drag(
        cls,
        *,
        direction: int,
        row: int,
        col: int,
        char_uid: int,
        char_id: str,
        side: int = 0,
    ) -> GameMarkData:
        return cls(
            opr=int(PlayerMarkType.DUMMY_DRAG),
            int_params=[int(direction), int(row), int(col), int(char_uid)],
            str_params=[char_id],
            side=int(side),
        )

    @classmethod
    def emoji(cls, *, emoji_group: str, emoji_id: str, side: int = 0) -> GameMarkData:
        return cls(
            opr=int(PlayerMarkType.EMOJI),
            int_params=[],
            str_params=[emoji_group, emoji_id],
            side=int(side),
        )

    def write_up(self, w: ByteArrayWriter) -> None:
        """Write C->S payload (`GameMapMark = 119`, NO `side` byte)."""
        w.write_byte(int(self.opr) & 0xFF)
        w.write_int32_bits_list2(self.int_params)
        w.write_str2_list2(self.str_params)

    def write_dn(self, w: ByteArrayWriter) -> None:
        """Write S->C payload (`GameMapMarkRet = 120`, WITH leading `u8 side`)."""
        w.write_byte(int(self.side) & 0xFF)
        self.write_up(w)

    @classmethod
    def read_up(cls, r: ByteArrayReader) -> GameMarkData:
        """Read C->S payload (`GameMapMark = 119`, NO `side` byte)."""
        opr = r.read_byte()
        int_params = r.read_int32_list2()
        str_params = r.read_str2_list2()
        return cls(opr=opr, int_params=int_params, str_params=str_params, side=0)

    @classmethod
    def read_dn(cls, r: ByteArrayReader) -> GameMarkData:
        """Read S->C payload (`GameMapMarkRet = 120`, WITH leading `u8 side`)."""
        side = r.read_byte()
        opr = r.read_byte()
        int_params = r.read_int32_list2()
        str_params = r.read_str2_list2()
        return cls(opr=opr, int_params=int_params, str_params=str_params, side=side)


# ---------------------------------------------------------------------------
# Protocol Messages (SystemProtocol, GeneralProtocol, BattleProtocol)
# ---------------------------------------------------------------------------


@dataclass
class HeartBeat(_ProtocolMessage):
    """`SystemProtocol.HeartBeat` (ID 1, C->S, `OnWrite` @ `0x182BB5270`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.HEART_BEAT
    seq: int = 0
    time: int = 0  # Client Stopwatch.ElapsedTicks (int64)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.seq)
        w.write_int64(self.time)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HeartBeat:
        return cls(seq=r.read_uint32(), time=r.read_int64())


@dataclass
class HeartBeatRet(_ProtocolMessage):
    """`SystemProtocol.HeartBeatRet` (ID 2, S->C, `OnRead` @ `0x182BB50A0`).

    Server echoes client's exact `seq` and `time` ticks so `ServerHeartBeat.ProcHeartBeatRet`
    (`0x182BBE940`) calculates exact RTT via `_Ticks2Ms(_GetTicks() - ret.time)`.
    """

    MSG_ID: ClassVar[MsgId] = MsgId.HEART_BEAT_RET
    seq: int = 0
    time: int = 0

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.seq)
        w.write_int64(self.time)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HeartBeatRet:
        return cls(seq=r.read_uint32(), time=r.read_int64())


@dataclass
class MsgNotify(_ProtocolMessage):
    """`GeneralProtocol.MSG_NOTIFY` (ID 3, C->S)."""

    MSG_ID: ClassVar[MsgId] = MsgId.MSG_NOTIFY
    msg: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.msg)

    @classmethod
    def read(cls, r: ByteArrayReader) -> MsgNotify:
        return cls(msg=r.read_string2())


@dataclass
class MsgNotifyRet(_ProtocolMessage):
    """`GeneralProtocol.MsgNotifyRet` (ID 4, S->C, `OnRead` @ `0x182DBCED0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.MSG_NOTIFY_RET
    msg: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.msg)

    @classmethod
    def read(cls, r: ByteArrayReader) -> MsgNotifyRet:
        return cls(msg=r.read_string2())


@dataclass
class SceneJoin(_ProtocolMessage):
    """`BattleProtocol.SceneJoin` (ID 101, C->S, `OnWrite` @ `0x182DC8E40`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_JOIN
    uid: str = ""
    scene_id: str = ""
    token: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_string2(self.scene_id)
        w.write_string2(self.token)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SceneJoin:
        return cls(
            uid=r.read_string2(),
            scene_id=r.read_string2(),
            token=r.read_string2(),
        )


@dataclass
class SceneJoinRet(_ProtocolMessage):
    """`BattleProtocol.SceneJoinRet` (ID 102, S->C, `OnRead` @ `0x182DC86D0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_JOIN_RET
    code: int = int(GeneralRetCode.OK)
    now_ts: int = 0
    create_ts: int = 0
    force_end_ts: int = 0
    new_token: str = ""
    stage_id: str = ""
    stage_seed: int = 0
    reverse: bool = False
    players: list[NewPlayer] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(int(self.code))
        w.write_int64(self.now_ts)
        w.write_int64(self.create_ts)
        w.write_int64(self.force_end_ts)
        w.write_string2(self.new_token)
        w.write_string2(self.stage_id)
        w.write_int32(self.stage_seed)
        w.write_bool(self.reverse)
        w.write_obj_list2(self.players)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SceneJoinRet:
        return cls(
            code=r.read_int32(),
            now_ts=r.read_int64(),
            create_ts=r.read_int64(),
            force_end_ts=r.read_int64(),
            new_token=r.read_string2(),
            stage_id=r.read_string2(),
            stage_seed=r.read_int32(),
            reverse=r.read_bool(),
            players=r.read_obj_list2(NewPlayer),
        )


@dataclass
class SceneReady(_EmptyMessage):
    """`BattleProtocol.SceneReady` (ID 103, C->S, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_READY


@dataclass
class SceneReadyRet(_EmptyMessage):
    """`BattleProtocol.SceneReadyRet` (ID 104, S->C, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_READY_RET


@dataclass
class SceneQuitUp(_EmptyMessage):
    """`BattleProtocol.SceneQuitUp` (ID 105, C->S, empty — verified no `OnWrite`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_QUIT_UP


@dataclass
class SceneQuitDn(_EmptyMessage):
    """`BattleProtocol.SceneQuitDn` (ID 106, S->C, empty — verified no `OnRead`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_QUIT_DN


@dataclass
class GameSettle(_ProtocolMessage):
    """`BattleProtocol.GameSettle` (ID 107, C->S, `OnWrite` @ `0x182DBBA40`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_SETTLE
    oprt: int = 0  # u8
    checksum: int = 0  # C# uint written via WriteInt32 (raw 4 bytes)
    hp: int = 0
    kill_cnt: int = 0
    result_info: str = ""
    battle_stats: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(int(self.oprt) & 0xFF)
        w.write_int32_bits(self.checksum)
        w.write_int32(self.hp)
        w.write_int32(self.kill_cnt)
        w.write_string2(self.result_info)
        w.write_string2(self.battle_stats)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameSettle:
        return cls(
            oprt=r.read_byte(),
            checksum=r.read_uint32(),
            hp=r.read_int32(),
            kill_cnt=r.read_int32(),
            result_info=r.read_string2(),
            battle_stats=r.read_string2(),
        )


@dataclass
class GameSettleRet(_ProtocolMessage):
    """`BattleProtocol.GameSettleRet` (ID 108, S->C, `OnRead` @ `0x182DBB8F0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_SETTLE_RET
    result: int = 0  # u8
    has_settle: bool = True
    start_ts: int = 0
    end_ts: int = 0

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(int(self.result) & 0xFF)
        w.write_bool(self.has_settle)
        w.write_int64(self.start_ts)
        w.write_int64(self.end_ts)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameSettleRet:
        return cls(
            result=r.read_byte(),
            has_settle=r.read_bool(),
            start_ts=r.read_int64(),
            end_ts=r.read_int64(),
        )


@dataclass
class SceneEnd(_EmptyMessage):
    """`BattleProtocol.SceneEnd` (ID 109, C->S, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_END


@dataclass
class SceneEndRet(_ProtocolMessage):
    """`BattleProtocol.SceneEndRet` (ID 110, S->C, `OnRead` @ `0x182DC8560`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.SCENE_END_RET
    reason: int = int(SceneEndReason.GAME_END_OK)  # u8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(int(self.reason) & 0xFF)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SceneEndRet:
        return cls(reason=r.read_byte())


@dataclass
class GameAction(_ProtocolMessage):
    """`BattleProtocol.GameAction` (ID 111, C->S, `OnWrite` @ `0x182DBADE0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_ACTION
    oprts: list[PlayerOprtData] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.oprts)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameAction:
        return cls(oprts=r.read_obj_list2(PlayerOprtData))


@dataclass
class GameActionRet(_EmptyMessage):
    """`BattleProtocol.GameActionRet` (ID 112, S->C, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_ACTION_RET


@dataclass
class GameStep(_EmptyMessage):
    """`BattleProtocol.GameStep` (ID 113, C->S, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_STEP


@dataclass
class GameStepRet(_ProtocolMessage):
    """`BattleProtocol.GameStepRet` (ID 114, S->C, `OnRead` @ `0x182DBBCA0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_STEP_RET
    step: StepData = field(default_factory=StepData)

    def write(self, w: ByteArrayWriter) -> None:
        self.step.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameStepRet:
        return cls(step=StepData.read(r))


@dataclass
class GameCheck(_ProtocolMessage):
    """`BattleProtocol.GameCheck` (ID 115, C->S, `OnWrite` @ `0x182DBB180`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_CHECK
    seq: int = 0
    checksum: int = 0  # C# uint written via WriteInt32 (raw 4 bytes)
    hp: int = 0

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.seq)
        w.write_int32_bits(self.checksum)
        w.write_int32(self.hp)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameCheck:
        return cls(
            seq=r.read_int32(),
            checksum=r.read_uint32(),
            hp=r.read_int32(),
        )


@dataclass
class GameCheckRet(_ProtocolMessage):
    """`BattleProtocol.GameCheckRet` (ID 116, S->C, `OnRead` @ `0x182DBB090`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_CHECK_RET
    fail_seq: int = 0

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.fail_seq)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameCheckRet:
        return cls(fail_seq=r.read_int32())


@dataclass
class GameActionHistory(_ProtocolMessage):
    """`BattleProtocol.GameActionHistory` (ID 117, C->S, `OnWrite` @ `0x182DBAAF0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_ACTION_HISTORY
    from_seq: int = 0  # u32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.from_seq)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameActionHistory:
        return cls(from_seq=r.read_uint32())


@dataclass
class GameActionHistoryRet(_ProtocolMessage):
    """`BattleProtocol.GameActionHistoryRet` (ID 118, S->C, `OnRead` @ `0x182DBA7F0`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_ACTION_HISTORY_RET
    steps: list[StepData] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.steps)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameActionHistoryRet:
        return cls(steps=r.read_obj_list2(StepData))


@dataclass
class GameMapMark(_ProtocolMessage):
    """`BattleProtocol.GameMapMark` (ID 119, C->S, `OnWrite` @ `0x182DBB440`, NO `side`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_MAP_MARK
    mark: GameMarkData = field(default_factory=GameMarkData)

    def write(self, w: ByteArrayWriter) -> None:
        self.mark.write_up(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameMapMark:
        return cls(mark=GameMarkData.read_up(r))


@dataclass
class GameMapMarkRet(_ProtocolMessage):
    """`BattleProtocol.GameMapMarkRet` (ID 120, S->C, `OnRead` @ `0x182DBB290`, WITH `u8 side`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_MAP_MARK_RET
    mark: GameMarkData = field(default_factory=GameMarkData)

    def write(self, w: ByteArrayWriter) -> None:
        self.mark.write_dn(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> GameMapMarkRet:
        return cls(mark=GameMarkData.read_dn(r))


@dataclass
class GamePause(_ProtocolMessage):
    """`BattleProtocol.GamePause` (ID 211, C->S, `OnWrite` @ `0x182DBB640`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_PAUSE
    opr: int = int(GamePauseParam.NONE)  # i8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_sbyte(int(self.opr))

    @classmethod
    def read(cls, r: ByteArrayReader) -> GamePause:
        return cls(opr=r.read_sbyte())


@dataclass
class GamePauseRet(_ProtocolMessage):
    """`BattleProtocol.GamePauseRet` (ID 212, S->C, `OnRead` @ `0x182DBB530`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_PAUSE_RET
    uid: str = ""
    opr: int = int(GamePauseParam.NONE)  # i8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_sbyte(int(self.opr))

    @classmethod
    def read(cls, r: ByteArrayReader) -> GamePauseRet:
        return cls(uid=r.read_string2(), opr=r.read_sbyte())


@dataclass
class GamePlayerStatus(_EmptyMessage):
    """`BattleProtocol.GamePlayerStatus` (ID 215, C->S, empty)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_PLAYER_STATUS


@dataclass
class GamePlayerStatusRet(_ProtocolMessage):
    """`BattleProtocol.GamePlayerStatusRet` (ID 216, S->C, `OnRead` @ `0x182DBB730`)."""

    MSG_ID: ClassVar[MsgId] = MsgId.GAME_PLAYER_STATUS_RET
    uid: str = ""
    status: int = int(BattlePlayerStatus.NORMAL)  # i8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_sbyte(int(self.status))

    @classmethod
    def read(cls, r: ByteArrayReader) -> GamePlayerStatusRet:
        return cls(uid=r.read_string2(), status=r.read_sbyte())


# ---------------------------------------------------------------------------
# Message Registry & Outer Frame / Packet Codec
# ---------------------------------------------------------------------------

MSG_ID_TO_CLASS: dict[int, type[_ProtocolMessage]] = {
    MsgId.HEART_BEAT: HeartBeat,
    MsgId.HEART_BEAT_RET: HeartBeatRet,
    MsgId.MSG_NOTIFY: MsgNotify,
    MsgId.MSG_NOTIFY_RET: MsgNotifyRet,
    MsgId.SCENE_JOIN: SceneJoin,
    MsgId.SCENE_JOIN_RET: SceneJoinRet,
    MsgId.SCENE_READY: SceneReady,
    MsgId.SCENE_READY_RET: SceneReadyRet,
    MsgId.SCENE_QUIT_UP: SceneQuitUp,
    MsgId.SCENE_QUIT_DN: SceneQuitDn,
    MsgId.GAME_SETTLE: GameSettle,
    MsgId.GAME_SETTLE_RET: GameSettleRet,
    MsgId.SCENE_END: SceneEnd,
    MsgId.SCENE_END_RET: SceneEndRet,
    MsgId.GAME_ACTION: GameAction,
    MsgId.GAME_ACTION_RET: GameActionRet,
    MsgId.GAME_STEP: GameStep,
    MsgId.GAME_STEP_RET: GameStepRet,
    MsgId.GAME_CHECK: GameCheck,
    MsgId.GAME_CHECK_RET: GameCheckRet,
    MsgId.GAME_ACTION_HISTORY: GameActionHistory,
    MsgId.GAME_ACTION_HISTORY_RET: GameActionHistoryRet,
    MsgId.GAME_MAP_MARK: GameMapMark,
    MsgId.GAME_MAP_MARK_RET: GameMapMarkRet,
    MsgId.GAME_PAUSE: GamePause,
    MsgId.GAME_PAUSE_RET: GamePauseRet,
    MsgId.GAME_PLAYER_STATUS: GamePlayerStatus,
    MsgId.GAME_PLAYER_STATUS_RET: GamePlayerStatusRet,
}


def encode_payload(msg: _ProtocolMessage | None) -> bytes:
    """Serialize `msg` into a raw payload (without the 8-byte TCP frame header)."""
    if msg is None:
        return b""
    w = ByteArrayWriter()
    msg.write(w)
    return w.to_bytes()


def encode_packet(msg_id: int, msg: _ProtocolMessage | None) -> bytes:
    """Serialize `msg` into a complete TCP frame: `[u32 len][u32 msg_id][body]`."""
    return encode_frame(msg_id, encode_payload(msg))


def encode_message(msg: _ProtocolMessage) -> bytes:
    """Serialize a typed `_ProtocolMessage` using its `MSG_ID` into a complete TCP frame."""
    return encode_packet(msg.MSG_ID, msg)


def decode_packet(
    msg_id: int,
    payload: bytes | bytearray | memoryview,
    *,
    strict: bool = True,
) -> _ProtocolMessage:
    """Decode `payload` (after stripping 8B header) for `msg_id`."""
    mid = int(msg_id)
    cls = MSG_ID_TO_CLASS.get(mid)
    if cls is None:
        raise CodecError(f"Unknown BattleProtocol msg_id: {mid}")

    r = ByteArrayReader(payload)
    msg = cls.read(r)
    if strict and r.bytes_available != 0:
        raise CodecError(
            f"Trailing {r.bytes_available} unread bytes in msg_id={mid} ({cls.__name__})"
        )
    return msg


def decode_frame(
    data: bytes | bytearray | memoryview,
    *,
    strict: bool = True,
) -> tuple[int, _ProtocolMessage, int] | None:
    """Decode one full TCP frame -> `(msg_id, msg, consumed_bytes)` or `None`."""
    res = try_decode_frame(data)
    if res is None:
        return None
    msg_id, payload, consumed = res
    msg = decode_packet(msg_id, payload, strict=strict)
    return msg_id, msg, consumed
