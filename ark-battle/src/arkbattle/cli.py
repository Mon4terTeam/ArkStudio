"""Linux-native CLI for ark-battle: setup, prepare, and launch Arknights battles under Wine."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from arkbattle._runtime_bridge import (
    DEPENDENCIES,
    PROGRAM,
    STATE,
    AssetManager,
    Catalog,
    GameVersions,
    MaterialInstallation,
    ResourceLayout,
    resolve_client_dir,
    resolve_runtime_paths,
    resolve_unity_runtime,
)
from arkbattle.catalog import build_catalogs, format_lookup_entry, lookup_entries
from arkbattle.ctl import (
    add_sandbox_override_args,
    parse_sandbox_overrides,
    read_pre_lua_arg,
    register_ctl_subparser,
)
from arkbattle.custom_ops.cli_sub import register_custom_ops_subparsers
from arkbattle.sandbox import (
    load_stage_index,
    prepare_sandbox_battle,
    resolve_stage_spec,
)
from arkbattle.warm_pool import list_warm_players, stop_warm_players
from arkbattle.wine_runner import WinePlayerRunner, to_wine_path

DEFAULT_CLIENT = resolve_client_dir() or (PROGRAM.parent / "game" / "Arknights")
WINEPREFIX = PROGRAM / "wineprefix"
DEFAULT_SETUP_TOPICS: tuple[str, ...] = ("rogue_6",)


def _progress(msg: str, **kwargs) -> None:
    if kwargs.get("total"):
        c, t = kwargs.get("completed", 0), kwargs["total"]
        if c == t or c % 25 == 0:
            print(f"[ark-battle] {msg} ({c}/{t})", flush=True)
        return
    print(f"[ark-battle] {msg}", flush=True)


def _unity_source(*, auto_fetch: bool = True) -> Path:
    dst = DEPENDENCIES / "unity-runtime"
    if (dst / "UnityPlayer.dll").is_file() and (dst / "baselib.dll").is_file():
        return dst
    tools_dir = PROGRAM / "tools"
    if tools_dir.is_dir() and str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
    try:
        from fetch_unity_runtime import ensure_unity_runtime

        return ensure_unity_runtime(target_dir=dst, allow_download=auto_fetch, progress=_progress)
    except Exception:
        return dst


def cmd_setup(args: argparse.Namespace) -> int:
    state = Path(args.state).resolve()
    raw_client = getattr(args, "client", "") or ""
    client = Path(raw_client).expanduser().resolve() if raw_client else resolve_client_dir(state=state)
    if client is None or not client.is_dir():
        raise FileNotFoundError(
            "Official Arknights PC client directory not found. "
            "Pass `--client <path-to-Arknights>` or set `ARKSTUDIO_CLIENT_DIR`."
        )
    unity = resolve_unity_runtime(
        state,
        explicit_source=_unity_source(auto_fetch=not bool(getattr(args, "no_fetch_unity", False))),
        allow_download=False,
        progress=_progress,
    )
    paths = resolve_runtime_paths(state=state, dependencies=DEPENDENCIES, unity_runtime=unity)
    resources = AssetManager(state=state, runtime_paths=paths)
    try:
        versions = GameVersions(
            _progress,
            state=state,
            topic_ids=DEFAULT_SETUP_TOPICS,
            installation=MaterialInstallation(
                state,
                reclaim=resources.reclaim_for_space,
                dependencies=paths.dependencies,
            ),
        )
        old_directory = versions.active_directory()
        _progress(f"Inspecting official client: {client}")
        assessment = versions.inspect(client)
        if not assessment["compatible"]:
            raise RuntimeError("客户端版本不兼容：" + "；".join(assessment["issues"]))
        _progress(f"Client verified compatible: {assessment['id']}")
        version = versions.prepare(assessment["id"])
        topics = Catalog.available_topics(state=state, version=version) or list(DEFAULT_SETUP_TOPICS)
        _progress(f"Available roguelike topics: {topics}")
        topic_id = topics[0]
        _progress(f"Warming catalog index for {topic_id}...")
        resources.warm_catalog_index(version, topic_id, _progress)

        _progress(f"Preparing public services for {topic_id}...")
        target = resources.scope_request(version, "public", topic_id=topic_id)
        public_record = resources.prepare(version, target, progress=_progress, topic_id=topic_id)

        layout = ResourceLayout(state)
        exported_pairs = layout.runtime / "exported-scene-pairs.json"
        if exported_pairs.exists():
            exported_pairs.unlink()
        resources.deploy(
            version,
            public_record,
            deployed_files={},
            incremental=False,
            scene_pairs_output=exported_pairs,
        )

        runner = WinePlayerRunner(WINEPREFIX, layout.runtime)
        unity_extra = (
            ["-batchmode", "-nographics"]
            if args.nographics
            else (args.unity_args.split() if args.unity_args else [])
        )
        result = runner.run(
            ["--environment-only"],
            log_dir=state / "logs/setup",
            stop_on_substrings=("public_environment_ready", "battle_error=", "startup_error=", "host_error="),
            stop_on_file=exported_pairs,
            timeout_sec=args.timeout,
            use_xvfb=(sys.platform not in ("win32", "darwin")),
            unity_extra_args=unity_extra,
        )
        print(
            f"[setup] Player run finished in {result.elapsed_seconds:.1f}s "
            f"(matched={result.matched_milestone}, exit={result.exit_code}, "
            f"scene_pairs_exists={exported_pairs.is_file()})",
            flush=True,
        )
        if not exported_pairs.is_file():
            print(
                "[setup] scene_pairs was NOT exported; inspect logs:",
                result.startup_log,
                result.unity_log,
                result.wine_log,
            )
            return 1

        published = resources.publish_scene_pairs(version, exported_pairs)
        _progress(f"Published scene_pairs: {published}")
        versions.commit_activation(version.directory, old_directory)
        _progress(f"Setup COMPLETE! Active version: {version.directory}")
        return 0
    finally:
        resources.close()


def cmd_sandbox_stages(args: argparse.Namespace) -> int:
    state = Path(args.state).resolve()
    stages = load_stage_index(state, progress=_progress)
    rows = list(stages.values())
    if args.type:
        want = args.type.upper()
        rows = [r for r in rows if r["stageTypeName"] == want]
    if args.query:
        q = args.query.lower()
        rows = [
            r
            for r in rows
            if q in r["stageId"].lower()
            or q in r["code"].lower()
            or q in r["name"].lower()
            or q in r["levelId"].lower()
        ]
    rows.sort(key=lambda r: (r["stageType"], r["stageId"]))
    print(f"Matched {len(rows)} / {len(stages)} stages (showing first {min(len(rows), args.limit)}):")
    for r in rows[: args.limit]:
        hard = " [+突袭]" if r.get("hardStagedId") else ""
        print(
            f"  [{r['stageTypeName']:10s}] {r['stageId']:26s} {r['code']:10s} "
            f"{r['name']:18s} diff={r['difficultyName']:9s} level={r['levelId']}{hard}"
        )
    return 0


def cmd_sandbox_run(args: argparse.Namespace) -> int:
    state = Path(args.state).resolve()
    if args.spec_json:
        sandbox_cfg = json.loads(Path(args.spec_json).read_bytes())
    else:
        if args.custom_level:
            custom_path = Path(args.custom_level).resolve()
            stage_obj = {
                "id": args.stage or custom_path.stem,
                "name": args.stage or custom_path.stem,
                "code": "SANDBOX",
                "level_id": "",
                "difficulty": "FOUR_STAR" if args.challenge else ("SIX_STAR" if args.six_star else "NORMAL"),
                "stage_type": args.stage_type or "MAIN",
            }
            if args.scene_name:
                stage_obj["scene_name"] = args.scene_name
        else:
            if not args.stage:
                raise ValueError("必须指定 --stage <关卡>、--custom-level <json> 或 --spec-json <json>")
            stages = load_stage_index(state, progress=_progress)
            st = resolve_stage_spec(stages, args.stage, challenge=args.challenge, six_star=args.six_star)
            stage_obj = {
                "id": st["stageId"],
                "name": st["name"],
                "code": st["code"],
                "level_id": st["levelId"],
                "difficulty": st["difficulty"],
                "stage_type": st["stageType"],
            }
            if args.scene_name:
                stage_obj["scene_name"] = args.scene_name

        operators = [x.strip() for x in args.operators.split(",") if x.strip()]
        overrides = parse_sandbox_overrides(args)
        pre_lua = read_pre_lua_arg(args.pre_lua)

        sandbox_cfg = {
            "mode": args.mode,
            "game_tag": args.game_tag,
            "seed": args.seed,
            "stage": stage_obj,
            "operators": operators,
        }
        if args.custom_level:
            sandbox_cfg["custom_level_json_path"] = str(Path(args.custom_level).resolve())
        if overrides:
            sandbox_cfg["level_overrides"] = overrides
        if pre_lua:
            sandbox_cfg["pre_battle_lua"] = pre_lua

    extra_enemies = [x.strip() for x in args.extra_enemies.split(",") if x.strip()] if args.extra_enemies else None
    config_path, _meta = prepare_sandbox_battle(
        sandbox_cfg,
        state=state,
        extra_enemies=extra_enemies,
        progress=_progress,
    )

    layout = ResourceLayout(state)
    runner = WinePlayerRunner(WINEPREFIX, layout.runtime)
    records_dir = state / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    stage_label = (sandbox_cfg["stage"].get("code") or sandbox_cfg["stage"].get("id") or "sandbox").replace("/", "_").replace("#", "_")
    tag = f"sandbox-{stage_label}-{'nogfx' if args.nographics else 'gui'}"
    screenshot = None if args.nographics else (state / "screenshots" / f"{tag}.png")
    unity_extra = (
        ["-batchmode", "-nographics"]
        if args.nographics
        else (args.unity_args.split() if args.unity_args else [])
    )
    result = runner.run(
        [
            "--battle-config",
            to_wine_path(config_path),
            "--records",
            to_wine_path(records_dir),
        ],
        log_dir=state / "logs" / tag,
        stop_on_substrings=("original_battle_playing", "battle_error=", "startup_error=", "host_error="),
        screenshot_path=screenshot,
        screenshot_delay_sec=args.hold,
        timeout_sec=args.timeout,
        use_xvfb=True,
        unity_extra_args=unity_extra,
    )
    print(
        f"[sandbox] Finished in {result.elapsed_seconds:.1f}s: "
        f"matched={result.matched_milestone}, exit={result.exit_code}, screenshot={result.screenshot}",
        flush=True,
    )
    has_err = any(
        tok in line
        for line in result.startup_lines
        for tok in ("battle_error=", "startup_error=", "host_error=")
    )
    return 0 if result.matched_milestone and not has_err else 1


def cmd_lookup(args: argparse.Namespace) -> int:
    if args.rebuild:
        info = build_catalogs()
        print(json.dumps(info, ensure_ascii=False, indent=2))
        if not args.query:
            return 0
    hits = lookup_entries(args.query, kind=args.kind, limit=args.limit)
    if args.json:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print(f"未找到匹配项: {args.query}")
        return 1
    for i, rec in enumerate(hits):
        if i > 0:
            print()
        print(format_lookup_entry(rec))
    return 0


def cmd_record_video(args: argparse.Namespace) -> int:
    from arkbattle.custom_ops.compiler import validate_and_compile_unit
    from arkbattle.custom_ops.enemy_compiler import validate_and_compile_enemy
    from arkbattle.custom_ops.enemy_store import load_enemy_spec
    from arkbattle.custom_ops.store import load_unit_spec
    from arkbattle.custom_ops.trial import TEST_ARENA_LEVEL
    from arkbattle.video import record_battle_video

    w_str, h_str = args.size.lower().split("x", 1)
    window_size = (int(w_str), int(h_str))
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_mp4 = out_dir / args.mp4_name

    operators = [x.strip() for x in args.operators.split(",") if x.strip()] if args.operators else []
    custom_ops = []
    for cid in args.custom_operator or []:
        res = validate_and_compile_unit(load_unit_spec(cid))
        if not res.get("ok"):
            raise RuntimeError(f"Custom operator {cid} compile failed: {res.get('errors')}")
        custom_ops.append(res["runtime_bundle"])

    custom_enemies = []
    for eid in args.custom_enemy or []:
        res = validate_and_compile_enemy(load_enemy_spec(eid))
        if not (res.get("ok") or res.get("valid")):
            raise RuntimeError(f"Custom enemy {eid} compile failed: {res.get('errors')}")
        custom_enemies.append(res["runtime_bundle"])

    session_kwargs: dict = {
        "operators": operators,
        "custom_operators": custom_ops or None,
        "custom_enemies": custom_enemies or None,
        "seed": args.seed,
        "state": Path(args.state).resolve(),
        "progress": _progress,
    }
    if args.custom_level:
        session_kwargs["custom_level"] = Path(args.custom_level).resolve()
    elif args.stage:
        session_kwargs["stage"] = args.stage
        session_kwargs["challenge"] = bool(args.challenge)
        session_kwargs["six_star"] = bool(args.six_star)
    else:
        session_kwargs["custom_level"] = TEST_ARENA_LEVEL

    setup_actions = None
    record_actions = None
    if args.actions_json:
        raw_act = json.loads(Path(args.actions_json).read_text(encoding="utf-8"))
        if isinstance(raw_act, list):
            setup_actions = raw_act
        elif isinstance(raw_act, dict):
            setup_actions = raw_act.get("setup") or None
            record_actions = raw_act.get("record") or None

    keyframes = [int(x.strip()) for x in args.keyframes.split(",") if x.strip()] if args.keyframes else None
    report = record_battle_video(
        out_mp4,
        session_kwargs=session_kwargs,
        duration_sec=args.duration,
        fps=args.fps,
        window_size=window_size,
        renderer=args.renderer,
        lp_threads=args.lp_threads,
        warm=bool(args.warm),
        warm_key=args.warm_key or None,
        warmup_frames=args.warmup_frames,
        setup_actions=setup_actions,
        record_actions=record_actions,
        keyframes=keyframes,
        title=args.title,
        subtitle=args.subtitle,
        write_html=not args.no_html,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0


def cmd_warm(args: argparse.Namespace) -> int:
    state = Path(args.state).resolve()
    if args.warm_cmd == "status":
        rows = list_warm_players(state)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if args.warm_cmd == "stop":
        stopped = stop_warm_players(state, key=None if args.all else (args.key or None))
        print(json.dumps({"stopped": stopped}, ensure_ascii=False))
        return 0
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ark-battle")
    parser.add_argument("--state", default=str(STATE))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_setup = sub.add_parser("setup")
    p_setup.add_argument(
        "--client",
        default="",
        help="Path to official Arknights PC client directory (defaults to ARKSTUDIO_CLIENT_DIR or registered client)",
    )
    p_setup.add_argument("--no-fetch-unity", action="store_true", help="Do not auto-download Unity runtime if missing")
    p_setup.add_argument("--nographics", action="store_true")
    p_setup.add_argument("--unity-args", default="")
    p_setup.add_argument("--timeout", type=float, default=180.0)
    p_setup.set_defaults(func=cmd_setup)

    p_sb_stages = sub.add_parser("sandbox-stages")
    p_sb_stages.add_argument("--query", default="")
    p_sb_stages.add_argument("--type", default="", help="MAIN/ACTIVITY/CAMPAIGN/DAILY/TRAINING/HANDBOOK_BATTLE/CLIMB_TOWER")
    p_sb_stages.add_argument("--limit", type=int, default=30)
    p_sb_stages.set_defaults(func=cmd_sandbox_stages)

    p_sb_run = sub.add_parser("sandbox-run")
    add_sandbox_override_args(p_sb_run)
    p_sb_run.add_argument("--spec-json", default="", help="Path to full ark-sandbox-battle-v1 JSON")
    p_sb_run.add_argument("--nographics", action="store_true")
    p_sb_run.add_argument("--unity-args", default="")
    p_sb_run.add_argument("--hold", type=float, default=4.0)
    p_sb_run.add_argument("--timeout", type=float, default=180.0)
    p_sb_run.set_defaults(func=cmd_sandbox_run)

    p_lk = sub.add_parser("lookup", help="Instant offline lookup of official operator/token/enemy descriptions, stats, ranges & modules")
    p_lk.add_argument("query", nargs="?", default="", help="Chinese name, appellation, char_*/token_*/enemy_* ID, or skill name/ID")
    p_lk.add_argument("--kind", default="all", choices=["all", "operator", "enemy"])
    p_lk.add_argument("--limit", type=int, default=5)
    p_lk.add_argument("--json", action="store_true")
    p_lk.add_argument("--rebuild", action="store_true", help="Regenerate catalogs from analysis/client_data before lookup")
    p_lk.set_defaults(func=cmd_lookup)

    p_rec = sub.add_parser(
        "record-video",
        help="Record deterministic full-color real-Unity H.264 MP4 + HTML5 preview on headless Linux",
    )
    p_rec.add_argument("--stage", default="", help="Stage ID/code/name (omit to use TEST_ARENA_LEVEL)")
    p_rec.add_argument("--custom-level", default="", help="Path to custom LevelData JSON")
    p_rec.add_argument("--challenge", action="store_true")
    p_rec.add_argument("--six-star", action="store_true")
    p_rec.add_argument("--operators", default="", help="Comma-separated operator IDs or Chinese names")
    p_rec.add_argument("--custom-operator", action="append", default=[], help="Custom operator ID (repeatable)")
    p_rec.add_argument("--custom-enemy", action="append", default=[], help="Custom enemy ID (repeatable)")
    p_rec.add_argument("--actions-json", default="", help="JSON file of battle actions ([...] or {setup, record})")
    p_rec.add_argument("--warmup-frames", type=int, default=0, help="Fast-forward 30Hz frames before recording")
    p_rec.add_argument("--duration", type=float, default=10.0, help="Recorded game duration in seconds")
    p_rec.add_argument("--fps", type=int, default=15, help="Output video FPS (default: 15 -> 2 game frames/frame)")
    p_rec.add_argument("--size", default="1280x720", help="Unity window size WxH (e.g. 1280x720 or 960x540)")
    p_rec.add_argument("--renderer", choices=("vulkan", "gl"), default="vulkan")
    p_rec.add_argument("--lp-threads", type=int, default=None, help="Lavapipe/llvmpipe thread count")
    p_rec.add_argument("--warm", action="store_true", help="Reuse a persistent warm GUI ArkStudioPlayer (~2.5s switch)")
    p_rec.add_argument("--warm-key", default="", help="Optional named warm player key")
    p_rec.add_argument("--out-dir", default="ark-battle/exports/video_preview", help="Output directory")
    p_rec.add_argument("--mp4-name", default="preview.mp4", help="Output MP4 filename")
    p_rec.add_argument("--keyframes", default="25,70,118", help="Comma-separated video frame indices to export PNGs")
    p_rec.add_argument("--title", default="ArkBattle Linux 真 Unity 实机录制预览")
    p_rec.add_argument("--subtitle", default="")
    p_rec.add_argument("--no-html", action="store_true", help="Skip generating index.html")
    p_rec.add_argument("--seed", type=int, default=123456)
    p_rec.set_defaults(func=cmd_record_video)

    p_warm = sub.add_parser("warm", help="Inspect or stop persistent warm ArkStudioPlayer daemons")
    warm_sub = p_warm.add_subparsers(dest="warm_cmd", required=True)
    p_ws = warm_sub.add_parser("status", help="List running warm players")
    p_ws.set_defaults(func=cmd_warm)
    p_wk = warm_sub.add_parser("stop", help="Stop one or all warm players cleanly")
    p_wk.add_argument("--key", default="", help="Warm player key to stop (omit to stop all)")
    p_wk.add_argument("--all", action="store_true", help="Stop all warm players")
    p_wk.set_defaults(func=cmd_warm)

    register_ctl_subparser(sub)
    register_custom_ops_subparsers(sub)

    parsed = parser.parse_args(argv)
    return parsed.func(parsed)


if __name__ == "__main__":
    raise SystemExit(main())
