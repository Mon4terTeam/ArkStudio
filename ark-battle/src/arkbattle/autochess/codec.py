"""Disassembly-verified Big-Endian binary wire codec for Arknights 2.8.01 AutoChess.

Matches the exact runtime wire layout of `GameAssembly.dll`:
  - Framing:  `ServerNetMsgSerializer` (`HEAD_SIZE = 8`):
              `[uint32_be payload_len][uint32_be msg_id][payload]`
  - RRP:      `RRPairMsgProcessor` (`RRP_MSG_IDS = {317, 354, 359, 360, 823, 824}`):
              prepends `[int32_be req_id]` at payload byte 0 before body.
  - Primitives: `Torappu.DataStream.ByteArray` (Big-Endian, `m_inc = -8`) +
                `Torappu.DataStream.DataStreamUtil`.
  - Critical verified wire rules (from `extract_autochess_wire.py`):
      * `DataStreamUtil.ReadNullable<T>` (`0x4770490`) uses a **2-byte `uint16_be`**
        count prefix (`0` = None, `1` = present + T), NOT a 1-byte bool!
      * `DataStreamUtil.ReadClass<T>` / `Read<T>` / `Write<T>` / `DnProtocol<T>`
        have **zero prefix bytes** (read/write T directly).
      * `DataStreamUtil.ReadList2(List<string>)` & `WriteList2(IList<string>)`
        encode `uint16_be` count + `String2` (`uint16_be` byte len + UTF-8).
      * Wire field order differs from C# field declaration order in 4 classes:
          - `CommonJoinDn` (6): `svr_time (i64)`, `ret_code (i32)`, `reason (str2)`
          - `AutoChessBattleChessBondInfo`: `is_active (bool)`, `stack_persist_cnt (i16)`,
            `stack_tmp_cnt (i16)`, `bond_identifier (u8)`, `char_cnt (u8)`
          - `AutoChessBattleChessPosUnitInfo`: `inst_id (i32)`, `position (i32)`,
            `direction (u8 enum)`, `chess_type (u8 enum)`
          - `AutoChessBattleStoreGoodInfo`: `slot_id (u8)`, `price (u8)`,
            `chess_identifier (i16)`, `is_frozen (bool)`
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, TypeVar

T = TypeVar("T")
E = TypeVar("E", bound=IntEnum)

HEAD_SIZE = 8
MAX_FRAME_PAYLOAD = 4 * 1024 * 1024
_HEADER_STRUCT = struct.Struct(">II")
_REQ_ID_STRUCT = struct.Struct(">i")

# IRRPProtocol message IDs (prepend int32_be req_id at payload byte 0)
BATTLE_RRP_MSG_IDS: frozenset[int] = frozenset({317, 354, 359, 360})
RRP_MSG_IDS: frozenset[int] = frozenset({317, 354, 359, 360, 823, 824})


class CodecError(ValueError):
    """Raised when binary wire encoding or decoding fails."""


# ---------------------------------------------------------------------------
# Enums (exact values verified against dump.cs)
# ---------------------------------------------------------------------------


class MsgId(IntEnum):
    # SystemProtocol
    HEART_BEAT = 1
    HEART_BEAT_RET = 2
    # CommonServerProtocol
    COMMON_JOIN_UP = 5
    COMMON_JOIN_DN = 6
    # AutoChessBattleProtocol (all 49 MsgIds)
    QUIT_UP = 105
    PLAYER_KICK_DN = 110
    ALL_STATE_SYNC_DN = 300
    CHANGE_STATUS_DN = 302
    LOADING_READY_UP = 303
    PREPARATION_STATUS_DN = 306
    PREPARATION_READY_UP = 307
    PLAYER_STATUS_DN = 310
    SELF_BATTLE_FINISH_UP = 311
    HELP_BATTLE_FINISH_UP = 313
    SHOP_REFRESH_UP = 315
    SHOP_BUY_CHESS_UP = 317          # RRP -> 354
    SHOP_FROZE_UP = 319
    SHOP_FROZE_DN = 320
    SHOP_UPGRADE_UP = 321
    USE_EQUIP_UP = 323
    DESTROY_CHESS_UP = 325
    CHANGE_POSITION_UP = 327
    CHANGE_POSITION_DN = 328
    SP_PREPARATION_PICK_UP = 331
    SP_PREPARATION_PICK_DN = 332
    SELF_CHOICE_PICK_UP = 333
    SELF_BATTLE_KILL_ENEMY_UP = 335
    SELF_BATTLE_ENEMY_ESCAPE_UP = 337
    SELF_BATTLE_ADD_BOND_UP = 339
    ACTION_UP = 341
    HISTORY_UP = 343
    HISTORY_DN = 344
    STEP_DN = 348
    USE_MAGIC_UP = 351
    PREPARATION_STATUS_RESP = 354    # RRP response to 317
    OBSERVE_UP = 355
    CANCEL_OBSERVE_UP = 357
    DEAD_AUTO_OB_UP = 359            # RRP -> 360
    DEAD_AUTO_OB_DN = 360            # RRP response to 359
    SETTLE_LIKE_UP = 361
    SETTLE_LIKE_DN = 362
    CHAT_REQ = 363
    CHAT_DN = 364
    BROADCAST_UP = 365
    BROADCAST_DN = 366
    HELP_BATTLE_KILL_ENEMY_UP = 367
    HELP_BATTLE_ENEMY_ESCAPE_UP = 369
    SELF_BATTLE_INFO_UP = 371
    PAUSE_UP = 372
    RESUME_UP = 374
    USE_PLAYER_SKILL_UP = 376
    QUICK_VIEW_UP = 378
    QUICK_VIEW_DN = 379


class CommonProtocolRetCode(IntEnum):
    OK = 0
    SCENE_NOT_EXIST = 101
    SCENE_JOIN_FAILED = 102
    TEAM_NOT_EXIST = 601
    TEAM_JOIN_FAILED = 602
    TEAM_SCENE_START_FAILED = 603
    TEAM_FULL = 604
    TEAM_SCENE_START_FAILED_FULL = 605


class AutoChessBattleSceneEndReasonType(IntEnum):
    SCENE_END_OK = 0
    SCENE_END_QUITE = 7
    SCENE_END_NEGATIVE_GAME = 8


class AutoChessBattlePreparationReadyType(IntEnum):
    CANCEL_READY = 0
    READY = 1


class AutoChessBattleShopGoodsType(IntEnum):
    NORMAL = 0
    COMB = 1
    BUFF = 2


class AutoChessPlayerGameStateType(IntEnum):
    LOADING_NOT_READY = 0
    LOADING_READY = 1
    PREPARATION_NOT_READY = 2
    PREPARATION_READY = 3
    BATTLE_NOT_COMPLETE = 4
    BATTLE_COMPLETE = 5


class AutoChessPlayerConnectStateType(IntEnum):
    ONLINE = 1
    MISS_CONN = 2
    QUIT = 3


class AutoChessSettleStateType(IntEnum):
    FAILED = 0
    SUCCESS = 1


class AutoChessBattleDamageSrcType(IntEnum):
    UNKNOWN = 0
    CHAR = 1
    TRAP = 2
    NOSOURCE_CHAR = 3


class AutoChessGameStateType(IntEnum):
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
    PREPARE_RESTART = 102
    SP_PREPARE_RESTART = 103
    BOSS_BATTLE_RESTART = 104


class BossPlayerGroup(IntEnum):
    BOSS_PLAYER_GROUP_1 = 1
    BOSS_PLAYER_GROUP_2 = 2


class PlayerSkillTargetType(IntEnum):
    NO_TARGET = 0
    COMMON_CHESS = 1
    SHOP_SLOT = 2
    HAND_CHAR_CHESS = 3
    HAND_EQUIP_CHESS = 4
    MAP_TILE = 5


class AutoChessBattleStepActionOperate(IntEnum):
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


class AutoChessItemType(IntEnum):
    CHAR = 0
    EQUIP = 1
    MAGIC = 2
    TOKEN = 3


class Direction(IntEnum):
    """Mirrors `Torappu.SharedConsts.Direction`."""
    UP = 0
    RIGHT = 1
    DOWN = 2
    LEFT = 3
    INVALID = 4


class PreparationStatusRespRetCode(IntEnum):
    """Mirrors `AutoChessScenePreparationStatusResp.RetCode`."""
    SUC = 0
    FAIL = 1


# ---------------------------------------------------------------------------
# Big-Endian ByteArrayWriter & ByteArrayReader
# (Matches Torappu.DataStream.ByteArray + Torappu.DataStream.DataStreamUtil)
# ---------------------------------------------------------------------------


def _as_enum(enum_cls: type[E], raw: int) -> E | int:
    try:
        return enum_cls(raw)
    except ValueError:
        return raw


class ByteArrayWriter:
    """Big-Endian binary writer matching `Torappu.DataStream.ByteArray` & `DataStreamUtil`."""

    __slots__ = ("_buf",)

    def __init__(self) -> None:
        self._buf = bytearray()

    def to_bytes(self) -> bytes:
        return bytes(self._buf)

    def __len__(self) -> int:
        return len(self._buf)

    # --- Primitive writes ---

    def write_bool(self, v: bool) -> None:
        self._buf.append(1 if v else 0)

    def write_sbyte(self, v: int) -> None:
        iv = int(v)
        if not -128 <= iv <= 127:
            raise CodecError(f"sbyte out of range [-128, 127]: {iv}")
        self._buf.extend(struct.pack(">b", iv))

    def write_byte(self, v: int) -> None:
        iv = int(v)
        if not 0 <= iv <= 255:
            raise CodecError(f"byte out of range [0, 255]: {iv}")
        self._buf.append(iv)

    def write_int16(self, v: int) -> None:
        iv = int(v)
        if not -32768 <= iv <= 32767:
            raise CodecError(f"int16 out of range [-32768, 32767]: {iv}")
        self._buf.extend(struct.pack(">h", iv))

    def write_uint16(self, v: int) -> None:
        iv = int(v)
        if not 0 <= iv <= 65535:
            raise CodecError(f"uint16 out of range [0, 65535]: {iv}")
        self._buf.extend(struct.pack(">H", iv))

    def write_int32(self, v: int) -> None:
        iv = int(v)
        if not -2147483648 <= iv <= 2147483647:
            raise CodecError(f"int32 out of range: {iv}")
        self._buf.extend(struct.pack(">i", iv))

    def write_uint32(self, v: int) -> None:
        iv = int(v)
        if not 0 <= iv <= 4294967295:
            raise CodecError(f"uint32 out of range: {iv}")
        self._buf.extend(struct.pack(">I", iv))

    def write_int64(self, v: int) -> None:
        iv = int(v)
        if not -(1 << 63) <= iv <= (1 << 63) - 1:
            raise CodecError(f"int64 out of range: {iv}")
        self._buf.extend(struct.pack(">q", iv))

    def write_uint64(self, v: int) -> None:
        iv = int(v)
        if not 0 <= iv <= (1 << 64) - 1:
            raise CodecError(f"uint64 out of range: {iv}")
        self._buf.extend(struct.pack(">Q", iv))

    def write_float32(self, v: float) -> None:
        self._buf.extend(struct.pack(">f", float(v)))

    def write_bytes(self, data: bytes | bytearray | memoryview) -> None:
        self._buf.extend(data)

    def write_string(self, v: str | None) -> None:
        """1-byte length prefix + UTF-8 (`ByteArray.WriteString`)."""
        raw = (v or "").encode("utf-8")
        if len(raw) > 255:
            raise CodecError(f"String1 exceeds 255 UTF-8 bytes: {len(raw)}")
        self._buf.append(len(raw))
        self._buf.extend(raw)

    def write_string2(self, v: str | None) -> None:
        """2-byte Big-Endian length prefix + UTF-8 (`ByteArray.WriteString2`)."""
        raw = (v or "").encode("utf-8")
        if len(raw) > 65535:
            raise CodecError(f"String2 exceeds 65535 UTF-8 bytes: {len(raw)}")
        self._buf.extend(struct.pack(">H", len(raw)))
        self._buf.extend(raw)

    def write_byte_enum(self, v: int | IntEnum) -> None:
        """1-byte enum (`DataStreamUtil.WriteByteEnum<TEnum>`)."""
        self.write_byte(int(v))

    # --- Container helpers (DataStreamUtil) ---

    def write_list(self, items: list[T], elem_writer: Callable[[ByteArrayWriter, T], None]) -> None:
        """1-byte count + elements."""
        self.write_byte(len(items))
        for item in items:
            elem_writer(self, item)

    def write_list2(self, items: list[T], elem_writer: Callable[[ByteArrayWriter, T], None]) -> None:
        """2-byte Big-Endian count + elements (`DataStreamUtil.WriteList2<T>`)."""
        self.write_uint16(len(items))
        for item in items:
            elem_writer(self, item)

    def write_obj_list2(self, items: list[Any]) -> None:
        """2-byte count + `item.write(self)` for `IStreamSerialize` objects."""
        self.write_uint16(len(items))
        for item in items:
            item.write(self)

    def write_int32_list2(self, items: list[int]) -> None:
        self.write_uint16(len(items))
        for v in items:
            self.write_int32(v)

    def write_int16_list2(self, items: list[int]) -> None:
        self.write_uint16(len(items))
        for v in items:
            self.write_int16(v)

    def write_byte_list2(self, items: list[int]) -> None:
        self.write_uint16(len(items))
        for v in items:
            self.write_byte(v)

    def write_str2_list2(self, items: list[str]) -> None:
        self.write_uint16(len(items))
        for s in items:
            self.write_string2(s)

    def write_byte_enum_list2(self, items: list[int | IntEnum]) -> None:
        self.write_uint16(len(items))
        for e in items:
            self.write_byte_enum(e)

    def write_nullable(
        self,
        item: T | None,
        elem_writer: Callable[[ByteArrayWriter, T], None] | None = None,
    ) -> None:
        """Matches `DataStreamUtil.ReadNullable<T>` (`0x4770490`): uint16 count (0 or 1) + body."""
        if item is None:
            self.write_uint16(0)
            return
        self.write_uint16(1)
        if elem_writer is not None:
            elem_writer(self, item)
        else:
            item.write(self)  # type: ignore[attr-defined]

    def write_str2_dic2(
        self,
        mapping: dict[str, T],
        val_writer: Callable[[ByteArrayWriter, T], None],
    ) -> None:
        """Matches `DataStreamUtil.ReadStr2Dic2<T>`: uint16 count + (String2 key, value) pairs."""
        self.write_uint16(len(mapping))
        for k, v in mapping.items():
            self.write_string2(k)
            val_writer(self, v)

    def write_int_dic2(
        self,
        mapping: dict[int, T],
        val_writer: Callable[[ByteArrayWriter, T], None],
    ) -> None:
        """uint16 count + (int32 key, value) pairs."""
        self.write_uint16(len(mapping))
        for k, v in mapping.items():
            self.write_int32(k)
            val_writer(self, v)


class ByteArrayReader:
    """Big-Endian binary reader matching `Torappu.DataStream.ByteArray` & `DataStreamUtil`."""

    __slots__ = ("_buf", "_pos", "_size")

    def __init__(self, data: bytes | bytearray | memoryview) -> None:
        self._buf = memoryview(data)
        self._pos = 0
        self._size = len(self._buf)

    @property
    def position(self) -> int:
        return self._pos

    @property
    def bytes_available(self) -> int:
        return self._size - self._pos

    def _take(self, n: int) -> memoryview:
        end = self._pos + n
        if end > self._size:
            raise CodecError(
                f"Unexpected EOF: need {n} bytes at pos {self._pos}, only {self._size - self._pos} available"
            )
        chunk = self._buf[self._pos : end]
        self._pos = end
        return chunk

    # --- Primitive reads ---

    def read_bool(self) -> bool:
        return self._take(1)[0] != 0

    def read_sbyte(self) -> int:
        return struct.unpack(">b", self._take(1))[0]

    def read_byte(self) -> int:
        return self._take(1)[0]

    def read_int16(self) -> int:
        return struct.unpack(">h", self._take(2))[0]

    def read_uint16(self) -> int:
        return struct.unpack(">H", self._take(2))[0]

    def read_int32(self) -> int:
        return struct.unpack(">i", self._take(4))[0]

    def read_uint32(self) -> int:
        return struct.unpack(">I", self._take(4))[0]

    def read_int64(self) -> int:
        return struct.unpack(">q", self._take(8))[0]

    def read_uint64(self) -> int:
        return struct.unpack(">Q", self._take(8))[0]

    def read_float32(self) -> float:
        return struct.unpack(">f", self._take(4))[0]

    def read_bytes(self, n: int) -> bytes:
        return bytes(self._take(n))

    def read_string(self) -> str:
        """1-byte length prefix + UTF-8 (`ByteArray.ReadString`)."""
        n = self.read_byte()
        if n == 0:
            return ""
        return bytes(self._take(n)).decode("utf-8")

    def read_string2(self) -> str:
        """2-byte Big-Endian length prefix + UTF-8 (`ByteArray.ReadString2`)."""
        n = self.read_uint16()
        if n == 0:
            return ""
        return bytes(self._take(n)).decode("utf-8")

    def read_byte_enum(self, enum_cls: type[E]) -> E | int:
        return _as_enum(enum_cls, self.read_byte())

    # --- Container helpers (DataStreamUtil) ---

    def read_list(self, elem_reader: Callable[[ByteArrayReader], T]) -> list[T]:
        count = self.read_byte()
        return [elem_reader(self) for _ in range(count)]

    def read_list2(self, elem_reader: Callable[[ByteArrayReader], T]) -> list[T]:
        count = self.read_uint16()
        return [elem_reader(self) for _ in range(count)]

    def read_obj_list2(self, cls: type[T]) -> list[T]:
        count = self.read_uint16()
        return [cls.read(self) for _ in range(count)]  # type: ignore[attr-defined]

    def read_int32_list2(self) -> list[int]:
        count = self.read_uint16()
        return [self.read_int32() for _ in range(count)]

    def read_int16_list2(self) -> list[int]:
        count = self.read_uint16()
        return [self.read_int16() for _ in range(count)]

    def read_byte_list2(self) -> list[int]:
        count = self.read_uint16()
        return [self.read_byte() for _ in range(count)]

    def read_str2_list2(self) -> list[str]:
        count = self.read_uint16()
        return [self.read_string2() for _ in range(count)]

    def read_byte_enum_list2(self, enum_cls: type[E]) -> list[E | int]:
        count = self.read_uint16()
        return [self.read_byte_enum(enum_cls) for _ in range(count)]

    def read_nullable(self, elem_reader: Callable[[ByteArrayReader], T]) -> T | None:
        """Matches `DataStreamUtil.ReadNullable<T>` (`0x4770490`): uint16 count (0 = None)."""
        count = self.read_uint16()
        result: T | None = None
        for idx in range(count):
            val = elem_reader(self)
            if idx == 0:
                result = val
        return result

    def read_str2_dic2(self, val_reader: Callable[[ByteArrayReader], T]) -> dict[str, T]:
        count = self.read_uint16()
        out: dict[str, T] = {}
        for _ in range(count):
            k = self.read_string2()
            out[k] = val_reader(self)
        return out

    def read_int_dic2(self, val_reader: Callable[[ByteArrayReader], T]) -> dict[int, T]:
        count = self.read_uint16()
        out: dict[int, T] = {}
        for _ in range(count):
            k = self.read_int32()
            out[k] = val_reader(self)
        return out


# ---------------------------------------------------------------------------
# Base mixin for serializable dataclasses
# ---------------------------------------------------------------------------


class _WireStruct:
    def write(self, w: ByteArrayWriter) -> None:
        raise NotImplementedError

    @classmethod
    def read(cls: type[T], r: ByteArrayReader) -> T:
        raise NotImplementedError

    def encode(self) -> bytes:
        w = ByteArrayWriter()
        self.write(w)
        return w.to_bytes()

    @classmethod
    def decode(cls: type[T], data: bytes | bytearray | memoryview, *, strict: bool = True) -> T:
        r = ByteArrayReader(data)
        obj = cls.read(r)  # type: ignore[attr-defined]
        if strict and r.bytes_available != 0:
            raise CodecError(
                f"{cls.__name__} trailing unread bytes: {r.bytes_available} (pos={r.position})"
            )
        return obj


# ---------------------------------------------------------------------------
# Transitive Nested DTOs (all 51 battle-protocol DTOs, verified 1-to-1)
# ---------------------------------------------------------------------------


@dataclass
class BannedUnit(_WireStruct):
    """`Torappu.UI.AutoChess.Server.BannedUnit` (Read @ 0x29EE6C0)."""
    bond_id: str = ""
    chess_identifier: list[int] = field(default_factory=list)  # int16[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.bond_id)
        w.write_int16_list2(self.chess_identifier)

    @classmethod
    def read(cls, r: ByteArrayReader) -> BannedUnit:
        return cls(
            bond_id=r.read_string2(),
            chess_identifier=r.read_int16_list2(),
        )


@dataclass
class AutoChessBattleSquadSlot(_WireStruct):
    """`AutoChessBattleSquadSlot` (Read @ 0x29E5D50)."""
    chess_id: str = ""
    char_id: str = ""
    tmpl_id: str = ""
    cultivate_effect_id: str = ""
    current_equip: str = ""
    skin_id: str = ""
    type: int = 0            # uint8
    potential_rank: int = 0  # int8
    skill_index: int = 0     # int8
    bond_list: list[str] = field(default_factory=list)
    is_banned: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.chess_id)
        w.write_string2(self.char_id)
        w.write_string2(self.tmpl_id)
        w.write_string2(self.cultivate_effect_id)
        w.write_string2(self.current_equip)
        w.write_string2(self.skin_id)
        w.write_byte(self.type)
        w.write_sbyte(self.potential_rank)
        w.write_sbyte(self.skill_index)
        w.write_str2_list2(self.bond_list)
        w.write_bool(self.is_banned)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSquadSlot:
        return cls(
            chess_id=r.read_string2(),
            char_id=r.read_string2(),
            tmpl_id=r.read_string2(),
            cultivate_effect_id=r.read_string2(),
            current_equip=r.read_string2(),
            skin_id=r.read_string2(),
            type=r.read_byte(),
            potential_rank=r.read_sbyte(),
            skill_index=r.read_sbyte(),
            bond_list=r.read_str2_list2(),
            is_banned=r.read_bool(),
        )


@dataclass
class AutoChessBattlePlayerCardInfo(_WireStruct):
    """`AutoChessBattlePlayerCardInfo` (Read @ 0x29DE690)."""
    nick_name: str = ""
    nick_number: str = ""
    avatar_type: str = ""
    avatar_id: str = ""
    secretary: str = ""
    secretary_skin_id: str = ""
    secretary_skin_sp: bool = False
    level: int = 120            # int32
    name_card_skin: str = ""
    name_card_skin_tmpl: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.nick_name)
        w.write_string2(self.nick_number)
        w.write_string2(self.avatar_type)
        w.write_string2(self.avatar_id)
        w.write_string2(self.secretary)
        w.write_string2(self.secretary_skin_id)
        w.write_bool(self.secretary_skin_sp)
        w.write_int32(self.level)
        w.write_string2(self.name_card_skin)
        w.write_byte(self.name_card_skin_tmpl)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePlayerCardInfo:
        return cls(
            nick_name=r.read_string2(),
            nick_number=r.read_string2(),
            avatar_type=r.read_string2(),
            avatar_id=r.read_string2(),
            secretary=r.read_string2(),
            secretary_skin_id=r.read_string2(),
            secretary_skin_sp=r.read_bool(),
            level=r.read_int32(),
            name_card_skin=r.read_string2(),
            name_card_skin_tmpl=r.read_byte(),
        )


@dataclass
class AutoChessBattlePlayerStaticInfo(_WireStruct):
    """`AutoChessBattlePlayerStaticInfo` (Read @ 0x29DED40)."""
    uid: str = ""
    index: int = 0  # int8
    squad: list[AutoChessBattleSquadSlot] = field(default_factory=list)
    band_id: str = ""
    card_info: AutoChessBattlePlayerCardInfo = field(default_factory=AutoChessBattlePlayerCardInfo)
    auto_chess_skin: str = ""
    banned_units: list[BannedUnit] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_sbyte(self.index)
        w.write_obj_list2(self.squad)
        w.write_string2(self.band_id)
        self.card_info.write(w)
        w.write_string2(self.auto_chess_skin)
        w.write_obj_list2(self.banned_units)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePlayerStaticInfo:
        return cls(
            uid=r.read_string2(),
            index=r.read_sbyte(),
            squad=r.read_obj_list2(AutoChessBattleSquadSlot),
            band_id=r.read_string2(),
            card_info=AutoChessBattlePlayerCardInfo.read(r),
            auto_chess_skin=r.read_string2(),
            banned_units=r.read_obj_list2(BannedUnit),
        )


@dataclass
class AutoChessBattlePlayerRuntimeInfo(_WireStruct):
    """`AutoChessBattlePlayerRuntimeInfo` (Read @ 0x29DEB50)."""
    uid_index: int = 0                                                     # uint8
    game_finish: bool = False
    connect_state: AutoChessPlayerConnectStateType = AutoChessPlayerConnectStateType.ONLINE  # ByteEnum
    shop_lv: int = 1                                                       # uint8
    hp: int = 0                                                            # int16
    state: AutoChessPlayerGameStateType = AutoChessPlayerGameStateType.LOADING_NOT_READY     # ByteEnum
    streak: int = 0                                                        # uint8
    hp_not_changed_streak: int = 0                                         # uint8
    hp_changed_streak: int = 0                                             # uint8
    boss_damage: int = 0                                                   # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_bool(self.game_finish)
        w.write_byte_enum(self.connect_state)
        w.write_byte(self.shop_lv)
        w.write_int16(self.hp)
        w.write_byte_enum(self.state)
        w.write_byte(self.streak)
        w.write_byte(self.hp_not_changed_streak)
        w.write_byte(self.hp_changed_streak)
        w.write_int32(self.boss_damage)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePlayerRuntimeInfo:
        return cls(
            uid_index=r.read_byte(),
            game_finish=r.read_bool(),
            connect_state=r.read_byte_enum(AutoChessPlayerConnectStateType),  # type: ignore[arg-type]
            shop_lv=r.read_byte(),
            hp=r.read_int16(),
            state=r.read_byte_enum(AutoChessPlayerGameStateType),  # type: ignore[arg-type]
            streak=r.read_byte(),
            hp_not_changed_streak=r.read_byte(),
            hp_changed_streak=r.read_byte(),
            boss_damage=r.read_int32(),
        )


@dataclass
class AutoChessBattleRoundEnemyInfo(_WireStruct):
    """`AutoChessBattleRoundEnemyInfo` (Read @ 0x29DF570, Write @ 0x29DF640).

    Note: `action_index` is read as `sbyte` (`-1` allowed) and written as `byte`
    (`(byte)actionIndex` in C#), which produces the identical 1 byte (`0xFF` for `-1`).
    """
    enemy_type: int = 0    # uint8
    enemy_key: str = ""
    action_index: int = 0  # int8 on Read, byte on Write (-1 == 0xFF)
    count: int = 0         # uint8
    round: int = 0         # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.enemy_type)
        w.write_string2(self.enemy_key)
        if not -128 <= int(self.action_index) <= 255:
            raise CodecError(f"action_index out of 1-byte range: {self.action_index}")
        w.write_byte(int(self.action_index) & 0xFF)
        w.write_byte(self.count)
        w.write_byte(self.round)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleRoundEnemyInfo:
        return cls(
            enemy_type=r.read_byte(),
            enemy_key=r.read_string2(),
            action_index=r.read_sbyte(),
            count=r.read_byte(),
            round=r.read_byte(),
        )


@dataclass
class AutoChessBattleSpPrepareSlot(_WireStruct):
    """`AutoChessBattleSpPrepareSlot` (Read @ 0x29E5AF0)."""
    unit_id: str = ""
    slot_id: int = 0  # uint8
    price: int = 0    # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.unit_id)
        w.write_byte(self.slot_id)
        w.write_byte(self.price)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSpPrepareSlot:
        return cls(
            unit_id=r.read_string2(),
            slot_id=r.read_byte(),
            price=r.read_byte(),
        )


@dataclass
class AutoChessBattleSpPreparePlayer(_WireStruct):
    """`AutoChessBattleSpPreparePlayer` (Read @ 0x29E5A00)."""
    uid_index: int = 0  # uint8
    choice: int = -1    # int8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_sbyte(self.choice)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSpPreparePlayer:
        return cls(
            uid_index=r.read_byte(),
            choice=r.read_sbyte(),
        )


@dataclass
class AutoChessBattleSpPreparationInfo(_WireStruct):
    """`AutoChessBattleSpPreparationInfo` (Read @ 0x29E5880)."""
    options: list[AutoChessBattleSpPrepareSlot] = field(default_factory=list)
    players_queue: list[AutoChessBattleSpPreparePlayer] = field(default_factory=list)
    sp_id: str = ""
    fin_ts: int = 0            # int64
    curr_queue_index: int = 0  # int8
    is_coop_selection: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.options)
        w.write_obj_list2(self.players_queue)
        w.write_string2(self.sp_id)
        w.write_int64(self.fin_ts)
        w.write_sbyte(self.curr_queue_index)
        w.write_bool(self.is_coop_selection)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSpPreparationInfo:
        return cls(
            options=r.read_obj_list2(AutoChessBattleSpPrepareSlot),
            players_queue=r.read_obj_list2(AutoChessBattleSpPreparePlayer),
            sp_id=r.read_string2(),
            fin_ts=r.read_int64(),
            curr_queue_index=r.read_sbyte(),
            is_coop_selection=r.read_bool(),
        )


@dataclass
class AutoAutoChessBattleSpPreparationUpdateInfo(_WireStruct):
    """`AutoAutoChessBattleSpPreparationUpdateInfo` (Read @ 0x29DC8B0)."""
    player_choice: AutoChessBattleSpPreparePlayer = field(default_factory=AutoChessBattleSpPreparePlayer)
    fin_ts: int = 0            # int64
    curr_queue_index: int = 0  # int8

    def write(self, w: ByteArrayWriter) -> None:
        self.player_choice.write(w)
        w.write_int64(self.fin_ts)
        w.write_sbyte(self.curr_queue_index)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoAutoChessBattleSpPreparationUpdateInfo:
        return cls(
            player_choice=AutoChessBattleSpPreparePlayer.read(r),
            fin_ts=r.read_int64(),
            curr_queue_index=r.read_sbyte(),
        )


@dataclass
class AutoChessBattleStoreGoodInfo(_WireStruct):
    """`AutoChessBattleStoreGoodInfo` (Read @ 0x29E5F20).

    WIRE ORDER DIFFERS FROM C# DECLARATION:
    `slot_id (u8)`, `price (u8)`, `chess_identifier (i16)`, `is_frozen (bool)`.
    """
    slot_id: int = 0           # uint8
    price: int = 0             # uint8
    chess_identifier: int = 0  # int16
    is_frozen: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.slot_id)
        w.write_byte(self.price)
        w.write_int16(self.chess_identifier)
        w.write_bool(self.is_frozen)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleStoreGoodInfo:
        return cls(
            slot_id=r.read_byte(),
            price=r.read_byte(),
            chess_identifier=r.read_int16(),
            is_frozen=r.read_bool(),
        )


@dataclass
class AutoChessBattleStoreInfo(_WireStruct):
    """`AutoChessBattleStoreInfo` (Read @ 0x29E6030)."""
    level: int = 1                                                      # uint8
    coin: int = 0                                                       # uint8
    upgrade_price: int = 0                                              # uint8
    refresh_price: int = 0                                              # uint8
    is_special_goods: AutoChessBattleShopGoodsType = AutoChessBattleShopGoodsType.NORMAL  # ByteEnum
    free_refresh_cnt: int = 0                                           # int8
    special_refresh: bool = False
    goods: list[AutoChessBattleStoreGoodInfo] = field(default_factory=list)
    refresh_seq: int = 0                                                # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.level)
        w.write_byte(self.coin)
        w.write_byte(self.upgrade_price)
        w.write_byte(self.refresh_price)
        w.write_byte_enum(self.is_special_goods)
        w.write_sbyte(self.free_refresh_cnt)
        w.write_bool(self.special_refresh)
        w.write_obj_list2(self.goods)
        w.write_byte(self.refresh_seq)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleStoreInfo:
        return cls(
            level=r.read_byte(),
            coin=r.read_byte(),
            upgrade_price=r.read_byte(),
            refresh_price=r.read_byte(),
            is_special_goods=r.read_byte_enum(AutoChessBattleShopGoodsType),  # type: ignore[arg-type]
            free_refresh_cnt=r.read_sbyte(),
            special_refresh=r.read_bool(),
            goods=r.read_obj_list2(AutoChessBattleStoreGoodInfo),
            refresh_seq=r.read_byte(),
        )


@dataclass
class AutoChessBattleCharChess(_WireStruct):
    """`AutoChessBattleCharChess` (Read @ 0x29DD590)."""
    inst_id: int = 0                                       # int32
    equip_inst_ids: list[int] = field(default_factory=list)  # int32[]
    chess_identifier: int = 0                              # int16
    bond_max_add: int = 0                                  # int16
    sold_price: int = 0                                    # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_int32_list2(self.equip_inst_ids)
        w.write_int16(self.chess_identifier)
        w.write_int16(self.bond_max_add)
        w.write_byte(self.sold_price)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleCharChess:
        return cls(
            inst_id=r.read_int32(),
            equip_inst_ids=r.read_int32_list2(),
            chess_identifier=r.read_int16(),
            bond_max_add=r.read_int16(),
            sold_price=r.read_byte(),
        )


@dataclass
class AutoChessBattleEquipOrTrapChess(_WireStruct):
    """`AutoChessBattleEquipOrTrapChess` (Read @ 0x29DDE30)."""
    inst_id: int = 0           # int32
    chess_identifier: int = 0  # int16

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_int16(self.chess_identifier)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleEquipOrTrapChess:
        return cls(
            inst_id=r.read_int32(),
            chess_identifier=r.read_int16(),
        )


@dataclass
class AutoChessBattleChessPosUnitInfo(_WireStruct):
    """`AutoChessBattleChessPosUnitInfo` (Read @ 0x29DD9D0, Write @ 0x29DDB20).

    WIRE ORDER DIFFERS FROM C# DECLARATION:
    `inst_id (i32)`, `position (i32)`, `direction (u8 enum)`, `chess_type (u8 enum)`.
    """
    inst_id: int = 0
    position: int = 0
    direction: Direction = Direction.UP
    chess_type: AutoChessItemType = AutoChessItemType.CHAR

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_int32(self.position)
        w.write_byte_enum(self.direction)
        w.write_byte_enum(self.chess_type)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleChessPosUnitInfo:
        return cls(
            inst_id=r.read_int32(),
            position=r.read_int32(),
            direction=r.read_byte_enum(Direction),  # type: ignore[arg-type]
            chess_type=r.read_byte_enum(AutoChessItemType),  # type: ignore[arg-type]
        )


@dataclass
class AutoChessBattleChessBondInfo(_WireStruct):
    """`AutoChessBattleChessBondInfo` (Read @ 0x29DD700, Write @ 0x29DD7C0).

    WIRE ORDER DIFFERS FROM C# DECLARATION:
    `is_active (bool)`, `stack_persist_cnt (i16)`, `stack_tmp_cnt (i16)`,
    `bond_identifier (u8)`, `char_cnt (u8)`.
    """
    is_active: bool = False
    stack_persist_cnt: int = 0  # int16
    stack_tmp_cnt: int = 0      # int16
    bond_identifier: int = 0    # uint8
    char_cnt: int = 0           # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_bool(self.is_active)
        w.write_int16(self.stack_persist_cnt)
        w.write_int16(self.stack_tmp_cnt)
        w.write_byte(self.bond_identifier)
        w.write_byte(self.char_cnt)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleChessBondInfo:
        return cls(
            is_active=r.read_bool(),
            stack_persist_cnt=r.read_int16(),
            stack_tmp_cnt=r.read_int16(),
            bond_identifier=r.read_byte(),
            char_cnt=r.read_byte(),
        )


@dataclass
class AutoChessBattleSelfChoiceInfo(_WireStruct):
    """`AutoChessBattleSelfChoiceInfo` (Read @ 0x29E2AC0)."""
    options: list[AutoChessBattleSpPrepareSlot] = field(default_factory=list)
    id: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.options)
        w.write_string2(self.id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSelfChoiceInfo:
        return cls(
            options=r.read_obj_list2(AutoChessBattleSpPrepareSlot),
            id=r.read_string2(),
        )


@dataclass
class AutoChessBattleEffectEnemyInfo(_WireStruct):
    """`AutoChessBattleEffectEnemyInfo` (Read @ 0x29DDC90)."""
    effect_inst_id: int = 0  # int32
    enemy_id: str = ""
    count: int = 0           # uint8
    fixed_position: int = 0  # int32
    coin: int = 0            # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.effect_inst_id)
        w.write_string2(self.enemy_id)
        w.write_byte(self.count)
        w.write_int32(self.fixed_position)
        w.write_byte(self.coin)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleEffectEnemyInfo:
        return cls(
            effect_inst_id=r.read_int32(),
            enemy_id=r.read_string2(),
            count=r.read_byte(),
            fixed_position=r.read_int32(),
            coin=r.read_byte(),
        )


@dataclass
class AutoChessBattleChessCountInfo(_WireStruct):
    """`AutoChessBattleChessCountInfo` (Read @ 0x29DD8E0)."""
    chess_identifier: int = 0  # int16
    count: int = 0             # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int16(self.chess_identifier)
        w.write_byte(self.count)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleChessCountInfo:
        return cls(
            chess_identifier=r.read_int16(),
            count=r.read_byte(),
        )


@dataclass
class AutoChessBattlePreparationRoundAnalytics(_WireStruct):
    """`AutoChessBattlePreparationRoundAnalytics` (Read @ 0x29DEF10)."""
    chess_gained: list[AutoChessBattleChessCountInfo] = field(default_factory=list)
    coin_cost: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.chess_gained)
        w.write_byte(self.coin_cost)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePreparationRoundAnalytics:
        return cls(
            chess_gained=r.read_obj_list2(AutoChessBattleChessCountInfo),
            coin_cost=r.read_byte(),
        )


@dataclass
class AutoChessEffectProgressStatus(_WireStruct):
    """`AutoChessEffectProgressStatus` (Read @ 0x29E61D0)."""
    inst_id: int = 0      # int32
    inst_type: int = 0    # uint8
    tag: str = ""
    values: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_byte(self.inst_type)
        w.write_string2(self.tag)
        w.write_int32_list2(self.values)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessEffectProgressStatus:
        return cls(
            inst_id=r.read_int32(),
            inst_type=r.read_byte(),
            tag=r.read_string2(),
            values=r.read_int32_list2(),
        )


@dataclass
class AutoChessEffectStatus(_WireStruct):
    """`AutoChessEffectStatus` (Read @ 0x29E6340)."""
    progress_statuses: list[AutoChessEffectProgressStatus] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.progress_statuses)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessEffectStatus:
        return cls(progress_statuses=r.read_obj_list2(AutoChessEffectProgressStatus))


@dataclass
class AutoChessBattleSpecialEffect(_WireStruct):
    """`AutoChessBattleSpecialEffect` (Read @ 0x29E5C00)."""
    effect_id: str = ""
    effect_param: int = 0  # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.effect_id)
        w.write_int32(self.effect_param)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSpecialEffect:
        return cls(
            effect_id=r.read_string2(),
            effect_param=r.read_int32(),
        )


@dataclass
class AutoChessPlayerSkillStatus(_WireStruct):
    """`AutoChessPlayerSkillStatus` struct (Read @ 0x29E6570)."""
    skill_id: str = ""
    is_active: bool = False
    cost: int = 0               # uint8
    used_count: int = 0         # uint8
    limited_count: int = 0      # uint8
    available_round: int = 0    # uint8
    unlock_cur_value: int = 0   # int32
    unlock_tar_value: int = 0   # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.skill_id)
        w.write_bool(self.is_active)
        w.write_byte(self.cost)
        w.write_byte(self.used_count)
        w.write_byte(self.limited_count)
        w.write_byte(self.available_round)
        w.write_int32(self.unlock_cur_value)
        w.write_int32(self.unlock_tar_value)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessPlayerSkillStatus:
        return cls(
            skill_id=r.read_string2(),
            is_active=r.read_bool(),
            cost=r.read_byte(),
            used_count=r.read_byte(),
            limited_count=r.read_byte(),
            available_round=r.read_byte(),
            unlock_cur_value=r.read_int32(),
            unlock_tar_value=r.read_int32(),
        )


@dataclass
class AutoChessBattlePreparationStatus(_WireStruct):
    """`AutoChessBattlePreparationStatus` (Read @ 0x29DF030)."""
    uid_index: int = 0          # uint8
    hp: int = 0                 # int16
    round: int = 1              # uint8
    store: AutoChessBattleStoreInfo = field(default_factory=AutoChessBattleStoreInfo)
    char_chess: list[AutoChessBattleCharChess] = field(default_factory=list)
    equip_chess: list[AutoChessBattleEquipOrTrapChess] = field(default_factory=list)
    trap_chess: list[AutoChessBattleEquipOrTrapChess] = field(default_factory=list)
    positions: list[AutoChessBattleChessPosUnitInfo] = field(default_factory=list)
    bonds: list[AutoChessBattleChessBondInfo] = field(default_factory=list)
    self_choice: AutoChessBattleSelfChoiceInfo | None = None
    max_deployment_cnt: int = 8  # uint8
    effect_enemies: list[AutoChessBattleEffectEnemyInfo] = field(default_factory=list)
    round_analytics: AutoChessBattlePreparationRoundAnalytics = field(
        default_factory=AutoChessBattlePreparationRoundAnalytics
    )
    effect_status: AutoChessEffectStatus = field(default_factory=AutoChessEffectStatus)
    battle_special_effects: list[AutoChessBattleSpecialEffect] = field(default_factory=list)
    player_skill_status: AutoChessPlayerSkillStatus = field(default_factory=AutoChessPlayerSkillStatus)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_int16(self.hp)
        w.write_byte(self.round)
        self.store.write(w)
        w.write_obj_list2(self.char_chess)
        w.write_obj_list2(self.equip_chess)
        w.write_obj_list2(self.trap_chess)
        w.write_obj_list2(self.positions)
        w.write_obj_list2(self.bonds)
        w.write_nullable(self.self_choice)
        w.write_byte(self.max_deployment_cnt)
        w.write_obj_list2(self.effect_enemies)
        self.round_analytics.write(w)
        self.effect_status.write(w)
        w.write_obj_list2(self.battle_special_effects)
        self.player_skill_status.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePreparationStatus:
        return cls(
            uid_index=r.read_byte(),
            hp=r.read_int16(),
            round=r.read_byte(),
            store=AutoChessBattleStoreInfo.read(r),
            char_chess=r.read_obj_list2(AutoChessBattleCharChess),
            equip_chess=r.read_obj_list2(AutoChessBattleEquipOrTrapChess),
            trap_chess=r.read_obj_list2(AutoChessBattleEquipOrTrapChess),
            positions=r.read_obj_list2(AutoChessBattleChessPosUnitInfo),
            bonds=r.read_obj_list2(AutoChessBattleChessBondInfo),
            self_choice=r.read_nullable(AutoChessBattleSelfChoiceInfo.read),
            max_deployment_cnt=r.read_byte(),
            effect_enemies=r.read_obj_list2(AutoChessBattleEffectEnemyInfo),
            round_analytics=AutoChessBattlePreparationRoundAnalytics.read(r),
            effect_status=AutoChessEffectStatus.read(r),
            battle_special_effects=r.read_obj_list2(AutoChessBattleSpecialEffect),
            player_skill_status=AutoChessPlayerSkillStatus.read(r),
        )


@dataclass
class AutoChessBattleBossBattleGroupInfo(_WireStruct):
    """`AutoChessBattleBossBattleGroupInfo` (Read @ 0x29DCDF0)."""
    group: BossPlayerGroup = BossPlayerGroup.BOSS_PLAYER_GROUP_1  # ByteEnum
    players: list[int] = field(default_factory=list)              # uint8[] (ReadByteList2!)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.group)
        w.write_byte_list2(self.players)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleBossBattleGroupInfo:
        return cls(
            group=r.read_byte_enum(BossPlayerGroup),  # type: ignore[arg-type]
            players=r.read_byte_list2(),
        )


@dataclass
class AutoChessBattleBossRoundInfo(_WireStruct):
    """`AutoChessBattleBossRoundInfo` (Read @ 0x29DD250)."""
    is_hidden_boss: bool = False
    boss_id: str = ""
    hp: int = 0  # int16
    group_infos: list[AutoChessBattleBossBattleGroupInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_bool(self.is_hidden_boss)
        w.write_string2(self.boss_id)
        w.write_int16(self.hp)
        w.write_obj_list2(self.group_infos)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleBossRoundInfo:
        return cls(
            is_hidden_boss=r.read_bool(),
            boss_id=r.read_string2(),
            hp=r.read_int16(),
            group_infos=r.read_obj_list2(AutoChessBattleBossBattleGroupInfo),
        )


@dataclass
class AutoChessSelfBattleEnemyInfo(_WireStruct):
    """`AutoChessSelfBattleEnemyInfo` (Read @ 0x29E69B0)."""
    enemy_id: str = ""
    action_index: int = 0    # int8
    effect_inst_id: int = 0  # int32
    inst_id_list: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.enemy_id)
        w.write_sbyte(self.action_index)
        w.write_int32(self.effect_inst_id)
        w.write_int32_list2(self.inst_id_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessSelfBattleEnemyInfo:
        return cls(
            enemy_id=r.read_string2(),
            action_index=r.read_sbyte(),
            effect_inst_id=r.read_int32(),
            inst_id_list=r.read_int32_list2(),
        )


@dataclass
class AutoChessBattleSelfBattleInfo(_WireStruct):
    """`AutoChessBattleSelfBattleInfo` (Read @ 0x29E29A0)."""
    player_index: int = 0  # uint8
    enemy_infos: list[AutoChessSelfBattleEnemyInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.player_index)
        w.write_obj_list2(self.enemy_infos)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSelfBattleInfo:
        return cls(
            player_index=r.read_byte(),
            enemy_infos=r.read_obj_list2(AutoChessSelfBattleEnemyInfo),
        )


@dataclass
class AutoChessBattlePlayerDeploymentInfo(_WireStruct):
    """`AutoChessBattlePlayerDeploymentInfo` (Read @ 0x29DE880)."""
    uid_index: int = 0  # uint8
    char_chess: list[AutoChessBattleCharChess] = field(default_factory=list)
    equip_chess: list[AutoChessBattleEquipOrTrapChess] = field(default_factory=list)
    trap_chess: list[AutoChessBattleEquipOrTrapChess] = field(default_factory=list)
    positions: list[AutoChessBattleChessPosUnitInfo] = field(default_factory=list)
    bonds: list[AutoChessBattleChessBondInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_obj_list2(self.char_chess)
        w.write_obj_list2(self.equip_chess)
        w.write_obj_list2(self.trap_chess)
        w.write_obj_list2(self.positions)
        w.write_obj_list2(self.bonds)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePlayerDeploymentInfo:
        return cls(
            uid_index=r.read_byte(),
            char_chess=r.read_obj_list2(AutoChessBattleCharChess),
            equip_chess=r.read_obj_list2(AutoChessBattleEquipOrTrapChess),
            trap_chess=r.read_obj_list2(AutoChessBattleEquipOrTrapChess),
            positions=r.read_obj_list2(AutoChessBattleChessPosUnitInfo),
            bonds=r.read_obj_list2(AutoChessBattleChessBondInfo),
        )


@dataclass
class AutoChessBattleCharBattleStatus(_WireStruct):
    """`AutoChessBattleCharBattleStatus` (Read @ 0x29DD390, Write @ 0x29DD480)."""
    inst_id: int = 0        # int32
    hp_ratio: int = 100     # uint8
    sp_ratio: int = 0       # uint8
    respawn_ratio: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_byte(self.hp_ratio)
        w.write_byte(self.sp_ratio)
        w.write_byte(self.respawn_ratio)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleCharBattleStatus:
        return cls(
            inst_id=r.read_int32(),
            hp_ratio=r.read_byte(),
            sp_ratio=r.read_byte(),
            respawn_ratio=r.read_byte(),
        )


@dataclass
class AutoChessBattleEscapedEnemyInfo(_WireStruct):
    """`AutoChessBattleEscapedEnemyInfo` (Read @ 0x29DDF60, Write @ 0x29DE070)."""
    owner_player_index: int = 0  # uint8
    enemy_id: str = ""
    enemy_inst_id: int = 0       # int32
    is_token: bool = False
    is_special: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.owner_player_index)
        w.write_string2(self.enemy_id)
        w.write_int32(self.enemy_inst_id)
        w.write_bool(self.is_token)
        w.write_bool(self.is_special)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleEscapedEnemyInfo:
        return cls(
            owner_player_index=r.read_byte(),
            enemy_id=r.read_string2(),
            enemy_inst_id=r.read_int32(),
            is_token=r.read_bool(),
            is_special=r.read_bool(),
        )


@dataclass
class AutoChessBattleHelpBattlePlayerInfo(_WireStruct):
    """`AutoChessBattleHelpBattlePlayerInfo` (Read @ 0x29DE2C0)."""
    deployment: AutoChessBattlePlayerDeploymentInfo = field(
        default_factory=AutoChessBattlePlayerDeploymentInfo
    )
    char_battle_status_list: list[AutoChessBattleCharBattleStatus] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        self.deployment.write(w)
        w.write_obj_list2(self.char_battle_status_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleHelpBattlePlayerInfo:
        return cls(
            deployment=AutoChessBattlePlayerDeploymentInfo.read(r),
            char_battle_status_list=r.read_obj_list2(AutoChessBattleCharBattleStatus),
        )


@dataclass
class AutoChessBattleHelpBattleInfo(_WireStruct):
    """`AutoChessBattleHelpBattleInfo` (Read @ 0x29DE190)."""
    escaped_enemies: list[AutoChessBattleEscapedEnemyInfo] = field(default_factory=list)
    players: list[AutoChessBattleHelpBattlePlayerInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.escaped_enemies)
        w.write_obj_list2(self.players)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleHelpBattleInfo:
        return cls(
            escaped_enemies=r.read_obj_list2(AutoChessBattleEscapedEnemyInfo),
            players=r.read_obj_list2(AutoChessBattleHelpBattlePlayerInfo),
        )


@dataclass
class AutoChessHelpBattleKillInfo(_WireStruct):
    """`AutoChessHelpBattleKillInfo` (Write @ 0x29E6440)."""
    killed_by_player: int = 0  # uint8
    killed_enemy_info: AutoChessBattleEscapedEnemyInfo = field(
        default_factory=AutoChessBattleEscapedEnemyInfo
    )
    attacker_inst_id: int = 0  # int32
    damage_src: AutoChessBattleDamageSrcType = AutoChessBattleDamageSrcType.UNKNOWN  # ByteEnum

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.killed_by_player)
        self.killed_enemy_info.write(w)
        w.write_int32(self.attacker_inst_id)
        w.write_byte_enum(self.damage_src)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessHelpBattleKillInfo:
        return cls(
            killed_by_player=r.read_byte(),
            killed_enemy_info=AutoChessBattleEscapedEnemyInfo.read(r),
            attacker_inst_id=r.read_int32(),
            damage_src=r.read_byte_enum(AutoChessBattleDamageSrcType),  # type: ignore[arg-type]
        )


@dataclass
class AutoChessBattleBossEnemyUnitInfo(_WireStruct):
    """`AutoChessBattleBossEnemyUnitInfo` (Read @ 0x29DD0C0)."""
    player_group: BossPlayerGroup = BossPlayerGroup.BOSS_PLAYER_GROUP_1  # ByteEnum
    enemy_id: str = ""
    action_index: int = 0    # int8
    effect_inst_id: int = 0  # int32
    inst_id_list: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.player_group)
        w.write_string2(self.enemy_id)
        w.write_sbyte(self.action_index)
        w.write_int32(self.effect_inst_id)
        w.write_int32_list2(self.inst_id_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleBossEnemyUnitInfo:
        return cls(
            player_group=r.read_byte_enum(BossPlayerGroup),  # type: ignore[arg-type]
            enemy_id=r.read_string2(),
            action_index=r.read_sbyte(),
            effect_inst_id=r.read_int32(),
            inst_id_list=r.read_int32_list2(),
        )


@dataclass
class AutoChessBattleBossBattleInfo(_WireStruct):
    """`AutoChessBattleBossBattleInfo` (Read @ 0x29DCF00)."""
    group: BossPlayerGroup = BossPlayerGroup.BOSS_PLAYER_GROUP_1  # ByteEnum
    boss_hp: int = 0      # int32
    enemy_count: int = 0  # int16
    enemy_group: list[AutoChessBattleBossEnemyUnitInfo] = field(default_factory=list)
    players: list[AutoChessBattlePlayerDeploymentInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.group)
        w.write_int32(self.boss_hp)
        w.write_int16(self.enemy_count)
        w.write_obj_list2(self.enemy_group)
        w.write_obj_list2(self.players)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleBossBattleInfo:
        return cls(
            group=r.read_byte_enum(BossPlayerGroup),  # type: ignore[arg-type]
            boss_hp=r.read_int32(),
            enemy_count=r.read_int16(),
            enemy_group=r.read_obj_list2(AutoChessBattleBossEnemyUnitInfo),
            players=r.read_obj_list2(AutoChessBattlePlayerDeploymentInfo),
        )


@dataclass
class AutoChessBattlePlayerLastBattleResult(_WireStruct):
    """`AutoChessBattlePlayerLastBattleResult` (Read @ 0x29DEA60)."""
    uid_index: int = 0  # uint8
    hp_cost: int = 0    # int16

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_int16(self.hp_cost)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattlePlayerLastBattleResult:
        return cls(
            uid_index=r.read_byte(),
            hp_cost=r.read_int16(),
        )


@dataclass
class AutoChessBattleSettleBossSettleRecordInfo(_WireStruct):
    """`AutoChessBattleSettleBossSettleRecordInfo` (Read @ 0x29E5610)."""
    boss_id: str = ""
    is_dead: bool = False
    is_hidden_boss: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.boss_id)
        w.write_bool(self.is_dead)
        w.write_bool(self.is_hidden_boss)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSettleBossSettleRecordInfo:
        return cls(
            boss_id=r.read_string2(),
            is_dead=r.read_bool(),
            is_hidden_boss=r.read_bool(),
        )


@dataclass
class AutoChessBattleSettleInfo(_WireStruct):
    """`AutoChessBattleSettleInfo` (Read @ 0x29E5720)."""
    settle_state: AutoChessSettleStateType = AutoChessSettleStateType.FAILED  # ByteEnum
    boss_records: list[AutoChessBattleSettleBossSettleRecordInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.settle_state)
        w.write_obj_list2(self.boss_records)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSettleInfo:
        return cls(
            settle_state=r.read_byte_enum(AutoChessSettleStateType),  # type: ignore[arg-type]
            boss_records=r.read_obj_list2(AutoChessBattleSettleBossSettleRecordInfo),
        )


@dataclass
class AutoChessBattleSceneStatus(_WireStruct):
    """`AutoChessBattleSceneStatus` (Read @ 0x29E21C0)."""
    ob_uid_index: int = -1                                               # int8 (-1 when not observing)
    state: AutoChessGameStateType = AutoChessGameStateType.LOADING       # ByteEnum
    round: int = 1                                                       # uint8
    force_end_ts: int = 0                                                # int64
    runtime_players: list[AutoChessBattlePlayerRuntimeInfo] = field(default_factory=list)
    round_enemies: list[AutoChessBattleRoundEnemyInfo] = field(default_factory=list)
    special_preparation: AutoChessBattleSpPreparationInfo | None = None
    preparation_status: list[AutoChessBattlePreparationStatus] = field(default_factory=list)
    boss_round_detail: AutoChessBattleBossRoundInfo | None = None
    self_battle_infos: list[AutoChessBattleSelfBattleInfo] = field(default_factory=list)
    help_battle_info: AutoChessBattleHelpBattleInfo | None = None
    boss_battle_info: AutoChessBattleBossBattleInfo | None = None
    last_battle_result: list[AutoChessBattlePlayerLastBattleResult] = field(default_factory=list)
    settle_battle_result: AutoChessBattleSettleInfo | None = None
    global_battle_effects: list[AutoChessBattleSpecialEffect] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_sbyte(self.ob_uid_index)
        w.write_byte_enum(self.state)
        w.write_byte(self.round)
        w.write_int64(self.force_end_ts)
        w.write_obj_list2(self.runtime_players)
        w.write_obj_list2(self.round_enemies)
        w.write_nullable(self.special_preparation)
        w.write_obj_list2(self.preparation_status)
        w.write_nullable(self.boss_round_detail)
        w.write_obj_list2(self.self_battle_infos)
        w.write_nullable(self.help_battle_info)
        w.write_nullable(self.boss_battle_info)
        w.write_obj_list2(self.last_battle_result)
        w.write_nullable(self.settle_battle_result)
        w.write_obj_list2(self.global_battle_effects)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleSceneStatus:
        return cls(
            ob_uid_index=r.read_sbyte(),
            state=r.read_byte_enum(AutoChessGameStateType),  # type: ignore[arg-type]
            round=r.read_byte(),
            force_end_ts=r.read_int64(),
            runtime_players=r.read_obj_list2(AutoChessBattlePlayerRuntimeInfo),
            round_enemies=r.read_obj_list2(AutoChessBattleRoundEnemyInfo),
            special_preparation=r.read_nullable(AutoChessBattleSpPreparationInfo.read),
            preparation_status=r.read_obj_list2(AutoChessBattlePreparationStatus),
            boss_round_detail=r.read_nullable(AutoChessBattleBossRoundInfo.read),
            self_battle_infos=r.read_obj_list2(AutoChessBattleSelfBattleInfo),
            help_battle_info=r.read_nullable(AutoChessBattleHelpBattleInfo.read),
            boss_battle_info=r.read_nullable(AutoChessBattleBossBattleInfo.read),
            last_battle_result=r.read_obj_list2(AutoChessBattlePlayerLastBattleResult),
            settle_battle_result=r.read_nullable(AutoChessBattleSettleInfo.read),
            global_battle_effects=r.read_obj_list2(AutoChessBattleSpecialEffect),
        )


@dataclass
class AutoChessBattleAllStateSyncData(_WireStruct):
    """`AutoChessBattleAllStateSyncData` struct (Read @ 0x29DC9D0)."""
    mode_id: str = ""
    stage_id: str = ""
    boss_id: str = ""
    hidden_boss_id: str = ""
    stage_seed: int = 0   # int32
    uid_index: int = 0    # uint8
    banned_bonds: list[str] = field(default_factory=list)
    static_players: list[AutoChessBattlePlayerStaticInfo] = field(default_factory=list)
    scene_detail: AutoChessBattleSceneStatus = field(default_factory=AutoChessBattleSceneStatus)
    enemy_types: list[str] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.mode_id)
        w.write_string2(self.stage_id)
        w.write_string2(self.boss_id)
        w.write_string2(self.hidden_boss_id)
        w.write_int32(self.stage_seed)
        w.write_byte(self.uid_index)
        w.write_str2_list2(self.banned_bonds)
        w.write_obj_list2(self.static_players)
        self.scene_detail.write(w)
        w.write_str2_list2(self.enemy_types)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleAllStateSyncData:
        return cls(
            mode_id=r.read_string2(),
            stage_id=r.read_string2(),
            boss_id=r.read_string2(),
            hidden_boss_id=r.read_string2(),
            stage_seed=r.read_int32(),
            uid_index=r.read_byte(),
            banned_bonds=r.read_str2_list2(),
            static_players=r.read_obj_list2(AutoChessBattlePlayerStaticInfo),
            scene_detail=AutoChessBattleSceneStatus.read(r),
            enemy_types=r.read_str2_list2(),
        )


@dataclass
class AutoChessBattleBoardStatus(_WireStruct):
    """`AutoChessBattleBoardStatus` (Read @ 0x29DCBE0, Write @ 0x29DCCD0)."""
    uid_index: int = 0  # uint8
    positions: list[AutoChessBattleChessPosUnitInfo] = field(default_factory=list)
    updated_bonds: list[AutoChessBattleChessBondInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.uid_index)
        w.write_obj_list2(self.positions)
        w.write_obj_list2(self.updated_bonds)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleBoardStatus:
        return cls(
            uid_index=r.read_byte(),
            positions=r.read_obj_list2(AutoChessBattleChessPosUnitInfo),
            updated_bonds=r.read_obj_list2(AutoChessBattleChessBondInfo),
        )


@dataclass
class AutoChessBattleQuickViewContent(_WireStruct):
    """`AutoChessBattleQuickViewContent` (Read @ 0x29DF3F0)."""
    uid_index: int = 0  # int8
    char_chess: list[AutoChessBattleCharChess] = field(default_factory=list)
    equip_chess: list[AutoChessBattleEquipOrTrapChess] = field(default_factory=list)
    bonds: list[AutoChessBattleChessBondInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_sbyte(self.uid_index)
        w.write_obj_list2(self.char_chess)
        w.write_obj_list2(self.equip_chess)
        w.write_obj_list2(self.bonds)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleQuickViewContent:
        return cls(
            uid_index=r.read_sbyte(),
            char_chess=r.read_obj_list2(AutoChessBattleCharChess),
            equip_chess=r.read_obj_list2(AutoChessBattleEquipOrTrapChess),
            bonds=r.read_obj_list2(AutoChessBattleChessBondInfo),
        )


@dataclass
class AutoChessSelfBattleKillRecord(_WireStruct):
    """`AutoChessBattleProtocol.AutoChessSelfBattleKillRecord` (Write @ 0x29E6B20)."""
    enemy_inst_id: int = 0     # int32
    attacker_inst_id: int = 0  # int32
    damage_src: AutoChessBattleDamageSrcType = AutoChessBattleDamageSrcType.UNKNOWN  # ByteEnum

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.enemy_inst_id)
        w.write_int32(self.attacker_inst_id)
        w.write_byte_enum(self.damage_src)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessSelfBattleKillRecord:
        return cls(
            enemy_inst_id=r.read_int32(),
            attacker_inst_id=r.read_int32(),
            damage_src=r.read_byte_enum(AutoChessBattleDamageSrcType),  # type: ignore[arg-type]
        )


@dataclass
class AutoChessBattleInfoCheckMeta(_WireStruct):
    """`AutoChessBattleProtocol.AutoChessBattleInfoCheckMeta` (Write @ 0x29DE3F0)."""
    inst_id: int = 0    # int32
    atk: int = 0        # int32
    atk_speed: int = 0  # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_int32(self.atk)
        w.write_int32(self.atk_speed)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleInfoCheckMeta:
        return cls(
            inst_id=r.read_int32(),
            atk=r.read_int32(),
            atk_speed=r.read_int32(),
        )


@dataclass
class AutoChessSelfBattleBondAddInfo(_WireStruct):
    """`AutoChessBattleProtocol.AutoChessSelfBattleBondAddInfo` (Write @ 0x29E6940)."""
    is_temp: bool = False
    bond_identifier: int = 0  # uint8
    add_count: int = 0        # int16
    total_count: int = 0      # int16

    def write(self, w: ByteArrayWriter) -> None:
        w.write_bool(self.is_temp)
        w.write_byte(self.bond_identifier)
        w.write_int16(self.add_count)
        w.write_int16(self.total_count)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessSelfBattleBondAddInfo:
        return cls(
            is_temp=r.read_bool(),
            bond_identifier=r.read_byte(),
            add_count=r.read_int16(),
            total_count=r.read_int16(),
        )


@dataclass
class AutoChessBattleStepActionData(_WireStruct):
    """`Torappu.AutoChessBattleStepActionData` (Read @ 0x214B950, Write @ 0x214BA00)."""
    operate: AutoChessBattleStepActionOperate = AutoChessBattleStepActionOperate.ENEMY_KILLED  # ByteEnum
    param_list: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.operate)
        w.write_int32_list2(self.param_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleStepActionData:
        return cls(
            operate=r.read_byte_enum(AutoChessBattleStepActionOperate),  # type: ignore[arg-type]
            param_list=r.read_int32_list2(),
        )


@dataclass
class AutoChessBattleStepData(_WireStruct):
    """`Torappu.AutoChessBattleStepData` (Read @ 0x214BD90)."""
    seq: int = 0       # int32
    duration: int = 0  # int32
    actions: list[AutoChessBattleStepActionData] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.seq)
        w.write_int32(self.duration)
        w.write_obj_list2(self.actions)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBattleStepData:
        return cls(
            seq=r.read_int32(),
            duration=r.read_int32(),
            actions=r.read_obj_list2(AutoChessBattleStepActionData),
        )


@dataclass
class AutoChessChatData(_WireStruct):
    """`Torappu.AutoChessChatData` (Read @ 0x214C330)."""
    uid: str = ""
    emoji_group: str = ""
    emoji_id: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_string2(self.emoji_group)
        w.write_string2(self.emoji_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessChatData:
        return cls(
            uid=r.read_string2(),
            emoji_group=r.read_string2(),
            emoji_id=r.read_string2(),
        )


@dataclass
class AutoChessBroadcast(_WireStruct):
    """`Torappu.AutoChessBroadcast` (Read @ 0x214C110)."""
    u_idx: int = 0              # uint8
    broadcast_id_code: int = 0  # int16
    str_params: list[str] = field(default_factory=list)
    int_params: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.u_idx)
        w.write_int16(self.broadcast_id_code)
        w.write_str2_list2(self.str_params)
        w.write_int32_list2(self.int_params)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AutoChessBroadcast:
        return cls(
            u_idx=r.read_byte(),
            broadcast_id_code=r.read_int16(),
            str_params=r.read_str2_list2(),
            int_params=r.read_int32_list2(),
        )


# ---------------------------------------------------------------------------
# Protocol Messages (ALL 53 Battle-Connection MsgIds)
# ---------------------------------------------------------------------------


class _ProtocolMessage(_WireStruct):
    MSG_ID: MsgId
    IS_RRP: bool = False


class _EmptyMessage(_ProtocolMessage):
    def write(self, w: ByteArrayWriter) -> None:
        pass

    @classmethod
    def read(cls: type[T], r: ByteArrayReader) -> T:
        return cls()


# --- SystemProtocol (1, 2) ---


@dataclass
class HeartBeatUp(_ProtocolMessage):
    """`SystemProtocol.HeartBeat` (ID 1, OnWrite @ 0x2BB5270)."""
    MSG_ID = MsgId.HEART_BEAT
    seq: int = 0   # uint32
    time: int = 0  # int64

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.seq)
        w.write_int64(self.time)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HeartBeatUp:
        return cls(seq=r.read_uint32(), time=r.read_int64())


@dataclass
class HeartBeatDn(_ProtocolMessage):
    """`SystemProtocol.HeartBeatRet` (ID 2, OnRead @ 0x2BB50A0)."""
    MSG_ID = MsgId.HEART_BEAT_RET
    seq: int = 0   # uint32
    time: int = 0  # int64

    def write(self, w: ByteArrayWriter) -> None:
        w.write_uint32(self.seq)
        w.write_int64(self.time)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HeartBeatDn:
        return cls(seq=r.read_uint32(), time=r.read_int64())


# --- CommonServerProtocol (5, 6) ---


@dataclass
class CommonJoinUp(_ProtocolMessage):
    """`CommonServerProtocol.CommonJoinUp` (ID 5, OnWrite @ 0x2BB2230)."""
    MSG_ID = MsgId.COMMON_JOIN_UP
    uid: str = ""
    svr_id: str = ""
    svr_token: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)
        w.write_string2(self.svr_id)
        w.write_string2(self.svr_token)

    @classmethod
    def read(cls, r: ByteArrayReader) -> CommonJoinUp:
        return cls(
            uid=r.read_string2(),
            svr_id=r.read_string2(),
            svr_token=r.read_string2(),
        )


@dataclass
class CommonJoinDn(_ProtocolMessage):
    """`CommonServerProtocol.CommonJoinDn` (ID 6, OnRead @ 0x2BB1FB0).

    WIRE ORDER DIFFERS FROM C# DECLARATION:
    `svr_time (i64)`, `ret_code (i32)`, `reason (str2)`.
    """
    MSG_ID = MsgId.COMMON_JOIN_DN
    svr_time: int = 0  # int64 (FIRST on wire!)
    ret_code: CommonProtocolRetCode = CommonProtocolRetCode.OK  # int32 (NOT ByteEnum!)
    reason: str = ""   # String2

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int64(self.svr_time)
        w.write_int32(int(self.ret_code))
        w.write_string2(self.reason)

    @classmethod
    def read(cls, r: ByteArrayReader) -> CommonJoinDn:
        svr_time = r.read_int64()
        ret_code = _as_enum(CommonProtocolRetCode, r.read_int32())
        reason = r.read_string2()
        return cls(svr_time=svr_time, ret_code=ret_code, reason=reason)  # type: ignore[arg-type]


# --- AutoChessBattleProtocol (all 49 MsgIds) ---


@dataclass
class BattleQuitUp(_EmptyMessage):
    """`AutoChessBattleSceneQuitUp` (ID 105, empty)."""
    MSG_ID = MsgId.QUIT_UP


@dataclass
class PlayerKickDn(_ProtocolMessage):
    """`AutoChessBattleScenePlayerKickDn` (ID 110, OnRead @ 0x29E0C60)."""
    MSG_ID = MsgId.PLAYER_KICK_DN
    reason: AutoChessBattleSceneEndReasonType = AutoChessBattleSceneEndReasonType.SCENE_END_OK

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.reason)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PlayerKickDn:
        return cls(reason=r.read_byte_enum(AutoChessBattleSceneEndReasonType))  # type: ignore[arg-type]


@dataclass
class AllStateSyncDn(_ProtocolMessage):
    """`AutoChessBattleSceneAllStateSyncDn` (ID 300, OnRead @ 0x29DF8D0)."""
    MSG_ID = MsgId.ALL_STATE_SYNC_DN
    all_state_sync_data: AutoChessBattleAllStateSyncData = field(
        default_factory=AutoChessBattleAllStateSyncData
    )

    def write(self, w: ByteArrayWriter) -> None:
        self.all_state_sync_data.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> AllStateSyncDn:
        return cls(all_state_sync_data=AutoChessBattleAllStateSyncData.read(r))


@dataclass
class ChangeStatusDn(_ProtocolMessage):
    """`AutoChessBattleSceneChangeStatusDn` (ID 302, OnRead @ 0x29DFED0)."""
    MSG_ID = MsgId.CHANGE_STATUS_DN
    scene_status: AutoChessBattleSceneStatus = field(default_factory=AutoChessBattleSceneStatus)

    def write(self, w: ByteArrayWriter) -> None:
        self.scene_status.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ChangeStatusDn:
        return cls(scene_status=AutoChessBattleSceneStatus.read(r))


@dataclass
class LoadingReadyUp(_ProtocolMessage):
    """`AutoChessBattleSceneLoadingReadyUp` (ID 303, OnWrite @ 0x29E0A00)."""
    MSG_ID = MsgId.LOADING_READY_UP
    round_enemies: list[AutoChessBattleRoundEnemyInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.round_enemies)

    @classmethod
    def read(cls, r: ByteArrayReader) -> LoadingReadyUp:
        return cls(round_enemies=r.read_obj_list2(AutoChessBattleRoundEnemyInfo))


@dataclass
class PreparationStatusDn(_ProtocolMessage):
    """`AutoChessBattleScenePreparationStatusDn` (ID 306, OnRead @ 0x29E0F70)."""
    MSG_ID = MsgId.PREPARATION_STATUS_DN
    preparation_status: AutoChessBattlePreparationStatus = field(
        default_factory=AutoChessBattlePreparationStatus
    )

    def write(self, w: ByteArrayWriter) -> None:
        self.preparation_status.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PreparationStatusDn:
        return cls(preparation_status=AutoChessBattlePreparationStatus.read(r))


@dataclass
class PreparationReadyUp(_ProtocolMessage):
    """`AutoChessBattleScenePreparationReadyUp` (ID 307, OnWrite @ 0x29E0E70)."""
    MSG_ID = MsgId.PREPARATION_READY_UP
    ready_type: AutoChessBattlePreparationReadyType = AutoChessBattlePreparationReadyType.READY

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.ready_type)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PreparationReadyUp:
        return cls(ready_type=r.read_byte_enum(AutoChessBattlePreparationReadyType))  # type: ignore[arg-type]


@dataclass
class PlayerStatusDn(_ProtocolMessage):
    """`AutoChessBattleScenePlayerStatusDn` (ID 310, OnRead @ 0x29E0D60)."""
    MSG_ID = MsgId.PLAYER_STATUS_DN
    player_status: list[AutoChessBattlePlayerRuntimeInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.player_status)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PlayerStatusDn:
        return cls(player_status=r.read_obj_list2(AutoChessBattlePlayerRuntimeInfo))


@dataclass
class SelfBattleFinishUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfBattleFinishUp` (ID 311, OnWrite @ 0x29E1500)."""
    MSG_ID = MsgId.SELF_BATTLE_FINISH_UP
    round: int = 1                                                    # uint8
    from_rejoin: bool = False
    escaped_inst_ids: list[int] = field(default_factory=list)         # int32[]
    escaped_token_inst_ids: list[int] = field(default_factory=list)   # int32[]
    killed_insts: list[AutoChessSelfBattleKillRecord] = field(default_factory=list)
    char_battle_status_list: list[AutoChessBattleCharBattleStatus] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.round)
        w.write_bool(self.from_rejoin)
        w.write_int32_list2(self.escaped_inst_ids)
        w.write_int32_list2(self.escaped_token_inst_ids)
        w.write_obj_list2(self.killed_insts)
        w.write_obj_list2(self.char_battle_status_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfBattleFinishUp:
        return cls(
            round=r.read_byte(),
            from_rejoin=r.read_bool(),
            escaped_inst_ids=r.read_int32_list2(),
            escaped_token_inst_ids=r.read_int32_list2(),
            killed_insts=r.read_obj_list2(AutoChessSelfBattleKillRecord),
            char_battle_status_list=r.read_obj_list2(AutoChessBattleCharBattleStatus),
        )


@dataclass
class HelpBattleFinishUp(_ProtocolMessage):
    """`AutoChessBattleSceneHelpBattleFinishUp` (ID 313, OnWrite @ 0x29E0520)."""
    MSG_ID = MsgId.HELP_BATTLE_FINISH_UP
    round: int = 1  # uint8
    from_rejoin: bool = False
    escaped_enemies: list[AutoChessBattleEscapedEnemyInfo] = field(default_factory=list)
    kill_infos: list[AutoChessHelpBattleKillInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.round)
        w.write_bool(self.from_rejoin)
        w.write_obj_list2(self.escaped_enemies)
        w.write_obj_list2(self.kill_infos)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HelpBattleFinishUp:
        return cls(
            round=r.read_byte(),
            from_rejoin=r.read_bool(),
            escaped_enemies=r.read_obj_list2(AutoChessBattleEscapedEnemyInfo),
            kill_infos=r.read_obj_list2(AutoChessHelpBattleKillInfo),
        )


@dataclass
class ShopRefreshUp(_EmptyMessage):
    """`AutoChessBattleSceneShopRefreshUp` (ID 315, empty)."""
    MSG_ID = MsgId.SHOP_REFRESH_UP


@dataclass
class ShopBuyChessUp(_ProtocolMessage):
    """`AutoChessBattleSceneShopBuyChessUp` (ID 317, RRP, OnWrite @ 0x29E1BF0)."""
    MSG_ID = MsgId.SHOP_BUY_CHESS_UP
    IS_RRP = True
    slot_id: int = 0  # uint8
    is_special: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.slot_id)
        w.write_bool(self.is_special)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ShopBuyChessUp:
        return cls(slot_id=r.read_byte(), is_special=r.read_bool())


