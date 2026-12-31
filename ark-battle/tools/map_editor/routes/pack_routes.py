"""REST routes for ArkStudio Pack discovery and dry-run dependency / conflict resolution.

Exposes:
  - ``GET  /api/packs``         : list discovered packs (optional ``?mode=...&kind=...&tag=...&exclude_kinds=...``)
  - ``POST /api/packs/resolve`` : resolve root ``pack_ids`` / ``manifest_paths`` / ``operator_ids`` into a ``MountPlan``
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from map_editor._paths import REPO_ROOT, ensure_sys_paths, resolve_repo_manifest_path
from map_editor.routes import query_str

ensure_sys_paths()

from arkbattle.packs import LaunchAssembler, PackRegistry  # noqa: E402
from arkbattle.remote_packs import resolve_implicit_unit_pack_refs  # noqa: E402


def _parse_exclude_kinds(params: Mapping[str, Sequence[str]]) -> set[str]:
    raw_vals = params.get("exclude_kinds")
    if not raw_vals:
        return set()
    items = [raw_vals] if isinstance(raw_vals, str) else list(raw_vals)
    out: set[str] = set()
    for raw in items:
        for part in str(raw or "").split(","):
            clean = part.strip()
            if clean:
                out.add(clean)
    return out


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
    exclude_kinds = _parse_exclude_kinds(params)

    registry = PackRegistry.default()
    packs = registry.list_packs(kind=kind, mode=mode, tag=tag)
    if exclude_kinds:
        packs = [p for p in packs if p.kind not in exclude_kinds]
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
    seen_str_roots: set[str] = set()
    raw_ids = body.get("pack_ids")
    if isinstance(raw_ids, list):
        for x in raw_ids:
            s = str(x or "").strip()
            if s and s not in seen_str_roots:
                seen_str_roots.add(s)
                roots.append(s)

    raw_mfs = body.get("manifest_paths")
    if isinstance(raw_mfs, list):
        for raw_mf in raw_mfs:
            s = str(raw_mf or "").strip()
            if not s:
                continue
            try:
                resolved_mf = resolve_repo_manifest_path(s)
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return True
            mf_key = str(resolved_mf)
            if mf_key not in seen_str_roots:
                seen_str_roots.add(mf_key)
                roots.append(resolved_mf)

    registry = PackRegistry.default()
    implicit_unit_ids: list[str] = []
    raw_op_ids = body.get("operator_ids")
    if raw_op_ids is not None:
        resolved_units = resolve_implicit_unit_pack_refs(raw_op_ids, registry=registry)
        for pid in resolved_units:
            if pid and pid not in seen_str_roots:
                seen_str_roots.add(pid)
                roots.append(pid)
                implicit_unit_ids.append(pid)

    assembler = LaunchAssembler(registry)
    plan = assembler.resolve(roots, mode=mode, strict_modes=strict_modes)
    payload = plan.to_dict(repo_root=REPO_ROOT)
    payload["implicit_unit_pack_ids"] = implicit_unit_ids
    handler._send_json(payload)
    return True
