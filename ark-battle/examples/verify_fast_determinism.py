"""Bit-for-bit determinism A/B test: mode='realtime' (native 1x Unity clock) vs mode='fast' (best-effort FixedUpdate pump)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

ARK_BATTLE_ROOT = Path(__file__).resolve().parents[1]
if str(ARK_BATTLE_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ARK_BATTLE_ROOT / "src"))

from arkbattle import BattleSession

CUSTOM_LEVEL = Path(__file__).resolve().parent / "custom_patriot_sandbox.json"


def run_scenario(mode: str, *, also_benchmark_1800: bool = False) -> dict:
    print(f"\n================ RUN mode={mode} ================", flush=True)
    with BattleSession.start(
        stage=f"det_{mode}",
        custom_level=CUSTOM_LEVEL,
        operators=["维什戴尔", "凛御银灰", "假日威龙陈", "凯尔希"],
        seed=123456,
        headless=True,
        pause_on_start=True,
        skip_avg=True,
        trace=True,
        timeout=90.0,
    ) as s:
        st0 = s.state()
        print(f"[{mode}] started at frame={st0['frame']} paused={st0['paused']}", flush=True)

        # Align both runs to exact frame 10 before deploying
        s.step_to(10, mode=mode, include_trace=False)
        assert s.state()["frame"] == 10, f"Expected frame 10, got {s.state()['frame']}"

        # Exact frame-aligned ops: frames 11, 12, 13, 14
        d1 = s.deploy("维什戴尔", 4, 6, "right", commit=True)
        d2 = s.deploy("凯尔希", 2, 6, "up", commit=True)
        d3 = s.deploy("凛御银灰", 3, 5, "right", commit=True)
        s.set_sp("维什戴尔")
        sk = s.skill("维什戴尔", commit=True)
        st_after_ops = s.state()
        print(
            f"[{mode}] ops committed at frames: {d1.get('committed_frame')}, "
            f"{d2.get('committed_frame')}, {d3.get('committed_frame')}, {sk.get('committed_frame')} "
            f"(now frame={st_after_ops['frame']})",
            flush=True,
        )
        assert st_after_ops["frame"] == 14, f"Expected frame 14, got {st_after_ops['frame']}"

        # Clear trace before the 300-frame combat window so trace comparison starts cleanly at frame 14
        s.trace_clear()

        # Advance 300 logical frames (10.0s) to exact frame 314
        step_res = s.step_to(314, mode=mode, include_trace=True, trace_limit=2000)
        st_end = step_res["state"]
        print(
            f"[{mode}] step 14->314: end_frame={step_res['end_frame']} "
            f"wall={step_res['wall_seconds']}s "
            f"fps={step_res['effective_fps']} ({step_res['effective_speed_x']}x) "
            f"trace_events={len(step_res['trace_delta'])}",
            flush=True,
        )
        assert step_res["end_frame"] == 314, f"OVERSHOOT! target=314 end={step_res['end_frame']}"

        patriot_detail = s.unit_detail("enemy_1506_patrt", side="enemy")
        wisdel_detail = s.unit_detail("维什戴尔", side="character")

        snapshot = {
            "mode": mode,
            "wall_seconds": step_res["wall_seconds"],
            "effective_fps": step_res["effective_fps"],
            "effective_speed_x": step_res["effective_speed_x"],
            "frame": st_end["frame"],
            "elapsed_seconds": st_end["elapsed_seconds"],
            "cost": st_end["cost"],
            "cost_timer_progress": st_end["cost_timer_progress"],
            "life_point": st_end["life_point"],
            "remaining_enemies": st_end["remaining_enemies"],
            "characters": [
                {
                    "id": c["id"],
                    "hp": c["hp"],
                    "sp": c["sp"],
                    "in_skill": c["in_skill"],
                    "pos": c["grid_pos"],
                }
                for c in st_end["characters"]
            ],
            "enemies": [
                {
                    "id": e["id"],
                    "hp": e["hp"],
                    "pos": e["map_pos"],
                    "mode": e["mode_index"],
                }
                for e in st_end["enemies"]
            ],
            "patriot_hp": patriot_detail["hp"],
            "patriot_buff_keys": [b["key"] for b in patriot_detail["buffs"]],
            "wisdel_buff_keys": [b["key"] for b in wisdel_detail["buffs"]],
            "damage_events": [
                {
                    "frame": ev["frame"],
                    "src": (ev.get("source") or {}).get("id"),
                    "tgt": (ev.get("target") or {}).get("id"),
                    "type": ev.get("damage_type"),
                    "atk": ev.get("origin_atk"),
                    "val": ev.get("value"),
                    "delta": ev.get("real_delta"),
                    "hp_after": ev.get("target_hp_after"),
                    "crit": ev.get("is_critical"),
                }
                for ev in step_res["trace_delta"]
                if ev.get("kind") == "damage"
            ],
            "skill_events": [
                {
                    "frame": ev["frame"],
                    "kind": ev["kind"],
                    "owner": (ev.get("owner") or {}).get("id"),
                    "skill": ev.get("skill_id"),
                }
                for ev in step_res["trace_delta"]
                if ev.get("kind") in ("skill_start", "skill_end")
            ],
            "buff_event_count": sum(
                1 for ev in step_res["trace_delta"] if ev.get("kind") in ("buff_start", "buff_end")
            ),
        }

        if also_benchmark_1800:
            # 1800-frame (60s) best-effort fast-forward benchmark!
            s.set_god_mode("凛御银灰", True)
            b60 = s.step(frames=1800, mode="fast", include_trace=False)
            print(
                f"[benchmark 1800 frames = 60.0s] start={b60['start_frame']} "
                f"target={b60['target_frame']} end={b60['end_frame']} "
                f"wall={b60['wall_seconds']}s fps={b60['effective_fps']} "
                f"speed={b60['effective_speed_x']}x is_playing={b60['state']['is_playing']}",
                flush=True,
            )
            snapshot["benchmark_1800"] = {
                "start_frame": b60["start_frame"],
                "target_frame": b60["target_frame"],
                "end_frame": b60["end_frame"],
                "advanced_frames": b60["advanced_frames"],
                "wall_seconds": b60["wall_seconds"],
                "effective_fps": b60["effective_fps"],
                "effective_speed_x": b60["effective_speed_x"],
                "is_playing": b60["state"]["is_playing"],
            }

        return snapshot


def main() -> int:
    rt = run_scenario("realtime")
    fast = run_scenario("fast", also_benchmark_1800=True)

    compare_keys = [
        "frame",
        "elapsed_seconds",
        "cost",
        "cost_timer_progress",
        "life_point",
        "remaining_enemies",
        "characters",
        "enemies",
        "patriot_hp",
        "patriot_buff_keys",
        "wisdel_buff_keys",
        "damage_events",
        "skill_events",
        "buff_event_count",
    ]
    diffs = {}
    for k in compare_keys:
        if rt[k] != fast[k]:
            diffs[k] = {"realtime": rt[k], "fast": fast[k]}

    print("\n================ A/B DETERMINISM VERDICT ================", flush=True)
    print(f"realtime 300 frames: {rt['wall_seconds']}s ({rt['effective_speed_x']}x)")
    print(f"fast     300 frames: {fast['wall_seconds']}s ({fast['effective_speed_x']}x)")
    print(f"damage_events count: realtime={len(rt['damage_events'])}, fast={len(fast['damage_events'])}")
    print(f"buff_events   count: realtime={rt['buff_event_count']}, fast={fast['buff_event_count']}")
    if not diffs:
        print("RESULT: 100% BIT-FOR-BIT IDENTICAL (0 diffs across state, positions, HP, SP, buffs, skills, and every damage tick!)", flush=True)
        return 0
    else:
        print(f"RESULT: FOUND {len(diffs)} DIFF(S)!!", flush=True)
        print(json.dumps(diffs, ensure_ascii=False, indent=2)[:4000], flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
