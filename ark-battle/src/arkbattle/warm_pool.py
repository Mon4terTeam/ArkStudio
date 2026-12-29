"""Persistent warm ArkStudioPlayer pool management & cross-platform orphan reaping."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import subprocess
import time
from typing import IO, Any

from arkbattle._runtime_bridge import DEPENDENCIES, STATE
from arkbattle.dev_channel import DevChannelClient, DevChannelError
from arkbattle.wine_runner import WinePlayerRunner, kill_pid, lock_file, pid_alive, unlock_file


@dataclass
class WarmPlayerRecord:
    key: str
    port: int
    display: str | None
    headless: bool
    offscreen_gpu: bool
    window_size: list[int]
    renderer: str
    lp_threads: int
    wine_pid: int
    xvfb_pid: int
    runtime_dir: str
    wineprefix: str
    log_dir: str
    unity_log: str
    startup_log: str
    exe_mtime_ns: int
    exe_size: int
    deployed_files: dict[str, str] = field(default_factory=dict)
    started_at: float = 0.0
    last_used: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> WarmPlayerRecord:
        return cls(
            key=str(raw.get("key") or ""),
            port=int(raw.get("port") or 0),
            display=raw.get("display"),
            headless=bool(raw.get("headless", True)),
            offscreen_gpu=bool(raw.get("offscreen_gpu", False)),
            window_size=[int(x) for x in (raw.get("window_size") or [1280, 720])[:2]],
            renderer=str(raw.get("renderer") or "vulkan"),
            lp_threads=int(raw.get("lp_threads") or 4),
            wine_pid=int(raw.get("wine_pid") or 0),
            xvfb_pid=int(raw.get("xvfb_pid") or 0),
            runtime_dir=str(raw.get("runtime_dir") or ""),
            wineprefix=str(raw.get("wineprefix") or ""),
            log_dir=str(raw.get("log_dir") or ""),
            unity_log=str(raw.get("unity_log") or ""),
            startup_log=str(raw.get("startup_log") or ""),
            exe_mtime_ns=int(raw.get("exe_mtime_ns") or 0),
            exe_size=int(raw.get("exe_size") or 0),
            deployed_files=dict(raw.get("deployed_files") or {}),
            started_at=float(raw.get("started_at") or 0.0),
            last_used=float(raw.get("last_used") or 0.0),
        )


@dataclass
class WarmLease:
    key: str
    meta_path: Path
    lock_fh: IO[str]
    record: WarmPlayerRecord | None = None

    def save(self) -> None:
        if self.record is not None:
            self.meta_path.write_text(
                json.dumps(self.record.to_dict(), ensure_ascii=False),
                encoding="utf-8",
            )

    def unlock(self) -> None:
        if self.lock_fh is not None:
            unlock_file(self.lock_fh)
            try:
                self.lock_fh.close()
            except OSError:
                pass


def probe_warm_player(port: int, *, timeout: float = 2.0) -> dict[str, Any] | None:
    """Probe a running warm player over DevChannel; returns status dict or ``None`` if unreachable/failed."""
    if not port:
        return None
    client = DevChannelClient(port=int(port), timeout=timeout)
    try:
        st_res = client.request({"cmd": "session_status"}, timeout=timeout)
    except (ConnectionError, OSError, TimeoutError, DevChannelError):
        return None
    finally:
        client.close()
    if str(st_res.get("state_name") or "").lower() == "failed":
        return None
    return st_res


def stop_warm_record(rec: WarmPlayerRecord | dict[str, Any], meta_path: Path | None = None) -> None:
    """Gracefully stop a persistent warm ArkStudioPlayer + Xvfb described by ``rec``."""
    data = rec.to_dict() if isinstance(rec, WarmPlayerRecord) else dict(rec)
    port = int(data.get("port") or 0)
    if port:
        client = DevChannelClient(port=port, timeout=2.0)
        try:
            client.request({"cmd": "quit"}, timeout=2.0)
        except (ConnectionError, OSError, TimeoutError, DevChannelError):
            pass
        finally:
            client.close()

    wine_pid = int(data.get("wine_pid") or 0)
    if pid_alive(wine_pid):
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and pid_alive(wine_pid):
            time.sleep(0.1)
        if pid_alive(wine_pid):
            kill_pid(wine_pid, force=False, group=True)
            time.sleep(0.4)
            if pid_alive(wine_pid):
                kill_pid(wine_pid, force=True, group=True)

    wineprefix = data.get("wineprefix")
    runtime_dir = data.get("runtime_dir")
    if wineprefix and runtime_dir:
        try:
            runner = WinePlayerRunner(Path(wineprefix), Path(runtime_dir))
            env = runner.build_env(display=data.get("display"), software_gl=False, headless=True)
            runner.kill_wineserver(env, timeout=8.0, force=True)
        except (OSError, RuntimeError):
            pass

    xvfb_pid = int(data.get("xvfb_pid") or 0)
    if pid_alive(xvfb_pid):
        kill_pid(xvfb_pid, force=False)
        time.sleep(0.2)
        if pid_alive(xvfb_pid):
            kill_pid(xvfb_pid, force=True)

    if meta_path is not None:
        try:
            meta_path.unlink(missing_ok=True)
        except OSError:
            pass


def acquire_warm_player(
    *,
    state: Path,
    key: str,
    offscreen_gpu: bool,
) -> tuple[WarmLease, WarmPlayerRecord | None]:
    """Acquire exclusive file lock for warm player ``key`` and probe any existing instance.

    Returns ``(lease, reusable_record_or_None)``. If an existing record is stale or
    unresponsive, it is torn down cleanly while still holding ``lease``.
    """
    warm_dir = Path(state).resolve() / "warm"
    warm_dir.mkdir(parents=True, exist_ok=True)
    meta_path = warm_dir / f"{key}.json"
    lock_fh = (warm_dir / f"{key}.lock").open("a+", encoding="utf-8")
    lock_file(lock_fh)
    lease = WarmLease(key=key, meta_path=meta_path, lock_fh=lock_fh)
    try:
        if meta_path.is_file():
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            rec = WarmPlayerRecord.from_dict(raw)
            src_exe = DEPENDENCIES / "player" / "ArkStudioPlayer.exe"
            cur_exe_stat = src_exe.stat() if src_exe.is_file() else None
            exe_match = (
                cur_exe_stat is not None
                and rec.exe_mtime_ns == cur_exe_stat.st_mtime_ns
                and rec.exe_size == cur_exe_stat.st_size
                and bool(rec.offscreen_gpu) == bool(offscreen_gpu)
            )
            if exe_match and probe_warm_player(rec.port, timeout=2.0) is not None:
                lease.record = rec
                return lease, rec
            stop_warm_record(rec, meta_path=meta_path)
        return lease, None
    except Exception:
        lease.unlock()
        raise


def release_warm_player(
    lease: WarmLease,
    *,
    deployed_files: dict[str, str],
    healthy: bool = True,
) -> None:
    """Persist updated deployed inventory on a healthy warm lease (or tear down if unhealthy) and unlock."""
    try:
        if lease.record is not None:
            if healthy:
                lease.record.deployed_files = dict(deployed_files)
                lease.record.last_used = time.time()
                lease.save()
            else:
                stop_warm_record(lease.record, meta_path=lease.meta_path)
    finally:
        lease.unlock()


def list_warm_players(state: Path = STATE) -> list[dict[str, Any]]:
    """Return status summaries for all persistent warm ArkStudioPlayer daemons."""
    warm_dir = Path(state).resolve() / "warm"
    if not warm_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for mp in sorted(warm_dir.glob("*.json")):
        try:
            rec = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        port = int(rec.get("port") or 0)
        status = probe_warm_player(port, timeout=1.5) if port else None
        out.append(
            {
                "key": rec.get("key") or mp.stem,
                "alive": status is not None,
                "port": port,
                "display": rec.get("display"),
                "headless": bool(rec.get("headless")),
                "window_size": rec.get("window_size"),
                "renderer": rec.get("renderer"),
                "wine_pid": rec.get("wine_pid"),
                "xvfb_pid": rec.get("xvfb_pid"),
                "deployed_files_count": len(rec.get("deployed_files") or {}),
                "status": status,
                "last_used": rec.get("last_used"),
            }
        )
    return out


def stop_warm_players(state: Path = STATE, key: str | None = None) -> list[str]:
    """Stop one (``key``) or all persistent warm ArkStudioPlayer daemons cleanly."""
    warm_dir = Path(state).resolve() / "warm"
    if not warm_dir.is_dir():
        return []
    targets = [warm_dir / f"{key}.json"] if key else sorted(warm_dir.glob("*.json"))
    stopped: list[str] = []
    for mp in targets:
        if not mp.is_file():
            continue
        try:
            rec = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = {}
        stop_warm_record(rec, meta_path=mp)
        stopped.append(rec.get("key") or mp.stem)
    return stopped


def reap_slot_orphans(slot: str, *, state: Path = STATE) -> list[int]:
    """Stop any warm player & lingering Wine/Xvfb processes tied to ``slot`` (Linux ``/proc`` + macOS ``ps``)."""
    displays_to_reap: set[str] = set()
    for wp in list_warm_players(state):
        wkey = str(wp.get("key") or "")
        if wkey == slot or wkey.startswith(f"{slot}-"):
            dpy = str(wp.get("display") or "").strip()
            if dpy.startswith(":"):
                displays_to_reap.add(dpy)
            stop_warm_players(state, key=wkey)

    marker = f"/runtimes/{slot}/"
    my_pid = os.getpid()
    pids_to_kill: list[int] = []

    def _matches_orphan(cmd_str: str) -> bool:
        if marker in cmd_str and ("ArkStudioPlayer" in cmd_str or "explorer" in cmd_str):
            return True
        if displays_to_reap and "Xvfb" in cmd_str:
            parts = cmd_str.split()
            if any(d in parts for d in displays_to_reap):
                return True
        return False

    if os.name == "nt":
        return []

    proc_root = Path("/proc")
    if proc_root.is_dir():
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == my_pid:
                continue
            try:
                raw_cmd = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if not raw_cmd:
                continue
            cmd_str = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if _matches_orphan(cmd_str):
                pids_to_kill.append(pid)
    else:
        try:
            res = subprocess.run(
                ["ps", "-axo", "pid=,command="],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout:
                for line in res.stdout.splitlines():
                    stripped = line.strip()
                    if not stripped:
                        continue
                    parts = stripped.split(None, 1)
                    if len(parts) < 2 or not parts[0].isdigit():
                        continue
                    pid = int(parts[0])
                    if pid == my_pid:
                        continue
                    if _matches_orphan(parts[1]):
                        pids_to_kill.append(pid)
        except (OSError, subprocess.SubprocessError):
            pass

    if not pids_to_kill:
        return []

    for pid in pids_to_kill:
        kill_pid(pid, force=False)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if not any(pid_alive(p) for p in pids_to_kill):
            break
        time.sleep(0.05)
    for pid in pids_to_kill:
        if pid_alive(pid):
            kill_pid(pid, force=True)
    return pids_to_kill


__all__ = [
    "WarmLease",
    "WarmPlayerRecord",
    "acquire_warm_player",
    "list_warm_players",
    "pid_alive",
    "probe_warm_player",
    "reap_slot_orphans",
    "release_warm_player",
    "stop_warm_players",
    "stop_warm_record",
]
