"""Player launcher, log watcher, and screenshot capture for ArkStudioPlayer.exe (Windows native + Linux Xvfb + macOS DXMT/Metal)."""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from typing import IO, Any
import zlib

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def to_wine_path(path: Path | str) -> str:
    """Convert a host path into the Windows path expected by ``ArkStudioPlayer.exe``."""
    raw = str(path)
    if os.name == "nt":
        return str(Path(raw).resolve())
    if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
        return raw.replace("/", "\\")
    resolved = str(Path(raw).resolve())
    return "Z:" + resolved.replace("/", "\\")


def lock_file(fh: IO[Any]) -> None:
    """Acquire an exclusive advisory lock on an open file handle (POSIX flock / Windows msvcrt)."""
    if os.name == "nt":
        fd = fh.fileno()
        while True:
            try:
                fh.seek(0)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                return
            except OSError:
                time.sleep(0.05)
    else:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)


def unlock_file(fh: IO[Any]) -> None:
    """Release an exclusive advisory lock acquired by ``lock_file``."""
    try:
        if os.name == "nt":
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def detached_popen_kwargs(detached: bool) -> dict[str, Any]:
    """Return cross-platform ``subprocess.Popen`` detachment kwargs."""
    if not detached:
        return {}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags} if flags else {}
    return {"start_new_session": True}


def pid_alive(pid: int | None) -> bool:
    """Return True if process ``pid`` currently exists (Windows + POSIX)."""
    if not pid or int(pid) <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) == 0:
                return False
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def kill_pid(pid: int | None, *, force: bool = False, group: bool = False) -> None:
    """Terminate or kill a process by PID across Windows and POSIX."""
    if not pid or int(pid) <= 0:
        return
    pid_i = int(pid)
    if os.name == "nt":
        PROCESS_TERMINATE = 0x0001
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid_i)
        if handle:
            try:
                kernel32.TerminateProcess(handle, 1)
            finally:
                kernel32.CloseHandle(handle)
        return
    sig = signal.SIGKILL if force else signal.SIGTERM
    if group:
        try:
            os.killpg(pid_i, sig)
            return
        except OSError:
            pass
    try:
        os.kill(pid_i, sig)
    except OSError:
        pass


_pid_is_alive = pid_alive


def _reclaim_stale_x11_display(display: int) -> None:
    """Remove stale /tmp/.X<n>-lock & socket when the owning Xvfb PID is dead."""
    lock = Path(f"/tmp/.X{display}-lock")
    sock = Path(f"/tmp/.X11-unix/X{display}")
    if lock.exists():
        try:
            raw = lock.read_text("utf-8", errors="ignore").strip()
            pid = int(raw.split()[0]) if raw else -1
        except (OSError, ValueError):
            pid = -1
        if pid > 0 and pid_alive(pid):
            return
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            return
    if not lock.exists() and sock.exists():
        try:
            st = sock.stat()
            if st.st_uid == os.getuid():
                sock.unlink(missing_ok=True)
        except OSError:
            pass


def find_free_display(start: int = 95, end: int = 400) -> int:
    for display in range(start, end):
        _reclaim_stale_x11_display(display)
        lock = Path(f"/tmp/.X{display}-lock")
        sock = Path(f"/tmp/.X11-unix/X{display}")
        if not lock.exists() and not sock.exists():
            return display
    raise RuntimeError("No free Xvfb display number available")


_find_free_display = find_free_display


@dataclass
class RunResult:
    exit_code: int | None
    matched_milestone: bool
    elapsed_seconds: float
    startup_log: Path
    unity_log: Path
    wine_log: Path
    screenshot: Path | None = None
    startup_lines: list[str] = field(default_factory=list)


@dataclass
class PlayerLaunchSpec:
    """Declarative specification for launching ``ArkStudioPlayer.exe`` under Wine."""

    wineprefix: Path
    runtime_dir: Path
    config_path: Path
    records_dir: Path
    unity_log: Path
    wine_log: Path
    dev_port: int | None = None
    headless: bool = True
    offscreen_gpu: bool = False
    window_size: tuple[int, int] = (1280, 720)
    renderer: str = "vulkan"
    lp_threads: int = 4
    pause_on_start: bool = True
    display: str | None = ":95"
    use_xvfb: bool = True
    use_virtual_desktop: bool = True
    software_gl: bool | None = None
    slot: str | None = None
    state_dir: Path | None = None
    detached: bool = False
    extra_player_args: tuple[str, ...] = ()


@dataclass
class PlayerProcessHandle:
    """Live process handle returned by ``WinePlayerRunner.spawn_player`` / ``spawn_player``."""

    wine_proc: subprocess.Popen
    xvfb_proc: subprocess.Popen | None
    wine_stderr_fh: IO[bytes] | None
    runner: WinePlayerRunner
    env: dict[str, str]
    display: str | None
    startup_log: Path
    unity_log: Path
    wine_log: Path
    cmd: list[str]

    def poll(self) -> int | None:
        return self.wine_proc.poll()

    def terminate(self, *, force_wineserver: bool = False, wait_timeout: float = 4.0) -> None:
        """Gracefully terminate Wine, wineserver, Xvfb, and close log file handles."""
        if self.wine_proc.poll() is None:
            try:
                self.wine_proc.terminate()
            except OSError:
                pass
            try:
                self.wine_proc.wait(timeout=max(0.1, float(wait_timeout)))
            except subprocess.TimeoutExpired:
                try:
                    self.wine_proc.kill()
                except OSError:
                    pass
                try:
                    self.wine_proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    pass
        self.runner.kill_wineserver(self.env, timeout=10.0, force=force_wineserver)
        if self.xvfb_proc is not None and self.xvfb_proc.poll() is None:
            self.xvfb_proc.terminate()
            try:
                self.xvfb_proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self.xvfb_proc.kill()
                self.xvfb_proc.wait(timeout=3.0)
        if self.wine_stderr_fh is not None:
            try:
                self.wine_stderr_fh.close()
            except OSError:
                pass
            self.wine_stderr_fh = None


