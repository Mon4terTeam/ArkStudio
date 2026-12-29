"""Persistent interactive battle CLI (`ark-battle ctl`) + idle-safe session supervisor + shared CLI flag helpers."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any

from arkbattle._runtime_bridge import STATE
from arkbattle.session import BattleSession, DevChannelError, pick_free_port
from arkbattle.warm_pool import pid_alive


def add_sandbox_override_args(parser: argparse.ArgumentParser) -> None:
    """Register shared sandbox battle override CLI flags (reused by `sandbox-run` and `ctl start`)."""
    parser.add_argument("--stage", default="", help="stageId, code (e.g. 1-7, 7-18, BI-EX-8), Chinese name, or levelId")
    parser.add_argument("--custom-level", default="", help="Path to full custom LevelData JSON")
    parser.add_argument("--challenge", action="store_true", help="Run challenge mode (FOUR_STAR / 突袭)")
    parser.add_argument("--six-star", action="store_true", help="Run six-star / 磨难 mode (SIX_STAR)")
    parser.add_argument("--mode", default="DEFAULT", help="GameModeType (DEFAULT, ROGUELIKE, etc.)")
    parser.add_argument("--game-tag", default="")
    parser.add_argument("--stage-type", default="", help="Override StageType for custom levels")
    parser.add_argument("--scene-name", default="", help="Override Unity map scene name")
    parser.add_argument("--operators", default="维什戴尔,凛御银灰,假日威龙陈,凯尔希")
    parser.add_argument("--extra-enemies", default="", help="Extra enemy DB IDs to preload (comma-separated)")
    parser.add_argument("--initial-cost", type=int, default=None)
    parser.add_argument("--max-cost", type=int, default=None)
    parser.add_argument("--char-limit", type=int, default=None)
    parser.add_argument("--max-hp", type=int, default=None)
    parser.add_argument("--cost-rate", type=float, default=None)
    parser.add_argument("--tile", action="append", default=[], help="row,col,tileKey[,heightType[,buildableType]]")
    parser.add_argument("--pre-lua", default="", help="Inline Lua or path to Lua script executed before battle")
    parser.add_argument("--seed", type=int, default=123456)


def parse_sandbox_overrides(args: argparse.Namespace) -> dict[str, Any]:
    """Build ``level_overrides`` dict from shared sandbox CLI flags."""
    overrides: dict[str, Any] = {}
    opts: dict[str, Any] = {}
    if args.initial_cost is not None:
        opts["initial_cost"] = args.initial_cost
    if args.max_cost is not None:
        opts["max_cost"] = args.max_cost
    if args.char_limit is not None:
        opts["character_limit"] = args.char_limit
    if args.max_hp is not None:
        opts["max_life_point"] = args.max_hp
    if args.cost_rate is not None:
        opts["cost_increase_time"] = args.cost_rate
    if opts:
        overrides["options"] = opts

    tiles: list[dict[str, Any]] = []
    for raw_t in args.tile or []:
        parts = [p.strip() for p in raw_t.split(",")]
        entry: dict[str, Any] = {"row": int(parts[0]), "col": int(parts[1])}
        if len(parts) > 2 and parts[2]:
            entry["tile_key"] = parts[2]
        if len(parts) > 3 and parts[3]:
            entry["height_type"] = int(parts[3])
        if len(parts) > 4 and parts[4]:
            entry["buildable_type"] = int(parts[4])
        tiles.append(entry)
    if tiles:
        overrides["tiles"] = tiles
    return overrides


def read_pre_lua_arg(raw: str | None) -> str:
    """Resolve ``--pre-lua`` accepting either a file path or inline Lua code."""
    if not raw:
        return ""
    p = Path(raw)
    return p.read_text("utf-8") if p.is_file() else raw


def _session_file(state: Path) -> Path:
    return Path(state).resolve() / "ctl-session.json"


def _heartbeat_file(state: Path) -> Path:
    return Path(state).resolve() / "ctl-heartbeat"


def _touch_heartbeat(state: Path) -> None:
    try:
        hb = _heartbeat_file(state)
        hb.parent.mkdir(parents=True, exist_ok=True)
        hb.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def _stop_existing(state: Path, *, wait_sec: float = 10.0) -> bool:
    sf = _session_file(state)
    if not sf.is_file():
        return False
    try:
        info = json.loads(sf.read_text("utf-8"))
    except (OSError, ValueError):
        sf.unlink(missing_ok=True)
        return False

    port = int(info.get("port") or 0)
    sup_pid = int(info.get("supervisor_pid") or 0)
    if port:
        try:
            sess = BattleSession.connect(port, ensure_lab=False)
            sess.client.request({"cmd": "quit"}, timeout=3.0)
            sess.client.close()
        except (ConnectionError, OSError, TimeoutError, DevChannelError):
            pass
    if sup_pid and pid_alive(sup_pid):
        from arkbattle.wine_runner import kill_pid

        kill_pid(sup_pid, force=False)
        deadline = time.monotonic() + wait_sec
        while time.monotonic() < deadline and pid_alive(sup_pid):
            time.sleep(0.15)
        if pid_alive(sup_pid):
            kill_pid(sup_pid, force=True)
    sf.unlink(missing_ok=True)
    _heartbeat_file(state).unlink(missing_ok=True)
    return True


def _connect_active(state: Path, *, ensure_lab: bool = True) -> tuple[BattleSession, dict[str, Any]]:
    sf = _session_file(state)
    if not sf.is_file():
        raise RuntimeError("没有正在运行的战斗会话；请先执行 `ark-battle ctl start --stage <关卡>`")
    info = json.loads(sf.read_text("utf-8"))
    if info.get("status") != "ready":
        raise RuntimeError(f"战斗会话尚未就绪或已出错：{info}")
    sup_pid = int(info.get("supervisor_pid") or 0)
    if sup_pid and not pid_alive(sup_pid):
        sf.unlink(missing_ok=True)
        raise RuntimeError("战斗会话守护进程已退出，请重新 start")
    _touch_heartbeat(state)
    sess = BattleSession.connect(
        int(info["port"]),
        name_to_char_id=info.get("name_to_char_id") or {},
        display=info.get("display"),
        headless=bool(info.get("headless", True)),
        log_dir=Path(info["log_dir"]) if info.get("log_dir") else None,
        ensure_lab=ensure_lab,
        meta=info,
    )
    return sess, info


def _parse_target(raw: str) -> str | int:
    s = raw.strip()
    return int(s) if s.isdigit() else s


def _parse_bb(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    out: dict[str, Any] = {}
    for pair in raw.split(","):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k:
            continue
        try:
            out[k] = float(v) if "." in v else int(v)
        except ValueError:
            out[k] = v
    return out or None


def run_supervisor(params_path: Path) -> int:
    """Detached supervisor entry point holding a single live BattleSession with idle timeout."""
    params = json.loads(params_path.read_text("utf-8"))
    params_path.unlink(missing_ok=True)
    state = Path(params["state"]).resolve()
    sf = _session_file(state)
    hb = _heartbeat_file(state)
    idle_timeout = float(params.get("idle_timeout_sec", 900.0))

    stop_flag = False

    def _on_signal(_signum, _frame):
        nonlocal stop_flag
        stop_flag = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    sess: BattleSession | None = None
    try:
        sf.write_text(
            json.dumps(
                {"status": "starting", "supervisor_pid": os.getpid(), "started_at": time.time()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        sess = BattleSession.start(
            stage=params.get("stage") or "",
            custom_level=params.get("custom_level"),
            challenge=bool(params.get("challenge", False)),
            six_star=bool(params.get("six_star", False)),
            mode=params.get("mode") or "DEFAULT",
            game_tag=params.get("game_tag") or "",
            stage_type=params.get("stage_type"),
            scene_name=params.get("scene_name") or "",
            operators=params.get("operators"),
            extra_enemies=params.get("extra_enemies"),
            level_overrides=params.get("level_overrides"),
            pre_lua=params.get("pre_lua") or "",
            seed=int(params.get("seed", 123456)),
            headless=bool(params.get("headless", True)),
            pause_on_start=bool(params.get("pause_on_start", True)),
            skip_avg=bool(params.get("skip_avg", True)),
            trace=bool(params.get("trace", True)),
            port=int(params.get("port") or 0),
            display=params.get("display") or ":95",
            timeout=float(params.get("timeout", 120.0)),
            state=state,
        )
        sess.client.close()
        _touch_heartbeat(state)
        sf.write_text(
            json.dumps(
                {
                    "status": "ready",
                    "supervisor_pid": os.getpid(),
                    "started_at": time.time(),
                    "idle_timeout_sec": idle_timeout,
                    "port": sess.meta["port"],
                    "stage": sess.meta["stage"],
                    "headless": sess.headless,
                    "display": sess.display,
                    "log_dir": str(sess.log_dir) if sess.log_dir else None,
                    "unity_log": sess.meta.get("unity_log"),
                    "startup_log": sess.meta.get("startup_log"),
                    "name_to_char_id": sess.name_to_char_id,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        handle = sess.process_handle
        while not stop_flag:
            if handle is not None and handle.poll() is not None:
                break
            try:
                last_beat = float(hb.read_text("utf-8").strip()) if hb.is_file() else time.time()
            except (OSError, ValueError):
                last_beat = time.time()
            if time.time() - last_beat > idle_timeout:
                break
            time.sleep(0.5)
        return 0
    except Exception as exc:
        try:
            sf.write_text(
                json.dumps(
                    {"status": "error", "error": str(exc), "supervisor_pid": os.getpid()},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass
        return 1
    finally:
        if sess is not None:
            sess.close()
        if sf.is_file():
            try:
                cur = json.loads(sf.read_text("utf-8"))
                if cur.get("supervisor_pid") == os.getpid() and cur.get("status") != "error":
                    sf.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        hb.unlink(missing_ok=True)


def _dump_json(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_ctl(args: argparse.Namespace) -> int:
    state = Path(args.state).resolve()
    action = args.ctl_cmd

    if action == "stop":
        stopped = _stop_existing(state)
        _dump_json({"ok": True, "stopped": stopped})
        return 0

    if action == "start":
        _stop_existing(state)
        operators = [x.strip() for x in args.operators.split(",") if x.strip()]
        extra_enemies = [x.strip() for x in args.extra_enemies.split(",") if x.strip()] if args.extra_enemies else None
        overrides = parse_sandbox_overrides(args)
        pre_lua = read_pre_lua_arg(args.pre_lua)

        params = {
            "state": str(state),
            "stage": args.stage,
            "custom_level": str(Path(args.custom_level).resolve()) if args.custom_level else None,
            "challenge": bool(args.challenge),
            "six_star": bool(args.six_star),
            "mode": args.mode,
            "game_tag": args.game_tag,
            "stage_type": args.stage_type or None,
            "scene_name": args.scene_name,
            "operators": operators,
            "extra_enemies": extra_enemies,
            "level_overrides": overrides or None,
            "pre_lua": pre_lua,
            "seed": args.seed,
            "headless": not bool(args.gui),
            "pause_on_start": not bool(args.no_pause),
            "skip_avg": not bool(args.keep_avg),
            "trace": not bool(args.no_trace),
            "port": args.port or pick_free_port(),
            "display": args.display,
            "timeout": args.timeout,
            "idle_timeout_sec": args.idle_timeout,
        }
        tmp_params = state / f".ctl-launch-{os.getpid()}.json"
        tmp_params.parent.mkdir(parents=True, exist_ok=True)
        tmp_params.write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")

        sup_log = state / "logs/ctl-supervisor.log"
        sup_log.parent.mkdir(parents=True, exist_ok=True)
        with sup_log.open("wb") as fh:
            from arkbattle.wine_runner import detached_popen_kwargs

            env = dict(os.environ)
            src_root = str(Path(__file__).resolve().parent.parent)
            env["PYTHONPATH"] = src_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            sup = subprocess.Popen(
                [sys.executable, "-m", "arkbattle.ctl", "--_supervisor", str(tmp_params)],
                stdout=fh,
                stderr=fh,
                stdin=subprocess.DEVNULL,
                env=env,
                **detached_popen_kwargs(True),
            )

        sf = _session_file(state)
        deadline = time.monotonic() + float(args.timeout) + 30.0
        while time.monotonic() < deadline:
            if sf.is_file():
                try:
                    info = json.loads(sf.read_text("utf-8"))
                except (OSError, ValueError):
                    info = {}
                if info.get("status") == "ready" and info.get("supervisor_pid") == sup.pid:
                    sess, _ = _connect_active(state, ensure_lab=True)
                    try:
                        st = sess.state()
                        mp = sess.map(with_ascii=True)
                    finally:
                        sess.client.close()
                    _dump_json(
                        {
                            "ok": True,
                            "session": {
                                "port": info["port"],
                                "supervisor_pid": info["supervisor_pid"],
                                "stage": info["stage"],
                                "headless": info["headless"],
                                "unity_log": info.get("unity_log"),
                            },
                            "state": st,
                            "map_ascii": mp["ascii"],
                        }
                    )
                    return 0
                if info.get("status") == "error" and info.get("supervisor_pid") == sup.pid:
                    sf.unlink(missing_ok=True)
                    _dump_json({"ok": False, "error": info.get("error"), "supervisor_log": str(sup_log)})
                    return 1
            if sup.poll() is not None:
                _dump_json(
                    {
                        "ok": False,
                        "error": f"Supervisor exited early (rc={sup.returncode})",
                        "supervisor_log": str(sup_log),
                    }
                )
                return 1
            time.sleep(0.2)
        _dump_json({"ok": False, "error": "Timed out waiting for ctl session ready"})
        return 1

    try:
        sess, info = _connect_active(
            state,
            ensure_lab=(action not in ("state", "map", "pause", "resume", "speed", "time-scale", "diag")),
        )
    except Exception as exc:
        _dump_json({"ok": False, "error": str(exc)})
        return 1

    try:
        if action in ("state", "status"):
            res = sess.state()
            if action == "status":
                res = {"session": info, "state": res}
            _dump_json(res)
        elif action == "map":
            mp = sess.map(with_ascii=True)
            if args.ascii_only:
                print(mp["ascii"])
            else:
                _dump_json(mp)
        elif action == "pause":
            _dump_json(sess.pause())
        elif action == "resume":
            _dump_json(sess.resume())
        elif action == "speed":
            _dump_json(sess.speed(args.level))
        elif action == "time-scale":
            _dump_json(sess.time_scale(args.scale))
        elif action == "step":
            _dump_json(
                sess.step(
                    frames=args.frames,
                    to_frame=args.to_frame,
                    seconds=args.seconds,
                    mode=args.mode,
                    include_trace=not args.no_trace,
                    trace_limit=args.trace_limit,
                )
            )
        elif action == "deploy":
            _dump_json(
                sess.deploy(
                    _parse_target(args.char),
                    args.row,
                    args.col,
                    args.dir,
                    commit=not args.no_commit,
                )
            )
        elif action == "skill":
            _dump_json(sess.skill(_parse_target(args.unit), extra=args.extra, commit=not args.no_commit))
        elif action == "withdraw":
            _dump_json(sess.withdraw(_parse_target(args.unit), commit=not args.no_commit))
        elif action == "unit":
            _dump_json(
                sess.unit_detail(
                    _parse_target(args.target),
                    side=args.side or None,
                    include_finished_buffs=bool(args.include_finished_buffs),
                )
            )
        elif action == "attrs":
            attr_list = [a.strip() for a in args.attrs.split(",") if a.strip()] if args.attrs else None
            _dump_json(sess.attr_breakdown(_parse_target(args.target), attrs=attr_list, side=args.side or None))
        elif action == "global-buffs":
            _dump_json(sess.global_buffs())
        elif action == "tiles":
            _dump_json(
                sess.buildable_tiles(
                    _parse_target(args.card),
                    check_host=not args.no_check_host,
                    spawn_manually=not args.no_manual,
                    ignore_advanced=bool(args.ignore_advanced),
                )
            )
        elif action == "range":
            rg = sess.unit_range(_parse_target(args.target), side=args.side or None, with_ascii=True)
            if args.ascii_only:
                print(rg["ascii"])
            else:
                _dump_json(rg)
        elif action == "frame-rec":
            if args.on or args.off or args.clear:
                _dump_json(
                    sess.frame_recorder(
                        enabled=not args.off if (args.on or args.off) else False,
                        clear=bool(args.clear),
                    )
                )
            else:
                _dump_json(sess.read_frame_log(after_frame=args.after, limit=args.limit))
        elif action == "timeline":
            _dump_json({"enemies": sess.enemy_timeline(trace_limit=args.trace_limit)})
        elif action == "trace":
            if args.clear:
                _dump_json(sess.trace_clear())
            elif args.on or args.off:
                kinds = None
                if args.kinds:
                    kinds = {k.strip(): True for k in args.kinds.split(",") if k.strip()}
                    for all_k in (
                        "damage",
                        "heal",
                        "ep_damage",
                        "ep_heal",
                        "sp",
                        "cancelled",
                        "skipped",
                        "hp_recovery",
                        "ep_break",
                        "buff",
                        "skill",
                    ):
                        kinds.setdefault(all_k, False)
                _dump_json(sess.trace_config(enabled=bool(args.on), kinds=kinds))
            else:
                _dump_json(sess.trace_read(after_seq=args.after, kind=args.kind or None, limit=args.limit))
        elif action == "diag":
            _dump_json(sess.diagnostics(after=args.after))
        elif action == "eval":
            code = Path(args.code).read_text("utf-8") if Path(args.code).is_file() else args.code
            val = sess.lua_eval(code, raw_json=args.raw_json)
            _dump_json({"ok": True, "result": val})
        elif action == "screenshot":
            out = sess.screenshot(args.output)
            _dump_json({"ok": True, "screenshot": str(out)})
        elif action == "lab":
            sub = args.lab_cmd
            if sub == "cost":
                _dump_json(sess.set_cost(args.value))
            elif sub == "sp":
                _dump_json(sess.set_sp(_parse_target(args.target), args.value))
            elif sub == "hp":
                _dump_json(sess.set_hp(_parse_target(args.target), args.value, side=args.side or None))
            elif sub == "kill":
                _dump_json(
                    sess.kill(
                        _parse_target(args.target),
                        side=args.side or None,
                        skip_reborn=bool(args.skip_reborn),
                        mode=args.mode,
                    )
                )
            elif sub == "god":
                _dump_json(sess.set_god_mode(_parse_target(args.target), enabled=not args.off))
            elif sub == "buff-add":
                _dump_json(
                    sess.add_buff(
                        _parse_target(args.target),
                        args.buff_key,
                        blackboard=_parse_bb(args.bb),
                        side=args.side or None,
                    )
                )
            elif sub == "buff-rm":
                _dump_json(sess.remove_buff(_parse_target(args.target), args.buff_key, side=args.side or None))
            elif sub == "spawn":
                _dump_json(sess.spawn_enemy(args.enemy_id, route_index=args.route, level=args.level))
            elif sub == "skip-avg":
                _dump_json(sess.skip_avg(enabled=not args.off))
            else:
                raise ValueError(f"Unknown lab subcommand: {sub}")
        else:
            raise ValueError(f"Unknown ctl subcommand: {action}")
        return 0
    except DevChannelError as exc:
        _dump_json({"ok": False, "error": exc.code, "message": exc.raw_message})
        return 1
    except Exception as exc:
        _dump_json({"ok": False, "error": str(exc)})
        return 1
    finally:
        sess.client.close()


def register_ctl_subparser(subparsers: argparse._SubParsersAction) -> None:
    p_ctl = subparsers.add_parser("ctl", help="Interactive battle session control & mechanics verification CLI")
    ctl_sub = p_ctl.add_subparsers(dest="ctl_cmd", required=True)
    p_ctl.set_defaults(func=cmd_ctl)

    p_start = ctl_sub.add_parser("start", help="Launch a persistent battle session (default headless + paused on frame 0)")
    add_sandbox_override_args(p_start)
    p_start.add_argument("--gui", action="store_true", help="Launch rendered 1280x720 GUI instead of fast headless mode")
    p_start.add_argument("--no-pause", action="store_true", help="Do not auto-pause on battle start")
    p_start.add_argument("--keep-avg", action="store_true", help="Do not auto-skip AVG/tutorial dialogs")
    p_start.add_argument("--no-trace", action="store_true", help="Do not enable mechanics event tracer on start")
    p_start.add_argument("--port", type=int, default=0)
    p_start.add_argument("--display", default=":95")
    p_start.add_argument("--timeout", type=float, default=120.0)
    p_start.add_argument("--idle-timeout", type=float, default=900.0)

    ctl_sub.add_parser("stop", help="Stop active battle session and clean up Wine/Xvfb")
    ctl_sub.add_parser("status", help="Show active session metadata + live battle state")
    ctl_sub.add_parser("state", help="Read live battle state (frame, DP, HP, hand, characters, enemies)")

    p_map = ctl_sub.add_parser("map", help="Read full battlefield map + ASCII grid")
    p_map.add_argument("--ascii-only", action="store_true")

    ctl_sub.add_parser("pause")
    ctl_sub.add_parser("resume")

    p_spd = ctl_sub.add_parser("speed")
    p_spd.add_argument("level", choices=["standard", "fast"])

    p_ts = ctl_sub.add_parser("time-scale")
    p_ts.add_argument("scale", type=float)

    p_step = ctl_sub.add_parser("step", help="Advance deterministic battle strictly by integer logical frames (30Hz)")
    p_step.add_argument("--frames", type=int, default=None, help="Advance by N logical frames")
    p_step.add_argument("--to-frame", type=int, default=None, help="Advance to exact absolute logical frame F")
    p_step.add_argument("--seconds", type=float, default=None, help="Convenience alias converted to round(seconds * 30) frames")
    p_step.add_argument("--mode", default="fast", choices=["fast", "realtime"], help="fast = best-effort direct FixedUpdate pump (default); realtime = native Unity clock")
    p_step.add_argument("--no-trace", action="store_true")
    p_step.add_argument("--trace-limit", type=int, default=200)

    p_dep = ctl_sub.add_parser("deploy", help="Deploy operator/token by Chinese name, char_id, or card_uid")
    p_dep.add_argument("char")
    p_dep.add_argument("row", type=int)
    p_dep.add_argument("col", type=int)
    p_dep.add_argument("--dir", default="right", choices=["up", "right", "down", "left"])
    p_dep.add_argument("--no-commit", action="store_true")

    p_sk = ctl_sub.add_parser("skill", help="Trigger skill on deployed unit")
    p_sk.add_argument("unit")
    p_sk.add_argument("--extra", default="")
    p_sk.add_argument("--no-commit", action="store_true")

    p_wd = ctl_sub.add_parser("withdraw", help="Withdraw deployed unit")
    p_wd.add_argument("unit")
    p_wd.add_argument("--no-commit", action="store_true")

    p_unit = ctl_sub.add_parser("unit", help="Inspect full live Attributes, EP/ES/minusHp/Shield, Abnormal flags, Buffs, and Skill")
    p_unit.add_argument("target", help="Chinese operator name, char_id, enemy_id, or numeric instance_uid")
    p_unit.add_argument("--side", default="", choices=["", "character", "enemy"])
    p_unit.add_argument("--include-finished-buffs", action="store_true")

    p_attrs = ctl_sub.add_parser("attrs", help="Inspect 4-bucket Attributes.m_attributeModifiers breakdown (A/Dp/Dt/Fp/Ft/Clamp)")
    p_attrs.add_argument("target", help="Chinese operator name, char_id, enemy_id, or numeric instance_uid")
    p_attrs.add_argument("--attrs", default="", help="Comma-separated attribute keys (e.g. atk,def,move_speed); default all")
    p_attrs.add_argument("--side", default="", choices=["", "character", "enemy"])

    ctl_sub.add_parser("global-buffs", help="Inspect active BattleController.m_globalBuffs")

    p_tiles = ctl_sub.add_parser("tiles", help="Check legal buildable tiles for a hand card via Deck.Card.CheckBuildable")
    p_tiles.add_argument("card", help="Chinese operator name, char_id, or numeric card_uid")
    p_tiles.add_argument("--no-check-host", action="store_true")
    p_tiles.add_argument("--no-manual", action="store_true")
    p_tiles.add_argument("--ignore-advanced", action="store_true")

    p_rng = ctl_sub.add_parser("range", help="Inspect live unit attack/skill range tiles + ASCII map overlay")
    p_rng.add_argument("target", help="Chinese operator name, char_id, enemy_id, or numeric instance_uid")
    p_rng.add_argument("--side", default="", choices=["", "character", "enemy"])
    p_rng.add_argument("--ascii-only", action="store_true")

    p_frec = ctl_sub.add_parser("frame-rec", help="Control or read per-logical-frame full-state OnTick recorder")
    p_frec.add_argument("--on", action="store_true")
    p_frec.add_argument("--off", action="store_true")
    p_frec.add_argument("--clear", action="store_true")
    p_frec.add_argument("--after", type=int, default=-1)
    p_frec.add_argument("--limit", type=int, default=120)

    p_tl = ctl_sub.add_parser("timeline", help="Summarize every recorded enemy lifecycle (spawn/states/death/damage sources)")
    p_tl.add_argument("--trace-limit", type=int, default=6000)

    p_tr = ctl_sub.add_parser("trace", help="Configure or read structured Mechanics Tracer")
    p_tr.add_argument("--on", action="store_true")
    p_tr.add_argument("--off", action="store_true")
    p_tr.add_argument("--clear", action="store_true")
    p_tr.add_argument(
        "--kinds",
        default="",
        help="Comma-separated: damage,heal,ep_damage,ep_heal,sp,cancelled,skipped,hp_recovery,ep_break,buff,skill",
    )
    p_tr.add_argument("--after", type=int, default=0)
    p_tr.add_argument("--kind", default="", help="Filter read by event kind")
    p_tr.add_argument("--limit", type=int, default=200)

    p_diag = ctl_sub.add_parser("diag", help="Read Unity diagnostics/errors/resource failures")
    p_diag.add_argument("--after", type=int, default=0)

    p_eval = ctl_sub.add_parser("eval", help="Execute live XLua expression or .lua file on Unity main thread")
    p_eval.add_argument("code")
    p_eval.add_argument("--raw-json", action="store_true")

    p_ss = ctl_sub.add_parser("screenshot", help="Capture live 1280x720 screenshot (requires --gui)")
    p_ss.add_argument("output")

    p_lab = ctl_sub.add_parser("lab", help="Sandbox Lab shortcuts (cost/sp/hp/god/buff/spawn/skip-avg)")
    lab_sub = p_lab.add_subparsers(dest="lab_cmd", required=True)

    p_lcost = lab_sub.add_parser("cost", help="Set current DP directly")
    p_lcost.add_argument("value", type=int)

    p_lsp = lab_sub.add_parser("sp", help="Set unit SP (omit value to fill max SP)")
    p_lsp.add_argument("target")
    p_lsp.add_argument("value", type=float, nargs="?", default=None)

    p_lhp = lab_sub.add_parser("hp", help="Set unit HP via Entity.SetHpDirectly (does NOT trigger OnHpZero on 0)")
    p_lhp.add_argument("target")
    p_lhp.add_argument("value", type=float)
    p_lhp.add_argument("--side", default="", choices=["", "character", "enemy"])

    p_lkill = lab_sub.add_parser("kill", help="Trigger real unit death/reborn via SetHpInternal or FinishMe")
    p_lkill.add_argument("target")
    p_lkill.add_argument("--side", default="", choices=["", "character", "enemy"])
    p_lkill.add_argument("--skip-reborn", action="store_true")
    p_lkill.add_argument("--mode", default="hp_zero", choices=["hp_zero", "finish"])

    p_lgod = lab_sub.add_parser("god", help="Toggle god mode (auto-refill HP on damage)")
    p_lgod.add_argument("target")
    p_lgod.add_argument("--off", action="store_true")

    p_lba = lab_sub.add_parser("buff-add", help="Add any BuffDB buff by key to a unit")
    p_lba.add_argument("target")
    p_lba.add_argument("buff_key")
    p_lba.add_argument("--bb", default="", help="Optional blackboard k=v,k2=v2")
    p_lba.add_argument("--side", default="", choices=["", "character", "enemy"])

    p_lbr = lab_sub.add_parser("buff-rm", help="Remove buff by key from a unit")
    p_lbr.add_argument("target")
    p_lbr.add_argument("buff_key")
    p_lbr.add_argument("--side", default="", choices=["", "character", "enemy"])

    p_lspw = lab_sub.add_parser("spawn", help="Spawn a preloaded enemy live on route")
    p_lspw.add_argument("enemy_id")
    p_lspw.add_argument("--route", type=int, default=0)
    p_lspw.add_argument("--level", type=int, default=0)

    p_lavg = lab_sub.add_parser("skip-avg", help="Toggle auto-skip of AVG/tutorial popups")
    p_lavg.add_argument("--off", action="store_true")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--_supervisor", required=True)
    ns = p.parse_args()
    raise SystemExit(run_supervisor(Path(ns._supervisor)))