@dataclass
class ShopFrozeUp(_ProtocolMessage):
    """`AutoChessBattleSceneShopFrozeUp` (ID 319, OnWrite @ 0x29E1DF0)."""
    MSG_ID = MsgId.SHOP_FROZE_UP
    is_frozen: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_bool(self.is_frozen)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ShopFrozeUp:
        return cls(is_frozen=r.read_bool())


@dataclass
class ShopFrozeDn(_ProtocolMessage):
    """`AutoChessBattleSceneShopFrozeDn` (ID 320, OnRead @ 0x29E1CF0)."""
    MSG_ID = MsgId.SHOP_FROZE_DN
    uid_idx: int = 0  # int8
    is_frozen: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_sbyte(self.uid_idx)
        w.write_bool(self.is_frozen)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ShopFrozeDn:
        return cls(uid_idx=r.read_sbyte(), is_frozen=r.read_bool())


@dataclass
class ShopUpgradeUp(_EmptyMessage):
    """`AutoChessBattleSceneShopUpgradeUp` (ID 321, empty)."""
    MSG_ID = MsgId.SHOP_UPGRADE_UP


@dataclass
class UseEquipUp(_ProtocolMessage):
    """`AutoChessBattleSceneUseEquipUp` (ID 323, OnWrite @ 0x29E2610)."""
    MSG_ID = MsgId.USE_EQUIP_UP
    char_chess_inst_id: int = 0   # int32
    equip_chess_inst_id: int = 0  # int32
    is_change_equip: bool = False
    unload_inst_id: int = 0       # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.char_chess_inst_id)
        w.write_int32(self.equip_chess_inst_id)
        w.write_bool(self.is_change_equip)
        w.write_int32(self.unload_inst_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> UseEquipUp:
        return cls(
            char_chess_inst_id=r.read_int32(),
            equip_chess_inst_id=r.read_int32(),
            is_change_equip=r.read_bool(),
            unload_inst_id=r.read_int32(),
        )


@dataclass
class DestroyChessUp(_ProtocolMessage):
    """`AutoChessBattleSceneDestroyChessUp` (ID 325, OnWrite @ 0x29E0310)."""
    MSG_ID = MsgId.DESTROY_CHESS_UP
    chess_inst_id: int = 0  # int32
    chess_type: AutoChessItemType = AutoChessItemType.CHAR  # ByteEnum

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.chess_inst_id)
        w.write_byte_enum(self.chess_type)

    @classmethod
    def read(cls, r: ByteArrayReader) -> DestroyChessUp:
        return cls(
            chess_inst_id=r.read_int32(),
            chess_type=r.read_byte_enum(AutoChessItemType),  # type: ignore[arg-type]
        )


