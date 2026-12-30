"""Interactive play session launch/status/stop & stage-bound Crisis Contract Board routes."""
from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from map_editor.project import compile_project


def handle_play_get(handler: Any, state: Any, path: str) -> bool:
    if path == "/api/play/status":
        handler._send_json(state.play_launcher.status())
        return True
    if path == "/api/play/crisis_stages":
        handler._send_json({"stages": state.preview_assets.get_crisis_stages()})
        return True
    return False


def _release_preview_worker(state: Any) -> None:
    """Stop the idle background 3D preview warm player so playable_window never competes for GPU/RAM."""
    jobs = getattr(state, "preview_jobs", None)
    if jobs is not None and hasattr(jobs, "restart_engine"):
        try:
            jobs.restart_engine()
            return
        except Exception:
            pass
    engine = getattr(state, "engine", None)
    if engine is None:
        return
    for method_name in ("restart", "close", "stop"):
        fn = getattr(engine, method_name, None)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass
            return


def handle_play_post(handler: Any, state: Any, path: str, body: Mapping[str, Any]) -> bool:
    if path == "/api/play/stop":
        handler._send_json(state.play_launcher.stop())
        return True

    if path == "/api/play/launch":
        target = str(body.get("target") or "project").strip().lower()
        stage_id = str(body.get("stage_id") or "").strip() or None
        proj = body.get("project")
        if target == "project" and not isinstance(proj, Mapping):
            handler._send_json(
                {"ok": False, "error": "缺少当前地图项目数据", "errors": ["缺少当前地图项目数据"]},
                HTTPStatus.BAD_REQUEST,
            )
            return True

        raw_squad = body.get("squad")
        if not isinstance(raw_squad, list):
            raw_squad = body.get("operators") if isinstance(body.get("operators"), list) else []

        raw_proj_mfs = body.get("project_custom_manifests")
        proj_mfs = [str(x) for x in raw_proj_mfs] if isinstance(raw_proj_mfs, list) else []

        raw_pack_ids = body.get("pack_ids")
        pack_ids = [str(x).strip() for x in raw_pack_ids if str(x).strip()] if isinstance(raw_pack_ids, list) else []

        raw_ep_rules = body.get("ep_rules")
        ep_rules = dict(raw_ep_rules) if isinstance(raw_ep_rules, Mapping) and raw_ep_rules else None

        raw_sel = body.get("selected_affix_ids")
        sel_ids = [str(x) for x in raw_sel] if isinstance(raw_sel, list) else None
        difficulty = str(body.get("difficulty") or "NORMAL")
        mode = str(body.get("mode") or "playable_window").strip().lower()

        if mode == "playable_window":
            _release_preview_worker(state)

        try:
            res = state.play_launcher.launch(
                target=target,
                project=proj if isinstance(proj, Mapping) else None,
                stage_id=stage_id,
                squad=raw_squad,
                compile_project_fn=lambda p, **kw: compile_project(p, theme_packs_root=state.theme_packs_root, **kw),
                project_custom_manifests=proj_mfs,
                pack_ids=pack_ids,
                ep_rules=ep_rules,
                mode=mode,
                display=str(body.get("display") or "").strip() or None,
                seed=int(body.get("seed", 123456) or 123456),
                difficulty=difficulty,
                selected_affix_ids=sel_ids,
            )
        except ValueError as exc:
            handler._send_json(
                {"ok": False, "error": str(exc), "errors": [str(exc)]},
                HTTPStatus.BAD_REQUEST,
            )
            return True
        handler._send_json(res)
        return True

    return False
