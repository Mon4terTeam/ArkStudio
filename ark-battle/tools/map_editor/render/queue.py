"""Single-worker async preview render job queue with latest-wins coalescing and immutable frames."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping, Sequence
import copy
import queue
import secrets
import sys
import threading
import time
from typing import Any

from map_editor.render.camera_views import RenderFrame, RenderViewFrame
from map_editor.render.engine import RenderCancelledError, RenderEngine


class PreviewRenderQueue:
    """Single-worker async render job queue with unique per-boot job IDs and immutable frames."""

    def __init__(self, engine: RenderEngine, *, max_cached_frames: int = 16) -> None:
        self.engine = engine
        self._max_cached = max(4, int(max_cached_frames))
        self._boot_nonce = secrets.token_hex(4)
        self._cond = threading.Condition()
        self._seq = 0
        self._pending: dict[str, Any] | None = None
        self._active: dict[str, Any] | None = None
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._frames: OrderedDict[str, RenderFrame] = OrderedDict()
        self._latest_job_id: str | None = None
        self._subscribers: dict[str, list[queue.Queue[dict[str, Any] | None]]] = {}
        self._stop = False

        self._worker = threading.Thread(
            target=self._worker_loop,
            name=f"render-worker-{engine.slot}",
            daemon=True,
        )
        self._worker.start()

    def _public_snapshot_locked(self, job: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "job_id": job["job_id"],
            "seq": job["seq"],
            "kind": job["kind"],
            "state": job["state"],
            "stage": job["stage"],
            "stage_label": job["stage_label"],
            "progress": job["progress"],
            "project_token": job.get("project_token"),
            "png_url": job.get("png_url"),
            "jpg_url": job.get("jpg_url"),
            "views": copy.deepcopy(job.get("views") or []),
            "frame_sha256": job.get("frame_sha256"),
            "rendered_frame": job.get("rendered_frame"),
            "version": job.get("version"),
            "mode": job.get("mode"),
            "topology_hash": job.get("topology_hash") or "",
            "visual_hash": job.get("visual_hash") or "",
            "total_ms": job.get("total_ms"),
            "build_ms": job.get("build_ms"),
            "warnings": list(job.get("warnings") or []),
            "errors": list(job.get("errors") or []),
            "error": job.get("error"),
            "created_at": job["created_at"],
            "updated_at": job["updated_at"],
        }

    def _emit_locked(self, job: dict[str, Any], *, close_subscribers: bool = False) -> None:
        snap = self._public_snapshot_locked(job)
        jid = job["job_id"]
        for q in list(self._subscribers.get(jid) or ()):
            try:
                q.put_nowait(snap)
                if close_subscribers:
                    q.put_nowait(None)
            except queue.Full:
                pass
        if close_subscribers:
            self._subscribers.pop(jid, None)

    def _trim_history_locked(self) -> None:
        max_jobs = self._max_cached * 4
        while len(self._jobs) > max_jobs:
            old_id, old_job = next(iter(self._jobs.items()))
            if old_job["state"] in ("queued", "running"):
                break
            self._jobs.pop(old_id, None)
        while len(self._frames) > self._max_cached:
            self._frames.popitem(last=False)

    def submit(
        self,
        *,
        kind: str,
        project: Mapping[str, Any],
        force_reload: bool = False,
        deploy_op: str = "char_180_amgoat",
        deploy_pos: Sequence[int] | None = None,
        deploy_dir: str = "RIGHT",
        frames: int = 90,
        project_token: str | None = None,
    ) -> dict[str, Any]:
        now = time.time()
        with self._cond:
            self._seq += 1
            jid = f"r_{self._boot_nonce}_{self._seq:05d}"

            if self._pending is not None:
                old_p = self._pending
                old_p["cancel_requested"] = True
                old_p["state"] = "cancelled"
                old_p["stage"] = "cancelled"
                old_p["stage_label"] = "已取消"
                old_p["updated_at"] = now
                old_p["done_event"].set()
                self._emit_locked(old_p, close_subscribers=True)
                self._pending = None

            if self._active is not None:
                self._active["cancel_requested"] = True

            job: dict[str, Any] = {
                "job_id": jid,
                "seq": self._seq,
                "kind": "playtest" if kind == "playtest" else "render",
                "state": "queued",
                "stage": "queued",
                "stage_label": "排队中…",
                "progress": 5,
                "project_token": project_token,
                "project": copy.deepcopy(dict(project)),
                "force_reload": bool(force_reload),
                "deploy_op": str(deploy_op or "char_180_amgoat"),
                "deploy_pos": list(deploy_pos) if isinstance(deploy_pos, Sequence) and len(deploy_pos) == 2 else None,
                "deploy_dir": str(deploy_dir or "RIGHT"),
                "frames": int(frames or 90),
                "cancel_requested": False,
                "png_url": None,
                "jpg_url": None,
                "views": [],
                "frame_sha256": None,
                "rendered_frame": None,
                "version": self._seq,
                "mode": None,
                "topology_hash": "",
                "visual_hash": "",
                "total_ms": None,
                "build_ms": None,
                "warnings": [],
                "errors": [],
                "error": None,
                "created_at": now,
                "updated_at": now,
                "done_event": threading.Event(),
            }
            self._jobs[jid] = job
            self._pending = job
            self._trim_history_locked()
            snap = self._public_snapshot_locked(job)
            self._cond.notify_all()
            return snap

    def cancel(self, job_id: str | None = None) -> dict[str, Any]:
        now = time.time()
        cancelled: list[str] = []
        with self._cond:
            if self._pending is not None and (job_id is None or self._pending["job_id"] == job_id):
                p = self._pending
                p["cancel_requested"] = True
                p["state"] = "cancelled"
                p["stage"] = "cancelled"
                p["stage_label"] = "已取消"
                p["updated_at"] = now
                p["done_event"].set()
                self._emit_locked(p, close_subscribers=True)
                cancelled.append(p["job_id"])
                self._pending = None
            if self._active is not None and (job_id is None or self._active["job_id"] == job_id):
                self._active["cancel_requested"] = True
                cancelled.append(self._active["job_id"])
        return {"ok": True, "cancelled": cancelled}

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._cond:
            job = self._jobs.get(job_id)
            return self._public_snapshot_locked(job) if job is not None else None

    def get_status(self) -> dict[str, Any]:
        with self._cond:
            latest_job = self._jobs.get(self._latest_job_id) if self._latest_job_id else None
            return {
                "ok": True,
                "boot_nonce": self._boot_nonce,
                "warm_active": self.engine.warm_active,
                "active_job": self._public_snapshot_locked(self._active) if self._active else None,
                "pending_job": self._public_snapshot_locked(self._pending) if self._pending else None,
                "latest_views": copy.deepcopy((latest_job or {}).get("views") or []),
                "cached_frames": len(self._frames),
            }

    def get_job_image(self, job_id: str, fmt: str = "png") -> bytes | None:
        with self._cond:
            frame = self._frames.get(job_id)
        if frame is None:
            return None
        return frame.jpg_bytes if fmt == "jpg" else frame.get_png_bytes()

    def get_job_view_image(self, job_id: str, view_id: str, fmt: str = "png") -> bytes | None:
        target: RenderViewFrame | RenderFrame | None = None
        with self._cond:
            frame = self._frames.get(job_id)
            if frame is not None:
                for vf in frame.views:
                    if vf.id == view_id:
                        target = vf
                        break
                if target is None and view_id == "view_0":
                    target = frame
        if target is None:
            return None
        return target.jpg_bytes if fmt == "jpg" else target.get_png_bytes()

    def get_latest_views(self) -> list[dict[str, Any]]:
        with self._cond:
            if not self._latest_job_id:
                return []
            job = self._jobs.get(self._latest_job_id)
            return copy.deepcopy((job or {}).get("views") or [])

    def get_latest_view_image(self, view_id: str, fmt: str = "png") -> tuple[bytes, int]:
        with self._cond:
            if not self._latest_job_id:
                return b"", 0
            jid = self._latest_job_id
            seq = int((self._jobs.get(jid) or {}).get("seq") or 0)
        data = self.get_job_view_image(jid, view_id, fmt)
        return (data, seq) if data else (b"", 0)

    def get_job_extra(self, job_id: str) -> dict[str, Any]:
        with self._cond:
            frame = self._frames.get(job_id)
            return copy.deepcopy(frame.extra) if (frame is not None and frame.extra) else {}

    def get_latest_image(self, fmt: str = "png") -> tuple[bytes, int]:
        with self._cond:
            if not self._latest_job_id:
                return b"", 0
            frame = self._frames.get(self._latest_job_id)
            job = self._jobs.get(self._latest_job_id)
            seq = int((job or {}).get("seq") or 0)
        if frame is None:
            return b"", 0
        return (frame.jpg_bytes if fmt == "jpg" else frame.get_png_bytes()), seq

    def subscribe(self, job_id: str) -> tuple[dict[str, Any] | None, queue.Queue[dict[str, Any] | None] | None]:
        with self._cond:
            job = self._jobs.get(job_id)
            if job is None:
                return None, None
            snap = self._public_snapshot_locked(job)
            if job["state"] in ("done", "error", "cancelled"):
                return snap, None
            q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=64)
            self._subscribers.setdefault(job_id, []).append(q)
            return snap, q

    def unsubscribe(self, job_id: str, q: queue.Queue[dict[str, Any] | None]) -> None:
        with self._cond:
            subs = self._subscribers.get(job_id)
            if subs and q in subs:
                subs.remove(q)
                if not subs:
                    self._subscribers.pop(job_id, None)

    def wait_for_job(self, job_id: str, timeout: float = 180.0) -> dict[str, Any]:
        with self._cond:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"Unknown preview job: {job_id}")
            ev = job["done_event"]
        ev.wait(timeout=timeout)
        with self._cond:
            j = self._jobs.get(job_id)
            if j is None:
                raise RuntimeError("Preview job disappeared")
            return self._public_snapshot_locked(j)

    def restart_engine(self) -> dict[str, Any]:
        self.cancel(None)
        self.engine.restart()
        return {"ok": True, "warm_active": self.engine.warm_active}

    def shutdown(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        self.cancel(None)
        self.engine.stop()

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._stop and self._pending is None:
                    self._cond.wait(timeout=1.0)
                if self._stop:
                    return
                job = self._pending
                self._pending = None
                if job is None or job["cancel_requested"]:
                    if job is not None:
                        job["state"] = "cancelled"
                        job["stage"] = "cancelled"
                        job["stage_label"] = "已取消"
                        job["updated_at"] = time.time()
                        job["done_event"].set()
                        self._emit_locked(job, close_subscribers=True)
                    continue
                self._active = job
                job["state"] = "running"
                job["stage"] = "starting"
                job["stage_label"] = "准备渲染…"
                job["progress"] = 8
                job["updated_at"] = time.time()
                self._emit_locked(job)

            jid = job["job_id"]

            def _on_stage(stage: str, label: str, progress: int) -> None:
                with self._cond:
                    if job["state"] != "running":
                        return
                    job["stage"] = stage
                    job["stage_label"] = label
                    job["progress"] = max(0, min(99, int(progress)))
                    job["updated_at"] = time.time()
                    self._emit_locked(job)

            def _is_cancelled() -> bool:
                return bool(job["cancel_requested"] or self._stop)

            try:
                if job["kind"] == "playtest":
                    frame = self.engine.playtest_project(
                        job["project"],
                        deploy_op=job["deploy_op"],
                        deploy_pos=job["deploy_pos"],
                        deploy_dir=job["deploy_dir"],
                        frames=job["frames"],
                        on_stage=_on_stage,
                        cancel_check=_is_cancelled,
                    )
                else:
                    frame = self.engine.render_project(
                        job["project"],
                        force_reload_level=job["force_reload"],
                        on_stage=_on_stage,
                        cancel_check=_is_cancelled,
                    )

                with self._cond:
                    if job["cancel_requested"]:
                        job["state"] = "cancelled"
                        job["stage"] = "cancelled"
                        job["stage_label"] = "已取消"
                    else:
                        self._frames[jid] = frame
                        self._latest_job_id = jid
                        job["state"] = "done"
                        job["stage"] = "done"
                        job["stage_label"] = "渲染完成"
                        job["progress"] = 100
                        base_png_url = f"/api/preview/jobs/{jid}.png?h={frame.sha256[:12]}"
                        base_jpg_url = f"/api/preview/jobs/{jid}.jpg?h={frame.sha256[:12]}"
                        job["png_url"] = base_png_url
                        job["jpg_url"] = base_jpg_url
                        if frame.views:
                            job["views"] = [
                                {
                                    "id": vf.id,
                                    "label": vf.label,
                                    "offset": [round(float(x), 3) for x in vf.offset],
                                    "rule_id": vf.rule_id,
                                    "png_url": f"/api/preview/jobs/{jid}/views/{vf.id}.png?h={vf.sha256[:12]}",
                                    "jpg_url": f"/api/preview/jobs/{jid}/views/{vf.id}.jpg?h={vf.sha256[:12]}",
                                    "width": vf.width,
                                    "height": vf.height,
                                }
                                for vf in frame.views
                            ]
                        else:
                            job["views"] = [
                                {
                                    "id": "view_0",
                                    "label": "初始视角",
                                    "offset": [0.0, 0.0, 0.0],
                                    "rule_id": None,
                                    "png_url": base_png_url,
                                    "jpg_url": base_jpg_url,
                                    "width": frame.width,
                                    "height": frame.height,
                                }
                            ]
                        job["frame_sha256"] = frame.sha256
                        job["rendered_frame"] = frame.rendered_frame
                        job["mode"] = frame.mode
                        job["topology_hash"] = frame.topology_hash
                        job["visual_hash"] = frame.visual_hash
                        job["total_ms"] = frame.total_ms
                        job["build_ms"] = frame.build_ms
                        job["warnings"] = list(frame.warnings)
                        job["errors"] = list(frame.errors)
                    job["updated_at"] = time.time()
                    job.pop("project", None)
                    self._active = None
                    self._trim_history_locked()
                    job["done_event"].set()
                    self._emit_locked(job, close_subscribers=True)
            except RenderCancelledError:
                with self._cond:
                    job["state"] = "cancelled"
                    job["stage"] = "cancelled"
                    job["stage_label"] = "已取消"
                    job["updated_at"] = time.time()
                    job.pop("project", None)
                    self._active = None
                    job["done_event"].set()
                    self._emit_locked(job, close_subscribers=True)
            except Exception as exc:
                err_msg = str(exc) or type(exc).__name__
                print(f"[render_queue] Preview job {jid} failed: {err_msg}", file=sys.stderr, flush=True)
                with self._cond:
                    job["state"] = "error"
                    job["stage"] = "error"
                    job["stage_label"] = "渲染失败"
                    job["error"] = err_msg
                    job["errors"] = [err_msg]
                    job["updated_at"] = time.time()
                    job.pop("project", None)
                    self._active = None
                    job["done_event"].set()
                    self._emit_locked(job, close_subscribers=True)