@dataclass
class ChangePositionUp(_ProtocolMessage):
    """`AutoChessBattleSceneChangePositionUp` (ID 327, OnWrite @ 0x29DFDC0)."""
    MSG_ID = MsgId.CHANGE_POSITION_UP
    deploy_count: int = 0  # uint8
    unit_position_info: list[AutoChessBattleChessPosUnitInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.deploy_count)
        w.write_obj_list2(self.unit_position_info)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ChangePositionUp:
        return cls(
            deploy_count=r.read_byte(),
            unit_position_info=r.read_obj_list2(AutoChessBattleChessPosUnitInfo),
        )


@dataclass
class ChangePositionDn(_ProtocolMessage):
    """`AutoChessBattleSceneChangePositionDn` (ID 328, OnRead @ 0x29DFCB0)."""
    MSG_ID = MsgId.CHANGE_POSITION_DN
    board_status: AutoChessBattleBoardStatus = field(default_factory=AutoChessBattleBoardStatus)

    def write(self, w: ByteArrayWriter) -> None:
        self.board_status.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ChangePositionDn:
        return cls(board_status=AutoChessBattleBoardStatus.read(r))


@dataclass
class SpPreparationPickUp(_ProtocolMessage):
    """`AutoChessBattleSceneSpPreparationPickUp` (ID 331, OnWrite @ 0x29E20D0)."""
    MSG_ID = MsgId.SP_PREPARATION_PICK_UP
    slot_id: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.slot_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SpPreparationPickUp:
        return cls(slot_id=r.read_byte())


