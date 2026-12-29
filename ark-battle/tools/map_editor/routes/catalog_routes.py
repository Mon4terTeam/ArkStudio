"""Catalog, thumbnail, icon, tile-skin, and unified operator REST routes."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from http import HTTPStatus
import mimetypes
from typing import Any
from urllib.parse import unquote

from map_editor._paths import ensure_sys_paths
from map_editor.catalogs import get_operator_catalog, resolve_custom_asset_file
from map_editor.routes import query_int, query_str

ensure_sys_paths()

from custom_map_kit.functional_catalog import _resolve_canonical_theme_id  # noqa: E402


def handle_catalog_get(
    handler: Any,
    state: Any,
    path: str,
    qs: Mapping[str, Sequence[str]],
) -> bool:
    """Handle GET catalog/asset routes. Returns ``True`` if the path was handled."""
    assets = state.preview_assets

    if path == "/api/themes":
        handler._send_json({"themes": assets.get_themes_summary()})
        return True

    if path.startswith("/api/themes/"):
        cid_part = unquote(path[len("/api/themes/"):]).strip("/")
        handler._send_json(assets.get_theme_detail(cid_part))
        return True

    if path == "/api/surfaces":
        items = assets.list_surfaces()
        tf = query_str(qs, "theme")
        sf = query_str(qs, "slot")
        if tf:
            tcid = _resolve_canonical_theme_id(tf)
            items = [x for x in items if x["theme_id"] == tcid]
        if sf:
            items = [x for x in items if x["slot"] == sf]
        handler._send_json({"surfaces": items, "total": len(items)})
        return True

    if path.startswith("/api/surfaces/"):
        rest = unquote(path[len("/api/surfaces/"):]).strip("/")
        parts = rest.split("/", 1)
        if len(parts) != 2:
            handler._send_json({"ok": False, "error": f"Invalid surface path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        sp = assets.get_surface_png_path(parts[0], parts[1])
        if sp is None or not sp.is_file():
            handler._send_json({"ok": False, "error": f"Surface not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(sp.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/thumbs/stage_asset/"):
        rest = unquote(path[len("/api/thumbs/stage_asset/"):]).strip("/")
        parts = rest.split("/", 2)
        if len(parts) != 3:
            handler._send_json({"ok": False, "error": f"Invalid stage asset thumb path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        sp = assets.get_stage_asset_thumb_path(parts[0], parts[1], parts[2])
        if sp is None or not sp.is_file():
            handler._send_json({"ok": False, "error": f"Stage asset thumbnail not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(sp.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/thumbs/brush/"):
        rest = unquote(path[len("/api/thumbs/brush/"):]).strip("/")
        parts = rest.split("/", 1)
        if len(parts) != 2:
            handler._send_json({"ok": False, "error": f"Invalid brush thumb path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        bp = assets.get_brush_thumb_path(parts[0], parts[1])
        if bp is None or not bp.is_file():
            handler._send_json({"ok": False, "error": f"Brush thumbnail not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(bp.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/thumbs/prop/"):
        rest = unquote(path[len("/api/thumbs/prop/"):]).strip("/")
        parts = rest.split("/", 1)
        if len(parts) != 2:
            handler._send_json({"ok": False, "error": f"Invalid prop thumb path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        pp = assets.get_prop_thumb_path(parts[0], parts[1])
        if pp is None or not pp.is_file():
            handler._send_json({"ok": False, "error": f"Prop thumbnail not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(pp.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/thumbs/water/"):
        rest = unquote(path[len("/api/thumbs/water/"):]).strip("/")
        parts = rest.split("/", 1)
        if len(parts) != 2:
            handler._send_json({"ok": False, "error": f"Invalid water thumb path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        wbytes = assets.get_water_thumb_bytes(parts[0], parts[1])
        if not wbytes:
            handler._send_json({"ok": False, "error": f"Water thumbnail not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(wbytes, "image/png", cache_control="public, max-age=3600")
        return True

    if path.startswith("/api/thumbs/tile_skin/"):
        fname_part = unquote(path[len("/api/thumbs/tile_skin/"):]).strip("/")
        spath = assets.get_tile_skin_thumb_path(fname_part)
        if spath is None or not spath.is_file():
            handler._send_json({"ok": False, "error": f"Tile skin thumbnail not found: {fname_part}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(spath.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/thumbs/tile/"):
        tk_part = unquote(path[len("/api/thumbs/tile/"):]).strip("/")
        tbytes = assets.get_tile_thumb_bytes(tk_part)
        if not tbytes:
            handler._send_json({"ok": False, "error": f"Tile thumbnail not found: {tk_part}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(tbytes, "image/png", cache_control="public, max-age=3600")
        return True

    if path.startswith("/api/thumbs/"):
        cid_part = unquote(path[len("/api/thumbs/"):])
        tpath = assets.get_thumb_path(cid_part)
        if tpath is None or not tpath.is_file():
            handler._send_json({"ok": False, "error": f"Thumbnail not found: {cid_part}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(tpath.read_bytes(), "image/png", cache_control="public, max-age=3600")
        return True

    if path.startswith("/api/icons/custom_enemies/"):
        eid_part = unquote(path[len("/api/icons/custom_enemies/"):]).strip("/")
        ip = assets.get_custom_enemy_icon_path(eid_part)
        if ip is None or not ip.is_file():
            handler._send_json({"ok": False, "error": f"Custom enemy icon not found: {eid_part}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(ip.read_bytes(), handler._guess_content_type(ip), cache_control="public, max-age=3600")
        return True

    if path.startswith("/api/icons/"):
        rest = unquote(path[len("/api/icons/"):]).strip("/")
        parts = rest.split("/", 1)
        if len(parts) != 2 or parts[0] not in ("enemies", "traps", "operators"):
            handler._send_json({"ok": False, "error": f"Invalid icon path: {rest}"}, HTTPStatus.BAD_REQUEST)
            return True
        ip = state.icon_cache.get_icon_path(parts[0], parts[1])
        if ip is None or not ip.is_file():
            handler._send_json({"ok": False, "error": f"Icon not found: {rest}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(ip.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path == "/api/operators":
        rar = query_int(qs, "rarity")
        lim = query_int(qs, "limit")
        payload = get_operator_catalog(
            q=query_str(qs, "q"),
            profession=query_str(qs, "profession"),
            source=query_str(qs, "source", "all"),
            rarity=rar,
            limit=lim if (lim is not None and lim > 0) else None,
            icon_cache=state.icon_cache,
        )
        handler._send_json(payload)
        return True

    if path == "/api/operators/custom-asset":
        mf = query_str(qs, "manifest")
        rel = query_str(qs, "file")
        try:
            target = resolve_custom_asset_file(mf, rel)
        except PermissionError as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.FORBIDDEN)
            return True
        except ValueError as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        except FileNotFoundError as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
            return True
        ctype, _ = mimetypes.guess_type(str(target))
        handler._send_bytes(target.read_bytes(), ctype or "application/octet-stream", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/operators/avatar/"):
        char_id = unquote(path[len("/api/operators/avatar/"):]).strip("/")
        if not char_id:
            handler._send_json({"ok": False, "error": "Missing operator id"}, HTTPStatus.BAD_REQUEST)
            return True
        ip = state.icon_cache.get_icon_path("operators", char_id)
        if ip is None or not ip.is_file():
            handler._send_json({"ok": False, "error": f"Avatar not found: {char_id}"}, HTTPStatus.NOT_FOUND)
            return True
        handler._send_bytes(ip.read_bytes(), "image/png", cache_control="public, max-age=86400")
        return True

    if path.startswith("/api/catalog/enemies/") and path.endswith("/detail"):
        enemy_id = unquote(path[len("/api/catalog/enemies/") : -len("/detail")]).strip("/")
        if not enemy_id or "/" in enemy_id:
            handler._send_json(
                {"ok": False, "error": f"Invalid enemy id: {enemy_id!r}"},
                HTTPStatus.BAD_REQUEST,
            )
            return True
        raw_lvl = query_str(qs, "level", "0")
        try:
            lvl = int(raw_lvl) if raw_lvl else 0
        except ValueError:
            handler._send_json(
                {"ok": False, "error": f"Invalid level query parameter: {raw_lvl!r}"},
                HTTPStatus.BAD_REQUEST,
            )
            return True
        detail = assets.get_enemy_detail(enemy_id, level=lvl)
        if detail is None:
            handler._send_json(
                {"ok": False, "error": f"Enemy not found: {enemy_id}"},
                HTTPStatus.NOT_FOUND,
            )
            return True
        handler._send_json(detail)
        return True

    if path == "/api/enemies":
        items = assets.get_enemies_catalog()
        q = query_str(qs, "q").lower()
        lvl_f = query_str(qs, "level").upper()
        mot_f = query_str(qs, "motion").upper()
        src_f = query_str(qs, "source").lower()
        if src_f == "custom":
            items = [e for e in items if e.get("is_custom")]
        elif src_f == "official":
            items = [e for e in items if not e.get("is_custom")]
        if q:
            items = [
                e
                for e in items
                if q in str(e.get("name") or "").lower()
                or q in str(e.get("id") or "").lower()
                or q in str(e.get("index") or "").lower()
                or q in str(e.get("appellation") or "").lower()
                or q in str(e.get("source_manifest_name") or "").lower()
            ]
        if lvl_f:
            items = [e for e in items if e.get("levelType") == lvl_f]
        if mot_f:
            items = [e for e in items if e.get("motion") == mot_f]
        total = len(items)
        custom_count = sum(1 for e in items if e.get("is_custom"))
        off = max(0, query_int(qs, "offset", 0) or 0)
        lim = query_int(qs, "limit")
        if lim is not None and lim > 0:
            items = items[off : off + lim]
        elif off > 0:
            items = items[off:]
        handler._send_json({"enemies": items, "total": total, "custom_count": custom_count})
        return True

    if path == "/api/traps":
        items = assets.get_traps_catalog()
        q = query_str(qs, "q").lower()
        cat_f = query_str(qs, "category")
        if q:
            items = [
                t
                for t in items
                if q in t["name"].lower()
                or q in t["trap_id"].lower()
                or q in (t.get("description") or "").lower()
            ]
        if cat_f:
            items = [t for t in items if t.get("category") == cat_f]
        handler._send_json({"traps": items, "total": len(items)})
        return True

    if path == "/api/tiles":
        items = assets.get_tiles_catalog()
        q = query_str(qs, "q").lower()
        cat_f = query_str(qs, "category")
        if q:
            items = [
                t
                for t in items
                if q in t["name"].lower()
                or q in t["tile_key"].lower()
                or q in (t.get("description") or "").lower()
            ]
        if cat_f:
            items = [t for t in items if t.get("category") == cat_f]
        handler._send_json({"tiles": items, "total": len(items)})
        return True

    if path == "/api/tile_skins":
        tk = query_str(qs, "tile_key") or None
        handler._send_json(assets.get_tile_skins(tile_key=tk))
        return True

    if path == "/api/tile_skins/ambiguous":
        tk = query_str(qs, "tile_key") or None
        inc_dec = query_str(qs, "include_decided", "0").lower() in ("1", "true", "yes")
        handler._send_json(assets.get_ambiguous_tile_skins(tile_key=tk, include_decided=inc_dec))
        return True

    if path == "/api/assets/search":
        items = assets.search_cross_theme_assets(
            kind=query_str(qs, "kind", "all") or "all",
            q=query_str(qs, "q"),
            theme=query_str(qs, "theme"),
            limit=query_int(qs, "limit", 80) or 80,
        )
        handler._send_json({"assets": items, "total": len(items)})
        return True

    if path == "/api/stages":
        items = assets.get_stages_catalog()
        q = query_str(qs, "q").lower()
        cat_f = query_str(qs, "category")
        if q:
            items = [
                s
                for s in items
                if q in s["code"].lower()
                or q in s["name"].lower()
                or q in s["activity_name"].lower()
                or q in s["stage_id"].lower()
            ]
        if cat_f and cat_f != "全部":
            items = [s for s in items if s.get("category") == cat_f]
        handler._send_json({"stages": items, "total": len(items)})
        return True

    if path == "/api/functional":
        handler._send_json(assets.get_functional_catalog())
        return True

    if path == "/api/presets":
        handler._send_json(assets.get_presets())
        return True

    if path == "/api/affixes/catalog":
        handler._send_json(assets.get_affixes_catalog())
        return True

    return False


def handle_catalog_post(
    handler: Any,
    state: Any,
    path: str,
    body: Mapping[str, Any],
) -> bool:
    """Handle POST catalog mutation routes (tile-skin review)."""
    if path == "/api/tile_skins/review":
        cid = str(body.get("candidate_id") or "").strip()
        action = str(body.get("action") or "").strip()
        tk = str(body.get("tile_key") or "").strip() or None
        if not cid or not action:
            handler._send_json(
                {"ok": False, "error": "candidate_id and action are required"},
                HTTPStatus.BAD_REQUEST,
            )
            return True
        handler._send_json(state.preview_assets.review_ambiguous_skin(cid, action, tile_key=tk))
        return True
    return False
