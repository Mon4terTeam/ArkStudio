"""Minimal Standalone AutoChess LAN Client Launcher (Windows / macOS / Linux).

Connects to a remote ``AutoChessLanHost`` (``http://<host>:<http_port>/join-info``),
prepares only the minimal local runtime pointing read-only at an existing Arknights
installation, and spawns ``ArkStudioPlayer.exe`` directly into the multiplayer match!

Designed to run inside an isolated local folder without modifying the official game
folder or needing the full ArkStudio server/UI stack.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys
import time
from urllib.parse import quote
import urllib.request
from typing import Any


def _normalize_base_url(url: str) -> str:
    from arkbattle.autochess.lan_server import normalize_remote_base_url

    return normalize_remote_base_url(url)


def fetch_join_info(url: str, *, uid: str = "") -> dict[str, Any]:
    from arkbattle.autochess.lan_server import MAX_JSON_RESP_BYTES, read_bounded_json_response

    base = _normalize_base_url(url)
    target = f"{base}/join-info?uid={quote(uid, safe='')}" if uid else f"{base}/join-info"
    with urllib.request.urlopen(target, timeout=15) as resp:
        data = read_bounded_json_response(resp, MAX_JSON_RESP_BYTES)
    if not isinstance(data, dict):
        raise ValueError("远程服务端返回格式无效")
    return data


def _post_json(url: str, body: dict[str, Any]) -> dict[str, Any]:
    from arkbattle.autochess.lan_server import MAX_JSON_RESP_BYTES, read_bounded_json_response

    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = read_bounded_json_response(resp, MAX_JSON_RESP_BYTES)
    if not isinstance(data, dict):
        raise ValueError("远程服务端返回格式无效")
    return data


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Join a LAN Arknights AutoChess server")
    parser.add_argument("--join-url", required=True, help="Server HTTP join-info URL (e.g. http://host:19101/join-info)")
    parser.add_argument("--uid", default="", help="Optional preferred player UID (auto-assigned by lobby if omitted)")
    parser.add_argument("--nick", default="", help="Player display nickname in lobby (default: computer hostname)")
    parser.add_argument("--band", default="", help="Optional band_id override when joining a lobby")
    parser.add_argument("--slot", default="lan_p2", help="Isolated runtime slot name")
    parser.add_argument("--state-dir", default="", help="Override ArkStudio state dir")
    parser.add_argument("--headless", action="store_true", help="Run headless (-batchmode -nographics)")
    parser.add_argument("--dev-port", type=int, default=0, help="Optional BattleDevChannel TCP port (0 = disabled)")
    parser.add_argument("--width", type=int, default=1280, help="Window width")
    parser.add_argument("--height", type=int, default=720, help="Window height")
    parser.add_argument("--wait-exit", action="store_true", help="Wait for player process to exit")
    parser.add_argument("--no-preload-ops", action="store_true", help="Skip operator preload (fast smoke test)")
    parser.add_argument(
        "--trust-remote-packs",
        action="store_true",
        help="Acknowledge risk and allow downloading/executing unsandboxed packs from this remote server",
    )
    args = parser.parse_args(argv)

    script_dir = Path(__file__).resolve().parent
    src_dir = script_dir.parent / "src"
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    from arkbattle.autochess.lan_server import inspect_remote_pack_trust
    from arkbattle.autochess.launcher import resolve_remote_pre_lua

    base_url = _normalize_base_url(args.join_url)
    info = fetch_join_info(args.join_url)
    if not info.get("ok"):
        raise SystemExit(f"Server returned error: {info}")

    trusted_fingerprint = ""
    initial_cli_trust_available = bool(args.trust_remote_packs)

    def _check_pack_trust(desc: dict[str, Any]) -> None:
        nonlocal trusted_fingerprint, initial_cli_trust_available
        requires_trust, pack_fp, packs = inspect_remote_pack_trust(desc)
        if not requires_trust:
            return
        if trusted_fingerprint and trusted_fingerprint == pack_fp:
            return
        if not trusted_fingerprint and initial_cli_trust_available:
            trusted_fingerprint = pack_fp
            initial_cli_trust_available = False
            return
        changed = bool(trusted_fingerprint and trusted_fingerprint != pack_fp)
        print("\n" + "=" * 72, flush=True)
        if changed:
            print("[安全警告 / SECURITY WARNING] 远程服务端扩展包或脚本清单已发生变动！", flush=True)
            print(f"  之前已确认指纹: {trusted_fingerprint} -> 当前指纹: {pack_fp}", flush=True)
        else:
            print("[安全警告 / SECURITY WARNING] 远程服务端挂载了扩展包或自定义脚本！", flush=True)
            print(f"  内容指纹: {pack_fp}", flush=True)
        print("当前扩展包未做任何安全沙箱限制，加载不可信来源的扩展包可能导致：", flush=True)
        print("  - 任意脚本/代码执行、游戏崩溃、本地数据损坏或其它危险情况。", flush=True)
        for p in packs:
            if isinstance(p, dict):
                print(f"  * {p.get('name') or p.get('id')} ({p.get('id')})", flush=True)
        print("=" * 72, flush=True)
        if not sys.stdin.isatty():
            raise SystemExit("拒绝自动加载未确认或已变动的远端扩展包；如确认信任此服务端，请交互确认或检查扩展包变更。")
        ans = input("仅在完全信任该服务端时输入 yes 继续（其它任意输入取消）: ").strip().lower()
        if ans != "yes":
            raise SystemExit("已取消加入。")
        trusted_fingerprint = pack_fp

    _check_pack_trust(info)

    uid = args.uid.strip()
    # Dynamic LAN Lobby handshake: register seat & wait until host clicks Start!
    if info.get("phase") == "lobby":
        nick = args.nick.strip() or socket.gethostname()
        joined = _post_json(
            base_url + "/lobby/join",
            {"nick_name": nick, "band_id": args.band.strip(), "uid": uid},
        )
        if not joined.get("ok"):
            raise SystemExit(f"Failed to join lobby: {joined}")
        uid = str(joined["uid"])
        token = str(joined.get("token") or "")
        print(
            f"[LAN Lobby] Joined as P{joined.get('wire_index', '?')} ({joined.get('nick_name')}, uid={uid}). "
            "Waiting for host to start match...",
            flush=True,
        )
        last_hb = time.time()
        try:
            while True:
                time.sleep(1.0)
                if time.time() - last_hb >= 3.0:
                    try:
                        _post_json(base_url + "/lobby/heartbeat", {"uid": uid, "token": token})
                    except Exception:
                        pass
                    last_hb = time.time()
                try:
                    info = fetch_join_info(args.join_url)
                except Exception as exc:
                    raise SystemExit(f"[LAN Lobby] Host closed the room ({exc})")
                if info.get("phase") == "started" and info.get("tcp_address"):
                    print(
                        f"[LAN Lobby] Match started with {len(info.get('players') or ())} player(s)! Launching game...",
                        flush=True,
                    )
                    break
        except KeyboardInterrupt:
            try:
                _post_json(base_url + "/lobby/leave", {"uid": uid, "token": token})
            except Exception:
                pass
            print("\n[LAN Lobby] Left room.", flush=True)
            return 0

    players = info.get("players") or []
    if not uid:
        # Pick the first offline player slot (e.g. P2=100002 when host is P1=100001), or fallback
        offline = [p["uid"] for p in players if not p.get("online")]
        if offline:
            uid = str(offline[0])
        elif len(players) >= 2:
            uid = str(players[1]["uid"])
        else:
            uid = "100002"

    # Re-fetch per-player join-info (?uid=...) BEFORE final trust verification so any swap is caught!
    try:
        info = fetch_join_info(base_url, uid=uid)
    except Exception:
        pass
    _check_pack_trust(info)
    if args.state_dir:
        os.environ["ARKSTUDIO_STATE_ROOT"] = str(Path(args.state_dir).resolve())
    local_deps = script_dir / "dependencies"
    if local_deps.is_dir():
        os.environ.setdefault("ARKSTUDIO_DEPENDENCIES", str(local_deps))
    # Keep short NTFS junction alias inside our lan-client directory on Windows so AutoChess subscenes stay << MAX_PATH (260)
    os.environ.setdefault("ARK_UNITY_ALIAS_DIR", str(script_dir))

    from arkbattle.autochess.lan_server import sync_remote_pack_bundle
    from arkbattle.prepare import BattleSpec, prepare_battle_config
    from arkbattle.client_tables import STATE
    from arkbattle.wine_runner import PlayerLaunchSpec, WinePlayerRunner

    state_root = Path(args.state_dir).resolve() if args.state_dir else STATE
    custom_manifest_path = sync_remote_pack_bundle(base_url, info, state_root)
    resolved_pre_lua, _has_raw_script = resolve_remote_pre_lua(info)

    operators = [] if args.no_preload_ops else list(info.get("preload_operators") or [])
    spec = BattleSpec(
        stage=str(info["level_id"]),
        mode="AUTOCHESS",
        game_tag="autochess",
        stage_type="ACTIVITY",
        operators=operators,
        custom_manifest_path=custom_manifest_path,
        autochess={
            "activity_id": str(info.get("activity_id") or "act3autochess"),
            "version_id": str(info.get("client_version_id") or info.get("version_id") or "V3_1_1"),
            "mode_id": str(info["mode_id"]),
            "scene_id": str(info["scene_id"]),
            "server_address": str(info["tcp_address"]),
            "server_token": str(info.get("server_token") or "lan_token"),
            "player_uid": uid,
            "skin_id": str(info.get("skin_id") or "ac_n_initial"),
            "enable_multi_player": bool(info.get("enable_multi_player", True)),
            "sync_timestamp": int(info.get("sync_timestamp") or 1798588800),
            "preload_waves": list(info.get("preload_waves") or []),
            "preload_traps": list(info.get("preload_traps") or []),
            "preload_enemies": list(info.get("preload_enemies") or []),
        },
        pre_lua=resolved_pre_lua,
        seed=int(info.get("seed") or 42),
        skip_avg=True,
    )

    runtime_dir = (state_root / "runtimes" / args.slot).resolve()
    wineprefix = (state_root.parent / "wineprefixes" / args.slot).resolve()
    records_dir = (state_root / "records").resolve()
    logs_dir = (state_root / "logs" / f"lan_{args.slot}_{int(time.time())}").resolve()
    records_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    print(f"[LAN Client] Preparing runtime slot={args.slot} for uid={uid} -> {info['tcp_address']} ...", flush=True)
    config_path, _meta, _n2i, _stage = prepare_battle_config(
        spec,
        state=state_root,
        runtime_dir=runtime_dir,
        slot=args.slot,
    )

    # If a freshly synced ArkStudioPlayer.exe sits beside this script, install it into runtime_dir!
    local_player = Path(__file__).resolve().parent / "ArkStudioPlayer.exe"
    if local_player.is_file():
        dst_player = runtime_dir / "ArkStudioPlayer.exe"
        if not dst_player.is_file() or dst_player.stat().st_size != local_player.stat().st_size:
            import shutil

            try:
                if dst_player.exists():
                    dst_player.unlink()
                shutil.copy2(local_player, dst_player)
                print(
                    f"[LAN Client] Installed updated ArkStudioPlayer.exe ({local_player.stat().st_size} bytes)",
                    flush=True,
                )
            except PermissionError:
                print(
                    "[LAN Client] Warning: ArkStudioPlayer.exe 正在被占用，跳过覆盖，继续使用现有版本。",
                    flush=True,
                )

    unity_log = logs_dir / "unity-player.log"
    wine_log = logs_dir / "stderr.log"
    runner = WinePlayerRunner(wineprefix, runtime_dir)
    handle = runner.spawn_player(
        PlayerLaunchSpec(
            wineprefix=wineprefix,
            runtime_dir=runtime_dir,
            config_path=config_path,
            records_dir=records_dir,
            unity_log=unity_log,
            wine_log=wine_log,
            headless=bool(args.headless),
            offscreen_gpu=False,
            window_size=(args.width, args.height),
            renderer="vulkan",
            pause_on_start=False,
            dev_port=args.dev_port if args.dev_port > 0 else None,
            slot=args.slot,
            state_dir=state_root,
            detached=not args.wait_exit,
        )
    )
    print(
        json.dumps(
            {
                "ok": True,
                "pid": int(handle.wine_proc.pid),
                "uid": uid,
                "tcp_address": info["tcp_address"],
                "runtime_dir": str(runtime_dir),
                "config_path": str(config_path),
                "unity_log": str(unity_log),
                "dev_port": args.dev_port if args.dev_port > 0 else None,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    if args.wait_exit:
        rc = handle.wine_proc.wait()
        print(f"[LAN Client] Player exited with code {rc}", flush=True)
        return int(rc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