@dataclass
class SpPreparationPickDn(_ProtocolMessage):
    """`AutoChessBattleSceneSpPreparationPickDn` (ID 332, OnRead @ 0x29E1FC0)."""
    MSG_ID = MsgId.SP_PREPARATION_PICK_DN
    update_info: AutoAutoChessBattleSpPreparationUpdateInfo = field(
        default_factory=AutoAutoChessBattleSpPreparationUpdateInfo
    )

    def write(self, w: ByteArrayWriter) -> None:
        self.update_info.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SpPreparationPickDn:
        return cls(update_info=AutoAutoChessBattleSpPreparationUpdateInfo.read(r))


@dataclass
class SelfChoicePickUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfChoicePickUp` (ID 333, OnWrite @ 0x29E1910)."""
    MSG_ID = MsgId.SELF_CHOICE_PICK_UP
    slot_id: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.slot_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfChoicePickUp:
        return cls(slot_id=r.read_byte())


@dataclass
class SelfBattleKillEnemyUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfBattleKillEnemyUp` (ID 335, OnWrite @ 0x29E1790)."""
    MSG_ID = MsgId.SELF_BATTLE_KILL_ENEMY_UP
    record: AutoChessSelfBattleKillRecord = field(default_factory=AutoChessSelfBattleKillRecord)

    def write(self, w: ByteArrayWriter) -> None:
        self.record.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfBattleKillEnemyUp:
        return cls(record=AutoChessSelfBattleKillRecord.read(r))


@dataclass
class SelfBattleEnemyEscapeUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfBattleEnemyEscapeUp` (ID 337, OnWrite @ 0x29E1400)."""
    MSG_ID = MsgId.SELF_BATTLE_ENEMY_ESCAPE_UP
    enemy_inst_id: int = 0  # int32
    is_token: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.enemy_inst_id)
        w.write_bool(self.is_token)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfBattleEnemyEscapeUp:
        return cls(enemy_inst_id=r.read_int32(), is_token=r.read_bool())


