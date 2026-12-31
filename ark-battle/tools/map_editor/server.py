#!/usr/bin/env python3
"""Interactive Custom Map Editor HTTP Server & REST API.

Pure Python stdlib ``ThreadingHTTPServer``:
  - Serves the React/Vite editor bundle from ``ark-battle/tools/map_editor/web/dist/``
    (fails fast with a clear build instruction if ``web/dist/index.html`` is missing)
    and serves the standalone skin review UI at ``/skin-review/`` from ``static/skin_review.html``.
  - Delegates API routes cleanly to ``routes/{catalog,project,preview,play}_routes.py``.
"""
from __future__ import annotations

import argparse
import copy
import html
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import shutil
import signal
import sys
import threading
import traceback
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

_TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from map_editor._paths import (  # noqa: E402
    DATA_DIR,
    DEFAULT_THUMBS_ROOT,
    EDITOR_PROJECTS_DIR,
    EXPORT_BUNDLES_DIR,
    STATIC_DIR,
    WEB_DIST_DIR,
    ensure_sys_paths,
    sanitize_name,
)

ensure_sys_paths()

from custom_map_kit.functional_catalog import DEFAULT_THEME_PACKS_ROOT  # noqa: E402
from map_editor.catalogs import PreviewAssetService  # noqa: E402
from map_editor.icon_cache import IconCache  # noqa: E402
from map_editor.io_utils import read_json_if_exists, write_json_atomic  # noqa: E402
from map_editor.play_launcher import PlaySessionLauncher  # noqa: E402
from map_editor.project import compile_project, get_starter_templates, normalize_project  # noqa: E402
from map_editor.render import PreviewRenderQueue, RenderEngine  # noqa: E402
from map_editor.routes.autochess_routes import handle_autochess_get, handle_autochess_post  # noqa: E402
from map_editor.routes.catalog_routes import handle_catalog_get, handle_catalog_post  # noqa: E402
from map_editor.routes.cooperate_routes import handle_cooperate_get, handle_cooperate_post  # noqa: E402
from map_editor.routes.pack_routes import handle_pack_get, handle_pack_post  # noqa: E402
from map_editor.routes.play_routes import handle_play_get, handle_play_post  # noqa: E402
from map_editor.routes.preview_routes import handle_preview_get, handle_preview_post  # noqa: E402
from map_editor.routes.project_routes import handle_project_get, handle_project_post  # noqa: E402
from map_editor.routes.setup_routes import handle_setup_get, handle_setup_post  # noqa: E402
from map_editor.routes.wiki_routes import handle_wiki_get  # noqa: E402

_DEMO_SEED_LOCK = threading.Lock()
MAX_POST_BYTES = 16 * 1024 * 1024


class _PayloadTooLargeError(ValueError):
    """Raised when an HTTP POST body exceeds MAX_POST_BYTES."""


def _find_blueprint_dist_dir() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [
        here.parents[4] / "apps" / "operator-blueprint" / "dist",
        here.parents[3] / "apps" / "operator-blueprint" / "dist",
        Path.cwd() / "apps" / "operator-blueprint" / "dist",
    ]
    for cand in candidates:
        if (cand / "index.html").is_file():
            return cand.resolve()
    return None


def _seed_demo_projects(projects_dir: Path) -> None:
    """Copy bundled demo projects from ``ark-battle/data/demo_projects/`` if not yet present."""
    demo_dir = DATA_DIR / "demo_projects"
    if not demo_dir.is_dir():
        return
    target_dir = Path(projects_dir)
    with _DEMO_SEED_LOCK:
        for src in sorted(demo_dir.glob("*.json")):
            if not src.is_file():
                continue
            dst = target_dir / src.name
            if dst.exists():
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            tmp = target_dir / f".{src.name}.seed.{os.getpid()}.{threading.get_ident()}.tmp"
            try:
                shutil.copy2(src, tmp)
                if not dst.exists():
                    os.replace(tmp, dst)
                else:
                    tmp.unlink(missing_ok=True)
            except OSError:
                tmp.unlink(missing_ok=True)


