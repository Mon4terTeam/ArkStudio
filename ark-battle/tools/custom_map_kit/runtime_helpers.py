"""Shared runtime helpers for rendering & smoke-testing custom maps in `BattleSession`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

_ARK_BATTLE_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _ARK_BATTLE_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from arkbattle.dev_channel import DevChannelError  # noqa: E402

if TYPE_CHECKING:
    from arkbattle import BattleSession

EMPTY_BATTLE_SCENE = "empty_scene"

DEFAULT_OPS: list[dict[str, Any]] = [
    {"id": "char_151_myrtle", "evolvePhase": 2, "level": 70, "skillIndex": 0},
    {"id": "char_180_amgoat", "evolvePhase": 2, "level": 90, "skillIndex": 2},
    {"id": "char_136_hsguma", "evolvePhase": 2, "level": 90, "skillIndex": 1},
]


def choose_smoke_deploy(
    sess: BattleSession,
    preferred_op: str | None = None,
    preferred_pos: tuple[int, int] | None = None,
) -> tuple[str, int, int]:
    """Select a legal ``(operator, row, col)`` for a 30Hz playable deploy smoke test."""
    map_info = sess.map(with_ascii=False)
    w = int(map_info.get("width") or 11)
    h = int(map_info.get("height") or 7)
    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5

    candidates = [preferred_op] if preferred_op else [
        "char_180_amgoat",
        "char_136_hsguma",
        "char_151_myrtle",
    ]

    for op_id in candidates:
        if not op_id:
            continue
        if preferred_pos is not None:
            return op_id, int(preferred_pos[0]), int(preferred_pos[1])
        try:
            bt = sess.buildable_tiles(op_id)
            tiles = bt.get("tiles") or []
            if tiles:
                best = min(
                    tiles,
                    key=lambda t: (float(t["col"]) - cx) ** 2 + (float(t["row"]) - cy) ** 2,
                )
                return op_id, int(best["row"]), int(best["col"])
        except (DevChannelError, KeyError, ValueError, RuntimeError):
            continue

    tiles_raw = map_info.get("tiles") or []
    for bt_name, op_id in (("RANGED", "char_180_amgoat"), ("MELEE", "char_136_hsguma"), ("ALL", "char_180_amgoat")):
        matching = [t for t in tiles_raw if t.get("buildable_type") == bt_name and t.get("occupied_uid") is None]
        if matching:
            best = min(
                matching,
                key=lambda t: (float(t["col"]) - cx) ** 2 + (float(t["row"]) - cy) ** 2,
            )
            return preferred_op or op_id, int(best["row"]), int(best["col"])

    raise RuntimeError("No legal buildable tile found on custom map for --deploy-test")


__all__ = [
    "DEFAULT_OPS",
    "EMPTY_BATTLE_SCENE",
    "choose_smoke_deploy",
]
