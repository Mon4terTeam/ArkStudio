"""3D preview job queue, SSE progress stream, per-view frame serving, and playtest routes."""
from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
import json
import queue
from typing import Any
from urllib.parse import unquote


def _finish_sync_preview_job(
    handler: Any,
    state: Any,
    job_id: str,
    fail_label: str,
    *,
    include_extra: bool = False,
) -> None:
    jobs = state.preview_jobs
    done = jobs.wait_for_job(job_id, timeout=180.0)
    if done["state"] == "error":
        handler._send_json(
            {"ok": False, "error": done.get("error") or fail_label, "job": done},
            HTTPStatus.INTERNAL_SERVER_ERROR,
        )
        return
    ver = done.get("version") or 0
    payload: dict[str, Any] = {
        "ok": done["state"] == "done" and len(done.get("errors") or []) == 0,
        "job_id": done["job_id"],
        "version": ver,
        "mode": done.get("mode"),
        "topology_hash": done.get("topology_hash") or "",
        "visual_hash": done.get("visual_hash") or "",
        "build_ms": done.get("build_ms"),
        "total_ms": done.get("total_ms"),
        "warnings": done.get("warnings") or [],
        "errors": done.get("errors") or [],
        "png_url": done.get("png_url") or f"/api/preview/latest.png?v={ver}",
        "jpg_url": done.get("jpg_url") or f"/api/preview/latest.jpg?v={ver}",
        "views": done.get("views") or [],
    }
    if include_extra:
        payload.update(jobs.get_job_extra(job_id))
    handler._send_json(payload)


