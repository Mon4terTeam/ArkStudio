"""Deterministic warm Unity 3D preview & playtest renderer consuming ``CompiledProject``."""
from __future__ import annotations

import atexit
from collections.abc import Callable, Mapping, Sequence
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Any

from map_editor._paths import TMP_QA_ROOT, ensure_sys_paths
from map_editor.project.compiler import compile_project
from map_editor.project.models import (
    CompiledProject,
    compute_full_level_hash,
    normalize_scene_name,
)
from map_editor.project.normalizer import prepare_custom_manifest_path
from map_editor.render.camera_views import (
    CameraViewpointSpec,
    RenderFrame,
    RenderViewFrame,
    bgr0_mean_luma,
    encode_bgr0_jpeg_only,
    extract_camera_viewpoints,
    jpg_mean_luma,
)

ensure_sys_paths()

from arkbattle import BattleSession  # noqa: E402
from arkbattle.video import X11FrameGrabber  # noqa: E402
from arkbattle.warm_pool import reap_slot_orphans  # noqa: E402
from custom_map_kit.builder import (  # noqa: E402
    DEFAULT_THEME_PACKS_ROOT,
    extract_custom_map_planner_deps,
)
from custom_map_kit.runtime_helpers import (  # noqa: E402
    DEFAULT_OPS,
    EMPTY_BATTLE_SCENE,
    choose_smoke_deploy,
)


class RenderCancelledError(RuntimeError):
    """Raised when an in-flight preview job is cancelled or superseded."""