class EditorState:
    """Shared catalog cache, RenderEngine, PreviewRenderQueue, and PlaySessionLauncher."""

    def __init__(
        self,
        *,
        engine: RenderEngine,
        port: int = 8766,
        theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
        projects_dir: Path = EDITOR_PROJECTS_DIR,
        bundles_dir: Path = EXPORT_BUNDLES_DIR,
        web_dist_dir: Path = WEB_DIST_DIR,
        thumbs_root: Path = DEFAULT_THUMBS_ROOT,
        preview_root: Path | None = None,
    ) -> None:
        self.engine = engine
        self.preview_jobs = PreviewRenderQueue(engine)
        self.port = int(port)
        self.theme_packs_root = Path(theme_packs_root)
        self.projects_dir = Path(projects_dir)
        self.bundles_dir = Path(bundles_dir)
        self.web_dist_dir = Path(web_dist_dir).resolve()
        self.preview_root = Path(preview_root).resolve() if preview_root is not None else None
        self.icon_cache = IconCache()
        self.play_launcher = PlaySessionLauncher()
        self.preview_assets = PreviewAssetService(
            theme_packs_root=self.theme_packs_root,
            thumbs_root=thumbs_root,
            icon_cache=self.icon_cache,
        )
        self._templates_cache: list[dict[str, Any]] | None = None

    def active_editor_dir(self) -> Path:
        index_html = self.web_dist_dir / "index.html"
        if not index_html.is_file():
            raise FileNotFoundError(
                f"Map editor frontend bundle missing at {index_html}. "
                "Build it first with: cd ark-battle/tools/map_editor/web && npm run build"
            )
        return self.web_dist_dir

    def get_templates(self) -> list[dict[str, Any]]:
        if self._templates_cache is None:
            self._templates_cache = get_starter_templates(theme_packs_root=self.theme_packs_root)
        return copy.deepcopy(self._templates_cache)

    def list_projects(self) -> dict[str, Any]:
        _seed_demo_projects(self.projects_dir)
        theme_names: dict[str, str] = {}
        try:
            from theme_adapters.official_theme_registry import OFFICIAL_THEMES

            for tid, tinfo in OFFICIAL_THEMES.items():
                tlabel = str(tinfo.get("activity_name") or tinfo.get("official_name") or tid).strip()
                theme_names[str(tid)] = tlabel
        except Exception:
            pass
        saved: list[dict[str, Any]] = []
        if self.projects_dir.is_dir():
            for p in sorted(self.projects_dir.glob("*.json")):
                doc = json.loads(p.read_text(encoding="utf-8"))
                tid = str(doc.get("theme_id", "act16side"))
                entry: dict[str, Any] = {
                    "name": p.stem,
                    "theme_id": tid,
                    "width": doc.get("width", 12),
                    "height": doc.get("height", 8),
                    "stacked_mechanics": doc.get("stacked_mechanics") or [],
                    "custom_manifests": [
                        str(x).strip() for x in (doc.get("custom_manifests") or []) if str(x or "").strip()
                    ],
                    "pack_ids": [
                        str(x).strip() for x in (doc.get("pack_ids") or []) if str(x or "").strip()
                    ],
                    "mtime": int(p.stat().st_mtime),
                }
                if tid in theme_names:
                    entry["theme_name"] = theme_names[tid]
                saved.append(entry)
        templates = [
            {"id": t["id"], "name": t["name"], "theme_id": t["theme_id"]}
            for t in self.get_templates()
        ]
        return {"projects": saved, "templates": templates}

    def load_project(self, name_raw: str) -> dict[str, Any]:
        name = unquote(name_raw).strip()
        for t in self.get_templates():
            if name == t["id"] or name == t["id"].removeprefix("template:"):
                return normalize_project(t["project"])
        safe = sanitize_name(name)
        p = self.projects_dir / f"{safe}.json"
        if not p.is_file():
            _seed_demo_projects(self.projects_dir)
        if not p.is_file():
            raise FileNotFoundError(f"未找到已保存的项目：{name}")
        proj = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(proj, dict):
            raise ValueError(f"项目文件内容无效（须为 JSON 对象）：{p.name}")
        return normalize_project(proj)

    def save_project(self, name_raw: str, project: dict[str, Any]) -> dict[str, Any]:
        safe = sanitize_name(name_raw or str(project.get("name") or "untitled"))
        proj_copy = normalize_project(project)
        proj_copy["name"] = safe
        out = self.projects_dir / f"{safe}.json"
        write_json_atomic(out, proj_copy, indent=2)
        return {"ok": True, "name": safe, "path": str(out)}

    def export_project_bundle(self, name_raw: str, project: dict[str, Any]) -> dict[str, Any]:
        safe = sanitize_name(name_raw or str(project.get("name") or "custom_map"))
        compiled = compile_project(project, theme_packs_root=self.theme_packs_root)
        out_dir = (self.bundles_dir / safe).resolve()
        compiled.builder.export_bundle(out_dir, custom_level=compiled.level_builder)
        files = sorted(str(p.relative_to(out_dir)) for p in out_dir.rglob("*") if p.is_file())
        mf = read_json_if_exists(out_dir / "bundle_manifest.json", {})
        return {
            "ok": True,
            "name": safe,
            "bundle_dir": str(out_dir),
            "files": files,
            "manifest": mf,
            "warnings": compiled.warnings,
        }


