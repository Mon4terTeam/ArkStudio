"""Persistent interactive BattleSession SDK over BattleDevChannel TCP + XLua Lab runtime."""

from __future__ import annotations

from dataclasses import fields as dataclass_fields
import os
from pathlib import Path
import time
from typing import Any

from arkbattle._runtime_bridge import DEPENDENCIES, STATE, ResourceLayout
from arkbattle.dev_channel import DevChannelClient, DevChannelError, pick_free_port
from arkbattle.inspection import (
    render_ascii_map,
    render_range_ascii_map,
    summarize_enemy_timeline,
)
from arkbattle.lua_runtime import (
    LUA_RUNTIME_BOOTSTRAP,
    lua_bool,
    lua_list,
    lua_num,
    lua_str,
    lua_table,
)
from arkbattle.plan_runner import execute_battle_plan
from arkbattle.prepare import BattleSpec, prepare_battle_config
from arkbattle.warm_pool import (
    WarmLease,
    WarmPlayerRecord,
    acquire_warm_player,
    list_warm_players,
    release_warm_player,
    stop_warm_players,
    stop_warm_record,
)
from arkbattle.wine_runner import (
    PlayerLaunchSpec,
    PlayerProcessHandle,
    spawn_player,
    to_wine_path,
)

WINEPREFIX = STATE.parent / "wineprefix"

_BATTLE_SPEC_FIELDS = frozenset(f.name for f in dataclass_fields(BattleSpec))


def _default_lp_threads(headless: bool) -> int:
    return 2 if headless else max(4, min(24, os.cpu_count() or 8))


def _spec_from_kwargs(kwargs: dict[str, Any]) -> BattleSpec:
    return BattleSpec(**{k: v for k, v in kwargs.items() if k in _BATTLE_SPEC_FIELDS})


