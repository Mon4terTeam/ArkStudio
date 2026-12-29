#!/usr/bin/env python3
"""Generate `ArkGlobalApi` methods & enums in `ark-engine.d.ts` from `ark_script_api.inl`.

Single Source of Truth: edit ONLY `ark_script_api.inl` when adding/changing `ark.*` APIs or enums.
Invoked automatically by both `build_linux.py` and `build.ps1`.
"""
from __future__ import annotations

from pathlib import Path
import re
import sys

NATIVE_DIR = Path(__file__).resolve().parent
INL_PATH = NATIVE_DIR / "ark_script_api.inl"
DTS_PATH = NATIVE_DIR / "ark-engine.d.ts"

BEGIN_MARK = "  // <BEGIN GENERATED FROM ark_script_api.inl>"
END_MARK = "  // <END GENERATED FROM ark_script_api.inl>"

_FN_RE = re.compile(
    r'^ARK_JS_FN\(\s*"([^"]+)"\s*,\s*[^,]+\s*,\s*\d+\s*,\s*"(.*)"\s*\)\s*$'
)
_MAGIC_RE = re.compile(
    r'^ARK_JS_MAGIC_FN\(\s*"([^"]+)"\s*,\s*[^,]+\s*,\s*\d+\s*,\s*-?\d+\s*,\s*"(.*)"\s*\)\s*$'
)
_ENUM_BEGIN_RE = re.compile(r'^ARK_JS_ENUM_BEGIN\(\s*"([^"]+)"\s*\)\s*$')
_ENUM_VAL_RE = re.compile(r'^ARK_JS_ENUM_VAL\(\s*"([^"]+)"\s*,\s*(-?\d+)\s*\)\s*$')
_ENUM_END_RE = re.compile(r'^ARK_JS_ENUM_END\(\s*\)\s*$')


def generate_api_block(inl_text: str) -> str:
    out: list[str] = []
    cur_enum: str | None = None
    cur_vals: list[tuple[str, str]] = []
    started = False

    for raw in inl_text.splitlines():
        line = raw.strip()
        if not line:
            if started and cur_enum is None and out and out[-1] != "":
                out.append("")
            continue
        if line.startswith("//"):
            if started and cur_enum is None:
                out.append(f"  {line}")
            continue

        m = _FN_RE.match(line) or _MAGIC_RE.match(line)
        if m:
            started = True
            name, sig = m.group(1), m.group(2)
            out.append(f"  {name}{sig};")
            continue

        m = _ENUM_BEGIN_RE.match(line)
        if m:
            started = True
            cur_enum = m.group(1)
            cur_vals = []
            continue

        m = _ENUM_VAL_RE.match(line)
        if m:
            if cur_enum is None:
                raise ValueError(f"ARK_JS_ENUM_VAL outside enum block: {line}")
            cur_vals.append((m.group(1), m.group(2)))
            continue

        if _ENUM_END_RE.match(line):
            if cur_enum is None:
                raise ValueError("ARK_JS_ENUM_END without ARK_JS_ENUM_BEGIN")
            entries = "; ".join(f"readonly {k}: {v}" for k, v in cur_vals)
            out.append(f"  readonly {cur_enum}: {{ {entries} }};")
            cur_enum = None
            cur_vals = []
            continue

        raise ValueError(f"Unrecognized line in {INL_PATH.name}: {line}")

    if cur_enum is not None:
        raise ValueError(f"Unclosed ARK_JS_ENUM_BEGIN('{cur_enum}')")

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def sync_dts() -> bool:
    inl_text = INL_PATH.read_text(encoding="utf-8")
    dts_text = DTS_PATH.read_text(encoding="utf-8")
    b_idx = dts_text.find(BEGIN_MARK)
    e_idx = dts_text.find(END_MARK)
    if b_idx < 0 or e_idx < 0 or e_idx <= b_idx:
        raise RuntimeError(f"Missing generated markers in {DTS_PATH}")

    generated = generate_api_block(inl_text)
    updated = (
        dts_text[: b_idx + len(BEGIN_MARK)]
        + "\n"
        + generated
        + "\n"
        + dts_text[e_idx:]
    )
    if updated != dts_text:
        DTS_PATH.write_text(updated, encoding="utf-8")
        return True
    return False


if __name__ == "__main__":
    changed = sync_dts()
    if "--verbose" in sys.argv:
        print(f"[gen_ark_dts] {'updated' if changed else 'up-to-date'}: {DTS_PATH}")