class MapEditorRequestHandler(BaseHTTPRequestHandler):
    server: MapEditorHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "quiet", False):
            return
        super().log_message(format, *args)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status, cache_control="no-store")

    def _send_cache_headers(self, cache_control: str) -> None:
        self.send_header("Cache-Control", cache_control)
        if "no-store" in cache_control:
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        *,
        status: int = HTTPStatus.OK,
        cache_control: str = "no-store",
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self._send_cache_headers(cache_control)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ValueError("请求头 Content-Length 格式无效") from exc
        if length <= 0:
            return {}
        if length > MAX_POST_BYTES:
            raise _PayloadTooLargeError(f"请求体过大（上限 {MAX_POST_BYTES // (1024 * 1024)} MB）")
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体 JSON 格式无效") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须为 JSON 对象")
        return data

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def _send_redirect(self, location: str, status: int = HTTPStatus.FOUND) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    @staticmethod
    def _guess_content_type(target: Path) -> str:
        explicit = {
            ".html": "text/html; charset=utf-8",
            ".htm": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".mjs": "application/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
            ".woff": "font/woff",
            ".woff2": "font/woff2",
            ".ttf": "font/ttf",
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".txt": "text/plain; charset=utf-8",
        }
        suf = target.suffix.lower()
        if suf in explicit:
            return explicit[suf]
        ctype, _ = mimetypes.guess_type(str(target))
        return ctype or "application/octet-stream"

    def _serve_dir_from_root(
        self,
        root_dir: Path,
        rel_path: str,
        *,
        url_path: str,
        allow_dir_listing: bool = False,
        cache_control: str = "no-cache",
    ) -> None:
        base = root_dir.resolve()
        rel_clean = unquote(rel_path).lstrip("/")
        target = (base / rel_clean).resolve() if rel_clean else base
        if not target.is_relative_to(base):
            self._send_json({"ok": False, "error": "禁止访问该路径"}, HTTPStatus.FORBIDDEN)
            return

        if target.is_dir():
            if not url_path.endswith("/"):
                self._send_redirect(url_path + "/")
                return
            for idx_name in ("index.html", "index.htm"):
                cand = target / idx_name
                if cand.is_file():
                    self._send_bytes(cand.read_bytes(), self._guess_content_type(cand), cache_control=cache_control)
                    return
            if allow_dir_listing:
                entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                items = ['<li><a href="../">../</a></li>'] if target != base else []
                for ent in entries:
                    disp = ent.name + ("/" if ent.is_dir() else "")
                    href = quote(ent.name) + ("/" if ent.is_dir() else "")
                    items.append(f'<li><a href="{href}">{html.escape(disp)}</a></li>')
                title = html.escape(url_path)
                page = (
                    f"<!doctype html><html><head><meta charset='utf-8'><title>Index of {title}</title>"
                    f"<style>body{{font-family:system-ui,sans-serif;background:#11151d;color:#e4eaf4;padding:24px}}"
                    f"a{{color:#6ec3ff;text-decoration:none}}a:hover{{text-decoration:underline}}"
                    f"li{{margin:6px 0}}</style></head><body><h2>Index of {title}</h2>"
                    f"<p><a href='/editor/'>🛠 Interactive Custom Map Editor (/editor/)</a></p>"
                    f"<ul>{''.join(items)}</ul></body></html>"
                ).encode("utf-8")
                self._send_bytes(page, "text/html; charset=utf-8", cache_control="no-cache")
                return
            self._send_json({"ok": False, "error": f"未找到索引文件：{url_path}"}, HTTPStatus.NOT_FOUND)
            return

        if not target.is_file():
            self._send_json({"ok": False, "error": f"未找到文件：{url_path}"}, HTTPStatus.NOT_FOUND)
            return
        ctype = self._guess_content_type(target)
        fsize = target.stat().st_size
        range_hdr = self.headers.get("Range")
        if range_hdr and range_hdr.startswith("bytes="):
            spec = range_hdr[6:].split(",")[0].strip()
            parts = spec.split("-", 1)
            try:
                start = int(parts[0]) if parts[0] else max(0, fsize - int(parts[1]))
                end = int(parts[1]) if (len(parts) > 1 and parts[1] and parts[0]) else (fsize - 1)
                start = max(0, min(start, fsize - 1))
                end = max(start, min(end, fsize - 1))
                with target.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(end - start + 1)
                try:
                    self.send_response(HTTPStatus.PARTIAL_CONTENT)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{fsize}")
                    self.send_header("Content-Length", str(len(chunk)))
                    self._send_cache_headers(cache_control)
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            except ValueError:
                pass
        data = target.read_bytes()
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(data)))
            self._send_cache_headers(cache_control)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _serve_editor_bundle(self, rel_path: str, *, url_path: str) -> None:
        rel = rel_path.lstrip("/") or "index.html"
        root = self.server.editor_state.active_editor_dir()
        cc = (
            "public, max-age=31536000, immutable"
            if rel.startswith("assets/")
            else "no-store, no-cache, must-revalidate"
        )
        self._serve_dir_from_root(root, rel, url_path=url_path, allow_dir_listing=False, cache_control=cc)

    def do_GET(self) -> None:
        state = self.server.editor_state
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path == "/api/health":
                pstatus = state.preview_jobs.get_status()
                self._send_json(
                    {
                        "ok": True,
                        "warm_active": pstatus["warm_active"],
                        "boot_nonce": pstatus["boot_nonce"],
                        "cached_frames": pstatus["cached_frames"],
                        "port": self.server.server_port,
                        "preview_root": str(state.preview_root) if state.preview_root is not None else None,
                        "editor_url": "/editor/" if state.preview_root is not None else "/",
                    }
                )
                return

            if handle_catalog_get(self, state, path, qs):
                return
            if handle_project_get(self, state, path):
                return
            if handle_preview_get(self, state, path):
                return
            if handle_play_get(self, state, path):
                return
            if handle_autochess_get(self, state, path, qs):
                return
            if handle_cooperate_get(self, state, path, qs):
                return
            if handle_pack_get(self, state, path, qs):
                return
            if handle_wiki_get(self, state, path, qs):
                return
            if path == "/api/blueprint/status":
                bp_dir = _find_blueprint_dist_dir()
                self._send_json(
                    {
                        "ok": True,
                        "available": bp_dir is not None,
                        "url": "/blueprint/",
                    }
                )
                return
            if handle_setup_get(self, state, path):
                return

            if path in ("/favicon.ico", "/favicon.png"):
                self._serve_editor_bundle("favicon.png", url_path=path)
                return

            if path == "/blueprint":
                q = f"?{parsed.query}" if parsed.query else ""
                self._send_redirect(f"/blueprint/{q}")
                return
            if path.startswith("/blueprint/"):
                bp_dir = _find_blueprint_dist_dir()
                if bp_dir is None:
                    self._send_json(
                        {"ok": False, "error": "单位蓝图前端未构建 (apps/operator-blueprint/dist 缺失)"},
                        HTTPStatus.NOT_FOUND,
                    )
                    return
                rel = path[len("/blueprint/"):].lstrip("/") or "index.html"
                cc = (
                    "public, max-age=31536000, immutable"
                    if rel.startswith("assets/")
                    else "public, max-age=300" if rel.startswith("data/") else "no-store, no-cache, must-revalidate"
                )
                self._serve_dir_from_root(bp_dir, rel, url_path=path, allow_dir_listing=False, cache_control=cc)
                return

            # Clean direct path shortcuts (redirect /wiki, /roster, /modes, /setup -> SPA hash route)
            first_seg = path.lstrip("/").split("/", 1)[0].lower()
            if first_seg in ("wiki", "roster", "modes", "autochess", "cooperate", "roguelike", "setup", "map"):
                base_prefix = "/editor/" if state.preview_root is not None else "/"
                self._send_redirect(f"{base_prefix}#{path}")
                return

            if path in ("/skin-review", "/skin-review/"):
                review_file = STATIC_DIR / "skin_review.html"
                if not review_file.is_file():
                    self._send_json({"ok": False, "error": "skin_review.html not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(
                    review_file.read_bytes(),
                    "text/html; charset=utf-8",
                    cache_control="no-store, no-cache, must-revalidate",
                )
                return

            if path == "/editor":
                q = f"?{parsed.query}" if parsed.query else ""
                self._send_redirect(f"/editor/{q}")
                return
            if path.startswith("/editor/"):
                self._serve_editor_bundle(path[len("/editor/"):] or "index.html", url_path=path)
                return

            if state.preview_root is not None:
                self._serve_dir_from_root(
                    state.preview_root, path, url_path=path, allow_dir_listing=True, cache_control="no-cache"
                )
                return

            self._serve_editor_bundle(path, url_path=path)
        except (BrokenPipeError, ConnectionResetError):
            return
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            tb = traceback.format_exc()
            print(f"[map_editor] GET {path} failed: {exc}\n{tb[-1200:]}", file=sys.stderr, flush=True)
            self._send_json(
                {"ok": False, "error": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def do_POST(self) -> None:
        state = self.server.editor_state
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
            if handle_catalog_post(self, state, path, body):
                return
            if handle_project_post(self, state, path, body):
                return
            if handle_preview_post(self, state, path, body):
                return
            if handle_play_post(self, state, path, body):
                return
            if handle_autochess_post(self, state, path, body):
                return
            if handle_cooperate_post(self, state, path, body):
                return
            if handle_pack_post(self, state, path, body):
                return
            if handle_setup_post(self, state, path, body):
                return
            self._send_json({"ok": False, "error": f"未知的接口路径：{path}"}, HTTPStatus.NOT_FOUND)
        except (BrokenPipeError, ConnectionResetError):
            return
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
        except _PayloadTooLargeError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            tb = traceback.format_exc()
            print(f"[map_editor] POST {path} failed: {exc}\n{tb[-1200:]}", file=sys.stderr, flush=True)
            self._send_json(
                {"ok": False, "error": str(exc)},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )


class MapEditorHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        editor_state: EditorState,
        *,
        quiet: bool = False,
    ) -> None:
        self.editor_state = editor_state
        self.quiet = quiet
        super().__init__(server_address, MapEditorRequestHandler)


def create_server(
    *,
    host: str = "0.0.0.0",
    port: int = 8766,
    slot: str = "sw_editor",
    idle_timeout_sec: float = 600.0,
    preview_root: str | Path | None = None,
    quiet: bool = False,
    projects_dir: Path = EDITOR_PROJECTS_DIR,
    bundles_dir: Path = EXPORT_BUNDLES_DIR,
    web_dist_dir: Path = WEB_DIST_DIR,
    fast_opening: bool = True,
    fast_cleanup: bool = True,
) -> MapEditorHTTPServer:
    engine = RenderEngine(
        slot=slot,
        idle_timeout_sec=idle_timeout_sec,
        fast_opening=fast_opening,
        fast_cleanup=fast_cleanup,
    )
    resolved_preview = Path(preview_root).resolve() if preview_root is not None else None
    if resolved_preview is not None and not resolved_preview.is_dir():
        raise FileNotFoundError(f"Preview root directory not found: {resolved_preview}")
    state = EditorState(
        engine=engine,
        port=port,
        projects_dir=projects_dir,
        bundles_dir=bundles_dir,
        web_dist_dir=web_dist_dir,
        preview_root=resolved_preview,
    )
    return MapEditorHTTPServer((host, int(port)), state, quiet=quiet)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Arknights Custom Map Editor Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8766, help="Bind port (default: 8766)")
    parser.add_argument("--slot", default="sw_editor", help="Warm ArkStudioPlayer worker slot (default: sw_editor)")
    parser.add_argument("--idle-timeout", type=float, default=600.0, help="Warm player idle auto-shutdown seconds")
    parser.add_argument(
        "--preview-root",
        default=None,
        help="Optional root directory (e.g. ark-battle/exports/video_preview) to serve at / alongside /editor/ and /api/*",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress per-request access logs")
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="Open the browser automatically after the HTTP server has started listening",
    )
    args = parser.parse_args(argv)

    srv = create_server(
        host=args.host,
        port=args.port,
        slot=args.slot,
        idle_timeout_sec=args.idle_timeout,
        preview_root=args.preview_root,
        quiet=args.quiet,
    )

    def _handle_signal(_signum: int, _frame: Any) -> None:
        raise KeyboardInterrupt()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    print(
        f"[map_editor] Serving on http://{args.host}:{srv.server_port} "
        f"(slot={args.slot}, editor_dir={srv.editor_state.active_editor_dir()}, "
        f"preview_root={args.preview_root})",
        flush=True,
    )
    if args.open_browser:
        import webbrowser

        open_host = "127.0.0.1" if args.host in ("0.0.0.0", "", "::") else args.host
        suffix = "/"
        try:
            from map_editor.routes.setup_routes import collect_setup_status

            if not collect_setup_status().get("ready"):
                suffix = "/?setup=1"
        except Exception:
            pass
        open_url = f"http://{open_host}:{srv.server_port}{suffix}"
        print(f"[map_editor] Opening browser at {open_url}", flush=True)
        timer = threading.Timer(0.25, lambda: webbrowser.open(open_url))
        timer.daemon = True
        timer.start()
    def _prewarm_autochess() -> None:
        try:
            from map_editor.routes.autochess_routes import _ensure_manager as _ensure_ac_manager

            _ensure_ac_manager(srv.editor_state).catalog_payload()
        except Exception:
            pass

    threading.Thread(
        target=_prewarm_autochess,
        name="arkstudio-autochess-prewarm",
        daemon=True,
    ).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[map_editor] Shutting down cleanly...", flush=True)
    finally:
        ac_mgr = getattr(srv.editor_state, "autochess_manager", None)
        if ac_mgr is not None:
            try:
                ac_mgr.stop()
            except Exception:
                pass
        coop_mgr = getattr(srv.editor_state, "cooperate_manager", None)
        if coop_mgr is not None:
            try:
                coop_mgr.stop()
            except Exception:
                pass
        try:
            srv.editor_state.play_launcher.stop()
        except Exception:
            pass
        srv.editor_state.preview_jobs.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
