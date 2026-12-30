"""Setup diagnostics & guided environment initialization REST routes for Map Editor."""
from __future__ import annotations

from collections import deque
from http import HTTPStatus
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING, Any

from map_editor._paths import ARK_BATTLE_ROOT, SRC_DIR, TOOLS_DIR, ensure_sys_paths

ensure_sys_paths()

from arkstudio.core.client_version import BINARY_PATH, METADATA_PATH  # noqa: E402
from arkstudio.core.runtime_paths import (  # noqa: E402
    DEPENDENCIES,
    PROGRAM,
    resolve_client_data_dir,
    resolve_client_dir,
    settings_path,
    state_root,
)
from arkstudio.materials.formats.unity_reader import locate_native_lz4ak  # noqa: E402

if TYPE_CHECKING:
    from map_editor.server import EditorState, MapEditorRequestHandler


class _SetupJobManager:
    """Serialized background runner for guided Web Setup actions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "state": "idle",  # idle | running | done | error
            "action": "",
            "step": "",
            "active_check_id": "",
            "failed_check_id": "",
            "logs": [],
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        self._log_buf: deque[str] = deque(maxlen=400)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            out = dict(self._state)
            out["logs"] = list(self._log_buf)
            return out

    def _append_log(self, line: str) -> None:
        with self._lock:
            self._log_buf.append(line.rstrip("\r\n"))

    def _set_step(self, step: str, check_id: str = "") -> None:
        with self._lock:
            self._state["step"] = step
            self._state["active_check_id"] = check_id

    def start(self, action: str, fn: Any) -> dict[str, Any]:
        with self._lock:
            if self._state["state"] == "running":
                raise RuntimeError(f"当前已有配置任务正在执行：{self._state['action']}")
            self._log_buf.clear()
            self._state = {
                "state": "running",
                "action": action,
                "step": action,
                "active_check_id": "",
                "failed_check_id": "",
                "logs": [],
                "error": None,
                "started_at": time.time(),
                "finished_at": None,
            }

        def _worker() -> None:
            try:
                fn(self._append_log, self._set_step)
                with self._lock:
                    self._state["state"] = "done"
                    self._state["active_check_id"] = ""
                    self._state["failed_check_id"] = ""
                    self._state["finished_at"] = time.time()
            except Exception as exc:
                self._append_log(f"[ERROR] {exc}")
                with self._lock:
                    self._state["state"] = "error"
                    self._state["failed_check_id"] = str(self._state.get("active_check_id") or "")
                    self._state["active_check_id"] = ""
                    self._state["error"] = str(exc)
                    self._state["finished_at"] = time.time()

        threading.Thread(target=_worker, name=f"arkstudio-setup-{action}", daemon=True).start()
        return self.snapshot()


_JOB_MGR = _SetupJobManager()

REQUIRED_CLIENT_DATA_FILES: tuple[str, ...] = (
    "stage_table.json",
    "character_table.json",
    "enemy_handbook_table.json",
    "buff_template_data",
    "activity_table.json",
)


def _is_valid_client_dir(path: Path | None) -> bool:
    if path is None or not path.is_dir():
        return False
    return all((path / rel).is_file() for rel in ("Arknights.exe", BINARY_PATH, METADATA_PATH))


def _is_unity_runtime_ready() -> tuple[bool, Path]:
    rt_dir = DEPENDENCIES / "unity-runtime"
    ok = (rt_dir / "UnityPlayer.dll").is_file() and (rt_dir / "baselib.dll").is_file()
    return ok, rt_dir


_EXPECTED_OFFICIAL_THEMES_FALLBACK = 121


def _get_official_theme_ids() -> set[str] | None:
    try:
        from theme_adapters.official_theme_registry import OFFICIAL_THEMES

        return set(OFFICIAL_THEMES.keys())
    except Exception:
        return None


def _is_theme_packs_ready() -> tuple[bool, int, int, bool, bool, Path]:
    tp_root = state_root() / "theme_packs"
    official_ids = _get_official_theme_ids()
    expected_total = len(official_ids) if official_ids is not None else _EXPECTED_OFFICIAL_THEMES_FALLBACK
    installed = 0
    if tp_root.is_dir():
        if official_ids is not None:
            for cid in official_ids:
                p = tp_root / cid
                if (p / "pack_manifest.json").is_file() and (p / "catalogs" / "brushes.json").is_file():
                    installed += 1
        else:
            for child in tp_root.iterdir():
                if (
                    child.is_dir()
                    and not child.name.startswith("_")
                    and (child / "pack_manifest.json").is_file()
                    and (child / "catalogs" / "brushes.json").is_file()
                ):
                    installed += 1
    cf_ok = (tp_root / "_common_functional" / "functional_catalog.json").is_file()
    skins_ok = (tp_root / "_common_functional" / "skin_variants" / "skins_catalog.json").is_file()
    ready = installed >= expected_total and cf_ok and skins_ok
    return ready, installed, expected_total, cf_ok, skins_ok, tp_root


def _is_sandbox_ready() -> tuple[bool, str]:
    st = state_root()
    gv = st / "game-versions.json"
    if not gv.is_file():
        return False, "等待初始化"
    try:
        doc = json.loads(gv.read_text("utf-8"))
        active = str(doc.get("active") or "").strip()
        if not active:
            return False, "等待初始化"
        if not (st / "catalog" / active / "resources.sqlite").is_file():
            return False, "初始化未完成（缺少索引）"
        return True, f"已就绪（{active[:19]}）"
    except Exception as exc:
        return False, f"状态文件读取失败：{exc}"


def _save_client_dir_setting(client_dir: Path) -> None:
    cfg = settings_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, Any] = {}
    if cfg.is_file():
        try:
            loaded = json.loads(cfg.read_text("utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
        except Exception:
            doc = {}
    doc["client_dir"] = str(client_dir.resolve())
    cfg.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.environ["ARKSTUDIO_CLIENT_DIR"] = str(client_dir.resolve())


def collect_setup_status() -> dict[str, Any]:
    client = resolve_client_dir()
    client_ok = _is_valid_client_dir(client)
    lz4ak_path = locate_native_lz4ak()
    lz4ak_ok = lz4ak_path is not None
    player_exe = DEPENDENCIES / "player" / "ArkStudioPlayer.exe"
    player_ok = player_exe.is_file()
    unity_ok, unity_dir = _is_unity_runtime_ready()
    sandbox_ok, sandbox_detail = _is_sandbox_ready()
    client_data_dir = resolve_client_data_dir()
    missing_data_files = (
        [fname for fname in REQUIRED_CLIENT_DATA_FILES if not (client_data_dir / fname).is_file()]
        if client_data_dir is not None
        else list(REQUIRED_CLIENT_DATA_FILES)
    )
    client_data_ok = len(missing_data_files) == 0
    if client_data_ok:
        client_data_detail = "已就绪"
    elif client_data_dir is not None and len(missing_data_files) < len(REQUIRED_CLIENT_DATA_FILES):
        client_data_detail = f"数据表不完整（缺少 {len(missing_data_files)} 项），请重新提取客户端数据"
    else:
        client_data_detail = "等待从客户端提取（干员、关卡、技能与活动玩法数据）"
    lz4ak_lib_name = (
        "lz4ak_native.dll"
        if sys.platform == "win32"
        else ("liblz4ak_native.dylib" if sys.platform == "darwin" else "liblz4ak_native.so")
    )
    themes_ok, themes_count, themes_total, cf_ok, skins_ok, themes_dir = _is_theme_packs_ready()
    cf_mark = "✓" if cf_ok else "✗"
    skins_mark = "✓" if skins_ok else "✗"
    themes_progress = f"已安装 {themes_count}/{themes_total} 套主题、通用机关库 {cf_mark}、多皮肤图库 {skins_mark}"
    job_snap = _JOB_MGR.snapshot()
    job_running = job_snap["state"] == "running"
    active_cid = str(job_snap.get("active_check_id") or "") if job_running else ""
    failed_cid = str(job_snap.get("failed_check_id") or "") if job_snap["state"] == "error" else ""

    checks = [
        {
            "id": "client",
            "title": "游戏客户端",
            "required": True,
            "ok": client_ok,
            "path": str(client) if client else "",
            "detail": str(client) if client_ok else "请选择《明日方舟》PC 客户端目录（含 Arknights.exe）",
            "action": "save_client",
        },
        {
            "id": "lz4ak",
            "title": "资源解码器",
            "required": True,
            "ok": lz4ak_ok,
            "path": str(lz4ak_path) if lz4ak_path else str(DEPENDENCIES / "lz4ak-native"),
            "detail": "已就绪" if lz4ak_ok else f"缺少 {lz4ak_lib_name}",
            "action": "build_lz4ak",
        },
        {
            "id": "player",
            "title": "战斗程序（ArkStudioPlayer）",
            "required": True,
            "ok": player_ok,
            "path": str(player_exe),
            "detail": "已就绪" if player_ok else "缺少 ArkStudioPlayer.exe",
            "action": "build_player",
        },
        {
            "id": "unity_runtime",
            "title": "Unity 2021.3.39f1 运行时",
            "required": True,
            "ok": unity_ok,
            "path": str(unity_dir),
            "detail": "已就绪" if unity_ok else "需获取标准 UnityPlayer.dll 与 baselib.dll",
            "action": "fetch_unity",
        },
        {
            "id": "sandbox_state",
            "title": "战斗环境初始化",
            "required": True,
            "ok": sandbox_ok,
            "path": str(state_root()),
            "detail": sandbox_detail if sandbox_ok else "等待初始化",
            "action": "setup_sandbox",
        },
        {
            "id": "client_data",
            "title": "游戏数据表",
            "required": True,
            "ok": client_data_ok,
            "path": str(client_data_dir) if client_data_dir else str(state_root() / "client_data"),
            "detail": client_data_detail,
            "action": "extract_data",
        },
        {
            "id": "theme_packs",
            "title": "地图主题与皮肤素材",
            "required": False,
            "ok": themes_ok,
            "path": str(themes_dir),
            "detail": (
                f"已就绪（{themes_count}/{themes_total} 套主题）"
                if themes_ok
                else f"当前：{themes_progress}（制作自定义地图需要）"
            ),
            "action": "build_themes",
        },
    ]

    for c in checks:
        cid = c["id"]
        c["running"] = bool(job_running and active_cid == cid)
        c["failed"] = bool(failed_cid == cid)
        if c["running"]:
            c["ok"] = False
            c["detail"] = "正在执行，请等待下方日志完成…"
        elif c["failed"] and not c["ok"]:
            c["detail"] = "执行失败，请查看下方日志"

    required_ok = all(c["ok"] for c in checks if c["required"])
    ready_now = bool(required_ok and not job_running)
    plat = "windows" if sys.platform == "win32" else ("macos" if sys.platform == "darwin" else "linux")
    return {
        "ok": True,
        "platform": plat,
        "ready": ready_now,
        "client_dir": str(client) if client else "",
        "client_valid": client_ok,
        "tools": {
            "python": sys.executable,
            "rustc": shutil.which("rustc") or "",
            "node": shutil.which("node") or "",
        },
        "checks": checks,
        "job": job_snap,
    }


def _stream_cmd(cmd: list[str], *, cwd: Path, env: dict[str, str] | None, log: Any) -> None:
    log(f"$ {' '.join(cmd)}")
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env or os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        log(line)
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"步骤执行失败（退出码 {rc}），请查看下方日志")


def _py_env() -> dict[str, str]:
    env = os.environ.copy()
    parts = [str(SRC_DIR), str(TOOLS_DIR)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _step_build_lz4ak(log: Any) -> None:
    rustc = shutil.which("rustc")
    if not rustc:
        raise RuntimeError("未在 PATH 中找到 rustc，请先安装 Rust 工具链。")
    out_dir = DEPENDENCIES / "lz4ak-native"
    out_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        out_name = "lz4ak_native.dll"
    elif sys.platform == "darwin":
        out_name = "liblz4ak_native.dylib"
    else:
        out_name = "liblz4ak_native.so"
    src_rs = PROGRAM / "src" / "arkstudio" / "materials" / "formats" / "lz4ak_native.rs"
    _stream_cmd(
        [rustc, "--edition=2021", "-O", "--crate-type", "cdylib", str(src_rs), "-o", str(out_dir / out_name)],
        cwd=ARK_BATTLE_ROOT.parent,
        env=os.environ.copy(),
        log=log,
    )


def _step_build_player(log: Any) -> None:
    if sys.platform == "win32":
        ps = shutil.which("powershell") or "powershell"
        script = PROGRAM / "native" / "build.ps1"
        _stream_cmd(
            [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Python", sys.executable],
            cwd=PROGRAM,
            env=os.environ.copy(),
            log=log,
        )
    else:
        script = PROGRAM / "native" / "build_linux.py"
        _stream_cmd([sys.executable, str(script)], cwd=PROGRAM, env=_py_env(), log=log)


def _step_fetch_unity(log: Any) -> None:
    script = TOOLS_DIR / "fetch_unity_runtime.py"
    _stream_cmd([sys.executable, str(script)], cwd=ARK_BATTLE_ROOT.parent, env=_py_env(), log=log)


def _step_setup_sandbox(client_dir: Path, log: Any) -> None:
    _stream_cmd(
        [sys.executable, "-m", "arkbattle.cli", "setup", "--client", str(client_dir), "--nographics"],
        cwd=ARK_BATTLE_ROOT.parent,
        env=_py_env(),
        log=log,
    )


def _step_extract_data(client_dir: Path, log: Any) -> None:
    out_dir = state_root() / "client_data"
    script = TOOLS_DIR / "extract_client_data.py"
    _stream_cmd(
        [sys.executable, str(script), "--client", str(client_dir), "--out", str(out_dir)],
        cwd=ARK_BATTLE_ROOT.parent,
        env=_py_env(),
        log=log,
    )
    os.environ["ARKSTUDIO_CLIENT_DATA_DIR"] = str(out_dir)


def _invalidate_editor_caches(state: EditorState | None) -> None:
    try:
        from map_editor.catalogs.official_game import invalidate_official_operator_cache

        invalidate_official_operator_cache()
    except Exception:
        pass
    if state is None:
        return
    state._templates_cache = None
    pa = getattr(state, "preview_assets", None)
    if pa is not None and hasattr(pa, "invalidate_all"):
        pa.invalidate_all()
    ac_mgr = getattr(state, "autochess_manager", None)
    if ac_mgr is not None and hasattr(ac_mgr, "invalidate_catalog_cache"):
        ac_mgr.invalidate_catalog_cache()


def _step_build_themes(client_dir: Path, log: Any, state: EditorState | None = None) -> None:
    out_dir = state_root() / "theme_packs"
    script = TOOLS_DIR / "build_theme_packs.py"
    _stream_cmd(
        [sys.executable, str(script), "--all", "--client", str(client_dir), "--out-root", str(out_dir)],
        cwd=ARK_BATTLE_ROOT.parent,
        env=_py_env(),
        log=log,
    )
    _invalidate_editor_caches(state)


def handle_setup_get(
    handler: MapEditorRequestHandler,
    state: EditorState,
    path: str,
) -> bool:
    if path == "/api/setup/status":
        handler._send_json(collect_setup_status())
        return True
    return False


def _pick_folder_dialog(initial_dir: str = "") -> str | None:
    """Open a native OS folder selection dialog (works in Windows embedded Python without tkinter)."""
    if sys.platform == "win32":
        init_esc = initial_dir.replace("'", "''") if initial_dir and Path(initial_dir).is_dir() else ""
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$f = New-Object System.Windows.Forms.Form; "
            "$f.TopMost = $true; $f.StartPosition = 'CenterScreen'; $f.ShowInTaskbar = $false; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = '选择《明日方舟》PC 客户端目录（含 Arknights.exe）'; "
            "$d.ShowNewFolderButton = $false; "
            + (f"$d.SelectedPath = '{init_esc}'; " if init_esc else "")
            + "if ($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }; "
            "$f.Dispose()"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        chosen = (proc.stdout or "").strip()
        return chosen or None
    if sys.platform == "darwin":
        proc = subprocess.run(
            ["osascript", "-e", 'POSIX path of (choose folder with prompt "选择《明日方舟》客户端目录")'],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        chosen = (proc.stdout or "").strip()
        return chosen or None
    raise RuntimeError("当前系统不支持弹窗选择文件夹，请直接粘贴路径。")


def handle_setup_post(
    handler: MapEditorRequestHandler,
    state: EditorState,
    path: str,
    body: dict[str, Any],
) -> bool:
    if path == "/api/setup/browse-client":
        try:
            init_dir = str(body.get("initial_dir") or "").strip()
            chosen = _pick_folder_dialog(init_dir)
        except Exception as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return True
        if not chosen:
            handler._send_json({"ok": True, "cancelled": True, "path": ""})
            return True
        cand = Path(chosen).expanduser().resolve()
        valid = _is_valid_client_dir(cand)
        if valid:
            _save_client_dir_setting(cand)
        handler._send_json(
            {
                "ok": True,
                "cancelled": False,
                "path": str(cand),
                "valid": valid,
                "error": (
                    ""
                    if valid
                    else "所选目录未找到 Arknights.exe、GameAssembly.dll 或 global-metadata.dat，请确认选到游戏根目录。"
                ),
                "status": collect_setup_status(),
            }
        )
        return True

    if path != "/api/setup/run":
        return False

    action = str(body.get("action") or "").strip()
    raw_client = str(body.get("client_dir") or "").strip()
    client_path = Path(raw_client).expanduser().resolve() if raw_client else resolve_client_dir()

    if action == "save_client":
        if not _is_valid_client_dir(client_path):
            handler._send_json(
                {
                    "ok": False,
                    "error": f"无效的客户端目录（缺少 Arknights.exe、GameAssembly.dll 或 global-metadata.dat）：{raw_client}",
                },
                HTTPStatus.BAD_REQUEST,
            )
            return True
        assert client_path is not None
        _save_client_dir_setting(client_path)
        handler._send_json({"ok": True, "status": collect_setup_status()})
        return True

    valid_actions = {
        "build_lz4ak",
        "build_player",
        "fetch_unity",
        "setup_sandbox",
        "extract_data",
        "build_themes",
        "run_all",
    }
    if action not in valid_actions:
        handler._send_json({"ok": False, "error": f"不支持的配置动作：{action}"}, HTTPStatus.BAD_REQUEST)
        return True

    if action in {"setup_sandbox", "extract_data", "build_themes", "run_all"}:
        if not _is_valid_client_dir(client_path):
            handler._send_json(
                {"ok": False, "error": "请先输入有效的官方《明日方舟》PC 客户端目录。"},
                HTTPStatus.BAD_REQUEST,
            )
            return True
        assert client_path is not None
        _save_client_dir_setting(client_path)

    def _run(log: Any, set_step: Any) -> None:
        if action == "build_lz4ak":
            set_step("编译资源解码器", "lz4ak")
            _step_build_lz4ak(log)
        elif action == "build_player":
            set_step("编译战斗程序", "player")
            _step_build_player(log)
        elif action == "fetch_unity":
            set_step("下载 Unity 2021.3.39f1 运行时", "unity_runtime")
            _step_fetch_unity(log)
        elif action == "setup_sandbox":
            assert client_path is not None
            set_step("初始化战斗环境", "sandbox_state")
            _step_setup_sandbox(client_path, log)
            _invalidate_editor_caches(state)
        elif action == "extract_data":
            assert client_path is not None
            set_step("提取游戏数据表", "client_data")
            _step_extract_data(client_path, log)
            _invalidate_editor_caches(state)
        elif action == "build_themes":
            assert client_path is not None
            set_step("生成地图主题与皮肤素材", "theme_packs")
            _step_build_themes(client_path, log, state=state)
        elif action == "run_all":
            assert client_path is not None
            if locate_native_lz4ak() is None:
                set_step("[1/6] 编译资源解码器", "lz4ak")
                _step_build_lz4ak(log)
            if not (DEPENDENCIES / "player" / "ArkStudioPlayer.exe").is_file():
                set_step("[2/6] 编译战斗程序", "player")
                _step_build_player(log)
            if not _is_unity_runtime_ready()[0]:
                set_step("[3/6] 下载 Unity 2021.3.39f1 运行时", "unity_runtime")
                _step_fetch_unity(log)
            if not _is_sandbox_ready()[0]:
                set_step("[4/6] 初始化战斗环境", "sandbox_state")
                _step_setup_sandbox(client_path, log)
                _invalidate_editor_caches(state)
            cd_dir = resolve_client_data_dir()
            if cd_dir is None or any(
                not (cd_dir / fname).is_file() for fname in REQUIRED_CLIENT_DATA_FILES
            ):
                set_step("[5/6] 提取游戏数据表", "client_data")
                _step_extract_data(client_path, log)
                _invalidate_editor_caches(state)
            if not _is_theme_packs_ready()[0]:
                set_step("[6/6] 生成地图主题与皮肤素材", "theme_packs")
                _step_build_themes(client_path, log, state=state)
            _invalidate_editor_caches(state)
            log("[DONE] 配置完成！")

    try:
        job = _JOB_MGR.start(action, _run)
    except RuntimeError as exc:
        handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.CONFLICT)
        return True

    handler._send_json({"ok": True, "job": job, "status": collect_setup_status()})
    return True