def _is_exec(path: Path | None) -> bool:
    return bool(path is not None and path.is_file() and os.access(path, os.X_OK))


def discover_wine_runtime() -> tuple[str, str, Path | None]:
    """Resolve ``(wine_bin, wineserver_bin, dxmt_x64_dir)`` for the current platform.

    On macOS, automatically discovers the Wine + DXMT runtime bundled by
    ``LuMiSxh/Arknights-MacOS-Client`` (``~/Library/Application Support/com.lumisxh.arknights-client``),
    while honoring ``ARK_WINE_BIN`` / ``ARK_WINESERVER_BIN`` / ``ARK_DXMT_DIR`` overrides.
    """
    env_wine = os.environ.get("ARK_WINE_BIN", "").strip()
    env_ws = os.environ.get("ARK_WINESERVER_BIN", "").strip()
    env_dxmt = os.environ.get("ARK_DXMT_DIR", "").strip()

    wine_path: Path | None = None
    ws_path: Path | None = None
    dxmt_dir: Path | None = Path(env_dxmt).expanduser().resolve() if env_dxmt else None

    if env_wine:
        cand = Path(env_wine).expanduser()
        if _is_exec(cand):
            wine_path = cand.absolute()
        elif shutil.which(env_wine):
            wine_path = Path(shutil.which(env_wine)).absolute()
        else:
            raise RuntimeError(f"ARK_WINE_BIN is not executable: {env_wine}")

    if wine_path is None and sys.platform == "darwin":
        support_root = Path.home() / "Library/Application Support/com.lumisxh.arknights-client"
        runtime_roots: list[Path] = []
        sel_file = support_root / "runtime-selection.json"
        if sel_file.is_file():
            try:
                sel = json.loads(sel_file.read_text("utf-8"))
                arch = str(sel.get("selected") or "").strip()
                ver = str((sel.get("installed") or {}).get(arch) or "").strip()
                if arch and ver:
                    runtime_roots.append(support_root / "Runtimes" / f"{arch}-{ver}")
            except (OSError, ValueError):
                pass
        rt_parent = support_root / "Runtimes"
        if rt_parent.is_dir():
            for child in sorted(rt_parent.iterdir(), reverse=True):
                if child.is_dir() and not child.name.startswith(".") and child not in runtime_roots:
                    runtime_roots.append(child)

        for rt_root in runtime_roots:
            for bname in ("wine64", "wine"):
                cand = rt_root / "bin" / bname
                if _is_exec(cand):
                    wine_path = cand.absolute()
                    if ws_path is None and _is_exec(rt_root / "bin" / "wineserver"):
                        ws_path = (rt_root / "bin" / "wineserver").absolute()
                    if dxmt_dir is None:
                        dxmt_cand = rt_root / "DXMT" / "x64"
                        if dxmt_cand.is_dir():
                            dxmt_dir = dxmt_cand.resolve()
                    break
            if wine_path is not None:
                break

    if wine_path is None:
        found = shutil.which("wine64") or shutil.which("wine")
        if found:
            wine_path = Path(found).absolute()

    if wine_path is None:
        raise RuntimeError(
            "Neither wine64 nor wine found (checked ARK_WINE_BIN, Arknights Client macOS runtime, and PATH)"
        )

    if env_ws:
        cand = Path(env_ws).expanduser()
        ws_path = cand.absolute() if _is_exec(cand) else (Path(shutil.which(env_ws)).absolute() if shutil.which(env_ws) else None)
    if ws_path is None:
        sib = wine_path.with_name("wineserver")
        if _is_exec(sib):
            ws_path = sib
        elif shutil.which("wineserver"):
            ws_path = Path(shutil.which("wineserver")).absolute()

    if dxmt_dir is None and sys.platform == "darwin":
        cand = wine_path.parent.parent / "DXMT" / "x64"
        if cand.is_dir():
            dxmt_dir = cand.resolve()

    return str(wine_path), str(ws_path) if ws_path is not None else "wineserver", dxmt_dir


def _merge_dll_overrides(existing: str, additions: list[str]) -> str:
    parts = [p.strip() for p in existing.split(";") if p.strip()]
    existing_keys = {p.split("=", 1)[0].strip().lower() for p in parts if "=" in p}
    for item in additions:
        key = item.split("=", 1)[0].strip().lower()
        if key not in existing_keys:
            parts.append(item)
            existing_keys.add(key)
    return ";".join(parts)


