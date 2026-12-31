"""Shared Big-Endian binary wire primitives & TCP framing for Arknights 2.8.01 protocols.

Matches `Torappu.DataStream.ByteArray`, `Torappu.DataStream.DataStreamUtil`, and
`ServerNetMsgSerializer` in `GameAssembly.dll` (2.8.01), shared across both
AutoChess (`arkbattle.autochess.codec`) and Co-op (`arkbattle.cooperate.codec`):

  - Framing: `[uint32_be payload_len][uint32_be msg_id][payload]` (`HEAD_SIZE = 8`)
  - Primitives: Big-Endian fixed-width integers, floats, `String1` / `String2`,
    `List1` / `List2`, `Nullable<T>` (2-byte uint16 count prefix), and dicts.
"""

from __future__ import annotations

import struct
from enum import IntEnum
from typing import Any, Callable, TypeVar

T = TypeVar("T")
E = TypeVar("E", bound=IntEnum)

HEAD_SIZE = 8
MAX_FRAME_PAYLOAD = 4 * 1024 * 1024
_HEADER_STRUCT = struct.Struct(">II")


class CodecError(ValueError):
    """Raised when binary wire encoding or decoding fails."""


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

    def write_int32_bits(self, v: int) -> None:
        """Write a 32-bit integer accepting both signed i32 and unsigned u32 (C# uint -> WriteInt32)."""
        iv = int(v)
        if not -2147483648 <= iv <= 4294967295:
            raise CodecError(f"32-bit int out of range [-2^31, 2^32-1]: {iv}")
        self._buf.extend(struct.pack(">I", iv & 0xFFFFFFFF))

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

    def write_int32_bits_list2(self, items: list[int]) -> None:
        """2-byte count + 32-bit ints (accepts both signed i32 and unsigned u32 bit patterns)."""
        self.write_uint16(len(items))
        for v in items:
            self.write_int32_bits(v)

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
                f"Unexpected EOF: need {n} bytes at pos {self._pos}, "
                f"only {self._size - self._pos} available"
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


class WireStruct:
    """Base mixin for `IStreamSerialize` wire structs."""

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


_WireStruct = WireStruct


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
                raise CodecError(
                    f"Frame payload length {payload_len} exceeds limit {MAX_FRAME_PAYLOAD}"
                )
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


__all__ = [
    "HEAD_SIZE",
    "MAX_FRAME_PAYLOAD",
    "CodecError",
    "ByteArrayWriter",
    "ByteArrayReader",
    "WireStruct",
    "_WireStruct",
    "_as_enum",
    "encode_frame",
    "try_decode_frame",
    "FrameBuffer",
]
