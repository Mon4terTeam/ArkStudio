#!/usr/bin/env python3
"""Offline disassembly-backed AutoChessBattleProtocol wire verifier/extractor.

Parses:
  - analysis/il2cpp/dump.cs        (class fields, offsets, MsgIds, method RVAs)
  - analysis/il2cpp/script.json    (method names & generic MetadataMethod pointers)
  - game/Arknights/GameAssembly.dll (x86-64 disassembly via /usr/bin/objdump)

Produces a complete, disassembly-verified wire schema for every SystemProtocol,
CommonServerProtocol, and AutoChessBattleProtocol message + every transitively
referenced DTO, highlighting narrowed fields (e.g., C# int -> uint8/int16),
String (1B len) vs String2 (2B len), ByteEnum (1B), Nullable (uint16 count),
and List2 overloads.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DUMP_CS = REPO_ROOT / "analysis" / "il2cpp" / "dump.cs"
DEFAULT_SCRIPT_JSON = REPO_ROOT / "analysis" / "il2cpp" / "script.json"
DEFAULT_GAME_DLL = REPO_ROOT / "game" / "Arknights" / "GameAssembly.dll"

IMAGE_BASE = 0x180000000

ISTREAM_READER_SLOTS: dict[int, str] = {
    0: "ReadBool",
    1: "ReadSByte",
    2: "ReadByte",
    3: "ReadInt16",
    4: "ReadUint16",
    5: "ReadInt32",
    6: "ReadUint32",
    7: "ReadInt64",
    8: "ReadUint64",
    9: "ReadString",
    10: "ReadString2",
    11: "ReadBytes",
}

ISTREAM_WRITER_SLOTS: dict[int, str] = {
    0: "WriteBool",
    1: "WriteSByte",
    2: "WriteByte",
    3: "WriteInt16",
    4: "WriteUint16",
    5: "WriteInt32",
    6: "WriteUint32",
    7: "WriteInt64",
    8: "WriteUint64",
    9: "WriteBytes",
    10: "WriteString",
    11: "WriteString2",
}

BYTEARRAY_METHODS: dict[int, str] = {
    0x3F08100: "ReadBool",
    0x3F08F00: "ReadSByte",
    0x3F08180: "ReadByte",
    0x3F08390: "ReadInt16",
    0x3F090A0: "ReadUint16",
    0x3F08590: "ReadInt32",
    0x3F092A0: "ReadUint32",
    0x3F088F0: "ReadInt64",
    0x3F09600: "ReadUint64",
    0x3F09010: "ReadString",
    0x3F08F80: "ReadString2",
    0x3F08230: "ReadBytes",
    0x3F09CE0: "WriteBool",
    0x3F0ACB0: "WriteSByte",
    0x3F09D80: "WriteByte",
    0x3F0A160: "WriteInt16",
    0x3F0B1E0: "WriteUint16",
    0x3F0A3A0: "WriteInt32",
    0x3F0B420: "WriteUint32",
    0x3F0A700: "WriteInt64",
    0x3F0B780: "WriteUint64",
    0x3F0A030: "WriteBytes",
    0x3F0AF90: "WriteString",
    0x3F0AD40: "WriteString2",
}

FILE_IO_METHODS: dict[int, str] = {
    0x3F10CE0: "ReadBool",
    0x3F10FC0: "ReadSByte",
    0x3F10D50: "ReadByte",
    0x3F10E70: "ReadInt16",
    0x3F11150: "ReadUint16",
    0x3F10EE0: "ReadInt32",
    0x3F111C0: "ReadUint32",
    0x3F10F50: "ReadInt64",
    0x3F11230: "ReadUint64",
    0x3F110E0: "ReadString",
    0x3F11070: "ReadString2",
    0x3F10DC0: "ReadBytes",
    0x3F113D0: "WriteBool",
    0x3F11720: "WriteSByte",
    0x3F11460: "WriteByte",
    0x3F115A0: "WriteInt16",
    0x3F118A0: "WriteUint16",
    0x3F11620: "WriteInt32",
    0x3F11920: "WriteUint32",
    0x3F116A0: "WriteInt64",
    0x3F119A0: "WriteUint64",
    0x3F114F0: "WriteBytes",
    0x3F11820: "WriteString",
    0x3F117A0: "WriteString2",
}

DATASTREAM_UTIL_RVAS: dict[int, str] = {
    0x3F0F0E0: "DataStreamUtil.WriteList2(IList<int>)",       # u16 + int32[]
    0x3F0EBB0: "DataStreamUtil.WriteList2(IList<string>)",    # u16 + string2[]
    0x3F0EE70: "DataStreamUtil.WriteList2(IList<byte>)",      # u16 + uint8[]
    0x3F0F3B0: "DataStreamUtil.WriteList2(IList<short>)",     # u16 + int16[]
    0x3F0E070: "DataStreamUtil.ReadList2(List<int>)",         # u16 + int32[]
    0x3F0E610: "DataStreamUtil.ReadListInt16(List<int>)",     # u16 + int16[]
    0x3F0E340: "DataStreamUtil.ReadList2(List<short>)",       # u16 + int16[]
    0x3F0DD90: "DataStreamUtil.ReadList2(List<string>)",      # u16 + string2[]
    0x3F0E8E0: "DataStreamUtil.ReadStr2List2(List<string>)",  # u16 + string2[]
    0x3F0DAC0: "DataStreamUtil.ReadInt32List2(List<int>)",    # u16 + int32[]
    0x3F0D840: "DataStreamUtil.ReadByteList2(List<int>)",     # u16 + uint8[]
    0x4771B30: "DataStreamUtil.WriteByteEnum<T>",             # uint8
    0x4771EE0: "DataStreamUtil.Write<T>",                     # T.Write
    0x4771C30: "DataStreamUtil.WriteList2<T>",                # u16 + T.Write[]
    0x4770C80: "DataStreamUtil.ReadStr2Enum<T>",              # string2 -> enum
    0x476FDC0: "DataStreamUtil.ReadByteEnum<T>",              # uint8
    0x476FBE0: "DataStreamUtil.ReadByteEnumList2<T>",         # u16 + uint8[]
    0x4770DE0: "DataStreamUtil.Read<AutoChessBattleAllStateSyncData>",
    0x4771770: "DataStreamUtil.Read<T>",                      # T.Read
    0x4770230: "DataStreamUtil.ReadList2<T>",                 # u16 + T.Read[]
    0x4770490: "DataStreamUtil.ReadNullable<T>",              # u16(0/1) + T.Read?
    0x4770630: "DataStreamUtil.ReadStr2Dic2<T>(Dict)",        # u16 + (str2, T)[]
    0x4770950: "DataStreamUtil.ReadStr2Dic2<T>(ListDict)",    # u16 + (str2, T)[]
    0x476FF90: "DataStreamUtil.ReadClass<AutoChessPlayerSkillStatus>",
    0x4770110: "DataStreamUtil.ReadClass<T>",                 # T.Read
}


@dataclass
class FieldInfo:
    offset: int
    cs_type: str
    name: str


@dataclass
class TypeDef:
    name: str
    namespace: str
    kind: str  # class / struct / enum
    bases: list[str]
    msg_id: int | None = None
    is_rrp: bool = False
    dn_body_type: str | None = None
    fields: list[FieldInfo] = field(default_factory=list)
    enum_values: list[tuple[str, int]] = field(default_factory=list)
    methods: dict[str, int] = field(default_factory=dict)  # method_name -> rva


@dataclass
class WireOp:
    va: int
    op: str
    generic_hint: str | None = None
    field_offset: int | None = None
    field_name: str | None = None
    cs_type: str | None = None
    narrowed_note: str | None = None


@dataclass
class Insn:
    va: int
    mnemonic: str
    operands: str
    comment: str


INSN_RE = re.compile(
    r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{2}\s+)+\s*([a-zA-Z0-9_.]+)\s*([^#]*?)(?:\s*#\s*(.*))?$"
)


def parse_dump_cs(path: Path) -> dict[str, TypeDef]:
    """Parse relevant Protocol, AutoChess DTO, and enum definitions from dump.cs."""
    text = path.read_text(encoding="utf-8", errors="replace")
    blocks = text.split("\n// Namespace: ")
    types: dict[str, TypeDef] = {}

    decl_re = re.compile(
        r"^(?:public|internal|private|protected)\s+(?:static\s+|abstract\s+|sealed\s+)*"
        r"(class|struct|enum)\s+([^\s:{]+)(?:\s*:\s*([^/{]+))?"
    )
    field_re = re.compile(
        r"^\t(?:public|private|internal|protected)\s+(?:readonly\s+)?(.+?)\s+([A-Za-z_][A-Za-z0-9_]*);\s*//\s*0x([0-9a-fA-F]+)"
    )
    const_id_re = re.compile(r"^\tpublic\s+const\s+u?int\s+ID\s*=\s*(\d+);")
    enum_val_re = re.compile(r"^\tpublic\s+const\s+\S+\s+([A-Za-z0-9_]+)\s*=\s*(-?\d+);")
    rva_re = re.compile(r"^\t//\s*RVA:\s*0x([0-9a-fA-F]+)\s+Offset:")
    method_re = re.compile(
        r"^\t(?:public|protected|private|internal)\s+(?:override\s+|sealed\s+|virtual\s+|static\s+)*\S+\s+(OnRead|OnWrite|Read|Write)\s*\("
    )

    for blk in blocks[1:]:
        lines = blk.splitlines()
        ns = lines[0].strip()
        decl_idx = -1
        m_decl = None
        for idx in range(1, min(len(lines), 8)):
            m = decl_re.match(lines[idx].strip())
            if m:
                decl_idx = idx
                m_decl = m
                break
        if m_decl is None:
            continue
        kind, raw_name, bases_raw = m_decl.group(1), m_decl.group(2), m_decl.group(3) or ""
        bases = [b.strip() for b in bases_raw.split(",") if b.strip()]
        tdef = TypeDef(name=raw_name, namespace=ns, kind=kind, bases=bases)
        for b in bases:
            if b == "IRRPProtocol":
                tdef.is_rrp = True
            m_dn = re.match(r"DnProtocol<(.+)>", b)
            if m_dn:
                tdef.dn_body_type = m_dn.group(1)

        in_fields = False
        in_methods = False
        pending_rva: int | None = None
        for line in lines[decl_idx + 1 :]:
            if line == "\t// Fields":
                in_fields, in_methods = True, False
                continue
            if line == "\t// Methods":
                in_fields, in_methods = False, True
                continue
            if line == "\t// Properties":
                in_fields, in_methods = False, False
                continue
            if in_fields:
                if kind == "enum":
                    me = enum_val_re.match(line)
                    if me:
                        tdef.enum_values.append((me.group(1), int(me.group(2))))
                    continue
                mid = const_id_re.match(line)
                if mid:
                    tdef.msg_id = int(mid.group(1))
                    continue
                if " static " in line or " const " in line:
                    continue
                mf = field_re.match(line)
                if mf:
                    tdef.fields.append(
                        FieldInfo(
                            offset=int(mf.group(3), 16),
                            cs_type=mf.group(1).strip(),
                            name=mf.group(2).strip(),
                        )
                    )
            elif in_methods:
                mr = rva_re.match(line)
                if mr:
                    pending_rva = int(mr.group(1), 16)
                    continue
                mm = method_re.match(line)
                if mm and pending_rva is not None:
                    tdef.methods[mm.group(1)] = pending_rva
                    pending_rva = None
                elif line.strip() and not line.strip().startswith("[") and not line.strip().startswith("//"):
                    pending_rva = None

        types[raw_name] = tdef
    return types


def load_script_symbols(path: Path) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
    """Return (method_by_rva, meta_method_by_rva, meta_by_rva) from script.json."""
    data = json.loads(path.read_text(encoding="utf-8"))
    method_by_rva = {item["Address"]: item["Name"] for item in data.get("ScriptMethod", [])}
    meta_method_by_rva = {item["Address"]: item["Name"] for item in data.get("ScriptMetadataMethod", [])}
    meta_by_rva = {item["Address"]: item["Name"] for item in data.get("ScriptMetadata", [])}
    return method_by_rva, meta_method_by_rva, meta_by_rva


def objdump_range(dll: Path, start_rva: int, stop_rva: int) -> list[Insn]:
    cmd = [
        "/usr/bin/objdump",
        "-d",
        f"--start-address=0x{IMAGE_BASE + start_rva:x}",
        f"--stop-address=0x{IMAGE_BASE + stop_rva:x}",
        str(dll),
    ]
    out = subprocess.check_output(cmd, text=True)
    insns: list[Insn] = []
    for line in out.splitlines():
        m = INSN_RE.match(line)
        if not m:
            continue
        insns.append(
            Insn(
                va=int(m.group(1), 16),
                mnemonic=m.group(2),
                operands=m.group(3).strip(),
                comment=(m.group(4) or "").strip(),
            )
        )
    return insns


class DisasmResolver:
    def __init__(
        self,
        dll: Path,
        method_by_rva: dict[int, str],
        meta_method_by_rva: dict[int, str],
        meta_by_rva: dict[int, str],
    ) -> None:
        self.dll = dll
        self.method_by_rva = method_by_rva
        self.meta_method_by_rva = meta_method_by_rva
        self.meta_by_rva = meta_by_rva
        self.thunk_cache: dict[int, str | None] = {}
        self.sorted_method_rvas = sorted(method_by_rva.keys())
        self._rva_to_next: dict[int, int] = {}
        for i, rva in enumerate(self.sorted_method_rvas):
            if i + 1 < len(self.sorted_method_rvas):
                self._rva_to_next[rva] = self.sorted_method_rvas[i + 1]

    def method_insns(self, rva: int) -> list[Insn]:
        nxt = self._rva_to_next.get(rva, rva + 0x400)
        size = min(max(nxt - rva, 0x40), 0x1000)
        insns = objdump_range(self.dll, rva, rva + size)
        trimmed: list[Insn] = []
        for ins in insns:
            if ins.mnemonic == "int3" and len(trimmed) > 3:
                break
            trimmed.append(ins)
        return trimmed

    def resolve_thunk(self, rva: int) -> str | None:
        if rva in BYTEARRAY_METHODS:
            return BYTEARRAY_METHODS[rva]
        if rva in FILE_IO_METHODS:
            return FILE_IO_METHODS[rva]
        if rva in DATASTREAM_UTIL_RVAS:
            return DATASTREAM_UTIL_RVAS[rva]
        if rva in self.thunk_cache:
            return self.thunk_cache[rva]
        # Only inspect unnamed / outlined thunks (not real user methods in ScriptMethod)
        if rva in self.method_by_rva:
            self.thunk_cache[rva] = None
            return None
        insns = objdump_range(self.dll, rva, rva + 0x140)
        found: str | None = None
        has_type_check = False
        for ins in insns:
            if ins.mnemonic == "int3":
                break
            if "$0x559" in ins.operands:
                has_type_check = True
            if ins.mnemonic in ("callq", "jmp"):
                m = re.match(r"0x([0-9a-f]+)", ins.operands)
                if m:
                    trva = int(m.group(1), 16) - IMAGE_BASE
                    if trva in BYTEARRAY_METHODS:
                        found = BYTEARRAY_METHODS[trva]
                        break
                    if trva in FILE_IO_METHODS:
                        found = FILE_IO_METHODS[trva]
                        break
        if not has_type_check:
            found = None
        self.thunk_cache[rva] = found
        return found


def extract_rip_target(ins: Insn) -> int | None:
    if ins.comment.startswith("0x"):
        try:
            return int(ins.comment.split()[0], 16) - IMAGE_BASE
        except ValueError:
            return None
    return None


def extract_branch_target(ins: Insn) -> int | None:
    m = re.match(r"0x([0-9a-f]+)", ins.operands)
    return int(m.group(1), 16) if m else None


def detect_this_and_stream_regs(insns: list[Insn]) -> tuple[set[str], set[str]]:
    """Track which callee-saved registers receive %rcx (this) and %rdx (from/to)."""
    this_regs = {"%rcx"}
    stream_regs = {"%rdx"}
    for ins in insns[:25]:
        if ins.mnemonic == "movq":
            parts = [p.strip() for p in ins.operands.split(",")]
            if len(parts) == 2:
                src, dst = parts
                if src == "%rcx" and dst.startswith("%"):
                    this_regs.add(dst)
                elif src == "%rdx" and dst.startswith("%"):
                    stream_regs.add(dst)
        if ins.mnemonic == "callq":
            # Stop after first real call beyond metadata init
            tgt = extract_branch_target(ins)
            if tgt and (tgt - IMAGE_BASE) not in (0x4A64C0, 0x4A6700):
                break
    return this_regs, stream_regs


def find_hotfix_cutoff(insns: list[Insn]) -> int:
    """Find the VA where the XLua DelegateBridge hotfix trampoline begins (if any)."""
    # Pattern:
    #   movq 0xb8(%rax), %reg   (static_fields)
    #   movq disp(%reg), %reg2  (hotfix DelegateBridge field)
    #   testq %reg2, %reg2
    #   jne <hotfix_va>
    saw_static_fields = False
    saw_test = False
    for i, ins in enumerate(insns[:60]):
        if "0xb8(" in ins.operands:
            saw_static_fields = True
            saw_test = False
        elif saw_static_fields and ins.mnemonic == "testq":
            saw_test = True
        elif saw_test and ins.mnemonic == "jne":
            tgt = extract_branch_target(ins)
            if tgt and tgt > ins.va:
                return tgt
        elif ins.mnemonic in ("callq", "jmp") and saw_static_fields:
            tgt = extract_branch_target(ins)
            if tgt and (tgt - IMAGE_BASE) not in (0x4A64C0, 0x4A6700):
                break
    return 1 << 62


def parse_reg_offset(operand: str, regs: set[str]) -> int | None:
    """Parse `disp(%reg)` or `(%reg)` where `%reg` is in `regs`."""
    m = re.match(r"^(-?0x[0-9a-f]+|-?\d+)?\((%[a-z0-9]+)\)$", operand.strip())
    if not m:
        return None
    if m.group(2) not in regs:
        return None
    disp_s = m.group(1)
    if not disp_s:
        return 0
    return int(disp_s, 16) if "0x" in disp_s else int(disp_s)


def classify_narrowing(cs_type: str | None, op: str) -> str | None:
    if not cs_type:
        return None
    t = cs_type.strip()
    if t == "int":
        if op in ("ReadByte", "WriteByte"):
            return "NARROWED int -> uint8 (1B)"
        if op in ("ReadSByte", "WriteSByte"):
            return "NARROWED int -> int8 (1B)"
        if op in ("ReadInt16", "WriteInt16"):
            return "NARROWED int -> int16 (2B)"
        if op in ("ReadUint16", "WriteUint16"):
            return "NARROWED int -> uint16 (2B)"
    elif t == "string":
        if op in ("ReadString", "WriteString"):
            return "String1 (1B len)"
        if op in ("ReadString2", "WriteString2"):
            return "String2 (2B len)"
    elif t == "List<int>":
        if "ReadByteList2" in op or "IList<byte>" in op:
            return "NARROWED List<int> -> u16 + uint8[]"
        if "ReadListInt16" in op or "IList<short>" in op:
            return "NARROWED List<int> -> u16 + int16[]"
    elif t == "List<string>":
        return "List2<String2> (u16 cnt + u16 len)"
    elif "ReadByteEnum" in op or "WriteByteEnum" in op:
        return "ByteEnum (1B)"
    elif "ReadNullable" in op:
        return "Nullable (u16 0/1 prefix!)"
    return None


def analyze_method(
    resolver: DisasmResolver,
    tdef: TypeDef,
    method_name: str,
    rva: int,
) -> list[WireOp]:
    insns = resolver.method_insns(rva)
    if not insns:
        return []
    is_read = method_name in ("OnRead", "Read")
    cutoff_va = find_hotfix_cutoff(insns)
    this_regs, stream_regs = detect_this_and_stream_regs(insns)
    # Exclude %rcx/%rdx once moved into callee-saved regs so arg setup doesn't confuse field tracking
    saved_this = this_regs - {"%rcx"}
    if not saved_this:
        saved_this = {"%rcx"}

    field_by_offset = {f.offset: f for f in tdef.fields}

    ops: list[WireOp] = []
    last_meta_method: str | None = None
    last_meta_va: int = 0
    last_loaded_offset: int | None = None
    last_loaded_va: int = 0
    i = 0
    n = len(insns)

    while i < n:
        ins = insns[i]
        if ins.va >= cutoff_va:
            break

        # Track RIP-relative metadata loads (for generic DataStreamUtil<T>)
        rip_rva = extract_rip_target(ins)
        if rip_rva is not None and ins.mnemonic == "movq":
            if rip_rva in resolver.meta_method_by_rva:
                last_meta_method = resolver.meta_method_by_rva[rip_rva]
                last_meta_va = ins.va

        # Track loads from `this` (for Write methods OR existing field passed to ReadList2/ReadClass)
        if ins.mnemonic in ("movq", "movl", "movw", "movb", "movzbl", "movsbl", "movzwl", "movswl", "leaq"):
            parts = [p.strip() for p in ins.operands.split(",")]
            if len(parts) == 2:
                off_src = parse_reg_offset(parts[0], saved_this)
                if off_src is not None:
                    last_loaded_offset = off_src
                    last_loaded_va = ins.va

        # Detect inlined devirtualized IStreamReader/IStreamWriter dispatch (`subl $0x559`)
        if "$0x559" in ins.operands and ins.mnemonic in ("subl", "cmpl"):
            # Immediately after `subl $0x559, %reg`, `je <bytearray_va>` jumps to the
            # ByteArray.<Method> call/jmp (which is the LAST branch before the merge point!).
            bytearray_va: int | None = None
            if i + 1 < n and insns[i + 1].mnemonic == "je":
                bytearray_va = extract_branch_target(insns[i + 1])

            merge_va = ins.va
            detected_op: str | None = None
            slot_num: int | None = None
            iface_kind: str | None = None
            is_tail_dispatch = False
            j = i
            scan_limit = min(n, i + 110)
            while j < scan_limit:
                jins = insns[j]
                if jins.va >= cutoff_va:
                    break
                if bytearray_va is not None and jins.va >= bytearray_va:
                    # We are inside the ByteArray branch (last branch before merge)
                    if jins.mnemonic in ("callq", "jmp"):
                        tgt = extract_branch_target(jins)
                        if tgt:
                            trva = tgt - IMAGE_BASE
                            if trva in BYTEARRAY_METHODS:
                                detected_op = BYTEARRAY_METHODS[trva]
                                if jins.mnemonic == "jmp":
                                    is_tail_dispatch = True
                                    merge_va = jins.va + 1
                                else:
                                    merge_va = insns[j + 1].va if j + 1 < n else jins.va + 5
                                j += 1
                                break
                    j += 1
                    continue

                if jins.mnemonic == "jmp":
                    tgt = extract_branch_target(jins)
                    if tgt:
                        trva = tgt - IMAGE_BASE
                        if trva in BYTEARRAY_METHODS:
                            detected_op = BYTEARRAY_METHODS[trva]
                            is_tail_dispatch = True
                        elif trva in FILE_IO_METHODS:
                            if not detected_op:
                                detected_op = FILE_IO_METHODS[trva]
                            is_tail_dispatch = True
                        elif trva == 0x5310:
                            is_tail_dispatch = True
                        elif tgt > merge_va and tgt < cutoff_va and tgt < ins.va + 0x200:
                            merge_va = tgt
                elif jins.mnemonic == "callq":
                    tgt = extract_branch_target(jins)
                    if tgt:
                        trva = tgt - IMAGE_BASE
                        if trva in BYTEARRAY_METHODS:
                            detected_op = BYTEARRAY_METHODS[trva]
                        elif trva in FILE_IO_METHODS and not detected_op:
                            detected_op = FILE_IO_METHODS[trva]
                jrip = extract_rip_target(jins)
                if jrip in resolver.meta_by_rva:
                    mname = resolver.meta_by_rva[jrip]
                    if "IStreamReader" in mname:
                        iface_kind = "reader"
                    elif "IStreamWriter" in mname:
                        iface_kind = "writer"
                if jins.mnemonic == "movl" and (
                    jins.operands.endswith(", %ecx") or jins.operands.endswith(", %r8d")
                ):
                    ms = re.match(r"\$0x([0-9a-f]+)", jins.operands)
                    if ms:
                        slot_num = int(ms.group(1), 16)
                j += 1

            # If ByteArray branch jumped backwards/forwards to a merge point (e.g. `eb ae` to epilogue)
            if j < n and insns[j].mnemonic == "jmp" and not is_tail_dispatch:
                ep = extract_branch_target(insns[j])
                if ep and ep < insns[j].va:
                    # Back-jump to shared epilogue after final op
                    is_tail_dispatch = True

            if detected_op is None and slot_num is not None and iface_kind:
                slots = ISTREAM_READER_SLOTS if iface_kind == "reader" else ISTREAM_WRITER_SLOTS
                detected_op = slots.get(slot_num, f"{iface_kind}[{slot_num}]")

            if detected_op:
                # Find associated field offset:
                # For Read: look right after merge_va for store to saved_this
                # For Write: use last_loaded_offset right before `subl $0x559`
                foff: int | None = None
                if is_read:
                    # Advance k to merge_va if known
                    k_start = j
                    if merge_va > ins.va:
                        for kk in range(i, n):
                            if insns[kk].va >= merge_va:
                                k_start = kk
                                break
                    for k in range(k_start, min(n, k_start + 12)):
                        kins = insns[k]
                        if kins.va >= cutoff_va or kins.mnemonic in ("callq", "jmp"):
                            break
                        if kins.mnemonic in ("movq", "movl", "movw", "movb"):
                            parts = [p.strip() for p in kins.operands.split(",")]
                            if len(parts) == 2:
                                off_dst = parse_reg_offset(parts[1], saved_this)
                                if off_dst is not None:
                                    foff = off_dst
                                    break
                else:
                    if ins.va - last_loaded_va <= 0x40:
                        foff = last_loaded_offset
                fi = field_by_offset.get(foff) if foff is not None else None
                ops.append(
                    WireOp(
                        va=ins.va,
                        op=detected_op,
                        field_offset=foff,
                        field_name=fi.name if fi else None,
                        cs_type=fi.cs_type if fi else None,
                        narrowed_note=classify_narrowing(fi.cs_type if fi else None, detected_op),
                    )
                )
                if is_tail_dispatch:
                    break
                # Advance i past the inlined dispatch block (always strictly forward!)
                prev_i = i
                if merge_va > ins.va:
                    while i < n and insns[i].va < merge_va:
                        i += 1
                else:
                    i = max(prev_i + 1, j)
                if i <= prev_i:
                    i = prev_i + 1
                continue

        # Detect direct calls / tail jumps
        if ins.mnemonic in ("callq", "jmp"):
            tgt = extract_branch_target(ins)
            if tgt is not None:
                trva = tgt - IMAGE_BASE
                op_name: str | None = None
                hint: str | None = None

                # 1. DataStreamUtil call
                if trva in DATASTREAM_UTIL_RVAS:
                    op_name = DATASTREAM_UTIL_RVAS[trva]
                    if "<" in op_name and last_meta_method and (ins.va - last_meta_va) <= 0x35:
                        hint = last_meta_method
                        last_meta_method = None
                # 2. ByteArray / FileIO / Outlined IStream thunk
                else:
                    thunk_op = resolver.resolve_thunk(trva)
                    if thunk_op is not None:
                        op_name = thunk_op
                    # 3. Direct nested DTO Read/Write call
                    elif trva in resolver.method_by_rva:
                        mname = resolver.method_by_rva[trva]
                        if any(
                            mname.endswith(suf)
                            for suf in ("$$Read", "$$Write", "$$OnRead", "$$OnWrite")
                        ):
                            op_name = f"CALL {mname}"

                if op_name is not None:
                    foff = None
                    if is_read:
                        # Look ahead a few insns for store to saved_this
                        for k in range(i + 1, min(n, i + 10)):
                            kins = insns[k]
                            if kins.va >= cutoff_va:
                                break
                            if kins.mnemonic in ("callq", "jmp"):
                                ktgt = extract_branch_target(kins)
                                # Allow il2cpp_gc_wbarrier (0x4a5fa0)
                                if ktgt and (ktgt - IMAGE_BASE) == 0x4A5FA0:
                                    continue
                                break
                            if kins.mnemonic in ("movq", "movl", "movw", "movb"):
                                parts = [p.strip() for p in kins.operands.split(",")]
                                if len(parts) == 2:
                                    off_dst = parse_reg_offset(parts[1], saved_this)
                                    if off_dst is not None:
                                        foff = off_dst
                                        break
                        # If it's a struct-field in-place call (e.g. `leaq 0x18(%rbx), %rcx` -> `Read`)
                        if foff is None and (ins.va - last_loaded_va) <= 0x30:
                            foff = last_loaded_offset
                    else:
                        if (ins.va - last_loaded_va) <= 0x35:
                            foff = last_loaded_offset

                    fi = field_by_offset.get(foff) if foff is not None else None
                    # Clean hint display
                    clean_hint = None
                    if hint:
                        m_h = re.search(r"DataStreamUtil\.([^(]+)", hint)
                        clean_hint = m_h.group(1) if m_h else hint
                    effective_op = clean_hint or op_name
                    ops.append(
                        WireOp(
                            va=ins.va,
                            op=effective_op,
                            generic_hint=hint,
                            field_offset=foff,
                            field_name=fi.name if fi else None,
                            cs_type=fi.cs_type if fi else None,
                            narrowed_note=classify_narrowing(
                                fi.cs_type if fi else None, effective_op
                            ),
                        )
                    )
                    if ins.mnemonic == "jmp":
                        break
        i += 1
    return ops


def collect_target_types(all_types: dict[str, TypeDef]) -> tuple[list[TypeDef], list[TypeDef]]:
    """Collect all protocol messages (System + Common + AutoChessBattleProtocol) and all transitive DTOs."""
    msg_types: list[TypeDef] = []
    for name in (
        "SystemProtocol.HeartBeat",
        "SystemProtocol.HeartBeatRet",
        "CommonServerProtocol.CommonJoinUp",
        "CommonServerProtocol.CommonJoinDn",
    ):
        if name in all_types:
            msg_types.append(all_types[name])

    for name, td in all_types.items():
        if name.startswith("AutoChessBattleProtocol.") and td.msg_id is not None:
            msg_types.append(td)

    msg_types.sort(key=lambda t: t.msg_id or 0)

    # BFS over field types & DnProtocol<T> body types to find all transitively referenced DTOs
    visited: set[str] = set()
    queue: list[str] = []

    def enqueue_type_str(ts: str) -> None:
        # Extract candidate identifiers including nested class names like Foo.Bar
        for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_.]*", ts):
            if tok in ("List", "Dictionary", "ListDict", "string", "int", "uint", "long", "ulong", "short", "ushort", "byte", "sbyte", "bool", "float", "double"):
                continue
            if tok in all_types and tok not in visited:
                visited.add(tok)
                queue.append(tok)

    for mt in msg_types:
        if mt.dn_body_type:
            enqueue_type_str(mt.dn_body_type)
        for f in mt.fields:
            enqueue_type_str(f.cs_type)

    dto_types: list[TypeDef] = []
    while queue:
        cur = queue.pop(0)
        td = all_types[cur]
        if td.kind != "enum":
            dto_types.append(td)
            for f in td.fields:
                enqueue_type_str(f.cs_type)

    dto_types.sort(key=lambda t: t.name)
    return msg_types, dto_types


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify AutoChessBattleProtocol wire format from GameAssembly.dll")
    parser.add_argument("--dump-cs", type=Path, default=DEFAULT_DUMP_CS)
    parser.add_argument("--script-json", type=Path, default=DEFAULT_SCRIPT_JSON)
    parser.add_argument("--dll", type=Path, default=DEFAULT_GAME_DLL)
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to dump machine-readable JSON")
    args = parser.parse_args()

    all_types = parse_dump_cs(args.dump_cs)
    method_by_rva, meta_method_by_rva, meta_by_rva = load_script_symbols(args.script_json)
    resolver = DisasmResolver(args.dll, method_by_rva, meta_method_by_rva, meta_by_rva)

    msg_types, dto_types = collect_target_types(all_types)

    report: dict[str, Any] = {
        "messages": [],
        "dtos": [],
        "narrowed_traps": [],
    }

    print(f"=== AutoChessBattleProtocol Wire Verification ===")
    print(f"Messages: {len(msg_types)} (System/Common + AutoChessBattleProtocol)")
    print(f"Transitive DTOs: {len(dto_types)}\n")

    def process_type(td: TypeDef, is_msg: bool) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": td.name,
            "kind": td.kind,
            "msg_id": td.msg_id,
            "is_rrp": td.is_rrp,
            "dn_body_type": td.dn_body_type,
            "fields": [{"offset": f"0x{f.offset:x}", "type": f.cs_type, "name": f.name} for f in td.fields],
            "methods": {},
        }
        header = f"[MsgId {td.msg_id:3d}] " if is_msg else "[DTO] "
        rrp_tag = " [RRP: +int32 req_id]" if td.is_rrp else ""
        dn_tag = f" [DnProtocol<{td.dn_body_type}>]" if td.dn_body_type else ""
        print(f"{header}{td.name}{rrp_tag}{dn_tag}")

        if not td.methods:
            if td.dn_body_type:
                print(f"    (inherits DnProtocol.OnRead -> {td.dn_body_type}.Read)")
            else:
                print(f"    (empty payload)")
        for mname in ("OnRead", "OnWrite", "Read", "Write"):
            if mname not in td.methods:
                continue
            rva = td.methods[mname]
            ops = analyze_method(resolver, td, mname, rva)
            entry["methods"][mname] = {
                "rva": f"0x{rva:x}",
                "ops": [
                    {
                        "va": f"0x{o.va:x}",
                        "op": o.op,
                        "field_offset": f"0x{o.field_offset:x}" if o.field_offset is not None else None,
                        "field_name": o.field_name,
                        "cs_type": o.cs_type,
                        "note": o.narrowed_note,
                    }
                    for o in ops
                ],
            }
            print(f"    {mname} @ 0x{rva:x} ({len(ops)} ops):")
            for idx, o in enumerate(ops, 1):
                fname = o.field_name or (f"off_0x{o.field_offset:x}" if o.field_offset is not None else "?")
                ctype = o.cs_type or "?"
                note = f"  <-- {o.narrowed_note}" if o.narrowed_note else ""
                print(f"      {idx:2d}. {fname:26s} ({ctype:36s}) => {o.op}{note}")
                if o.narrowed_note and ("NARROWED" in o.narrowed_note or "Nullable" in o.narrowed_note or "String1" in o.narrowed_note):
                    report["narrowed_traps"].append(
                        f"{td.name}.{fname} ({ctype}) [{mname}]: {o.op} ({o.narrowed_note})"
                    )
        return entry

    print("--- PROTOCOL MESSAGES ---")
    for mt in msg_types:
        report["messages"].append(process_type(mt, is_msg=True))

    print("\n--- NESTED DTOs ---")
    for dt in dto_types:
        report["dtos"].append(process_type(dt, is_msg=False))

    print(f"\n=== SUMMARY: {len(report['narrowed_traps'])} Narrowed / Special Wire Traps Caught ===")
    for trap in report["narrowed_traps"]:
        print("  *", trap)

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nWrote JSON report to {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
