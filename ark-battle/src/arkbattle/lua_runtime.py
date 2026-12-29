"""In-game XLua runtime library (__ark_lab) injected via BattleDevChannel lua_eval.

The Lua source lives in ``arkbattle/lua/ark_lab.lua`` and is loaded verbatim into
``LUA_RUNTIME_BOOTSTRAP``. Provides Lua literal formatting helpers alongside it.
"""

from __future__ import annotations

import json
from pathlib import Path

_ARK_LAB_LUA_PATH = Path(__file__).with_name("lua") / "ark_lab.lua"
LUA_RUNTIME_BOOTSTRAP: str = _ARK_LAB_LUA_PATH.read_text(encoding="utf-8")


def lua_str(s: str | None) -> str:
    if s is None:
        return "nil"
    return json.dumps(str(s), ensure_ascii=False)


def lua_num(v: int | float | None) -> str:
    if v is None:
        return "nil"
    return repr(v)


def lua_bool(v: bool) -> str:
    return "true" if v else "false"


def lua_list(items: list[str] | None) -> str:
    if not items:
        return "nil"
    return "{" + ", ".join(lua_str(str(x)) for x in items) + "}"


def lua_table(d: dict | None) -> str:
    if not d:
        return "nil"
    parts = []
    for k, v in d.items():
        if isinstance(v, bool):
            val = "true" if v else "false"
        elif isinstance(v, (int, float)):
            val = repr(v)
        else:
            val = lua_str(str(v))
        parts.append(f"[{lua_str(str(k))}] = {val}")
    return "{" + ", ".join(parts) + "}"


__all__ = [
    "LUA_RUNTIME_BOOTSTRAP",
    "lua_bool",
    "lua_list",
    "lua_num",
    "lua_str",
    "lua_table",
]
