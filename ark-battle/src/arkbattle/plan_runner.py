"""Deterministic integer-frame-indexed battle plan executor."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from arkbattle.session import BattleSession

_PLAYER_QUEUE_OPS = frozenset(("deploy", "skill", "withdraw"))


def execute_battle_plan(
    session: BattleSession,
    ops_by_frame: dict[int, list[Any]],
    *,
    stop_frame: int,
    mode: str = "fast",
    trace_limit: int = 6000,
) -> dict[str, Any]:
    """Execute a deterministic integer-frame-indexed plan and return final state + trace + snapshots.

    Player queue ops ('deploy', 'skill', 'withdraw') scheduled at frame F are enqueued at F-1
    so BattleController.OnTick Stage 4 drains them on exact frame F.
    Direct lab/inspection ops ('cost', 'sp', 'hp', 'kill', 'god', 'buff_add', 'buff_rm',
    'spawn', 'lua', 'snapshot', 'inspect', 'attrs', or callable(session, frame)) execute while
    paused at exact frame F.
    """
    session.ensure_lab_runtime()
    t0 = time.monotonic()
    st = session.state()
    cur_frame = int(st.get("frame") or 0)
    start_frame = cur_frame
    before_seq = int(session.trace_read(after_seq=0, limit=0).get("latest_seq", 0))

    schedule: dict[int, dict[str, list[Any]]] = {}
    for raw_f, ops in ops_by_frame.items():
        f = int(raw_f)
        bucket = schedule.setdefault(f, {"player": [], "direct": []})
        for op in ops:
            if callable(op):
                bucket["direct"].append(op)
            elif isinstance(op, (tuple, list)) and len(op) > 0 and str(op[0]) in _PLAYER_QUEUE_OPS:
                bucket["player"].append(op)
            else:
                bucket["direct"].append(op)

    op_results: list[dict[str, Any]] = []
    snapshots: dict[str, Any] = {}

    def _exec_op(op: Any, frame: int) -> Any:
        if callable(op):
            return op(session, frame)
        kind = str(op[0])
        args = list(op[1:])
        if kind == "deploy":
            char, row, col = args[0], int(args[1]), int(args[2])
            direction = str(args[3]) if len(args) > 3 else "right"
            return session.deploy(char, row, col, direction, commit=False)
        if kind == "skill":
            unit = args[0]
            extra = str(args[1]) if len(args) > 1 else ""
            return session.skill(unit, extra=extra, commit=False)
        if kind == "withdraw":
            return session.withdraw(args[0], commit=False)
        if kind == "cost":
            return session.set_cost(int(args[0]))
        if kind == "sp":
            return session.set_sp(args[0], args[1] if len(args) > 1 else None)
        if kind == "hp":
            return session.set_hp(args[0], float(args[1]), side=args[2] if len(args) > 2 else None)
        if kind == "kill":
            return session.kill(
                args[0],
                skip_reborn=bool(args[1]) if len(args) > 1 else False,
                mode=str(args[2]) if len(args) > 2 else "hp_zero",
            )
        if kind == "god":
            return session.set_god_mode(args[0], enabled=bool(args[1]) if len(args) > 1 else True)
        if kind == "buff_add":
            return session.add_buff(
                args[0],
                str(args[1]),
                blackboard=args[2] if len(args) > 2 else None,
                side=args[3] if len(args) > 3 else None,
            )
        if kind == "buff_rm":
            return session.remove_buff(args[0], str(args[1]), side=args[2] if len(args) > 2 else None)
        if kind == "spawn":
            return session.spawn_enemy(
                str(args[0]),
                route_index=int(args[1]) if len(args) > 1 else 0,
                level=int(args[2]) if len(args) > 2 else 0,
            )
        if kind == "lua":
            return session.lua_eval(str(args[0]), raw_json=bool(args[1]) if len(args) > 1 else False)
        if kind == "snapshot":
            label = str(args[0])
            snap = session.state()
            snapshots[label] = snap
            return {"snapshot": label, "frame": snap.get("frame")}
        if kind == "inspect":
            label = str(args[0])
            detail = session.unit_detail(args[1], side=args[2] if len(args) > 2 else None)
            snapshots[label] = detail
            return {"inspect": label, "frame": detail.get("frame"), "uid": detail.get("uid")}
        if kind == "attrs":
            label = str(args[0])
            bd = session.attr_breakdown(
                args[1],
                attrs=args[2] if len(args) > 2 else None,
                side=args[3] if len(args) > 3 else None,
            )
            snapshots[label] = bd
            return {"attrs": label, "frame": bd.get("frame"), "uid": bd.get("uid")}
        raise ValueError(f"Unknown plan op: {op!r}")

    for f in sorted(schedule.keys()):
        if f > stop_frame:
            break
        entry = schedule[f]
        if entry["player"]:
            pre_f = max(cur_frame, f - 1)
            if pre_f > cur_frame:
                stepped = session.step(to_frame=pre_f, mode=mode, include_trace=False)
                cur_frame = int(stepped["end_frame"])
                if not stepped["state"].get("is_playing"):
                    break
            # DevChannel enforces at most 1 un-drained player op at a time;
            # enqueue and advance 1 logical frame per player op (1 op -> drains on exact frame f).
            for op in entry["player"]:
                res = _exec_op(op, cur_frame)
                next_f = cur_frame + 1
                stepped = session.step(to_frame=next_f, mode=mode, include_trace=False)
                cur_frame = int(stepped["end_frame"])
                op_results.append(
                    {
                        "scheduled_frame": f,
                        "drained_frame": cur_frame,
                        "op": str(op[0]),
                        "result": res,
                    }
                )
                if not stepped["state"].get("is_playing"):
                    break
        if f > cur_frame:
            stepped = session.step(to_frame=f, mode=mode, include_trace=False)
            cur_frame = int(stepped["end_frame"])
            if not stepped["state"].get("is_playing"):
                break
        for op in entry["direct"]:
            res = _exec_op(op, cur_frame)
            label = op.__name__ if callable(op) else str(op[0])
            op_results.append({"scheduled_frame": f, "executed_at": cur_frame, "op": label, "result": res})

    if stop_frame > cur_frame:
        st_now = session.state()
        if st_now.get("is_playing"):
            stepped = session.step(to_frame=stop_frame, mode=mode, include_trace=False)
            cur_frame = int(stepped["end_frame"])

    final_state = session.state()
    trace_res = session.trace_read(after_seq=before_seq, limit=trace_limit)
    wall = time.monotonic() - t0
    advanced = max(0, cur_frame - start_frame)
    return {
        "mode": mode,
        "start_frame": start_frame,
        "stop_frame": stop_frame,
        "end_frame": int(final_state.get("frame") or cur_frame),
        "advanced_frames": advanced,
        "wall_seconds": round(wall, 3),
        "effective_fps": round(advanced / wall, 1) if wall > 0.001 else None,
        "ops": op_results,
        "snapshots": snapshots,
        "state": final_state,
        "trace_events": trace_res.get("events", []),
        "trace_latest_seq": trace_res.get("latest_seq", before_seq),
    }


__all__ = ["execute_battle_plan"]