class RenderEngine:
    """Thread-safe warm Unity renderer with strict ``Time.renderedFrameCount`` synchronization."""

    def __init__(
        self,
        *,
        slot: str = "sw_editor",
        idle_timeout_sec: float = 600.0,
        window_size: tuple[int, int] = (1280, 720),
        theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
        fast_opening: bool = True,
        fast_cleanup: bool = True,
        max_rebuilds_per_boot: int = 35,
        capture_backend: str | None = None,
    ) -> None:
        self.slot = str(slot).strip() or "sw_editor"
        self.idle_timeout_sec = max(30.0, float(idle_timeout_sec))
        self.window_size = (int(window_size[0]), int(window_size[1]))
        self.theme_packs_root = Path(theme_packs_root)
        self.fast_opening = bool(fast_opening)
        self.fast_cleanup = bool(fast_cleanup)
        self.max_rebuilds_per_boot = max(10, int(max_rebuilds_per_boot))
        raw_cap = capture_backend if capture_backend is not None else os.environ.get("ARK_PREVIEW_CAPTURE", "auto")
        self.capture_backend = str(raw_cap or "auto").strip().lower()
        self.tmp_dir = (TMP_QA_ROOT / self.slot).resolve()

        self._lock = threading.RLock()
        self._session: BattleSession | None = None
        self._grabber: X11FrameGrabber | None = None

        self._active_topology_key: str | None = None
        self._active_full_level_key: str | None = None
        self._active_scene_name: str | None = None
        self._active_use_native_scene: bool | None = None
        self._last_camera_type: str | None = None
        self._level_dirty = False
        self._rebuilds_since_boot = 0
        self._last_activity = 0.0

        self._stop_event = threading.Event()
        self._idle_thread = threading.Thread(
            target=self._idle_monitor_loop,
            name=f"render-idle-{self.slot}",
            daemon=True,
        )
        self._idle_thread.start()
        atexit.register(self.stop)

    @property
    def warm_active(self) -> bool:
        with self._lock:
            return self._session is not None

    def _idle_monitor_loop(self) -> None:
        while not self._stop_event.wait(10.0):
            with self._lock:
                if (
                    self._session is not None
                    and self._last_activity > 0.0
                    and (time.monotonic() - self._last_activity) >= self.idle_timeout_sec
                ):
                    self._stop_session_locked()

    def _stop_session_locked(self) -> None:
        if self._grabber is not None:
            try:
                self._grabber.close()
            except OSError:
                pass
            self._grabber = None
        if self._session is not None:
            try:
                self._session.close()
            except (OSError, RuntimeError):
                pass
            self._session = None
        reap_slot_orphans(self.slot)
        self._active_topology_key = None
        self._active_full_level_key = None
        self._active_scene_name = None
        self._active_use_native_scene = None
        self._last_camera_type = None
        self._level_dirty = False
        self._rebuilds_since_boot = 0
        if self.tmp_dir.exists():
            shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            self._stop_session_locked()

    def restart(self) -> None:
        with self._lock:
            self._stop_session_locked()

    def _ensure_healthy_locked(self) -> bool:
        if self._session is None:
            return False
        if self._rebuilds_since_boot >= self.max_rebuilds_per_boot:
            self._stop_session_locked()
            return False
        try:
            st = self._session.client.request({"cmd": "session_status"}, timeout=1.5)
            if not st or not st.get("ok"):
                self._stop_session_locked()
                return False
            return True
        except (OSError, TimeoutError, RuntimeError):
            self._stop_session_locked()
            return False

    def _launch_or_switch_locked(
        self,
        lvl_doc: dict[str, Any],
        grid_w: int,
        grid_h: int,
        map_cfg: dict[str, Any] | None,
        *,
        scene_name: str = "",
        use_native_scene: bool = False,
        custom_manifest_path: Path | None = None,
        rune_packages: list[dict[str, Any]] | None = None,
        on_stage: Callable[[str, str, int], None] | None = None,
    ) -> dict[str, Any]:
        del grid_w, grid_h
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        lvl_path = self.tmp_dir / "custom_level.json"
        lvl_path.write_text(
            json.dumps(lvl_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        eff_scene_name = normalize_scene_name(scene_name) or EMPTY_BATTLE_SCENE
        eff_map_cfg = None if use_native_scene else map_cfg

        t_sw0 = time.monotonic()
        switch_breakdown: dict[str, Any] = {}
        fast_cache_hit = False
        if self._session is None:
            reap_slot_orphans(self.slot)
            if on_stage:
                on_stage("booting_engine", "正在启动渲染进程…", 28)
            self._session = BattleSession.start(
                custom_level=lvl_path,
                custom_map=eff_map_cfg,
                custom_manifest_path=custom_manifest_path,
                rune_packages=rune_packages or None,
                scene_name=eff_scene_name,
                operators=DEFAULT_OPS,
                seed=123456,
                headless=False,
                offscreen_gpu=(sys.platform in ("darwin", "win32")),
                warm=True,
                worker_slot=self.slot,
                window_size=self.window_size,
                renderer="vulkan",
                pause_on_start=True,
                trace=False,
                ensure_lab=False,
                fast_opening=self.fast_opening,
                fast_cleanup=self.fast_cleanup,
            )
        else:
            if on_stage:
                on_stage("switching_stage", "正在载入关卡拓扑…", 42)
            sw_res = self._session.switch_battle(
                custom_level=lvl_path,
                custom_map=eff_map_cfg,
                custom_manifest_path=custom_manifest_path,
                rune_packages=rune_packages or None,
                scene_name=eff_scene_name,
                operators=DEFAULT_OPS,
                seed=123456,
                pause_on_start=True,
                trace=False,
                ensure_lab=False,
                fast_opening=self.fast_opening,
                fast_cleanup=self.fast_cleanup,
            )
            switch_breakdown = dict(sw_res.get("timings_ms") or {})
            fast_cache_hit = bool(sw_res.get("fast_cache_hit", False))
        switch_ms = round((time.monotonic() - t_sw0) * 1000.0, 1)

        self._level_dirty = False
        return {
            "switch_ms": switch_ms,
            "switch_breakdown": switch_breakdown,
            "camera_ms": 0.0,
            "fast_cache_hit": fast_cache_hit,
        }

    def _detect_player_crash_locked(self) -> str | None:
        sess = self._session
        if sess is None:
            return None
        ulog = (sess.meta or {}).get("unity_log")
        if not ulog:
            return None
        try:
            p = Path(str(ulog))
            if not p.is_file():
                return None
            tail = p.read_text(encoding="utf-8", errors="ignore")[-4096:]
            if "Crash!!!" in tail or "OUTPUTTING STACK TRACE" in tail:
                return f"Unity 渲染进程异常崩溃（详见 {p.name}）"
        except OSError:
            pass
        return None

    def _move_camera_locked(self, vp: CameraViewpointSpec) -> dict[str, Any]:
        """Snap the live Battle camera instantaneously to ``vp`` via native ``custom_map_camera_move``."""
        assert self._session is not None
        req: dict[str, Any] = {
            "cmd": "custom_map_camera_move",
            "duration": 0.0,
            "tween": False,
        }
        if vp.target_grid is not None:
            req["target_grid"] = [int(vp.target_grid[0]), int(vp.target_grid[1])]
        else:
            req["offset"] = [float(vp.offset[0]), float(vp.offset[1]), float(vp.offset[2])]
        resp = self._session.client.request(req, timeout=15.0)
        return dict(resp.get("camera") or {})

    def _should_use_native_capture_locked(self) -> bool:
        if sys.platform in ("darwin", "win32"):
            return True
        if self._session is not None and not self._session.display:
            return True
        return self.capture_backend != "x11"

    def _flush_and_wait_render_locked(
        self,
        frames: int,
        *,
        cancel_check: Callable[[], bool] | None = None,
        timeout_sec: float = 25.0,
        x11_margin: bool = True,
    ) -> tuple[int, float]:
        assert self._session is not None
        t0 = time.monotonic()
        n_frames = max(1, min(16, int(frames)))
        ack = self._session.client.request({"cmd": "flush_render", "frames": n_frames}, timeout=15.0)
        target_rf = int(ack.get("target_rendered_frame") or 0)
        cur_rf = int(ack.get("start_rendered_frame") or 0)
        deadline = t0 + timeout_sec
        poll_interval = 0.02 if x11_margin else 0.003

        while cur_rf < target_rf:
            if cancel_check is not None and cancel_check():
                raise RenderCancelledError("渲染任务已取消")
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Timed out waiting for Unity render fence (rendered_frame={cur_rf}, target={target_rf})"
                )
            time.sleep(poll_interval)
            st = self._session.client.request({"cmd": "session_status"}, timeout=5.0)
            cur_rf = int(st.get("rendered_frame") or 0)

        if x11_margin:
            time.sleep(0.025)
        return cur_rf, round((time.monotonic() - t0) * 1000.0, 1)

    def _capture_native_jpg_locked(self) -> tuple[bytes, tuple[int, int], str]:
        """Invoke native C++ GPU ``capture_frame`` directly onto disk (zero base64)."""
        assert self._session is not None
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        out_jpg = self.tmp_dir / "capture_live.jpg"
        cap_w, cap_h = self.window_size
        resp = self._session.capture_frame(
            out_jpg,
            width=cap_w,
            height=cap_h,
            fmt="jpg",
            quality=85,
            include_ui=True,
        )
        if not out_jpg.is_file() or out_jpg.stat().st_size == 0:
            raise RuntimeError(f"Native capture_frame produced no file at {out_jpg}")
        jpg_bytes = out_jpg.read_bytes()
        w = int(resp.get("width") or cap_w)
        h = int(resp.get("height") or cap_h)
        method = str(resp.get("method") or "camera_render_rt")
        return jpg_bytes, (w, h), f"native:{method}"

    def _grab_frame_locked(
        self,
        *,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[bytes, bytes | None, bytes, tuple[int, int], float, float, str]:
        assert self._session is not None
        t_grab0 = time.monotonic()

        if self._should_use_native_capture_locked():
            jpg_bytes, size, method = self._capture_native_jpg_locked()
            mean_luma = jpg_mean_luma(jpg_bytes)
            if mean_luma < 3.0:
                self._flush_and_wait_render_locked(2, cancel_check=cancel_check, x11_margin=False)
                jpg_bytes, size, method = self._capture_native_jpg_locked()
                mean_luma = jpg_mean_luma(jpg_bytes)
            grab_ms = round((time.monotonic() - t_grab0) * 1000.0, 1)
            return jpg_bytes, None, b"", size, mean_luma, grab_ms, method

        if self._grabber is None and self._session.display:
            win_w, win_h = self._session.window_size
            self._grabber = X11FrameGrabber(
                self._session.display,
                x=0,
                y=24,
                width=win_w,
                height=max(2, win_h - 24),
            )

        raw_bgr0 = b""
        raw_size = (0, 0)
        fallback_png = b""
        mean_luma = 128.0
        method = "x11_grabber"

        if self._grabber is not None:
            raw_bgr0 = self._grabber.grab_bgr0()
            raw_size = (self._grabber.width, self._grabber.height)
            mean_luma = bgr0_mean_luma(raw_bgr0)
            if mean_luma < 3.0:
                self._flush_and_wait_render_locked(2, cancel_check=cancel_check, x11_margin=True)
                raw_bgr0 = self._grabber.grab_bgr0()
                mean_luma = bgr0_mean_luma(raw_bgr0)
        else:
            self.tmp_dir.mkdir(parents=True, exist_ok=True)
            out_png = self.tmp_dir / "capture.png"
            self._session.screenshot(out_png)
            fallback_png = out_png.read_bytes()
            method = "session_screenshot"

        grab_ms = round((time.monotonic() - t_grab0) * 1000.0, 1)
        jpg_bytes, prebuilt_png, lazy_raw, size = encode_bgr0_jpeg_only(
            raw_bgr0, raw_size, fallback_png=fallback_png
        )
        return jpg_bytes, prebuilt_png, lazy_raw, size, mean_luma, grab_ms, method

    @staticmethod
    def _manifest_stat_sig(custom_manifest_path: Path | None) -> str:
        if custom_manifest_path is None or not custom_manifest_path.is_file():
            return ""
        st = custom_manifest_path.stat()
        return f"{custom_manifest_path.resolve()}|{st.st_mtime_ns}|{st.st_size}"

    def render_raw(
        self,
        cfg: dict[str, Any],
        lvl_doc: dict[str, Any],
        *,
        warnings: list[str] | None = None,
        custom_manifest_path: Path | None = None,
        rune_packages: list[dict[str, Any]] | None = None,
        scene_name: str = "",
        use_native_scene: bool = False,
        topology_hash: str = "",
        visual_hash: str = "",
        require_exact_level_logic: bool = False,
        force_reload_level: bool = False,
        on_stage: Callable[[str, str, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RenderFrame:
        def _check_cancel() -> None:
            if cancel_check is not None and cancel_check():
                raise RenderCancelledError("渲染任务已取消")

        _check_cancel()
        t0 = time.monotonic()
        eff_scene_name = normalize_scene_name(scene_name or cfg.get("scene_name")) or EMPTY_BATTLE_SCENE
        eff_use_native = bool(use_native_scene or (cfg.get("enabled") is False))
        extra_deps = {} if eff_use_native else extract_custom_map_planner_deps(cfg)
        mf_sig = self._manifest_stat_sig(custom_manifest_path)
        full_level_key = compute_full_level_hash(
            lvl_doc,
            extra_deps,
            [mf_sig] if mf_sig else [],
            rune_packages or [],
            scene_name=eff_scene_name,
            use_native_scene=eff_use_native,
        )
        topo_key = (
            f"{topology_hash}|{mf_sig}|{eff_scene_name}|{int(eff_use_native)}"
            if topology_hash
            else full_level_key
        )

        mat = (lvl_doc.get("mapData") or {}).get("map") or []
        grid_h = len(mat) if mat else 8
        grid_w = len(mat[0]) if (mat and mat[0]) else 12

        with self._lock:
            self._last_activity = time.monotonic()
            for attempt in range(2):
                _check_cancel()
                if self._session is not None:
                    self._ensure_healthy_locked()

                hash_matches = (
                    self._active_full_level_key == full_level_key
                    if require_exact_level_logic
                    else self._active_topology_key == topo_key
                )
                scene_matches = (
                    self._active_scene_name == eff_scene_name
                    and self._active_use_native_scene == eff_use_native
                )
                can_hot_reload = (
                    self._session is not None
                    and not force_reload_level
                    and not self._level_dirty
                    and hash_matches
                    and scene_matches
                )
                mode = "hot_reload" if can_hot_reload else "full_reload"
                sw_info: dict[str, Any] = {
                    "switch_ms": 0.0,
                    "switch_breakdown": {},
                    "camera_ms": 0.0,
                    "fast_cache_hit": False,
                }
                try:
                    if not can_hot_reload:
                        sw_info = self._launch_or_switch_locked(
                            lvl_doc,
                            grid_w,
                            grid_h,
                            map_cfg=cfg,
                            scene_name=eff_scene_name,
                            use_native_scene=eff_use_native,
                            custom_manifest_path=custom_manifest_path,
                            rune_packages=rune_packages,
                            on_stage=on_stage,
                        )
                        self._active_topology_key = topo_key
                        self._active_full_level_key = full_level_key
                        self._active_scene_name = eff_scene_name
                        self._active_use_native_scene = eff_use_native

                    _check_cancel()
                    assert self._session is not None
                    t_build0 = time.monotonic()
                    cm: dict[str, Any] = {}
                    skipped_redundant_rebuild = False
                    if eff_use_native:
                        cm = {
                            "enabled": False,
                            "native_scene": True,
                            "scene_name": eff_scene_name,
                        }
                        skipped_redundant_rebuild = True
                        build_ms = 0.0
                    else:
                        if mode == "full_reload":
                            if on_stage:
                                on_stage("rebuilding_scene", "正在校验地形与光照状态…", 64)
                            st_resp = self._session.client.request({"cmd": "custom_map_status"}, timeout=15.0)
                            st_cm = st_resp.get("custom_map") or {}
                            st_w = int(st_cm.get("width") or 0)
                            st_h = int(st_cm.get("height") or 0)
                            dims_ok = (grid_w <= 0 or st_w == grid_w) and (grid_h <= 0 or st_h == grid_h)
                            if st_cm.get("built") is True and not (st_cm.get("errors") or []) and dims_ok:
                                cm = st_cm
                                skipped_redundant_rebuild = True

                        if skipped_redundant_rebuild:
                            build_ms = round(float(cm.get("build_ms") or 0.0), 1)
                        else:
                            if on_stage:
                                on_stage("rebuilding_scene", "正在构建地形与光照…", 64)
                            resp = self._session.client.request(
                                {"cmd": "custom_map_rebuild", "config": cfg},
                                timeout=45.0,
                            )
                            build_ms = round((time.monotonic() - t_build0) * 1000.0, 1)
                            cm = resp.get("custom_map") or {}
                    self._rebuilds_since_boot += 1

                    _check_cancel()
                    cur_cam_type = str(
                        ((cfg.get("components") or {}).get("camera") or {}).get("type") or "none"
                    ).strip().lower()
                    self._last_camera_type = cur_cam_type

                    errors = list(cm.get("errors") or [])
                    if mode == "full_reload":
                        self._session.step(frames=12, mode="fast", include_trace=False)

                    _check_cancel()
                    if on_stage:
                        on_stage("flushing_gpu", "等待画面渲染输出…", 82)
                    use_native_cap = self._should_use_native_capture_locked()
                    flush_count = (2 if mode == "full_reload" else 1) if use_native_cap else (4 if mode == "full_reload" else 3)
                    rendered_frame, flush_ms = self._flush_and_wait_render_locked(
                        flush_count,
                        cancel_check=cancel_check,
                        x11_margin=not use_native_cap,
                    )

                    _check_cancel()
                    if on_stage:
                        on_stage("capturing", "采集画面…", 88)
                    jpg_bytes, pre_png, lazy_bgr0, size, mean_luma, grab_ms, cap_method = (
                        self._grab_frame_locked(cancel_check=cancel_check)
                    )
                    sha0 = hashlib.sha256(jpg_bytes).hexdigest()

                    viewpoints = extract_camera_viewpoints(cfg, grid_w=grid_w, grid_h=grid_h)
                    vp0 = viewpoints[0]
                    captured_views: list[RenderViewFrame] = [
                        RenderViewFrame(
                            id=vp0.id,
                            label=vp0.label,
                            offset=vp0.offset,
                            jpg_bytes=jpg_bytes,
                            sha256=sha0,
                            width=size[0],
                            height=size[1],
                            rule_id=vp0.rule_id,
                            _png_bytes=pre_png,
                            _raw_bgr0=lazy_bgr0,
                        )
                    ]

                    multi_view_ms = 0.0
                    if len(viewpoints) > 1:
                        t_mv0 = time.monotonic()
                        use_native_mv = self._should_use_native_capture_locked()
                        mv_flush_count = 2 if use_native_mv else 5
                        mv_restore_flush = 1 if use_native_mv else 2
                        for v_idx, vp in enumerate(viewpoints[1:], start=1):
                            _check_cancel()
                            if on_stage:
                                pct = 89 + min(9, int(round(9 * v_idx / max(1, len(viewpoints) - 1))))
                                on_stage(
                                    "capturing_views",
                                    f"正在采集多镜头视角（{v_idx + 1}/{len(viewpoints)}）…",
                                    pct,
                                )
                            self._move_camera_locked(vp)
                            rendered_frame, _ = self._flush_and_wait_render_locked(
                                mv_flush_count,
                                cancel_check=cancel_check,
                                x11_margin=not use_native_mv,
                            )
                            v_jpg, v_pre_png, v_bgr0, v_size, _l, _g, _m = self._grab_frame_locked(
                                cancel_check=cancel_check
                            )
                            captured_views.append(
                                RenderViewFrame(
                                    id=vp.id,
                                    label=vp.label,
                                    offset=vp.offset,
                                    jpg_bytes=v_jpg,
                                    sha256=hashlib.sha256(v_jpg).hexdigest(),
                                    width=v_size[0],
                                    height=v_size[1],
                                    rule_id=vp.rule_id,
                                    _png_bytes=v_pre_png,
                                    _raw_bgr0=v_bgr0,
                                )
                            )
                        self._move_camera_locked(vp0)
                        rendered_frame, _ = self._flush_and_wait_render_locked(
                            mv_restore_flush,
                            cancel_check=cancel_check,
                            x11_margin=not use_native_mv,
                        )
                        multi_view_ms = round((time.monotonic() - t_mv0) * 1000.0, 1)

                    total_ms = round((time.monotonic() - t0) * 1000.0, 1)
                    self._last_activity = time.monotonic()

                    timings_ms = {
                        "switch_ms": sw_info["switch_ms"],
                        "switch_breakdown": sw_info["switch_breakdown"],
                        "camera_ms": sw_info["camera_ms"],
                        "build_ms": build_ms,
                        "skipped_redundant_rebuild": skipped_redundant_rebuild,
                        "flush_ms": flush_ms,
                        "flush_frames": flush_count,
                        "grab_ms": grab_ms,
                        "capture_method": cap_method,
                        "multi_view_ms": multi_view_ms,
                        "views_count": len(captured_views),
                        "total_ms": total_ms,
                        "mean_luma": round(mean_luma, 1),
                        "fast_cache_hit": sw_info["fast_cache_hit"],
                    }
                    return RenderFrame(
                        jpg_bytes=jpg_bytes,
                        sha256=sha0,
                        width=size[0],
                        height=size[1],
                        mode=mode,
                        rendered_frame=rendered_frame,
                        build_ms=build_ms,
                        total_ms=total_ms,
                        timings_ms=timings_ms,
                        telemetry=cm,
                        errors=errors,
                        warnings=list(warnings or []),
                        extra={},
                        views=tuple(captured_views),
                        topology_hash=topology_hash,
                        visual_hash=visual_hash,
                        _png_bytes=pre_png,
                        _raw_bgr0=lazy_bgr0,
                    )
                except RenderCancelledError:
                    raise
                except (
                    TimeoutError,
                    BrokenPipeError,
                    ConnectionResetError,
                    EOFError,
                    OSError,
                    RuntimeError,
                ) as exc:
                    crash_hint = self._detect_player_crash_locked()
                    detail = f"{type(exc).__name__}: {exc}" + (f" ({crash_hint})" if crash_hint else "")
                    if attempt == 0 and not (cancel_check is not None and cancel_check()):
                        print(
                            f"[render_engine] Render failed ({detail}); restarting clean player and retrying once...",
                            file=sys.stderr,
                            flush=True,
                        )
                        if on_stage:
                            on_stage("restarting_engine", "渲染进程异常，正在重启重试…", 20)
                        self._stop_session_locked()
                        time.sleep(0.4)
                        continue
                    self._stop_session_locked()
                    if crash_hint:
                        raise RuntimeError(f"{crash_hint} ({type(exc).__name__}: {exc})") from exc
                    raise

        raise RuntimeError("Unexpected render loop termination")

    def render_compiled(
        self,
        compiled: CompiledProject,
        *,
        force_reload_level: bool = False,
        require_exact_level_logic: bool = False,
        on_stage: Callable[[str, str, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RenderFrame:
        """Render directly from a ``CompiledProject`` SSOT."""
        custom_manifest_path = prepare_custom_manifest_path(compiled.manifest_paths, tmp_root=TMP_QA_ROOT)
        return self.render_raw(
            compiled.map_config,
            compiled.level_doc,
            warnings=compiled.warnings,
            custom_manifest_path=custom_manifest_path,
            rune_packages=compiled.rune_packages,
            scene_name=compiled.scene_name,
            use_native_scene=compiled.use_native_scene,
            topology_hash=compiled.topology_hash,
            visual_hash=compiled.visual_hash,
            require_exact_level_logic=require_exact_level_logic,
            force_reload_level=force_reload_level,
            on_stage=on_stage,
            cancel_check=cancel_check,
        )

    def render_project(
        self,
        project: Mapping[str, Any],
        *,
        force_reload_level: bool = False,
        on_stage: Callable[[str, str, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RenderFrame:
        if cancel_check is not None and cancel_check():
            raise RenderCancelledError("渲染任务已取消")
        if on_stage:
            on_stage("compiling", "正在编译地图配置…", 12)
        t_c0 = time.monotonic()
        compiled = compile_project(project, theme_packs_root=self.theme_packs_root)
        compile_ms = round((time.monotonic() - t_c0) * 1000.0, 1)
        frame = self.render_compiled(
            compiled,
            force_reload_level=force_reload_level,
            on_stage=on_stage,
            cancel_check=cancel_check,
        )
        frame.timings_ms["compile_ms"] = compile_ms
        return frame

    def playtest_project(
        self,
        project: Mapping[str, Any],
        *,
        deploy_op: str = "char_180_amgoat",
        deploy_pos: Sequence[int] | None = None,
        deploy_dir: str = "RIGHT",
        frames: int = 90,
        on_stage: Callable[[str, str, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> RenderFrame:
        if cancel_check is not None and cancel_check():
            raise RenderCancelledError("试玩任务已取消")
        if on_stage:
            on_stage("compiling", "正在编译试玩关卡…", 10)
        t0 = time.monotonic()
        compiled = compile_project(project, theme_packs_root=self.theme_packs_root)
        with self._lock:
            base = self.render_compiled(
                compiled,
                force_reload_level=self._level_dirty,
                require_exact_level_logic=True,
                on_stage=on_stage,
                cancel_check=cancel_check,
            )
            if cancel_check is not None and cancel_check():
                raise RenderCancelledError("试玩任务已取消")
            if on_stage:
                on_stage("simulating", "正在推演战斗帧…", 88)
            assert self._session is not None
            self._session.set_cost(99)
            pref_pos = (
                (int(deploy_pos[0]), int(deploy_pos[1]))
                if (isinstance(deploy_pos, Sequence) and len(deploy_pos) == 2)
                else None
            )
            deployed: dict[str, Any] | None = None
            play_errors = list(base.errors)
            try:
                op_id, r, c = choose_smoke_deploy(self._session, deploy_op or None, pref_pos)
                self._session.deploy(op_id, r, c, direction=str(deploy_dir or "RIGHT").lower())
                deployed = {"operator": op_id, "row": r, "col": c, "direction": str(deploy_dir or "RIGHT")}
            except RuntimeError as exc:
                play_errors.append(f"deploy_skipped: {exc}")

            eff_frames = max(1, min(600, int(frames)))
            fast_frames = max(0, eff_frames - 4)
            if fast_frames > 0:
                self._session.step(frames=fast_frames, mode="fast", include_trace=False)
            self._session.step(frames=min(4, eff_frames), mode="realtime")

            use_native_pt = self._should_use_native_capture_locked()
            rendered_frame, flush_ms = self._flush_and_wait_render_locked(
                1 if use_native_pt else 3,
                cancel_check=cancel_check,
                x11_margin=not use_native_pt,
            )
            jpg_bytes, pre_png, lazy_bgr0, size, mean_luma, grab_ms, cap_method = (
                self._grab_frame_locked(cancel_check=cancel_check)
            )
            st = self._session.state()
            state_summary = {
                "frame": st.get("frame"),
                "cost": st.get("cost"),
                "life_points": st.get("life_point"),
                "enemies_count": len(st.get("enemies") or []),
                "chars_count": len(st.get("characters") or []),
            }
            self._level_dirty = True
            self._last_activity = time.monotonic()
            total_ms = round((time.monotonic() - t0) * 1000.0, 1)
            return RenderFrame(
                jpg_bytes=jpg_bytes,
                sha256=hashlib.sha256(jpg_bytes).hexdigest(),
                width=size[0],
                height=size[1],
                mode="playtest",
                rendered_frame=rendered_frame,
                build_ms=base.build_ms,
                total_ms=total_ms,
                timings_ms={
                    **base.timings_ms,
                    "playtest_flush_ms": flush_ms,
                    "playtest_grab_ms": grab_ms,
                    "playtest_capture_method": cap_method,
                    "mean_luma": round(mean_luma, 1),
                    "total_ms": total_ms,
                },
                telemetry=base.telemetry,
                errors=play_errors,
                warnings=compiled.warnings,
                extra={"deployed": deployed, "state": state_summary, "frames": eff_frames},
                topology_hash=compiled.topology_hash,
                visual_hash=compiled.visual_hash,
                _png_bytes=pre_png,
                _raw_bgr0=lazy_bgr0,
            )