@dataclass
class SelfBattleAddBondUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfBattleAddBondUp` (ID 339, OnWrite @ 0x29E12E0)."""
    MSG_ID = MsgId.SELF_BATTLE_ADD_BOND_UP
    source_inst_id: int = 0  # int32
    req_seq: int = 0         # int16
    bond_add_infos: list[AutoChessSelfBattleBondAddInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.source_inst_id)
        w.write_int16(self.req_seq)
        w.write_obj_list2(self.bond_add_infos)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfBattleAddBondUp:
        return cls(
            source_inst_id=r.read_int32(),
            req_seq=r.read_int16(),
            bond_add_infos=r.read_obj_list2(AutoChessSelfBattleBondAddInfo),
        )


@dataclass
class ActionUp(_ProtocolMessage):
    """`AutoChessBattleSceneActionUp` (ID 341, OnWrite @ 0x29DF760)."""
    MSG_ID = MsgId.ACTION_UP
    seq: int = 0        # int32
    uid_index: int = 0  # uint8
    actions: list[AutoChessBattleStepActionData] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.seq)
        w.write_byte(self.uid_index)
        w.write_obj_list2(self.actions)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ActionUp:
        return cls(
            seq=r.read_int32(),
            uid_index=r.read_byte(),
            actions=r.read_obj_list2(AutoChessBattleStepActionData),
        )


@dataclass
class HistoryUp(_ProtocolMessage):
    """`AutoChessBattleSceneHistoryUp` (ID 343, OnWrite @ 0x29E0910)."""
    MSG_ID = MsgId.HISTORY_UP
    seq: int = 0  # int32

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.seq)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HistoryUp:
        return cls(seq=r.read_int32())


@dataclass
class HistoryDn(_ProtocolMessage):
    """`AutoChessBattleSceneHistoryDn` (ID 344, OnRead @ 0x29E07A0)."""
    MSG_ID = MsgId.HISTORY_DN
    steps: list[AutoChessBattleStepData] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.steps)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HistoryDn:
        return cls(steps=r.read_obj_list2(AutoChessBattleStepData))


@dataclass
class StepDn(_ProtocolMessage):
    """`AutoChessBattleSceneStepDn` (ID 348, OnRead @ 0x29E2500)."""
    MSG_ID = MsgId.STEP_DN
    step_data: AutoChessBattleStepData = field(default_factory=AutoChessBattleStepData)

    def write(self, w: ByteArrayWriter) -> None:
        self.step_data.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> StepDn:
        return cls(step_data=AutoChessBattleStepData.read(r))


@dataclass
class UseMagicUp(_ProtocolMessage):
    """`AutoChessBattleSceneUseMagicUp` (ID 351, OnWrite @ 0x29E2730)."""
    MSG_ID = MsgId.USE_MAGIC_UP
    inst_id: int = 0       # int32
    deploy_count: int = 0  # uint8
    unit_position_info: list[AutoChessBattleChessPosUnitInfo] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.inst_id)
        w.write_byte(self.deploy_count)
        w.write_obj_list2(self.unit_position_info)

    @classmethod
    def read(cls, r: ByteArrayReader) -> UseMagicUp:
        return cls(
            inst_id=r.read_int32(),
            deploy_count=r.read_byte(),
            unit_position_info=r.read_obj_list2(AutoChessBattleChessPosUnitInfo),
        )


@dataclass
class PreparationStatusResp(_ProtocolMessage):
    """`AutoChessScenePreparationStatusResp` (ID 354, RRP resp to 317, OnRead @ 0x29E6810)."""
    MSG_ID = MsgId.PREPARATION_STATUS_RESP
    IS_RRP = True
    code: PreparationStatusRespRetCode = PreparationStatusRespRetCode.SUC  # ByteEnum
    preparation_status: AutoChessBattlePreparationStatus | None = None     # ReadNullable (u16!)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte_enum(self.code)
        w.write_nullable(self.preparation_status)

    @classmethod
    def read(cls, r: ByteArrayReader) -> PreparationStatusResp:
        return cls(
            code=r.read_byte_enum(PreparationStatusRespRetCode),  # type: ignore[arg-type]
            preparation_status=r.read_nullable(AutoChessBattlePreparationStatus.read),
        )


@dataclass
class ObserveUp(_ProtocolMessage):
    """`AutoChessBattleSceneObserveUp` (ID 355, OnWrite @ 0x29E0B00)."""
    MSG_ID = MsgId.OBSERVE_UP
    ob_index: int = 0  # uint8

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.ob_index)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ObserveUp:
        return cls(ob_index=r.read_byte())


@dataclass
class CancelObserveUp(_EmptyMessage):
    """`AutoChessBattleSceneCancelObserveUp` (ID 357, empty)."""
    MSG_ID = MsgId.CANCEL_OBSERVE_UP


@dataclass
class DeadAutoObUp(_EmptyMessage):
    """`AutoChessBattleSceneDeadAutoObUp` (ID 359, RRP, empty body)."""
    MSG_ID = MsgId.DEAD_AUTO_OB_UP
    IS_RRP = True


@dataclass
class DeadAutoObDn(_ProtocolMessage):
    """`AutoChessBattleSceneDeadAutoObDn` (ID 360, RRP resp to 359, OnRead @ 0x29E0160)."""
    MSG_ID = MsgId.DEAD_AUTO_OB_DN
    IS_RRP = True
    ob_index: int = 0  # uint8
    state: AutoChessGameStateType = AutoChessGameStateType.NONE  # ByteEnum
    preparation: AutoChessBattlePreparationStatus = field(
        default_factory=AutoChessBattlePreparationStatus
    )

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.ob_index)
        w.write_byte_enum(self.state)
        self.preparation.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> DeadAutoObDn:
        return cls(
            ob_index=r.read_byte(),
            state=r.read_byte_enum(AutoChessGameStateType),  # type: ignore[arg-type]
            preparation=AutoChessBattlePreparationStatus.read(r),
        )


@dataclass
class SettleLikeUp(_ProtocolMessage):
    """`AutoChessBattleSceneSettleLikeUp` (ID 361, OnWrite @ 0x29E1B00)."""
    MSG_ID = MsgId.SETTLE_LIKE_UP
    uid: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SettleLikeUp:
        return cls(uid=r.read_string2())


@dataclass
class SettleLikeDn(_ProtocolMessage):
    """`AutoChessBattleSceneSettleLikeDn` (ID 362, OnRead @ 0x29E1A00)."""
    MSG_ID = MsgId.SETTLE_LIKE_DN
    uid: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.uid)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SettleLikeDn:
        return cls(uid=r.read_string2())


@dataclass
class ChatReqUp(_ProtocolMessage):
    """`AutoChessBattleSceneChatReq` (ID 363, OnWrite @ 0x29E0060)."""
    MSG_ID = MsgId.CHAT_REQ
    emoji_group: str = ""
    emoji_id: str = ""

    def write(self, w: ByteArrayWriter) -> None:
        w.write_string2(self.emoji_group)
        w.write_string2(self.emoji_id)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ChatReqUp:
        return cls(emoji_group=r.read_string2(), emoji_id=r.read_string2())


@dataclass
class ChatDn(_ProtocolMessage):
    """`AutoChessBattleSceneChatDn : DnProtocol<AutoChessChatData>` (ID 364)."""
    MSG_ID = MsgId.CHAT_DN
    body: AutoChessChatData = field(default_factory=AutoChessChatData)

    def write(self, w: ByteArrayWriter) -> None:
        self.body.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> ChatDn:
        return cls(body=AutoChessChatData.read(r))


@dataclass
class BroadcastUp(_ProtocolMessage):
    """`AutoChessBattleSceneBroadcastUp` (ID 365, OnWrite @ 0x29DFAE0)."""
    MSG_ID = MsgId.BROADCAST_UP
    u_idx: int = 0  # uint8
    broadcast_id: str = ""
    str_params: list[str] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.u_idx)
        w.write_string2(self.broadcast_id)
        w.write_str2_list2(self.str_params)

    @classmethod
    def read(cls, r: ByteArrayReader) -> BroadcastUp:
        return cls(
            u_idx=r.read_byte(),
            broadcast_id=r.read_string2(),
            str_params=r.read_str2_list2(),
        )


@dataclass
class BroadcastDn(_ProtocolMessage):
    """`AutoChessBattleSceneBroadcastDn : DnProtocol<AutoChessBroadcast>` (ID 366)."""
    MSG_ID = MsgId.BROADCAST_DN
    body: AutoChessBroadcast = field(default_factory=AutoChessBroadcast)

    def write(self, w: ByteArrayWriter) -> None:
        self.body.write(w)

    @classmethod
    def read(cls, r: ByteArrayReader) -> BroadcastDn:
        return cls(body=AutoChessBroadcast.read(r))


@dataclass
class HelpBattleKillEnemyUp(_ProtocolMessage):
    """`AutoChessBattleSceneHelpBattleKillEnemyUp` (ID 367, OnWrite @ 0x29E0660)."""
    MSG_ID = MsgId.HELP_BATTLE_KILL_ENEMY_UP
    enemy_inst_id: int = 0     # int32
    is_token: bool = False
    killed_by_player: int = 0  # uint8
    attacker_inst_id: int = 0  # int32
    damage_src: AutoChessBattleDamageSrcType = AutoChessBattleDamageSrcType.UNKNOWN  # ByteEnum

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.enemy_inst_id)
        w.write_bool(self.is_token)
        w.write_byte(self.killed_by_player)
        w.write_int32(self.attacker_inst_id)
        w.write_byte_enum(self.damage_src)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HelpBattleKillEnemyUp:
        return cls(
            enemy_inst_id=r.read_int32(),
            is_token=r.read_bool(),
            killed_by_player=r.read_byte(),
            attacker_inst_id=r.read_int32(),
            damage_src=r.read_byte_enum(AutoChessBattleDamageSrcType),  # type: ignore[arg-type]
        )


@dataclass
class HelpBattleEnemyEscapeUp(_ProtocolMessage):
    """`AutoChessBattleSceneHelpBattleEnemyEscapeUp` (ID 369, OnWrite @ 0x29E0420)."""
    MSG_ID = MsgId.HELP_BATTLE_ENEMY_ESCAPE_UP
    enemy_inst_id: int = 0  # int32
    is_token: bool = False

    def write(self, w: ByteArrayWriter) -> None:
        w.write_int32(self.enemy_inst_id)
        w.write_bool(self.is_token)

    @classmethod
    def read(cls, r: ByteArrayReader) -> HelpBattleEnemyEscapeUp:
        return cls(enemy_inst_id=r.read_int32(), is_token=r.read_bool())


@dataclass
class SelfBattleInfoUp(_ProtocolMessage):
    """`AutoChessBattleSceneSelfBattleInfoUp` (ID 371, OnWrite @ 0x29E1660)."""
    MSG_ID = MsgId.SELF_BATTLE_INFO_UP
    round: int = 1  # uint8
    char_battle_status_list: list[AutoChessBattleCharBattleStatus] = field(default_factory=list)
    char_battle_info_list: list[AutoChessBattleInfoCheckMeta] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(self.round)
        w.write_obj_list2(self.char_battle_status_list)
        w.write_obj_list2(self.char_battle_info_list)

    @classmethod
    def read(cls, r: ByteArrayReader) -> SelfBattleInfoUp:
        return cls(
            round=r.read_byte(),
            char_battle_status_list=r.read_obj_list2(AutoChessBattleCharBattleStatus),
            char_battle_info_list=r.read_obj_list2(AutoChessBattleInfoCheckMeta),
        )


@dataclass
class PauseUp(_EmptyMessage):
    """`AutoChessBattleScenePauseUp` (ID 372, empty)."""
    MSG_ID = MsgId.PAUSE_UP


@dataclass
class ResumeUp(_EmptyMessage):
    """`AutoChessBattleSceneResumeUp` (ID 374, empty)."""
    MSG_ID = MsgId.RESUME_UP


@dataclass
class UsePlayerSkillUp(_ProtocolMessage):
    """`AutoChessBattleSceneUsePlayerSkillUp` (ID 376, OnWrite @ 0x29E2850)."""
    MSG_ID = MsgId.USE_PLAYER_SKILL_UP
    target_type: int = 0  # uint8 (`PlayerSkillTargetType`)
    int_params: list[int] = field(default_factory=list)  # int32[]

    def write(self, w: ByteArrayWriter) -> None:
        w.write_byte(int(self.target_type))
        w.write_int32_list2(self.int_params)

    @classmethod
    def read(cls, r: ByteArrayReader) -> UsePlayerSkillUp:
        return cls(
            target_type=r.read_byte(),
            int_params=r.read_int32_list2(),
        )


@dataclass
class QuickViewUp(_EmptyMessage):
    """`AutoChessBattleSceneQuickViewUp` (ID 378, empty)."""
    MSG_ID = MsgId.QUICK_VIEW_UP


@dataclass
class QuickViewDn(_ProtocolMessage):
    """`AutoChessBattleSceneQuickViewDn` (ID 379, OnRead @ 0x29E1080)."""
    MSG_ID = MsgId.QUICK_VIEW_DN
    view_contents: list[AutoChessBattleQuickViewContent] = field(default_factory=list)

    def write(self, w: ByteArrayWriter) -> None:
        w.write_obj_list2(self.view_contents)

    @classmethod
    def read(cls, r: ByteArrayReader) -> QuickViewDn:
        return cls(view_contents=r.read_obj_list2(AutoChessBattleQuickViewContent))


# Convenient aliases matching alternate naming conventions
KickDn = PlayerKickDn
PrepareReadyUp = PreparationReadyUp
ShopBuyChessDn = PreparationStatusResp
ShopFrozenUp = ShopFrozeUp
ShopFrozenDn = ShopFrozeDn
SellOrDestroyUp = DestroyChessUp
SpPrepareSelectUp = SpPreparationPickUp
SpPrepareUpdateDn = SpPreparationPickDn
SelfChoiceSelectUp = SelfChoicePickUp
AddBondStackCountUp = SelfBattleAddBondUp
BossActionUp = ActionUp
BossStepReqUp = HistoryUp
BossStepRespDn = HistoryDn
BossStepDn = StepDn
BattleInfoCheckMetaUp = SelfBattleInfoUp
PauseSingleModeUp = PauseUp
ResumeSingleModeUp = ResumeUp


# ---------------------------------------------------------------------------
# Message Registry & Outer Frame / Packet Codec
# ---------------------------------------------------------------------------

MSG_ID_TO_CLASS: dict[int, type[_ProtocolMessage]] = {
    MsgId.HEART_BEAT: HeartBeatUp,
    MsgId.HEART_BEAT_RET: HeartBeatDn,
    MsgId.COMMON_JOIN_UP: CommonJoinUp,
    MsgId.COMMON_JOIN_DN: CommonJoinDn,
    MsgId.QUIT_UP: BattleQuitUp,
    MsgId.PLAYER_KICK_DN: PlayerKickDn,
    MsgId.ALL_STATE_SYNC_DN: AllStateSyncDn,
    MsgId.CHANGE_STATUS_DN: ChangeStatusDn,
    MsgId.LOADING_READY_UP: LoadingReadyUp,
    MsgId.PREPARATION_STATUS_DN: PreparationStatusDn,
    MsgId.PREPARATION_READY_UP: PreparationReadyUp,
    MsgId.PLAYER_STATUS_DN: PlayerStatusDn,
    MsgId.SELF_BATTLE_FINISH_UP: SelfBattleFinishUp,
    MsgId.HELP_BATTLE_FINISH_UP: HelpBattleFinishUp,
    MsgId.SHOP_REFRESH_UP: ShopRefreshUp,
    MsgId.SHOP_BUY_CHESS_UP: ShopBuyChessUp,
    MsgId.SHOP_FROZE_UP: ShopFrozeUp,
    MsgId.SHOP_FROZE_DN: ShopFrozeDn,
    MsgId.SHOP_UPGRADE_UP: ShopUpgradeUp,
    MsgId.USE_EQUIP_UP: UseEquipUp,
    MsgId.DESTROY_CHESS_UP: DestroyChessUp,
    MsgId.CHANGE_POSITION_UP: ChangePositionUp,
    MsgId.CHANGE_POSITION_DN: ChangePositionDn,
    MsgId.SP_PREPARATION_PICK_UP: SpPreparationPickUp,
    MsgId.SP_PREPARATION_PICK_DN: SpPreparationPickDn,
    MsgId.SELF_CHOICE_PICK_UP: SelfChoicePickUp,
    MsgId.SELF_BATTLE_KILL_ENEMY_UP: SelfBattleKillEnemyUp,
    MsgId.SELF_BATTLE_ENEMY_ESCAPE_UP: SelfBattleEnemyEscapeUp,
    MsgId.SELF_BATTLE_ADD_BOND_UP: SelfBattleAddBondUp,
    MsgId.ACTION_UP: ActionUp,
    MsgId.HISTORY_UP: HistoryUp,
    MsgId.HISTORY_DN: HistoryDn,
    MsgId.STEP_DN: StepDn,
    MsgId.USE_MAGIC_UP: UseMagicUp,
    MsgId.PREPARATION_STATUS_RESP: PreparationStatusResp,
    MsgId.OBSERVE_UP: ObserveUp,
    MsgId.CANCEL_OBSERVE_UP: CancelObserveUp,
    MsgId.DEAD_AUTO_OB_UP: DeadAutoObUp,
    MsgId.DEAD_AUTO_OB_DN: DeadAutoObDn,
    MsgId.SETTLE_LIKE_UP: SettleLikeUp,
    MsgId.SETTLE_LIKE_DN: SettleLikeDn,
    MsgId.CHAT_REQ: ChatReqUp,
    MsgId.CHAT_DN: ChatDn,
    MsgId.BROADCAST_UP: BroadcastUp,
    MsgId.BROADCAST_DN: BroadcastDn,
    MsgId.HELP_BATTLE_KILL_ENEMY_UP: HelpBattleKillEnemyUp,
    MsgId.HELP_BATTLE_ENEMY_ESCAPE_UP: HelpBattleEnemyEscapeUp,
    MsgId.SELF_BATTLE_INFO_UP: SelfBattleInfoUp,
    MsgId.PAUSE_UP: PauseUp,
    MsgId.RESUME_UP: ResumeUp,
    MsgId.USE_PLAYER_SKILL_UP: UsePlayerSkillUp,
    MsgId.QUICK_VIEW_UP: QuickViewUp,
    MsgId.QUICK_VIEW_DN: QuickViewDn,
}


def encode_frame(msg_id: int, payload: bytes) -> bytes:
    """Wrap `payload` in `ServerNetMsgSerializer` 8B header: `[u32 len][u32 msg_id][payload]`."""
    return _HEADER_STRUCT.pack(len(payload), int(msg_id)) + payload


def try_decode_frame(buf: bytes | bytearray | memoryview) -> tuple[int, bytes, int] | None:
    """Mirror `ServerNetMsgSerializer.TryDeserialize`.

    Returns `(msg_id, payload, consumed_bytes)` if a complete frame is present,
    or `None` if more bytes are needed.
    """
    if len(buf) < HEAD_SIZE:
        return None
    payload_len, msg_id = _HEADER_STRUCT.unpack_from(buf, 0)
    if payload_len > MAX_FRAME_PAYLOAD:
        raise CodecError(f"Frame payload length {payload_len} exceeds limit {MAX_FRAME_PAYLOAD}")
    total = HEAD_SIZE + payload_len
    if len(buf) < total:
        return None
    return msg_id, bytes(buf[HEAD_SIZE:total]), total


class FrameBuffer:
    """Incremental TCP stream framer for `ServerNetMsgSerializer` frames."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes | bytearray | memoryview) -> None:
        self._buf.extend(data)
        if len(self._buf) >= HEAD_SIZE:
            payload_len, _ = _HEADER_STRUCT.unpack_from(self._buf, 0)
            if payload_len > MAX_FRAME_PAYLOAD:
                self._buf.clear()
                raise CodecError(f"Frame payload length {payload_len} exceeds limit {MAX_FRAME_PAYLOAD}")
        if len(self._buf) > MAX_FRAME_PAYLOAD * 2 + HEAD_SIZE:
            self._buf.clear()
            raise CodecError(f"FrameBuffer overflow (> {MAX_FRAME_PAYLOAD * 2} bytes)")

    def pop_frames(self) -> list[tuple[int, bytes]]:
        frames: list[tuple[int, bytes]] = []
        while True:
            res = try_decode_frame(self._buf)
            if res is None:
                break
            msg_id, payload, consumed = res
            del self._buf[:consumed]
            frames.append((msg_id, payload))
        return frames

    def __len__(self) -> int:
        return len(self._buf)


def encode_payload(msg_id: int, msg: Any, req_id: int | None = None) -> bytes:
    """Serialize `msg` into a raw payload (prepending `int32_be req_id` for RRP messages)."""
    mid = int(msg_id)
    w = ByteArrayWriter()
    if mid in RRP_MSG_IDS:
        if req_id is None:
            raise CodecError(f"req_id is required for RRP msg_id {mid}")
        w.write_int32(req_id)
    elif req_id is not None:
        raise CodecError(f"req_id must be None for non-RRP msg_id {mid}")

    if msg is not None:
        msg.write(w)
    return w.to_bytes()


def encode_packet(msg_id: int, msg: Any, req_id: int | None = None) -> bytes:
    """Serialize `msg` into a complete TCP frame: `[u32 len][u32 msg_id][optional req_id][body]`."""
    payload = encode_payload(msg_id, msg, req_id=req_id)
    return encode_frame(msg_id, payload)


def decode_packet(
    msg_id: int,
    payload: bytes | bytearray | memoryview,
    *,
    strict: bool = True,
) -> tuple[_ProtocolMessage, int | None]:
    """Decode `payload` (after stripping 8B header) for `msg_id`.

    Returns `(message_obj, req_id)` where `req_id` is `int` for `RRP_MSG_IDS`
    and `None` for non-RRP messages.
    """
    mid = int(msg_id)
    cls = MSG_ID_TO_CLASS.get(mid)
    if cls is None:
        raise CodecError(f"Unknown AutoChess battle msg_id: {mid}")

    r = ByteArrayReader(payload)
    req_id: int | None = None
    if mid in RRP_MSG_IDS:
        req_id = r.read_int32()

    msg = cls.read(r)
    if strict and r.bytes_available != 0:
        raise CodecError(
            f"Trailing {r.bytes_available} unread bytes in msg_id={mid} ({cls.__name__})"
        )
    return msg, req_id


def decode_frame(
    data: bytes | bytearray | memoryview,
    *,
    strict: bool = True,
) -> tuple[int, _ProtocolMessage, int | None, int] | None:
    """Decode one full TCP frame -> `(msg_id, msg, req_id, consumed_bytes)` or `None`."""
    res = try_decode_frame(data)
    if res is None:
        return None
    msg_id, payload, consumed = res
    msg, req_id = decode_packet(msg_id, payload, strict=strict)
    return msg_id, msg, req_id, consumed
