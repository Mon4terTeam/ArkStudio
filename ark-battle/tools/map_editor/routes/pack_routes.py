"""REST routes for ArkStudio Pack discovery and dry-run dependency / conflict resolution.

Exposes:
  - ``GET  /api/packs``         : list discovered packs (optional ``?mode=...&kind=...&tag=...``)
  - ``POST /api/packs/resolve`` : resolve root ``pack_ids`` / ``manifest_paths`` into a ``MountPlan``
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from map_editor._paths import REPO_ROOT, ensure_sys_paths, resolve_repo_manifest_path
from map_editor.routes import query_str

ensure_sys_paths()

from arkbattle.packs import LaunchAssembler, PackRegistry  # noqa: E402


def handle_pack_get(
    handler: Any,
    state: Any,
    path: str,
    qs: Mapping[str, Sequence[str]] | None = None,
) -> bool:
    del state
    if path != "/api/packs":
        return False

    params = qs or {}
    mode = query_str(params, "mode").strip() or None
    kind = query_str(params, "kind").strip() or None
    tag = query_str(params, "tag").strip() or None

    registry = PackRegistry.default()
    packs = registry.list_packs(kind=kind, mode=mode, tag=tag)
    handler._send_json(
        {
            "ok": True,
            "packs": [p.to_summary_dict(repo_root=REPO_ROOT) for p in packs],
            "load_errors": [{"path": fp, "error": err} for fp, err in registry.load_errors],
        }
    )
    return True


def handle_pack_post(
    handler: Any,
    state: Any,
    path: str,
    body: Mapping[str, Any],
) -> bool:
    del state
    if path != "/api/packs/resolve":
        return False

    mode = str(body.get("mode") or "standard").strip() or "standard"
    strict_modes = bool(body.get("strict_modes", True))

    roots: list[Any] = []
    raw_ids = body.get("pack_ids")
    if isinstance(raw_ids, list):
        for x in raw_ids:
            s = str(x or "").strip()
            if s:
                roots.append(s)

    raw_mfs = body.get("manifest_paths")
    if isinstance(raw_mfs, list):
        for raw_mf in raw_mfs:
            s = str(raw_mf or "").strip()
            if not s:
                continue
            try:
                roots.append(resolve_repo_manifest_path(s))
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return True

    assembler = LaunchAssembler(PackRegistry.default())
    plan = assembler.resolve(roots, mode=mode, strict_modes=strict_modes)
    handler._send_json(plan.to_dict(repo_root=REPO_ROOT))
    return True