class WinePlayerRunner:
    def __init__(self, wineprefix: Path, runtime_dir: Path):
        self.wineprefix = wineprefix.resolve()
        self.runtime_dir = runtime_dir.resolve()
        self.is_windows = sys.platform == "win32"
        self.is_macos = sys.platform == "darwin"
        self.ffmpeg_bin = shutil.which("ffmpeg")
        if self.is_windows:
            self.wine_bin = ""
            self.wineserver_bin = ""
            self.dxmt_dir = None
            self.is_arm64_fex = False
            self.xvfb_bin = None
            self.persistent_wineserver = False
            return
        self.wineprefix.mkdir(parents=True, exist_ok=True)
        self.wine_bin, self.wineserver_bin, self.dxmt_dir = discover_wine_runtime()
        wine_root = Path(self.wine_bin).parent.parent
        self.is_arm64_fex = self.is_macos and (
            "arm-" in str(self.wine_bin)
            or (wine_root / "lib" / "wine" / "aarch64-unix" / "libarm64ecfex.so").is_file()
        )
        self.xvfb_bin = None if self.is_macos else shutil.which("Xvfb")
        # On macOS, keep wineserver resident by default (1h idle TTL) to avoid repeated
        # wineboot startup overhead and wineboot progress popups between runs.
        pers_env = os.environ.get("ARK_WINE_PERSISTENT", "").strip().lower()
        if pers_env in ("0", "false", "no", "off"):
            self.persistent_wineserver = False
        elif pers_env in ("1", "true", "yes", "on"):
            self.persistent_wineserver = True
        else:
            self.persistent_wineserver = self.is_macos

    def _restart_stale_non_msync_wineserver(self, boot_env: dict[str, str]) -> None:
        """If an idle macOS wineserver for this prefix lacks WINEMSYNC=1, stop it before restarting."""
        if not self.is_macos or boot_env.get("WINEMSYNC") != "1":
            return
        prefix_token = f" WINEPREFIX={self.wineprefix} "
        try:
            res = subprocess.run(
                ["ps", "-Eww", "-U", str(os.getuid()), "-o", "pid=,command="],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            return
        if res.returncode != 0:
            return
        has_stale_server = False
        has_active_client = False
        my_pid = str(os.getpid())
        for raw_line in res.stdout.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) < 2 or parts[0] == my_pid:
                continue
            padded = f" {parts[1]} "
            if prefix_token not in padded:
                continue
            cmd_head = parts[1].split(" WINEPREFIX=", 1)[0]
            if (
                cmd_head.startswith(self.wineserver_bin)
                or "/wineserver " in f"{cmd_head} "
                or cmd_head == "wineserver"
                or cmd_head.startswith("wineserver ")
            ):
                if " WINEMSYNC=1 " not in padded:
                    has_stale_server = True
            elif any(tok in cmd_head.lower() for tok in ("wine", "arkstudioplayer", ".exe")):
                has_active_client = True
        if has_stale_server and not has_active_client:
            self.kill_wineserver(boot_env, timeout=10.0, force=True)
            self.wait_wineserver(boot_env, timeout=10.0)

    def ensure_persistent_wineserver(self, env: dict[str, str], persist_sec: int = 3600) -> None:
        """Start or refresh a background persistent wineserver with no GUI driver."""
        if self.is_windows or not self.persistent_wineserver:
            return
        boot_env = dict(env)
        if self.is_macos:
            boot_env.setdefault("WINEMSYNC", "1")
            boot_env["WINEDLLOVERRIDES"] = _merge_dll_overrides(
                boot_env.get("WINEDLLOVERRIDES", ""),
                ["winemac.drv=", "winecoreaudio.drv=", "mscoree=", "mshtml="],
            )
            self._restart_stale_non_msync_wineserver(boot_env)
        try:
            subprocess.run(
                [self.wineserver_bin, f"-p{max(60, int(persist_sec))}"],
                env=boot_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    def kill_wineserver(self, env: dict[str, str], timeout: float = 10.0, *, force: bool = False) -> None:
        if self.is_windows or (self.persistent_wineserver and not force):
            return
        try:
            subprocess.run(
                [self.wineserver_bin, "-k"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    def wait_wineserver(self, env: dict[str, str], timeout: float = 30.0) -> None:
        if self.is_windows:
            return
        try:
            subprocess.run(
                [self.wineserver_bin, "-w"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=timeout,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    def build_env(
        self,
        *,
        display: str | None,
        software_gl: bool = True,
        lp_threads: int = 4,
        renderer: str | None = None,
        headless: bool = False,
    ) -> dict[str, str]:
        """Build the player process environment for Windows native, macOS DXMT/Metal, or Linux Xvfb/Lavapipe."""
        env = os.environ.copy()
        if self.is_windows:
            return env
        env["WINEPREFIX"] = str(self.wineprefix)
        env["WINEARCH"] = "win64"
        wine_dir = str(Path(self.wine_bin).parent)
        cur_path = env.get("PATH", "")
        if wine_dir not in cur_path.split(os.pathsep):
            env["PATH"] = f"{wine_dir}{os.pathsep}{cur_path}" if cur_path else wine_dir

        if self.is_macos:
            env.pop("DISPLAY", None)
            env.setdefault("WINEDEBUG", "-all")
            env.setdefault("WINEMSYNC", "1")
            env.setdefault("MVK_CONFIG_LOG_LEVEL", "0")
            dxmt_cache = self.wineprefix / ".cache" / "dxmt"
            dxmt_cache.mkdir(parents=True, exist_ok=True)
            env.setdefault("DXMT_SHADER_CACHE", "1")
            env.setdefault("DXMT_SHADER_CACHE_PATH", str(dxmt_cache))
            env.setdefault("DXMT_LOG_LEVEL", "none")
            env.setdefault("DXMT_LOG_PATH", "none")
            if self.is_arm64_fex:
                env.setdefault("FEX_TSOENABLED", "1")
                env.setdefault("FEX_VECTORTSOENABLED", "1")
                env.setdefault("FEX_MEMCPYSETTSOENABLED", "1")
                env.setdefault("FEX_HALFBARRIERTSOENABLED", "0")
            overrides = [
                "d3d10core=n,b",
                "d3d11=n,b",
                "dxgi=n,b",
                "winemetal=b",
                "dcomp=",
                "mscoree=",
                "mshtml=",
            ]
            if headless:
                overrides.append("winecoreaudio.drv=")
                env["SDL_AUDIODRIVER"] = "dummy"
            else:
                env.setdefault("DXMT_CONFIG", "d3d11.preferredMaxFrameRate=60;")
            env["WINEDLLOVERRIDES"] = _merge_dll_overrides(env.get("WINEDLLOVERRIDES", ""), overrides)
            return env

        env.setdefault("WINEDEBUG", "-all,+err")

        wine_rt = Path(__file__).resolve().parents[3] / ".wt"
        wine_rt.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(wine_rt, 0o700)
        except OSError:
            pass
        env["XDG_RUNTIME_DIR"] = str(wine_rt)
        env.pop("TMPDIR", None)
        if software_gl:
            if renderer is not None:
                env["WINE_D3D_CONFIG"] = f"renderer={renderer}"
            else:
                env["WINE_D3D_CONFIG"] = env.get("WINE_D3D_CONFIG", "renderer=vulkan")
            lvp = Path("/usr/share/vulkan/icd.d/lvp_icd.json")
            if lvp.is_file():
                env.setdefault("VK_ICD_FILENAMES", str(lvp))
            env["LP_NUM_THREADS"] = str(max(1, int(lp_threads)))
            env["LIBGL_ALWAYS_SOFTWARE"] = "1"
            env["GALLIUM_DRIVER"] = "llvmpipe"
            shader_cache = self.runtime_dir.parent / "cache" / "mesa-shader-cache"
            if self.runtime_dir.parent.name == "runtimes":
                shader_cache = self.runtime_dir.parent.parent / "cache" / "mesa-shader-cache"
            shader_cache.mkdir(parents=True, exist_ok=True)
            env.setdefault("MESA_SHADER_CACHE_DISABLE", "false")
            env.setdefault("MESA_SHADER_CACHE_DIR", str(shader_cache))
        env["SDL_AUDIODRIVER"] = "dummy"
        if display is not None:
            env["DISPLAY"] = display
        else:
            env.pop("DISPLAY", None)
        return env

    # Compatibility alias until Wave 2-D migrates map_editor/squad_catalog.py
    _base_env = build_env

    def _sync_macos_dxmt_dlls(self) -> None:
        if not self.is_macos or self.dxmt_dir is None or not self.dxmt_dir.is_dir():
            return
        sys32 = self.wineprefix / "drive_c" / "windows" / "system32"
        if not sys32.is_dir():
            return
        for dll_name in ("d3d10core.dll", "d3d11.dll", "dxgi.dll"):
            src = self.dxmt_dir / dll_name
            dst = sys32 / dll_name
            if not src.is_file():
                continue
            try:
                if dst.is_file() and dst.stat().st_size == src.stat().st_size:
                    continue
                shutil.copy2(src, dst)
            except OSError:
                pass

    def _sync_macos_audio_driver(self, env: dict[str, str], *, enabled: bool) -> None:
        """Toggle HKCU\\Software\\Wine\\Drivers\\Audio once per state change on macOS.

        Setting Audio="" completely disables winecoreaudio.drv for headless/offscreen
        preview prefixes (zero CoreAudio device open, zero audio leak), while removing
        the override restores default CoreAudio for interactive play prefixes.
        """
        if not self.is_macos:
            return
        want = "enabled" if enabled else "disabled"
        marker = self.wineprefix / ".arkstudio-audio-state"
        try:
            if marker.is_file() and marker.read_text(encoding="utf-8").strip() == want:
                return
        except OSError:
            pass
        reg_env = dict(env)
        reg_env.setdefault("WINEMSYNC", "1")
        reg_env["WINEDLLOVERRIDES"] = _merge_dll_overrides(
            reg_env.get("WINEDLLOVERRIDES", ""),
            ["winemac.drv=", "winecoreaudio.drv=", "mscoree=", "mshtml="],
        )
        cmd = (
            [self.wine_bin, "reg", "delete", r"HKCU\Software\Wine\Drivers", "/v", "Audio", "/f"]
            if enabled
            else [
                self.wine_bin,
                "reg",
                "add",
                r"HKCU\Software\Wine\Drivers",
                "/v",
                "Audio",
                "/t",
                "REG_SZ",
                "/d",
                "",
                "/f",
            ]
        )
        try:
            res = subprocess.run(
                cmd,
                env=reg_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=30,
            )
            # `reg delete` exits 1 when the value is already absent (which already means enabled).
            if res.returncode == 0 or enabled:
                marker.write_text(f"{want}\n", encoding="utf-8")
        except (OSError, subprocess.SubprocessError):
            pass

    def _configure_macos_prefix_registry(self, env: dict[str, str], *, force: bool = False) -> None:
        """Apply Arknights Client.app macOS Wine registry defaults once per prefix."""
        if not self.is_macos:
            return
        marker = self.wineprefix / ".arkstudio-macos-reg-v1"
        if not force and marker.is_file():
            return
        reg_env = dict(env)
        reg_env.setdefault("WINEMSYNC", "1")
        reg_env["WINEDLLOVERRIDES"] = _merge_dll_overrides(
            reg_env.get("WINEDLLOVERRIDES", ""),
            ["winemac.drv=", "winecoreaudio.drv=", "mscoree=", "mshtml="],
        )
        reg_entries = (
            (r"HKCU\Software\Wine\DllOverrides", "d3d10core", "REG_SZ", "native,builtin"),
            (r"HKCU\Software\Wine\DllOverrides", "d3d11", "REG_SZ", "native,builtin"),
            (r"HKCU\Software\Wine\DllOverrides", "dxgi", "REG_SZ", "native,builtin"),
            (r"HKCU\Software\Wine\DllOverrides", "winemetal", "REG_SZ", "builtin"),
            (r"HKCU\Software\Wine\DllOverrides", "dcomp", "REG_SZ", ""),
            (r"HKCU\Software\Wine\DllOverrides", "mscoree", "REG_SZ", ""),
            (r"HKCU\Software\Wine\DllOverrides", "mshtml", "REG_SZ", ""),
            (r"HKCU\Software\Wine\Mac Driver", "RetinaMode", "REG_SZ", "n"),
            (r"HKCU\Software\Wine\Mac Driver", "UsePreciseScrolling", "REG_SZ", "n"),
            (r"HKCU\Software\Wine\Mac Driver", "LeftCommandIsCtrl", "REG_SZ", "y"),
            (r"HKCU\Software\Wine\Mac Driver", "RightCommandIsCtrl", "REG_SZ", "y"),
            (r"HKCU\Software\Wine\WineDbg", "ShowCrashDialog", "REG_DWORD", "0"),
        )
        reg_content = (
            "Windows Registry Editor Version 5.00\r\n"
            "\r\n"
            "[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]\r\n"
            '"d3d10core"="native,builtin"\r\n'
            '"d3d11"="native,builtin"\r\n'
            '"dxgi"="native,builtin"\r\n'
            '"winemetal"="builtin"\r\n'
            '"dcomp"=""\r\n'
            '"mscoree"=""\r\n'
            '"mshtml"=""\r\n'
            "\r\n"
            "[HKEY_CURRENT_USER\\Software\\Wine\\Mac Driver]\r\n"
            '"RetinaMode"="n"\r\n'
            '"UsePreciseScrolling"="n"\r\n'
            '"LeftCommandIsCtrl"="y"\r\n'
            '"RightCommandIsCtrl"="y"\r\n'
            "\r\n"
            "[HKEY_CURRENT_USER\\Software\\Wine\\WineDbg]\r\n"
            '"ShowCrashDialog"=dword:00000000\r\n'
        )
        ok = False
        tmp_reg = self.wineprefix / ".arkstudio-macos-reg.reg"
        try:
            tmp_reg.write_text(reg_content, encoding="utf-8")
            res = subprocess.run(
                [self.wine_bin, "reg", "import", to_wine_path(tmp_reg)],
                env=reg_env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=30,
            )
            ok = res.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        finally:
            try:
                tmp_reg.unlink(missing_ok=True)
            except OSError:
                pass
        if not ok:
            all_ok = True
            for reg_path, reg_k, reg_t, reg_v in reg_entries:
                try:
                    res = subprocess.run(
                        [self.wine_bin, "reg", "add", reg_path, "/v", reg_k, "/t", reg_t, "/d", reg_v, "/f"],
                        env=reg_env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        timeout=30,
                    )
                    if res.returncode != 0:
                        all_ok = False
                except (OSError, subprocess.SubprocessError):
                    all_ok = False
            ok = all_ok
        if ok:
            try:
                marker.write_text("v1\n", encoding="utf-8")
            except OSError:
                pass

    def ensure_prefix(self) -> None:
        if self.is_windows:
            return
        system_reg = self.wineprefix / "system.reg"
        if system_reg.is_file():
            self._sync_macos_dxmt_dlls()
            if self.is_macos:
                env = self.build_env(display=None, software_gl=False, headless=True)
                if self.persistent_wineserver:
                    self.ensure_persistent_wineserver(env)
                self._configure_macos_prefix_registry(env)
            return
        if self.is_macos:
            base_prefix = Path(__file__).resolve().parents[2] / "wineprefix"
            if (
                base_prefix.resolve() != self.wineprefix
                and (base_prefix / "system.reg").is_file()
                and not any(self.wineprefix.iterdir())
            ):
                try:
                    self.wineprefix.rmdir()
                    res = subprocess.run(
                        ["cp", "-cR", str(base_prefix), str(self.wineprefix)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        timeout=30,
                    )
                    if res.returncode == 0 and (self.wineprefix / "system.reg").is_file():
                        self._sync_macos_dxmt_dlls()
                        env = self.build_env(display=None, software_gl=False, headless=True)
                        if self.persistent_wineserver:
                            self.ensure_persistent_wineserver(env)
                        self._configure_macos_prefix_registry(env)
                        return
                except (OSError, subprocess.SubprocessError):
                    pass
                self.wineprefix.mkdir(parents=True, exist_ok=True)

        env = self.build_env(display=None, software_gl=False, headless=True)
        init_overrides = ["mscoree=", "mshtml="]
        if self.is_macos:
            init_overrides.extend(["winemac.drv=", "winecoreaudio.drv="])
        env["WINEDLLOVERRIDES"] = _merge_dll_overrides(env.get("WINEDLLOVERRIDES", ""), init_overrides)
        print("[wine] Initializing 64-bit WINEPREFIX...", flush=True)
        subprocess.run(
            [self.wine_bin, "wineboot", "--init"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=120,
        )
        self.wait_wineserver(env, timeout=30)
        if self.is_macos:
            self._sync_macos_dxmt_dlls()
            self._configure_macos_prefix_registry(env, force=True)
            self.wait_wineserver(env, timeout=30)
            if self.persistent_wineserver:
                self.ensure_persistent_wineserver(env)
            else:
                self.kill_wineserver(env, timeout=15, force=True)
        else:
            subprocess.run(
                [
                    self.wine_bin,
                    "reg",
                    "add",
                    r"HKCU\Software\Wine\Drivers",
                    "/v",
                    "Audio",
                    "/t",
                    "REG_SZ",
                    "/d",
                    "",
                    "/f",
                ],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=30,
            )
            self.kill_wineserver(env, timeout=15, force=True)
        print("[wine] WINEPREFIX ready:", self.wineprefix, flush=True)

    def spawn_player(self, spec: PlayerLaunchSpec) -> PlayerProcessHandle:
        """Spawn ``ArkStudioPlayer.exe`` (plus Xvfb on Linux when requested) and return a ``PlayerProcessHandle``."""
        self.ensure_prefix()
        spec.records_dir.mkdir(parents=True, exist_ok=True)
        spec.unity_log.parent.mkdir(parents=True, exist_ok=True)
        spec.wine_log.parent.mkdir(parents=True, exist_ok=True)

        startup_log = self.runtime_dir / "arkstudio-startup.log"
        if startup_log.exists():
            try:
                startup_log.unlink()
            except OSError:
                pass

        win_w = int(spec.window_size[0]) & ~1
        win_h = int(spec.window_size[1]) & ~1
        res_str = f"{win_w}x{win_h}"

        xvfb_proc: subprocess.Popen | None = None
        eff_display: str | None = spec.display
        eff_sw_gl = (not self.is_macos) if spec.software_gl is None else bool(spec.software_gl)

        if self.is_windows:
            eff_display = None
            env = self.build_env(display=None, software_gl=False, headless=spec.headless)
        elif self.is_macos:
            eff_display = None
            is_non_interactive = bool(spec.headless or spec.offscreen_gpu)
            env = self.build_env(
                display=None,
                software_gl=False,
                lp_threads=spec.lp_threads,
                renderer=None,
                headless=is_non_interactive,
            )
            self._sync_macos_audio_driver(env, enabled=not is_non_interactive)
        else:
            if spec.use_xvfb:
                lock_dir = spec.state_dir if spec.state_dir is not None else self.runtime_dir.parent
                lock_dir.mkdir(parents=True, exist_ok=True)
                disp_lock = lock_dir / "display.lock"
                with disp_lock.open("a+") as dlf:
                    lock_file(dlf)
                    try:
                        if not eff_display or eff_display == "auto":
                            if spec.slot:
                                disp_start = 100 + (zlib.crc32(str(spec.slot).encode("utf-8")) % 180)
                            else:
                                disp_start = 96 if spec.detached else 95
                            eff_display = f":{find_free_display(start=disp_start)}"
                        xvfb_proc = subprocess.Popen(
                            ["Xvfb", eff_display, "-screen", "0", f"{res_str}x24", "-nolisten", "tcp"],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            **detached_popen_kwargs(bool(spec.detached)),
                        )
                        time.sleep(0.35)
                    finally:
                        unlock_file(dlf)
            env = self.build_env(
                display=eff_display,
                software_gl=eff_sw_gl,
                lp_threads=spec.lp_threads,
                renderer=None if spec.headless else spec.renderer,
                headless=spec.headless,
            )

        # Provide a short symlink/junction alias for prepared resources so deeply nested
        # official AB paths (e.g. AutoChess sub-scenes, ~168 chars) stay strictly below
        # Windows MAX_PATH (260) on BOTH Wine and native Windows.
        try:
            inv_path = self.runtime_dir / "prepared-resources.json"
            if inv_path.is_file():
                import json as _json

                inv_data = _json.loads(inv_path.read_text(encoding="utf-8"))
                res_root = inv_data.get("resource_root")
                if isinstance(res_root, str) and res_root:
                    if not self.is_windows and len(res_root) >= 3 and res_root[1:3] in (":\\", ":/") and res_root[0].upper() == "Z":
                        res_root_p = Path(res_root[2:].replace("\\", "/"))
                    else:
                        res_root_p = Path(res_root.replace("\\", "/") if not self.is_windows else res_root)
                    if not res_root_p.is_absolute():
                        res_root_p = (self.runtime_dir / res_root_p).resolve()
                    if res_root_p.is_dir():
                        if not self.is_windows:
                            alias_link = self.wineprefix / "drive_c" / "arkres"
                            if alias_link.is_symlink():
                                if alias_link.resolve() != res_root_p.resolve():
                                    alias_link.unlink()
                                    alias_link.symlink_to(res_root_p)
                            elif not alias_link.exists():
                                alias_link.parent.mkdir(parents=True, exist_ok=True)
                                alias_link.symlink_to(res_root_p)
                            if alias_link.is_symlink():
                                env["ARK_UNITY_RESOURCE_ALIAS"] = r"C:\arkres"
                        elif len(str(res_root_p)) > 55 and not env.get("ARK_UNITY_RESOURCE_ALIAS"):
                            # Create an NTFS junction at the shortest writable anchor inside our workspace/state tree
                            candidates: list[Path] = []
                            env_alias_dir = os.environ.get("ARK_UNITY_ALIAS_DIR", "").strip()
                            if env_alias_dir:
                                candidates.append(Path(env_alias_dir) / "r")
                            # Walk up from runtime_dir toward workspace root (stay inside workspace/state tree, never root drive)
                            st_p = spec.state_dir.resolve() if spec.state_dir is not None else self.runtime_dir.parent.parent
                            if st_p.parent.parent != st_p.parent:
                                candidates.append(st_p.parent.parent / ".arkres")
                            candidates.append(st_p.parent / ".arkres")
                            candidates.append(st_p / "r")
                            for cand in candidates:
                                if len(str(cand)) >= len(str(res_root_p)):
                                    continue
                                try:
                                    if cand.exists() or cand.is_symlink():
                                        if cand.resolve() == res_root_p.resolve():
                                            env["ARK_UNITY_RESOURCE_ALIAS"] = str(cand)
                                            break
                                        subprocess.run(["cmd", "/c", "rmdir", str(cand)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                                    cand.parent.mkdir(parents=True, exist_ok=True)
                                    mk = subprocess.run(
                                        ["cmd", "/c", "mklink", "/J", str(cand), str(res_root_p)],
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,
                                        check=False,
                                    )
                                    if mk.returncode == 0 and cand.is_dir():
                                        env["ARK_UNITY_RESOURCE_ALIAS"] = str(cand)
                                        break
                                except OSError:
                                    continue
        except Exception:
            pass

        player_exe = self.runtime_dir / "ArkStudioPlayer.exe"
        player_args = [
            "--battle-config",
            to_wine_path(spec.config_path),
            "--records",
            to_wine_path(spec.records_dir),
            "-logFile",
            to_wine_path(spec.unity_log),
        ]
        if spec.dev_port is not None:
            player_args.extend(["--dev-port", str(int(spec.dev_port))])
        if spec.pause_on_start:
            player_args.append("--pause-on-start")
        if spec.extra_player_args:
            player_args.extend(spec.extra_player_args)

        if self.is_windows:
            if spec.headless:
                player_args.extend(["-batchmode", "-nographics"])
            elif spec.offscreen_gpu:
                player_args.extend([
                    "-batchmode",
                    "-screen-width",
                    str(win_w),
                    "-screen-height",
                    str(win_h),
                    "-screen-fullscreen",
                    "0",
                ])
            else:
                player_args.extend([
                    "-screen-width",
                    str(win_w),
                    "-screen-height",
                    str(win_h),
                    "-screen-fullscreen",
                    "0",
                ])
            cmd = [str(player_exe), *player_args]
        elif spec.headless:
            player_args.extend(["-batchmode", "-nographics"])
            cmd = [self.wine_bin, str(player_exe), *player_args]
        elif spec.offscreen_gpu:
            player_args.extend([
                "-batchmode",
                "-screen-width",
                str(win_w),
                "-screen-height",
                str(win_h),
                "-screen-fullscreen",
                "0",
            ])
            cmd = [self.wine_bin, str(player_exe), *player_args]
        elif self.is_macos:
            player_args.extend([
                "-screen-width",
                str(win_w),
                "-screen-height",
                str(win_h),
                "-screen-fullscreen",
                "0",
            ])
            cmd = [self.wine_bin, str(player_exe), *player_args]
        elif spec.use_virtual_desktop and spec.use_xvfb:
            player_args.extend(["-screen-width", str(win_w), "-screen-height", str(win_h)])
            cmd = [self.wine_bin, "explorer", f"/desktop=ArkStudio,{res_str}", str(player_exe), *player_args]
        else:
            player_args.extend(["-screen-width", str(win_w), "-screen-height", str(win_h)])
            cmd = [self.wine_bin, str(player_exe), *player_args]

        wine_stderr_fh: IO[bytes] | None = spec.wine_log.open("wb")
        try:
            wine_proc = subprocess.Popen(
                cmd,
                cwd=str(player_exe.parent),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=wine_stderr_fh,
                **detached_popen_kwargs(bool(spec.detached)),
            )
        except Exception:
            wine_stderr_fh.close()
            if xvfb_proc is not None and xvfb_proc.poll() is None:
                xvfb_proc.terminate()
            raise

        if spec.detached:
            wine_stderr_fh.close()
            wine_stderr_fh = None

        return PlayerProcessHandle(
            wine_proc=wine_proc,
            xvfb_proc=xvfb_proc,
            wine_stderr_fh=wine_stderr_fh,
            runner=self,
            env=env,
            display=eff_display,
            startup_log=startup_log,
            unity_log=spec.unity_log,
            wine_log=spec.wine_log,
            cmd=cmd,
        )

    def capture_screenshot(self, display: str, output_png: Path, resolution: str = "1280x720") -> bool:
        if not self.ffmpeg_bin:
            return False
        output_png.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            [
                self.ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "x11grab",
                "-video_size",
                resolution,
                "-i",
                display,
                "-vframes",
                "1",
                str(output_png),
            ],
            check=False,
            timeout=15,
        )
        return res.returncode == 0 and output_png.is_file() and output_png.stat().st_size > 0

    def run(
        self,
        args: list[str],
        *,
        log_dir: Path,
        stop_on_substrings: tuple[str, ...] = (),
        stop_on_file: Path | None = None,
        screenshot_path: Path | None = None,
        screenshot_delay_sec: float = 3.0,
        timeout_sec: float = 180.0,
        use_xvfb: bool = True,
        unity_extra_args: list[str] | None = None,
        resolution: str = "1280x720",
    ) -> RunResult:
        self.ensure_prefix()
        log_dir.mkdir(parents=True, exist_ok=True)
        startup_log = self.runtime_dir / "arkstudio-startup.log"
        if startup_log.exists():
            try:
                startup_log.unlink()
            except OSError:
                pass
        unity_log = log_dir / "unity-player.log"
        wine_log = log_dir / "wine-stderr.log"
        if unity_log.exists():
            unity_log.unlink()

        xvfb_proc = None
        display = None
        is_nographics = bool(unity_extra_args and "-nographics" in unity_extra_args)
        if use_xvfb and not self.is_macos and not self.is_windows:
            if not self.xvfb_bin:
                raise RuntimeError("Xvfb not found")
            disp_num = find_free_display()
            display = f":{disp_num}"
            xvfb_proc = subprocess.Popen(
                [
                    self.xvfb_bin,
                    display,
                    "-screen",
                    "0",
                    f"{resolution}x24",
                    "-ac",
                    "+extension",
                    "GLX",
                    "+render",
                    "-noreset",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.6)

        is_batchmode = bool(unity_extra_args and "-batchmode" in unity_extra_args)
        env = self.build_env(
            display=display,
            software_gl=(not self.is_macos and not self.is_windows),
            headless=(is_nographics or is_batchmode),
        )
        exe = self.runtime_dir / "ArkStudioPlayer.exe"
        if self.is_windows:
            prefix_cmd: list[str] = []
        elif not self.is_macos and use_xvfb and not is_nographics:
            prefix_cmd = [self.wine_bin, "explorer", f"/desktop=ArkStudio,{resolution}"]
        else:
            prefix_cmd = [self.wine_bin]
        cmd = [
            *prefix_cmd,
            str(exe),
            *args,
            "-logFile",
            to_wine_path(unity_log),
            *(unity_extra_args or []),
        ]
        if self.is_windows:
            mode_tag = "windows-headless" if (is_nographics or is_batchmode) else "windows-native"
        elif self.is_macos:
            mode_tag = "macos-headless" if is_nographics else "macos-dxmt"
        else:
            mode_tag = display or "no-xvfb"
        print(f"[player] Launching ({mode_tag}): {' '.join(cmd)}", flush=True)

        started = time.monotonic()
        matched = False
        shot_taken: Path | None = None
        seen_lines = 0
        all_lines: list[str] = []

        with wine_log.open("wb") as err_f:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.runtime_dir),
                env=env,
                stdout=err_f,
                stderr=subprocess.STDOUT,
                **detached_popen_kwargs(True),
            )
            try:
                while True:
                    elapsed = time.monotonic() - started
                    if startup_log.is_file():
                        text = startup_log.read_text("utf-8", errors="replace")
                        lines = text.splitlines()
                        if len(lines) > seen_lines:
                            for line in lines[seen_lines:]:
                                print(f"  [player] {line}", flush=True)
                                all_lines.append(line)
                            seen_lines = len(lines)

                    if stop_on_file is not None and stop_on_file.is_file() and stop_on_file.stat().st_size > 0:
                        matched = True
                    if not matched and stop_on_substrings:
                        for line in all_lines:
                            if any(tok in line for tok in stop_on_substrings):
                                matched = True
                                break

                    if matched:
                        if screenshot_path is not None and display is not None:
                            print(
                                f"[wine] Milestone reached at {elapsed:.1f}s; waiting {screenshot_delay_sec:.1f}s then grabbing screenshot...",
                                flush=True,
                            )
                            time.sleep(screenshot_delay_sec)
                            if self.capture_screenshot(display, screenshot_path, resolution):
                                shot_taken = screenshot_path
                                print(f"[wine] Saved screenshot: {screenshot_path}", flush=True)
                        break

                    if proc.poll() is not None:
                        break
                    if elapsed >= timeout_sec:
                        print(f"[wine] Timeout after {timeout_sec:.0f}s", flush=True)
                        break
                    time.sleep(0.25)
            finally:
                if proc.poll() is None:
                    if self.is_windows:
                        proc.terminate()
                        try:
                            proc.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5)
                    else:
                        kill_pid(proc.pid, force=False, group=True)
                        try:
                            proc.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            kill_pid(proc.pid, force=True, group=True)
                            proc.wait(timeout=5)
                self.kill_wineserver(env, timeout=10)
                if startup_log.is_file():
                    lines = startup_log.read_text("utf-8", errors="replace").splitlines()
                    if len(lines) > seen_lines:
                        for line in lines[seen_lines:]:
                            print(f"  [player] {line}", flush=True)
                            all_lines.append(line)
                if xvfb_proc is not None:
                    xvfb_proc.terminate()
                    try:
                        xvfb_proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        xvfb_proc.kill()

        return RunResult(
            exit_code=proc.returncode,
            matched_milestone=matched,
            elapsed_seconds=time.monotonic() - started,
            startup_log=startup_log,
            unity_log=unity_log,
            wine_log=wine_log,
            screenshot=shot_taken,
            startup_lines=all_lines,
        )


def spawn_player(spec: PlayerLaunchSpec) -> PlayerProcessHandle:
    """Convenience SSOT entry point to spawn ``ArkStudioPlayer.exe`` from a ``PlayerLaunchSpec``."""
    runner = WinePlayerRunner(spec.wineprefix, spec.runtime_dir)
    return runner.spawn_player(spec)


__all__ = [
    "PlayerLaunchSpec",
    "PlayerProcessHandle",
    "RunResult",
    "WinePlayerRunner",
    "_find_free_display",
    "detached_popen_kwargs",
    "discover_wine_runtime",
    "find_free_display",
    "kill_pid",
    "lock_file",
    "pid_alive",
    "spawn_player",
    "to_wine_path",
    "unlock_file",
]