class BattleSession:
    """High-level interactive Arknights battle verification session.

    Use either:
      - ``with BattleSession.start(stage="7-18", challenge=True) as s:`` (manages Wine + Xvfb lifecycle)
      - ``s = BattleSession.connect(port=12345)`` (attaches to an already-running player)
    """

    def __init__(
        self,
        client: DevChannelClient,
        *,
        name_to_char_id: dict[str, str] | None = None,
        owned_handle: PlayerProcessHandle | None = None,
        display: str | None = None,
        headless: bool = True,
        window_size: tuple[int, int] = (1280, 720),
        renderer: str = "vulkan",
        lp_threads: int = 4,
        log_dir: Path | None = None,
        meta: dict[str, Any] | None = None,
        state_dir: Path = STATE,
        runtime_dir: Path | None = None,
        slot: str | None = None,
        deployed_files: dict[str, str] | None = None,
        warm_lease: WarmLease | None = None,
    ):
        self.client = client
        self.name_to_char_id: dict[str, str] = dict(name_to_char_id or {})
        self._owned_handle = owned_handle
        self.display = display
        self.headless = headless
        self.window_size = (int(window_size[0]), int(window_size[1]))
        self.renderer = str(renderer)
        self.lp_threads = int(lp_threads)
        self.log_dir = log_dir
        self.meta = dict(meta or {})
        self._state_dir = Path(state_dir).resolve()
        self._runtime_dir = Path(runtime_dir).resolve() if runtime_dir else None
        self._slot = slot
        self._deployed_files: dict[str, str] = dict(deployed_files or {})
        self._deployed_dep_atoms: set[tuple[Any, ...]] = set()
        self._dep_atoms_ready: bool = False
        self._warm_lease = warm_lease
        self._lab_loaded = False

    @property
    def process_handle(self) -> PlayerProcessHandle | None:
        return self._owned_handle

    def __enter__(self) -> BattleSession:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @classmethod
    def connect(
        cls,
        port: int,
        *,
        host: str = "127.0.0.1",
        name_to_char_id: dict[str, str] | None = None,
        display: str | None = None,
        headless: bool = True,
        window_size: tuple[int, int] = (1280, 720),
        renderer: str = "vulkan",
        lp_threads: int | None = None,
        log_dir: Path | None = None,
        ensure_lab: bool = True,
        meta: dict[str, Any] | None = None,
    ) -> BattleSession:
        win_w = int(window_size[0]) & ~1
        win_h = int(window_size[1]) & ~1
        eff_lp_threads = int(lp_threads) if lp_threads is not None else _default_lp_threads(headless)
        sess = cls(
            DevChannelClient(port=port, host=host),
            name_to_char_id=name_to_char_id,
            display=display,
            headless=headless,
            window_size=(win_w, win_h),
            renderer=renderer,
            lp_threads=eff_lp_threads,
            log_dir=log_dir,
            meta=meta,
        )
        if ensure_lab:
            sess.ensure_lab_runtime()
        return sess

    @classmethod
    def _prepare_battle_config(
        cls,
        *,
        spec: BattleSpec | None = None,
        state: Path = STATE,
        runtime_dir: Path | None = None,
        slot: str | None = None,
        incremental: bool = False,
        deployed_files: dict[str, str] | None = None,
        satisfied_dep_atoms: set[tuple[Any, ...]] | None = None,
        progress=lambda *a, **k: None,
        **battle_kwargs: Any,
    ) -> tuple[Path, dict[str, Any], dict[str, str], dict[str, Any]]:
        eff_spec = spec if spec is not None else _spec_from_kwargs(battle_kwargs)
        return prepare_battle_config(
            eff_spec,
            state=state,
            runtime_dir=runtime_dir,
            slot=slot,
            incremental=incremental,
            deployed_files=deployed_files,
            satisfied_dep_atoms=satisfied_dep_atoms,
            progress=progress,
        )

    @classmethod
    def start(
        cls,
        *,
        spec: BattleSpec | None = None,
        headless: bool = True,
        offscreen_gpu: bool = False,
        window_size: tuple[int, int] = (1280, 720),
        renderer: str = "vulkan",
        lp_threads: int | None = None,
        pause_on_start: bool = True,
        trace: bool = True,
        ensure_lab: bool = True,
        fast_cleanup: bool = False,
        port: int = 0,
        display: str = ":95",
        worker_slot: str | None = None,
        warm: bool = False,
        warm_key: str | None = None,
        timeout: float = 120.0,
        state: Path = STATE,
        progress=lambda *a, **k: None,
        **battle_kwargs: Any,
    ) -> BattleSession:
        eff_spec = spec if spec is not None else _spec_from_kwargs(battle_kwargs)
        unknown_kw = set(battle_kwargs) - _BATTLE_SPEC_FIELDS
        if unknown_kw:
            raise TypeError(f"BattleSession.start() got unexpected keyword argument(s): {sorted(unknown_kw)}")

        state = Path(state).resolve()
        slot = worker_slot if worker_slot is not None else (os.environ.get("ARK_BATTLE_SLOT") or None)
        if slot:
            slot = str(slot).strip().replace("/", "_")
        win_w = int(window_size[0]) & ~1
        win_h = int(window_size[1]) & ~1
        res_str = f"{win_w}x{win_h}"
        eff_lp_threads = int(lp_threads) if lp_threads is not None else _default_lp_threads(headless)

        eff_warm_key: str | None = None
        if warm:
            mode_tag = "headless" if headless else ("offscreen" if offscreen_gpu else "gui")
            eff_warm_key = (
                str(warm_key).strip().replace("/", "_")
                if warm_key
                else f"{slot or 'default'}-{mode_tag}-{res_str}-{renderer}"
            )
            if not slot:
                slot = f"warm-{eff_warm_key}"

        layout = ResourceLayout(state)
        runtime_dir = (state / "runtimes" / slot) if slot else layout.runtime
        wineprefix = (state.parent / "wineprefixes" / slot) if slot else WINEPREFIX
        if (slot or warm) and display == ":95":
            display = "auto"

        warm_lease: WarmLease | None = None
        if warm and eff_warm_key:
            warm_lease, reusable = acquire_warm_player(
                state=state,
                key=eff_warm_key,
                offscreen_gpu=offscreen_gpu,
            )
            if reusable is not None:
                progress(f"Reusing warm ArkStudioPlayer '{eff_warm_key}' on 127.0.0.1:{reusable.port}...")
                sess = cls(
                    DevChannelClient(port=reusable.port),
                    display=reusable.display,
                    headless=headless,
                    window_size=(win_w, win_h),
                    renderer=renderer,
                    lp_threads=eff_lp_threads,
                    log_dir=Path(reusable.log_dir) if reusable.log_dir else None,
                    meta={
                        "port": reusable.port,
                        "unity_log": reusable.unity_log,
                        "startup_log": reusable.startup_log,
                        "headless": headless,
                        "warm": True,
                    },
                    state_dir=state,
                    runtime_dir=runtime_dir,
                    slot=slot,
                    deployed_files=reusable.deployed_files,
                    warm_lease=warm_lease,
                )
                try:
                    sess.switch_battle(
                        spec=eff_spec,
                        pause_on_start=pause_on_start,
                        trace=trace,
                        ensure_lab=ensure_lab,
                        fast_cleanup=fast_cleanup,
                        timeout=timeout,
                        progress=progress,
                    )
                    reusable.deployed_files = dict(sess._deployed_files)
                    reusable.last_used = time.time()
                    warm_lease.save()
                    return sess
                except (ConnectionError, OSError, TimeoutError, DevChannelError, RuntimeError) as reuse_err:
                    progress(f"[warm] Incremental reuse failed ({reuse_err}); restarting warm player...")
                    sess.client.close()
                    stop_warm_record(reusable, meta_path=warm_lease.meta_path)
                    warm_lease.record = None

        try:
            config_path, prep_meta, name_to_id, stage_obj = prepare_battle_config(
                eff_spec,
                state=state,
                runtime_dir=runtime_dir,
                slot=slot,
                incremental=False,
                deployed_files=None,
                progress=progress,
            )

            tcp_port = int(port) if port else pick_free_port()
            records_dir = state / "records"
            stage_label = (stage_obj.get("code") or stage_obj.get("id") or "sandbox").replace("/", "_").replace("#", "_")
            log_dir = state / "logs" / f"session-{stage_label}-{tcp_port}"
            log_dir.mkdir(parents=True, exist_ok=True)
            unity_log = log_dir / "unity-player.log"
            wine_log = log_dir / "wine-stderr.log"

            mode_desc = "headless" if headless else ("offscreen-gpu" if offscreen_gpu else "GUI")
            progress(f"Starting interactive session on 127.0.0.1:{tcp_port} ({mode_desc}{', warm' if warm else ''})...")
            handle = spawn_player(
                PlayerLaunchSpec(
                    wineprefix=wineprefix,
                    runtime_dir=runtime_dir,
                    config_path=config_path,
                    records_dir=records_dir,
                    unity_log=unity_log,
                    wine_log=wine_log,
                    dev_port=tcp_port,
                    headless=headless,
                    offscreen_gpu=offscreen_gpu,
                    window_size=(win_w, win_h),
                    renderer=renderer,
                    lp_threads=eff_lp_threads,
                    pause_on_start=pause_on_start,
                    display=display,
                    use_xvfb=True,
                    use_virtual_desktop=True,
                    slot=slot,
                    state_dir=state,
                    detached=bool(warm),
                )
            )

            if warm and warm_lease is not None and eff_warm_key:
                src_exe = DEPENDENCIES / "player" / "ArkStudioPlayer.exe"
                player_exe = runtime_dir / "ArkStudioPlayer.exe"
                st_exe = src_exe.stat() if src_exe.is_file() else player_exe.stat()
                warm_lease.record = WarmPlayerRecord(
                    key=eff_warm_key,
                    port=tcp_port,
                    display=handle.display,
                    headless=headless,
                    offscreen_gpu=offscreen_gpu,
                    window_size=[win_w, win_h],
                    renderer=renderer,
                    lp_threads=eff_lp_threads,
                    wine_pid=handle.wine_proc.pid,
                    xvfb_pid=handle.xvfb_proc.pid if handle.xvfb_proc is not None else 0,
                    runtime_dir=str(runtime_dir),
                    wineprefix=str(wineprefix),
                    log_dir=str(log_dir),
                    unity_log=str(unity_log),
                    startup_log=str(handle.startup_log),
                    exe_mtime_ns=st_exe.st_mtime_ns,
                    exe_size=st_exe.st_size,
                    deployed_files=dict(prep_meta.get("deployed_files") or {}),
                    started_at=time.time(),
                    last_used=time.time(),
                )
                warm_lease.save()

            sess = cls(
                DevChannelClient(port=tcp_port),
                name_to_char_id=name_to_id,
                owned_handle=None if warm else handle,
                display=handle.display,
                headless=headless,
                window_size=(win_w, win_h),
                renderer=renderer,
                lp_threads=eff_lp_threads,
                log_dir=log_dir,
                state_dir=state,
                runtime_dir=runtime_dir,
                slot=slot,
                deployed_files=prep_meta.get("deployed_files") or {},
                warm_lease=warm_lease if warm else None,
                meta={
                    "port": tcp_port,
                    "stage": stage_obj,
                    "config_path": str(config_path),
                    "unity_log": str(unity_log),
                    "startup_log": str(handle.startup_log),
                    "headless": headless,
                    "warm": warm,
                    "warm_reused": False,
                    "name_to_char_id": name_to_id,
                    **{k: v for k, v in prep_meta.items() if k not in ("deployed_files", "dep_atoms")},
                },
            )
            if prep_meta.get("dep_atoms") is not None:
                sess._deployed_dep_atoms = set(prep_meta["dep_atoms"])
                sess._dep_atoms_ready = True

            try:
                sess._wait_until_ready(
                    startup_log=handle.startup_log,
                    handle=handle,
                    pause_on_start=pause_on_start,
                    timeout=timeout,
                )
                if ensure_lab:
                    sess.ensure_lab_runtime()
                    if eff_spec.skip_avg:
                        sess.skip_avg(True)
                if trace:
                    sess.trace_config(enabled=True)
                return sess
            except Exception:
                if warm and warm_lease is not None and warm_lease.record is not None:
                    stop_warm_record(warm_lease.record, meta_path=warm_lease.meta_path)
                    warm_lease.record = None
                    sess._warm_lease = None
                sess.close()
                raise
        except Exception:
            if warm_lease is not None:
                warm_lease.unlock()
            raise

    def _wait_until_ready(
        self,
        *,
        startup_log: Path,
        handle: PlayerProcessHandle,
        pause_on_start: bool,
        timeout: float,
    ) -> None:
        deadline = time.monotonic() + timeout
        tcp_up = False
        while time.monotonic() < deadline:
            if startup_log.is_file():
                text = startup_log.read_text("utf-8", errors="replace")
                for err_tok in ("battle_error=", "startup_error=", "host_error="):
                    if err_tok in text:
                        for line in text.splitlines():
                            if err_tok in line:
                                raise RuntimeError(f"Player failed during startup: {line}")
                if "dev_channel=tcp" in text:
                    tcp_up = True
            rc = handle.poll()
            if rc is not None and not tcp_up:
                raise RuntimeError(f"Player exited early with code {rc}")
            if not tcp_up and handle.unity_log.is_file():
                try:
                    utext = handle.unity_log.read_text("utf-8", errors="ignore")
                    if "DX11 could not switch resolution" in utext:
                        raise RuntimeError(
                            "Unity DX11 无法在当前无显示器的非交互会话（如 Windows SSH Session 0）中创建图形渲染窗口；"
                            "请在本地 Windows 桌面终端运行图形预览/试玩，或在无头环境下使用 headless=True。"
                        )
                except OSError:
                    pass
            if tcp_up:
                try:
                    st = self.state()
                    if st.get("is_playing") and (not pause_on_start or st.get("paused")):
                        return
                except (ConnectionError, OSError, DevChannelError):
                    pass
            time.sleep(0.02)
        raise TimeoutError(f"Timed out after {timeout}s waiting for battle session to start")

    def session_status(self) -> dict[str, Any]:
        """Return Player-level session lifecycle state (`environment_ready`, `running`, `cleaning`, ...)."""
        return self.client.request({"cmd": "session_status"})

    def end_battle(
        self,
        *,
        wait: bool = True,
        fast_cleanup: bool = False,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """End the active battle and return the warm ArkStudioPlayer to ``environment_ready``."""
        req: dict[str, Any] = {"cmd": "end_battle"}
        if fast_cleanup:
            req["fast_cleanup"] = True
        res = self.client.request(req)
        if not wait:
            return res
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = self.session_status()
            sname = str(st.get("state_name") or "")
            if sname in ("EnvironmentReady", "environment_ready"):
                return st
            if sname in ("Failed", "failed"):
                raise RuntimeError(f"Player entered failed state during end_battle: {st.get('error')}")
            time.sleep(0.002)
        raise TimeoutError(f"Timed out after {timeout}s waiting for environment_ready")

    def extend_resources(self, delta_path: str | Path) -> dict[str, Any]:
        """Hot-extend the warm player's AB persistent inventory using an ``arkstudio-resource-delta-v1`` file."""
        return self.client.request({"cmd": "extend_resources", "record": to_wine_path(delta_path)})

    def start_battle(
        self,
        config_path: str | Path,
        *,
        pause_on_start: bool = True,
        fast_opening: bool = False,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        """Start a new battle session inside this already-warm ArkStudioPlayer process."""
        req: dict[str, Any] = {
            "cmd": "start_battle",
            "config": to_wine_path(config_path),
            "pause_on_start": bool(pause_on_start),
        }
        if fast_opening:
            req["fast_opening"] = True
        res = self.client.request(req)
        target_session = int(res.get("session") or 0)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ss = self.session_status()
            sname = str(ss.get("state_name") or "")
            if sname in ("Failed", "failed"):
                raise RuntimeError(f"Warm battle start failed: {ss.get('error') or ss.get('request_error')}")
            if sname in ("Running", "running") and int(ss.get("session") or 0) >= target_session:
                try:
                    st = self.state()
                    if st.get("is_playing") and (not pause_on_start or st.get("paused")):
                        return st
                except (ConnectionError, OSError, DevChannelError):
                    pass
            time.sleep(0.002)
        raise TimeoutError(f"Timed out after {timeout}s waiting for warm battle session {target_session} to play")

    def switch_battle(
        self,
        *,
        spec: BattleSpec | None = None,
        pause_on_start: bool = True,
        trace: bool = True,
        ensure_lab: bool = True,
        fast_cleanup: bool = False,
        timeout: float = 60.0,
        progress=lambda *a, **k: None,
        **battle_kwargs: Any,
    ) -> dict[str, Any]:
        """Hot-switch this live ArkStudioPlayer to a completely new battle (reusing Wine/Unity/shaders)."""
        eff_spec = spec if spec is not None else _spec_from_kwargs(battle_kwargs)
        unknown_kw = set(battle_kwargs) - _BATTLE_SPEC_FIELDS
        if unknown_kw:
            raise TypeError(f"switch_battle() got unexpected keyword argument(s): {sorted(unknown_kw)}")

        t0 = time.monotonic()
        ss = self.session_status()
        t_end0 = time.monotonic()
        if str(ss.get("state_name") or "") not in ("EnvironmentReady", "environment_ready"):
            self.end_battle(wait=True, fast_cleanup=fast_cleanup, timeout=timeout)
        end_ms = round((time.monotonic() - t_end0) * 1000.0, 1)

        t_prep0 = time.monotonic()
        config_path, prep_meta, name_to_id, stage_obj = prepare_battle_config(
            eff_spec,
            state=self._state_dir,
            runtime_dir=self._runtime_dir,
            slot=self._slot,
            incremental=True,
            deployed_files=self._deployed_files,
            satisfied_dep_atoms=self._deployed_dep_atoms if self._dep_atoms_ready else None,
            progress=progress,
        )
        prepare_ms = round((time.monotonic() - t_prep0) * 1000.0, 1)

        t_ext0 = time.monotonic()
        if prep_meta.get("delta_path"):
            self.extend_resources(prep_meta["delta_path"])
        extend_ms = round((time.monotonic() - t_ext0) * 1000.0, 1)

        self._deployed_files = dict(prep_meta.get("deployed_files") or self._deployed_files)
        if prep_meta.get("dep_atoms") is not None:
            self._deployed_dep_atoms |= set(prep_meta["dep_atoms"])
            self._dep_atoms_ready = True
        self.name_to_char_id = name_to_id

        t_start0 = time.monotonic()
        st = self.start_battle(
            config_path,
            pause_on_start=pause_on_start,
            fast_opening=eff_spec.fast_opening,
            timeout=timeout,
        )
        start_ms = round((time.monotonic() - t_start0) * 1000.0, 1)

        t_lab0 = time.monotonic()
        self._lab_loaded = False
        if ensure_lab:
            self.ensure_lab_runtime()
            if eff_spec.skip_avg:
                self.skip_avg(True)
        if trace:
            self.trace_config(enabled=True)
        lab_ms = round((time.monotonic() - t_lab0) * 1000.0, 1)

        total_ms = round((time.monotonic() - t0) * 1000.0, 1)
        elapsed = round(total_ms / 1000.0, 2)
        timings_ms = {
            "end": end_ms,
            "prepare": prepare_ms,
            "extend": extend_ms,
            "start": start_ms,
            "lab": lab_ms,
            "total": total_ms,
        }
        self.meta.update(
            {
                "stage": stage_obj,
                "config_path": str(config_path),
                "name_to_char_id": name_to_id,
                "warm_reused": True,
                "switch_sec": elapsed,
                "switch_timings_ms": timings_ms,
                "fast_cache_hit": bool(prep_meta.get("fast_cache_hit", False)),
                "new_files": prep_meta.get("new_files", 0),
            }
        )
        return {
            "state": st,
            "switch_sec": elapsed,
            "timings_ms": timings_ms,
            "fast_cache_hit": bool(prep_meta.get("fast_cache_hit", False)),
            "new_files": prep_meta.get("new_files", 0),
        }

    def close(self) -> None:
        if self._warm_lease is not None:
            lease = self._warm_lease
            self._warm_lease = None
            healthy = True
            try:
                self.end_battle(wait=True, timeout=20.0)
            except (ConnectionError, OSError, TimeoutError, DevChannelError, RuntimeError):
                healthy = False
            finally:
                self.client.close()
                release_warm_player(lease, deployed_files=self._deployed_files, healthy=healthy)
            return

        try:
            self.client.request({"cmd": "quit"}, timeout=3.0)
        except (ConnectionError, OSError, TimeoutError, DevChannelError):
            pass
        self.client.close()
        if self._owned_handle is not None:
            self._owned_handle.terminate()
            self._owned_handle = None

    # ---- Helpers ----
    def resolve_char_id(self, char_or_name: str | None) -> str | None:
        if char_or_name is None:
            return None
        s = str(char_or_name).strip()
        return self.name_to_char_id.get(s, s)

    def ensure_lab_runtime(self) -> dict[str, Any]:
        if self._lab_loaded:
            return {"loaded": True}
        res = self.lua_eval(LUA_RUNTIME_BOOTSTRAP, raw_json=True)
        self._lab_loaded = True
        return res

    # ---- Core Native DevChannel Commands ----
    def state(self) -> dict[str, Any]:
        return self.client.request({"cmd": "state"})

    def map(self, *, with_ascii: bool = True) -> dict[str, Any]:
        res = self.client.request({"cmd": "map"})
        if with_ascii:
            res["ascii"] = render_ascii_map(res)
        return res

    def diagnostics(self, *, after: int = 0) -> dict[str, Any]:
        return self.client.request({"cmd": "diagnostics", "after": int(after)})

    def pause(self) -> dict[str, Any]:
        return self.client.request({"cmd": "pause"})

    def resume(self) -> dict[str, Any]:
        return self.client.request({"cmd": "resume"})

    def speed(self, level: str = "fast") -> dict[str, Any]:
        return self.client.request({"cmd": "speed", "level": level})

    def time_scale(self, scale: float) -> dict[str, Any]:
        return self.client.request({"cmd": "time_scale", "scale": float(scale)})

    def set_capture_delta_time(
        self,
        delta_time: float | None = None,
        *,
        use_fixed_dt: bool = False,
    ) -> dict[str, Any]:
        """Lock UnityEngine.Time.captureDeltaTime to a fixed step (or 0.0 to restore wall-clock)."""
        if use_fixed_dt:
            return self.client.request({"cmd": "capture_delta_time", "use_fixed_dt": True})
        return self.client.request(
            {"cmd": "capture_delta_time", "delta_time": float(0.0 if delta_time is None else delta_time)}
        )

    def step(
        self,
        *,
        frames: int | None = None,
        to_frame: int | None = None,
        seconds: float | None = None,
        mode: str = "fast",
        include_trace: bool = True,
        trace_limit: int = 200,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        """Advance deterministic battle simulation strictly by integer logical frames (30 fps)."""
        specified = sum(x is not None for x in (frames, to_frame, seconds))
        if specified != 1:
            raise ValueError("step() requires exactly one of frames=, to_frame=, or seconds=")
        if seconds is not None:
            frames = max(1, int(round(float(seconds) * 30.0)))

        before_seq = 0
        if include_trace and self._lab_loaded:
            before_seq = int(self.trace_read(after_seq=0, limit=0).get("latest_seq", 0))

        req: dict[str, Any] = {"cmd": "step", "mode": mode}
        if frames is not None:
            req["frames"] = int(frames)
        else:
            req["to_frame"] = int(to_frame)
        if mode == "fast":
            req["sync"] = True

        t0 = time.monotonic()
        step_ack = self.client.request(req)
        deadline = t0 + timeout
        final_state: dict[str, Any] | None = None
        if not step_ack.get("stepping", True):
            embedded_state = step_ack.get("state")
            if isinstance(embedded_state, dict) and embedded_state.get("ok"):
                final_state = embedded_state
            else:
                final_state = self.state()
        else:
            while time.monotonic() < deadline:
                st = self.state()
                if not st.get("stepping") or not st.get("is_playing"):
                    final_state = st
                    break
                time.sleep(0.01)
        if final_state is None:
            raise TimeoutError(f"step() timed out after {timeout}s (ack={step_ack})")

        wall = time.monotonic() - t0
        start_f = int(step_ack.get("start_frame") or 0)
        end_f = int(final_state.get("frame") or 0)
        advanced = max(0, end_f - start_f)
        out: dict[str, Any] = {
            "mode": step_ack.get("mode", mode),
            "start_frame": start_f,
            "target_frame": step_ack.get("target_frame"),
            "end_frame": end_f,
            "advanced_frames": advanced,
            "elapsed_seconds": final_state.get("elapsed_seconds"),
            "wall_seconds": round(wall, 3),
            "effective_fps": round(advanced / wall, 1) if wall > 0.001 else None,
            "effective_speed_x": round((advanced / 30.0) / wall, 1) if wall > 0.001 else None,
            "state": final_state,
        }
        if include_trace and self._lab_loaded:
            tr = self.trace_read(after_seq=before_seq, limit=trace_limit)
            out["trace_delta"] = tr.get("events", [])
            out["trace_latest_seq"] = tr.get("latest_seq", before_seq)
        return out

    def step_to(
        self,
        target_frame: int,
        *,
        mode: str = "fast",
        include_trace: bool = True,
        trace_limit: int = 200,
    ) -> dict[str, Any]:
        return self.step(
            to_frame=int(target_frame),
            mode=mode,
            include_trace=include_trace,
            trace_limit=trace_limit,
        )

    def _maybe_commit_player_op(self, res: dict[str, Any], *, commit: bool) -> dict[str, Any]:
        if commit:
            if "paused" in res:
                should_commit = bool(res.get("paused")) and int(res.get("pending_ops", 0)) > 0
            else:
                st = self.state()
                should_commit = bool(st.get("paused")) and int(st.get("pending_ops", 0)) > 0
            if should_commit:
                stepped = self.step(frames=1, mode="fast", include_trace=False)
                res["committed_frame"] = stepped.get("end_frame")
        return res

    def deploy(
        self,
        char: str | int,
        row: int,
        col: int,
        direction: str = "right",
        *,
        commit: bool = True,
    ) -> dict[str, Any]:
        req: dict[str, Any] = {
            "cmd": "deploy",
            "row": int(row),
            "col": int(col),
            "direction": direction.lower(),
        }
        if isinstance(char, int):
            req["card_uid"] = char
        else:
            req["char_id"] = self.resolve_char_id(char)
        return self._maybe_commit_player_op(self.client.request(req), commit=commit)

    def skill(self, unit: str | int, *, extra: str = "", commit: bool = True) -> dict[str, Any]:
        req: dict[str, Any] = {"cmd": "skill", "extra": extra}
        if isinstance(unit, int):
            req["unit_uid"] = unit
        else:
            req["char_id"] = self.resolve_char_id(unit)
        return self._maybe_commit_player_op(self.client.request(req), commit=commit)

    def withdraw(self, unit: str | int, *, commit: bool = True) -> dict[str, Any]:
        req: dict[str, Any] = {"cmd": "withdraw"}
        if isinstance(unit, int):
            req["unit_uid"] = unit
        else:
            req["char_id"] = self.resolve_char_id(unit)
        return self._maybe_commit_player_op(self.client.request(req), commit=commit)

    # ---- XLua Eval, Deep Inspection, Tracer & Lab Shortcuts ----
    def lua_eval(self, code: str, *, raw_json: bool = False) -> Any:
        resp = self.client.request({"cmd": "lua_eval", "code": code, "raw_json": bool(raw_json)})
        return resp.get("data") if raw_json else resp.get("result")

    def _split_target(self, target: str | int) -> tuple[int | None, str | None]:
        if isinstance(target, int):
            return target, None
        return None, self.resolve_char_id(target)

    def unit_detail(
        self,
        target: str | int,
        *,
        side: str | None = None,
        include_finished_buffs: bool = False,
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.inspect_unit({lua_num(uid)}, {lua_str(ident)}, "
            f"{lua_str(side)}, {lua_bool(include_finished_buffs)})",
            raw_json=True,
        )

    def attr_breakdown(
        self,
        target: str | int,
        *,
        attrs: list[str] | None = None,
        side: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.attr_breakdown({lua_num(uid)}, {lua_str(ident)}, "
            f"{lua_str(side)}, {lua_list(attrs)})",
            raw_json=True,
        )

    def global_buffs(self) -> dict[str, Any]:
        self.ensure_lab_runtime()
        return self.lua_eval("return __ark_lab.global_buffs()", raw_json=True)

    def buildable_tiles(
        self,
        card: str | int,
        *,
        check_host: bool = True,
        spawn_manually: bool = True,
        ignore_advanced: bool = False,
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        card_uid, char_id = self._split_target(card)
        return self.lua_eval(
            f"return __ark_lab.check_buildable_tiles({lua_num(card_uid)}, {lua_str(char_id)}, "
            f"{lua_bool(check_host)}, {lua_bool(spawn_manually)}, {lua_bool(ignore_advanced)})",
            raw_json=True,
        )

    def unit_range(
        self,
        target: str | int,
        *,
        side: str | None = None,
        with_ascii: bool = True,
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        res = self.lua_eval(
            f"return __ark_lab.unit_range({lua_num(uid)}, {lua_str(ident)}, {lua_str(side)})",
            raw_json=True,
        )
        if with_ascii:
            res["ascii"] = render_range_ascii_map(self.map(with_ascii=False), res, self.state())
        return res

    def enemy_timeline(self, *, trace_limit: int = 6000) -> list[dict[str, Any]]:
        fl = self.read_all_frame_log(page_size=120)
        tr = self.trace_read(after_seq=0, limit=trace_limit).get("events", [])
        return summarize_enemy_timeline(tr, fl)

    def trace_config(self, *, enabled: bool = True, kinds: dict[str, bool] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"cmd": "trace_set", "enabled": bool(enabled)}
        if kinds:
            for k, v in kinds.items():
                payload[str(k)] = bool(v)
        return self.client.request(payload)

    def trace_read(self, *, after_seq: int = 0, kind: str | None = None, limit: int = 200) -> dict[str, Any]:
        payload: dict[str, Any] = {"cmd": "trace_read", "after_seq": int(after_seq), "limit": int(limit)}
        if kind:
            payload["kind"] = str(kind)
        return self.client.request(payload).get("data") or {}

    def trace_clear(self) -> dict[str, Any]:
        return self.client.request({"cmd": "trace_clear"})

    def frame_recorder(self, enabled: bool = True, *, clear: bool = False) -> dict[str, Any]:
        return self.client.request({"cmd": "frame_log_set", "enabled": bool(enabled), "clear": bool(clear)})

    def read_frame_log(self, *, after_frame: int = -1, limit: int = 120) -> dict[str, Any]:
        resp = self.client.request({"cmd": "frame_log_read", "after_frame": int(after_frame), "limit": int(limit)})
        return resp.get("data") or {}

    def read_all_frame_log(self, *, page_size: int = 120) -> list[dict[str, Any]]:
        all_rows: list[dict[str, Any]] = []
        cursor = -1
        while True:
            page = self.read_frame_log(after_frame=cursor, limit=page_size)
            rows = page.get("frames", [])
            if not rows:
                break
            all_rows.extend(rows)
            cursor = int(page["last_frame"])
            if cursor >= int(page.get("latest_frame", -1)):
                break
        return all_rows

    def skip_avg(self, enabled: bool = True) -> dict[str, Any]:
        self.ensure_lab_runtime()
        return self.lua_eval(f"return __ark_lab.set_skip_avg({lua_bool(enabled)})", raw_json=True)

    def set_cost(self, cost: int) -> dict[str, Any]:
        self.ensure_lab_runtime()
        return self.lua_eval(f"return __ark_lab.set_cost({lua_num(int(cost))})", raw_json=True)

    def set_sp(self, target: str | int, sp: float | None = None) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.set_sp({lua_num(uid)}, {lua_str(ident)}, {lua_num(sp)})",
            raw_json=True,
        )

    def set_hp(self, target: str | int, hp: float, *, side: str | None = None) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.set_hp({lua_num(uid)}, {lua_str(ident)}, {lua_num(hp)}, {lua_str(side)})",
            raw_json=True,
        )

    def kill(
        self,
        target: str | int,
        *,
        side: str | None = None,
        skip_reborn: bool = False,
        mode: str = "hp_zero",
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.kill({lua_num(uid)}, {lua_str(ident)}, {lua_str(side)}, "
            f"{lua_bool(skip_reborn)}, {lua_str(mode)})",
            raw_json=True,
        )

    def set_god_mode(self, target: str | int, enabled: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {"cmd": "god_mode", "enabled": bool(enabled)}
        if isinstance(target, int):
            payload["unit_uid"] = int(target)
        else:
            payload["char_id"] = self.resolve_char_id(target)
        return self.client.request(payload)

    def add_buff(
        self,
        target: str | int,
        buff_key: str,
        *,
        blackboard: dict[str, Any] | None = None,
        side: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.add_buff({lua_num(uid)}, {lua_str(ident)}, {lua_str(buff_key)}, "
            f"{lua_str(side)}, {lua_table(blackboard)})",
            raw_json=True,
        )

    def remove_buff(self, target: str | int, buff_key: str, *, side: str | None = None) -> dict[str, Any]:
        self.ensure_lab_runtime()
        uid, ident = self._split_target(target)
        return self.lua_eval(
            f"return __ark_lab.remove_buff({lua_num(uid)}, {lua_str(ident)}, {lua_str(buff_key)}, {lua_str(side)})",
            raw_json=True,
        )

    def spawn_enemy(self, enemy_id: str, *, route_index: int = 0, level: int = 0) -> dict[str, Any]:
        self.ensure_lab_runtime()
        return self.lua_eval(
            f"return __ark_lab.spawn_enemy({lua_str(enemy_id)}, {lua_num(int(route_index))}, {lua_num(int(level))})",
            raw_json=True,
        )

    def run_plan(
        self,
        ops_by_frame: dict[int, list[Any]],
        *,
        stop_frame: int,
        mode: str = "fast",
        trace_limit: int = 6000,
    ) -> dict[str, Any]:
        return execute_battle_plan(
            self,
            ops_by_frame,
            stop_frame=stop_frame,
            mode=mode,
            trace_limit=trace_limit,
        )

    def custom_snapshot(self) -> dict[str, Any]:
        """Return live telemetry from native C++ CustomRuntime (zero Lua!)."""
        return self.client.request({"cmd": "custom_snapshot"}).get("data") or {}

    def custom_ops_snapshot(self) -> dict[str, Any]:
        snap = self.custom_snapshot()
        return {
            "version": snap.get("version"),
            "cur_frame": snap.get("cur_frame"),
            "load_report": snap.get("load_report") or {},
            "errors": snap.get("errors") or [],
            "entities": snap.get("operators") or {},
        }

    def custom_enemies_snapshot(self) -> dict[str, Any]:
        snap = self.custom_snapshot()
        return {
            "version": snap.get("version"),
            "cur_frame": snap.get("cur_frame"),
            "load_report": snap.get("load_report") or {},
            "errors": snap.get("errors") or [],
            "instances": snap.get("enemies") or {},
        }

    def capture_frame(
        self,
        output_path: str | Path,
        *,
        width: int | None = None,
        height: int | None = None,
        fmt: str | None = None,
        quality: int = 85,
        include_ui: bool = True,
        method: str = "auto",
    ) -> dict[str, Any]:
        """Capture an offscreen GPU frame directly via Unity RenderTexture (macOS Metal + Linux)."""
        if self.headless:
            raise RuntimeError("capture_frame() requires GPU rendering (headless=False or offscreen_gpu=True)")
        out = Path(output_path).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        eff_fmt = (fmt or out.suffix.lstrip(".") or "jpg").lower()
        if eff_fmt == "jpeg":
            eff_fmt = "jpg"
        w = int(width) if width is not None else int(self.window_size[0])
        h = int(height) if height is not None else int(self.window_size[1])
        return self.client.request(
            {
                "cmd": "capture_frame",
                "path": to_wine_path(out),
                "width": w,
                "height": h,
                "format": eff_fmt,
                "quality": int(quality),
                "include_ui": bool(include_ui),
                "method": str(method),
            },
            timeout=20.0,
        )

    def screenshot(
        self,
        output_path: str | Path,
        *,
        crop_titlebar: bool = True,
        titlebar_height: int = 24,
    ) -> Path:
        """Capture an opaque full-color PNG (native GPU RenderTexture on macOS/offscreen, X11 bgr0 on Linux)."""
        if self.headless:
            raise RuntimeError("screenshot() requires GPU rendering (headless=False or offscreen_gpu=True)")
        if not self.display:
            out = Path(output_path).resolve()
            self.capture_frame(out, fmt="png", include_ui=True)
            return out
        from arkbattle.video import X11FrameGrabber

        win_w, win_h = self.window_size
        y_off = int(titlebar_height) if crop_titlebar else 0
        with X11FrameGrabber(
            self.display,
            x=0,
            y=y_off,
            width=win_w,
            height=max(2, win_h - y_off),
        ) as grabber:
            return grabber.save_png(output_path)

    def record_video(
        self,
        output_mp4: str | Path,
        *,
        fps: int = 15,
        step_sz: int | None = None,
        step_mode: str = "realtime",
        crop_titlebar: bool = True,
        titlebar_height: int = 24,
        crf: int = 20,
        preset: str = "fast",
        keyframes: list[int] | dict[int, str] | None = None,
        keyframe_dir: str | Path | None = None,
        keyframe_prefix: str = "frame",
    ):
        from arkbattle.video import BattleVideoRecorder

        return BattleVideoRecorder(
            self,
            output_mp4,
            fps=fps,
            step_sz=step_sz,
            step_mode=step_mode,
            crop_titlebar=crop_titlebar,
            titlebar_height=titlebar_height,
            crf=crf,
            preset=preset,
            keyframes=keyframes,
            keyframe_dir=keyframe_dir,
            keyframe_prefix=keyframe_prefix,
        )


__all__ = [
    "BattleSession",
    "BattleSpec",
    "DevChannelClient",
    "DevChannelError",
    "list_warm_players",
    "pick_free_port",
    "render_ascii_map",
    "render_range_ascii_map",
    "stop_warm_players",
    "summarize_enemy_timeline",
    "to_wine_path",
]