def handle_preview_get(handler: Any, state: Any, path: str) -> bool:
    jobs = state.preview_jobs

    if path == "/api/preview/status":
        handler._send_json(jobs.get_status())
        return True

    if path.startswith("/api/preview/jobs/"):
        rest = unquote(path[len("/api/preview/jobs/"):]).strip("/")
        if rest.endswith("/events"):
            jid = rest[: -len("/events")].strip("/")
            snap, sub_q = jobs.subscribe(jid)
            if snap is None:
                handler._send_json({"ok": False, "error": f"Preview job not found: {jid}"}, HTTPStatus.NOT_FOUND)
                return True
            try:
                handler.send_response(HTTPStatus.OK)
                handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
                handler.send_header("Cache-Control", "no-cache, no-transform")
                handler.send_header("X-Accel-Buffering", "no")
                handler.send_header("Connection", "keep-alive")
                handler.end_headers()
                init_line = f"event: status\ndata: {json.dumps(snap, ensure_ascii=False)}\n\n".encode("utf-8")
                handler.wfile.write(init_line)
                handler.wfile.flush()
                if sub_q is None:
                    return True
                try:
                    while True:
                        try:
                            ev = sub_q.get(timeout=4.0)
                        except queue.Empty:
                            handler.wfile.write(b": keepalive\n\n")
                            handler.wfile.flush()
                            continue
                        if ev is None:
                            break
                        line = f"event: status\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode("utf-8")
                        handler.wfile.write(line)
                        handler.wfile.flush()
                        if ev.get("state") in ("done", "error", "cancelled"):
                            break
                finally:
                    jobs.unsubscribe(jid, sub_q)
            except (BrokenPipeError, ConnectionResetError, OSError):
                if sub_q is not None:
                    jobs.unsubscribe(jid, sub_q)
            return True

        if "/views/" in rest:
            jid_part, view_file = rest.split("/views/", 1)
            jid = jid_part.strip("/")
            view_file = view_file.strip("/")
            for ext, fmt, ctype in ((".png", "png", "image/png"), (".jpg", "jpg", "image/jpeg")):
                if view_file.endswith(ext):
                    vid = view_file[: -len(ext)]
                    img = jobs.get_job_view_image(jid, vid, fmt)
                    if not img:
                        handler._send_json(
                            {"ok": False, "error": f"Preview view image not ready: {jid}/{vid}"},
                            HTTPStatus.NOT_FOUND,
                        )
                        return True
                    handler._send_bytes(img, ctype, cache_control="no-store")
                    return True

        for ext, fmt, ctype in ((".png", "png", "image/png"), (".jpg", "jpg", "image/jpeg")):
            if rest.endswith(ext):
                jid = rest[: -len(ext)]
                img = jobs.get_job_image(jid, fmt)
                if not img:
                    handler._send_json({"ok": False, "error": f"Preview image not ready: {jid}"}, HTTPStatus.NOT_FOUND)
                    return True
                handler._send_bytes(img, ctype, cache_control="no-store")
                return True

        snap = jobs.get_job(rest)
        if snap is None:
            handler._send_json({"ok": False, "error": f"Preview job not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_json({"ok": True, "job": snap})
        return True

    if path == "/api/preview/latest/views":
        handler._send_json({"ok": True, "views": jobs.get_latest_views()})
        return True

    if path.startswith("/api/preview/latest/views/"):
        vfile = unquote(path[len("/api/preview/latest/views/"):]).strip("/")
        for ext, fmt, ctype in ((".png", "png", "image/png"), (".jpg", "jpg", "image/jpeg")):
            if vfile.endswith(ext):
                vid = vfile[: -len(ext)]
                img, _ver = jobs.get_latest_view_image(vid, fmt)
                if not img:
                    handler._send_json({"ok": False, "error": f"No preview view rendered: {vid}"}, HTTPStatus.NOT_FOUND)
                    return True
                handler._send_bytes(img, ctype, cache_control="no-store")
                return True

    if path == "/api/preview/latest.png":
        png_bytes, _ver = jobs.get_latest_image("png")
        if not png_bytes:
            handler._send_json({"ok": False, "error": "No preview rendered yet"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(png_bytes, "image/png", cache_control="no-store")
        return True

    if path == "/api/preview/latest.jpg":
        jpg_bytes, _ver = jobs.get_latest_image("jpg")
        if not jpg_bytes:
            handler._send_json({"ok": False, "error": "No preview rendered yet"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(jpg_bytes, "image/jpeg", cache_control="no-store")
        return True

    return False


def handle_preview_post(handler: Any, state: Any, path: str, body: Mapping[str, Any]) -> bool:
    jobs = state.preview_jobs

    if path == "/api/preview/jobs":
        proj = body.get("project")
        if not isinstance(proj, dict):
            handler._send_json({"ok": False, "error": "project dict is required"}, HTTPStatus.BAD_REQUEST)
            return True
        snap = jobs.submit(
            kind=str(body.get("kind") or "render"),
            project=proj,
            force_reload=bool(body.get("force_reload", False)),
            deploy_op=str(body.get("deploy_op") or "char_180_amgoat"),
            deploy_pos=body.get("deploy_pos"),
            deploy_dir=str(body.get("deploy_dir") or "RIGHT"),
            frames=int(body.get("frames", 90)),
            project_token=str(body.get("project_token") or "") or None,
        )
        handler._send_json({"ok": True, "job": snap}, HTTPStatus.ACCEPTED)
        return True

    if path == "/api/preview/jobs/cancel":
        jid = str(body.get("job_id") or "").strip() or None
        handler._send_json(jobs.cancel(jid))
        return True

    if path in ("/api/preview/restart", "/api/preview/stop"):
        handler._send_json(jobs.restart_engine())
        return True

    if path == "/api/preview/render":
        proj = body.get("project")
        if not isinstance(proj, dict):
            handler._send_json({"ok": False, "error": "project dict is required"}, HTTPStatus.BAD_REQUEST)
            return True
        submitted = jobs.submit(
            kind="render",
            project=proj,
            force_reload=bool(body.get("force_reload", False)),
        )
        _finish_sync_preview_job(handler, state, submitted["job_id"], "render failed")
        return True

    if path == "/api/preview/playtest":
        proj = body.get("project")
        if not isinstance(proj, dict):
            handler._send_json({"ok": False, "error": "project dict is required"}, HTTPStatus.BAD_REQUEST)
            return True
        submitted = jobs.submit(
            kind="playtest",
            project=proj,
            deploy_op=str(body.get("deploy_op") or "char_180_amgoat"),
            deploy_pos=body.get("deploy_pos"),
            deploy_dir=str(body.get("deploy_dir") or "RIGHT"),
            frames=int(body.get("frames", 90)),
        )
        _finish_sync_preview_job(handler, state, submitted["job_id"], "playtest failed", include_extra=True)
        return True

    return False
