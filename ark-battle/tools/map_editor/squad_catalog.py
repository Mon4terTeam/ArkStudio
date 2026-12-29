"""Thin compatibility facade re-exporting operator catalog, manifest merger, and play launcher."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import json
import mimetypes
from typing import Any
from urllib.parse import unquote

from map_editor._paths import (
    ARK_BATTLE_ROOT,
    DEFAULT_MERGED_MANIFESTS_DIR,
    DEFAULT_PLAY_RUNTIME_DIR,
    ensure_sys_paths,
)
from map_editor.catalogs import (
    PROFESSIONS,
    get_crisis_stages,
    get_default_icon_cache,
    get_operator_catalog,
    list_custom_operators,
    list_official_operators,
    resolve_custom_asset_file,
)
from map_editor.icon_cache import IconCache
from map_editor.play_launcher import (
    MAX_SQUAD_SIZE,
    PlaySessionLauncher,
    merge_explicit_manifests,
)
from map_editor.project import CompiledProject, compile_project

ensure_sys_paths()

from arkbattle.custom_ops.manifest_io import (  # noqa: E402
    collect_manifest_asset_paths as _collect_manifest_relative_paths,
)


class SquadHttpDispatcher:
    """Lightweight stdlib HTTP dispatcher for operator catalog and play launcher routes."""

    def __init__(
        self,
        *,
        get_project_fn: Callable[[], Mapping[str, Any] | None] | None = None,
        compile_project_fn: Callable[[Mapping[str, Any]], CompiledProject] | None = None,
        icon_cache: IconCache | None = None,
        launcher: PlaySessionLauncher | None = None,
    ) -> None:
        self.get_project_fn = get_project_fn
        self.compile_project_fn = compile_project_fn or compile_project
        self.icon_cache = icon_cache or get_default_icon_cache()
        self.launcher = launcher or PlaySessionLauncher()

    @staticmethod
    def _json_response(payload: Any, status: int = 200) -> tuple[int, str, bytes]:
        body = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        return status, "application/json; charset=utf-8", body

    def handle_request(
        self,
        method: str,
        path: str,
        query: Mapping[str, Sequence[str]] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> tuple[int, str, bytes] | None:
        m = str(method or "GET").upper()
        qs = query or {}

        def _q1(key: str, default: str = "") -> str:
            vals = qs.get(key)
            if not vals:
                return default
            return str(vals[0] if not isinstance(vals, str) else vals).strip()

        if m == "GET" and path == "/api/operators":
            rar_raw = _q1("rarity")
            lim_raw = _q1("limit")
            return self._json_response(
                get_operator_catalog(
                    q=_q1("q"),
                    profession=_q1("profession"),
                    source=_q1("source", "all"),
                    rarity=int(rar_raw) if rar_raw.isdigit() else None,
                    limit=int(lim_raw) if (lim_raw.isdigit() and int(lim_raw) > 0) else None,
                    icon_cache=self.icon_cache,
                )
            )

        if m == "GET" and path == "/api/operators/custom-asset":
            try:
                target = resolve_custom_asset_file(_q1("manifest"), _q1("file"))
            except PermissionError as exc:
                return self._json_response({"ok": False, "error": str(exc)}, 403)
            except ValueError as exc:
                return self._json_response({"ok": False, "error": str(exc)}, 400)
            except FileNotFoundError as exc:
                return self._json_response({"ok": False, "error": str(exc)}, 404)
            ctype, _ = mimetypes.guess_type(str(target))
            return 200, ctype or "application/octet-stream", target.read_bytes()

        if m == "GET" and path.startswith("/api/operators/avatar/"):
            char_id = unquote(path[len("/api/operators/avatar/"):]).strip("/")
            if not char_id:
                return self._json_response({"ok": False, "error": "Missing operator id"}, 400)
            ip = self.icon_cache.get_icon_path("operators", char_id)
            if ip is None or not ip.is_file():
                return self._json_response({"ok": False, "error": f"Avatar not found: {char_id}"}, 404)
            return 200, "image/png", ip.read_bytes()

        if m == "GET" and path == "/api/play/status":
            return self._json_response(self.launcher.status())

        if m == "GET" and path == "/api/play/crisis_stages":
            return self._json_response({"stages": get_crisis_stages()})

        if m == "POST" and path == "/api/play/stop":
            return self._json_response(self.launcher.stop())

        if m == "POST" and path == "/api/play/launch":
            req = body if isinstance(body, Mapping) else {}
            target = str(req.get("target") or "project").strip().lower()
            stage_id = str(req.get("stage_id") or "").strip() or None
            proj = req.get("project")
            if target == "project":
                if not isinstance(proj, Mapping):
                    proj = self.get_project_fn() if self.get_project_fn() is not None else None
                if not isinstance(proj, Mapping):
                    return self._json_response(
                        {"ok": False, "error": "缺少当前地图项目数据", "errors": ["缺少当前地图项目数据"]}, 400
                    )
            raw_squad = req.get("squad")
            if not isinstance(raw_squad, list):
                raw_squad = req.get("operators") if isinstance(req.get("operators"), list) else []
            raw_proj_mfs = req.get("project_custom_manifests")
            proj_mfs = [str(x) for x in raw_proj_mfs] if isinstance(raw_proj_mfs, list) else []
            raw_sel = req.get("selected_affix_ids")
            sel_ids = [str(x) for x in raw_sel] if isinstance(raw_sel, list) else None
            difficulty = str(req.get("difficulty") or "NORMAL")
            try:
                res = self.launcher.launch(
                    target=target,
                    project=proj if isinstance(proj, Mapping) else None,
                    stage_id=stage_id,
                    squad=raw_squad,
                    compile_project_fn=self.compile_project_fn,
                    project_custom_manifests=proj_mfs,
                    mode=str(req.get("mode") or "playable_window"),
                    display=str(req.get("display") or "").strip() or None,
                    seed=int(req.get("seed", 123456) or 123456),
                    difficulty=difficulty,
                    selected_affix_ids=sel_ids,
                )
            except ValueError as exc:
                return self._json_response({"ok": False, "error": str(exc), "errors": [str(exc)]}, 400)
            return self._json_response(res)

        return None

    def try_handle_stdlib(
        self,
        handler: Any,
        method: str,
        path: str,
        qs: Mapping[str, Sequence[str]] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> bool:
        result = self.handle_request(method, path, query=qs, body=body)
        if result is None:
            return False
        status, content_type, data = result
        cache_ctrl = "public, max-age=86400" if content_type.startswith("image/") else "no-store"
        handler._send_bytes(data, content_type, status=status, cache_control=cache_ctrl)
        return True


__all__ = [
    "ARK_BATTLE_ROOT",
    "DEFAULT_MERGED_MANIFESTS_DIR",
    "DEFAULT_PLAY_RUNTIME_DIR",
    "MAX_SQUAD_SIZE",
    "PROFESSIONS",
    "PlaySessionLauncher",
    "SquadHttpDispatcher",
    "_collect_manifest_relative_paths",
    "get_crisis_stages",
    "get_operator_catalog",
    "list_custom_operators",
    "list_official_operators",
    "merge_explicit_manifests",
    "resolve_custom_asset_file",
]
