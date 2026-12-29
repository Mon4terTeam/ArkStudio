"""Project CRUD, stage import, fast validation, compilation, and bundle export routes."""
from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any
from urllib.parse import unquote

from map_editor.project import (
    compile_project,
    compute_component_hints,
    import_stage_project,
    new_project,
    validate_project,
)


def handle_project_get(handler: Any, state: Any, path: str) -> bool:
    if path == "/api/projects":
        handler._send_json(state.list_projects())
        return True
    if path.startswith("/api/projects/"):
        name_part = unquote(path[len("/api/projects/"):]).strip("/")
        proj = state.load_project(name_part)
        handler._send_json({"ok": True, "project": proj})
        return True
    return False


def handle_project_post(handler: Any, state: Any, path: str, body: Mapping[str, Any]) -> bool:
    if path == "/api/projects/new":
        raw_large_cam = body.get("enable_large_map_camera", None)
        proj = new_project(
            width=int(body.get("width", 12)),
            height=int(body.get("height", 8)),
            theme_id=str(body.get("theme_id") or "act16side"),
            include_mechanics=bool(body.get("include_mechanics", False)),
            name=str(body.get("name") or "untitled"),
            camera_type=str(body.get("camera_type") or "none"),
            camera_view_level=int(body.get("camera_view_level", 2)),
            camera_start_grid=body.get("camera_start_grid"),
            camera_origin_offset=body.get("camera_origin_offset") or (0.0, 0.0, 0.0),
            camera_move_time=float(body.get("camera_move_time", 2.5)),
            vision_mode=str(body.get("vision_mode") or "none"),
            components=body.get("components") if isinstance(body.get("components"), dict) else None,
            enable_large_map_camera=(None if raw_large_cam is None else bool(raw_large_cam)),
            theme_packs_root=state.theme_packs_root,
        )
        handler._send_json({"ok": True, "project": proj, "hints": compute_component_hints(proj)})
        return True

    if path == "/api/projects/import_stage":
        stage_id = str(body.get("stage_id") or "").strip()
        if not stage_id:
            handler._send_json({"ok": False, "error": "stage_id is required"}, HTTPStatus.BAD_REQUEST)
            return True
        proj = import_stage_project(
            stage_id,
            theme_id=body.get("theme_id") or None,
            name=body.get("name") or None,
            theme_packs_root=state.theme_packs_root,
        )
        handler._send_json(
            {"ok": True, "stage_id": stage_id, "project": proj, "hints": compute_component_hints(proj)}
        )
        return True

    if path == "/api/projects/save":
        proj = body.get("project")
        if not isinstance(proj, dict):
            handler._send_json({"ok": False, "error": "project dict is required"}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(
            state.save_project(str(body.get("name") or proj.get("name") or "untitled"), proj)
        )
        return True

    if path == "/api/projects/validate":
        proj = body.get("project") if isinstance(body.get("project"), dict) else body
        raw_sel = body.get("selected_affix_ids")
        sel_ids = [str(x) for x in raw_sel] if isinstance(raw_sel, list) else None
        diff = str(body.get("difficulty") or "NORMAL")
        handler._send_json(
            validate_project(
                proj,
                theme_packs_root=state.theme_packs_root,
                difficulty=diff,
                selected_affix_ids=sel_ids,
            )
        )
        return True

    if path == "/api/projects/compile":
        proj = body.get("project") if isinstance(body.get("project"), dict) else body
        raw_sel = body.get("selected_affix_ids")
        sel_ids = [str(x) for x in raw_sel] if isinstance(raw_sel, list) else None
        diff = str(body.get("difficulty") or "NORMAL")
        compiled = compile_project(
            proj,
            theme_packs_root=state.theme_packs_root,
            difficulty=diff,
            selected_affix_ids=sel_ids,
        )
        handler._send_json(
            {
                "ok": len(compiled.errors) == 0,
                "map_config": compiled.map_config,
                "custom_level": compiled.level_doc,
                "rune_packages": compiled.rune_packages,
                "topology_hash": compiled.topology_hash,
                "visual_hash": compiled.visual_hash,
                "scene_name": compiled.scene_name,
                "use_native_scene": compiled.use_native_scene,
                "warnings": compiled.warnings,
                "errors": compiled.errors,
                "active_affix_count": compiled.active_affix_count,
                "total_score": compiled.total_score,
                "hints": compute_component_hints(proj),
            }
        )
        return True

    if path == "/api/projects/export_bundle":
        proj = body.get("project")
        if not isinstance(proj, dict):
            handler._send_json({"ok": False, "error": "project dict is required"}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(
            state.export_project_bundle(str(body.get("name") or proj.get("name") or "custom_map"), proj)
        )
        return True

    return False
