"""Shared mode-agnostic remote pack bundling, trust fingerprinting, and SHA-256 sync utilities.

Used by BOTH AutoChess (`arkbattle.autochess.lan_server`) and Co-op (`arkbattle.cooperate.lan_server`)
so LAN and centralized remote room servers share one audited security & transport layer:
  - Portable `pack_bundle` generation from an `AssembledLaunch` (rewriting manifest asset paths to
    SHA-256 keyed `/pack-assets/<key>` entries)
  - Canonical 16-hex SHA-256 trust fingerprinting (`inspect_remote_pack_trust`) covering packs,
    full `manifest_doc`, assets, `ep_rules`, `catalog_overrides`, custom maps/levels, and raw Lua
  - SSRF-safe, redirect-blocked, size-capped, SHA-256-verified remote asset download & manifest
    allowlist sanitization (`sync_remote_pack_bundle`)
  - URL normalization (preserving reverse-proxy paths & explicit HTTPS ports) and LAN IP detection
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
import copy
import hashlib
from http import HTTPStatus
from http.server import ThreadingHTTPServer
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import socket
import threading
import time
from typing import Any
import urllib.error
from urllib.parse import quote, unquote, urlparse
import urllib.request

from arkbattle.custom_ops.manifest_io import (
    is_foreign_wine_path,
    rewrite_manifest_paths,
    visit_manifest_asset_paths,
)

logger = logging.getLogger(__name__)

MAX_ASSET_COUNT = 256
MAX_SINGLE_ASSET_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BUNDLE_BYTES = 256 * 1024 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_JSON_RESP_BYTES = 16 * 1024 * 1024
MAX_LOBBY_POST_BYTES = 262144

_ASSET_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_WIN_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_ALLOWED_MANIFEST_KEYS: frozenset[str] = frozenset(
    {
        "schema",
        "preload",
        "external_assets",
        "ranges",
        "custom_elements",
        "custom_effects",
        "buffs",
        "operators",
        "tokens",
        "traps",
        "enemies",
        "scripts",
        "stage_mechanics",
        "ep_rules",
    }
)
_INTERNAL_ROOM_CFG_KEYS: frozenset[str] = frozenset({"pack_bundle_preview", "extra_pre_lua"})

_KNOWN_ENDPOINT_SUFFIXES = (
    "/api/join-info",
    "/api/status",
    "/join-info",
    "/status",
    "/lobby/join",
    "/lobby/heartbeat",
    "/lobby/leave",
    "/lobby",
)

_PROF_CODE_TO_INFO: dict[int, tuple[str, str]] = {
    512: ("PIONEER", "先锋"),
    1: ("WARRIOR", "近卫"),
    4: ("TANK", "重装"),
    2: ("SNIPER", "狙击"),
    32: ("CASTER", "术师"),
    8: ("MEDIC", "医疗"),
    16: ("SUPPORT", "辅助"),
    64: ("SPECIAL", "特种"),
}

_PROF_ALIAS_TO_INFO: dict[str, tuple[str, str]] = {
    "PIONEER": ("PIONEER", "先锋"),
    "VANGUARD": ("PIONEER", "先锋"),
    "先锋": ("PIONEER", "先锋"),
    "WARRIOR": ("WARRIOR", "近卫"),
    "GUARD": ("WARRIOR", "近卫"),
    "近卫": ("WARRIOR", "近卫"),
    "TANK": ("TANK", "重装"),
    "DEFENDER": ("TANK", "重装"),
    "重装": ("TANK", "重装"),
    "SNIPER": ("SNIPER", "狙击"),
    "狙击": ("SNIPER", "狙击"),
    "CASTER": ("CASTER", "术师"),
    "术师": ("CASTER", "术师"),
    "MEDIC": ("MEDIC", "医疗"),
    "医疗": ("MEDIC", "医疗"),
    "SUPPORT": ("SUPPORT", "辅助"),
    "SUPPORTER": ("SUPPORT", "辅助"),
    "辅助": ("SUPPORT", "辅助"),
    "SPECIAL": ("SPECIAL", "特种"),
    "SPECIALIST": ("SPECIAL", "特种"),
    "特种": ("SPECIAL", "特种"),
}


def _normalize_profession(raw: Any) -> tuple[str, str]:
    if isinstance(raw, bool):
        return ("SPECIAL", "特种")
    if isinstance(raw, int):
        return _PROF_CODE_TO_INFO.get(raw, ("SPECIAL", "特种"))
    if isinstance(raw, float) and raw.is_integer():
        return _PROF_CODE_TO_INFO.get(int(raw), ("SPECIAL", "特种"))
    if isinstance(raw, str):
        s = raw.strip()
        if s.isdigit():
            return _PROF_CODE_TO_INFO.get(int(s), ("SPECIAL", "特种"))
        hit = _PROF_ALIAS_TO_INFO.get(s.upper()) or _PROF_ALIAS_TO_INFO.get(s)
        if hit is not None:
            return hit
    return ("SPECIAL", "特种")


def extract_bundle_custom_operators(
    manifest_doc: Mapping[str, Any] | None,
    *,
    assets_by_key: Mapping[str, Path] | None = None,
    asset_base_url: str = "",
) -> list[dict[str, Any]]:
    """Extract normalized custom operator browse entries from a manifest doc or pack bundle.

    Each returned item contains ``{id, char_id, name, profession, profession_cn, rarity,
    is_custom: True, skills: [{index, skill_index, id, skill_id, name}], avatar_url,
    avatar_asset_key}``.
    """
    if not isinstance(manifest_doc, Mapping) or not manifest_doc:
        return []
    raw_ops: list[Any] = []
    if isinstance(manifest_doc.get("operators"), list):
        raw_ops.extend(manifest_doc["operators"])
    if isinstance(manifest_doc.get("characters"), list):
        raw_ops.extend(manifest_doc["characters"])

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    clean_base = asset_base_url.rstrip("/")

    for op in raw_ops:
        if not isinstance(op, Mapping):
            continue
        op_id = str(op.get("id") or "").strip()
        if not op_id or op_id in seen:
            continue
        seen.add(op_id)

        prof_id, prof_cn = _normalize_profession(op.get("profession"))
        try:
            rarity = max(1, min(6, int(op.get("rarity", 6) or 6)))
        except (TypeError, ValueError):
            rarity = 6

        skills_out: list[dict[str, Any]] = []
        raw_skills = op.get("skills")
        if isinstance(raw_skills, list):
            for idx, sk in enumerate(raw_skills):
                if not isinstance(sk, Mapping):
                    continue
                sk_id = str(sk.get("id") or sk.get("skillId") or f"skill_{idx + 1}").strip()
                sk_name = str(sk.get("name") or sk_id).strip()
                skills_out.append(
                    {
                        "index": idx,
                        "skill_index": idx,
                        "id": sk_id,
                        "skill_id": sk_id,
                        "name": sk_name,
                    }
                )

        avatar_key = ""
        avatar_url = ""
        raw_avatar = str(op.get("avatar_file") or op.get("icon_file") or "").strip()
        if raw_avatar:
            try:
                cand_key = validate_asset_key(raw_avatar)
                if assets_by_key is None or cand_key in assets_by_key:
                    avatar_key = cand_key
                    rel_url = f"/pack-assets/{quote(cand_key, safe='')}"
                    avatar_url = f"{clean_base}{rel_url}" if clean_base else rel_url
            except ValueError:
                pass

        out.append(
            {
                "id": op_id,
                "char_id": op_id,
                "name": str(op.get("name") or op_id).strip() or op_id,
                "profession": prof_id,
                "profession_cn": prof_cn,
                "rarity": rarity,
                "is_custom": True,
                "skills": skills_out,
                "avatar_url": avatar_url,
                "avatar_asset_key": avatar_key,
            }
        )
    return out


_AVATAR_FIELD_CANDIDATES: tuple[str, ...] = (
    "avatar_file",
    "avatar_path",
    "icon_file",
    "icon_path",
    "avatar",
    "icon",
    "portrait_file",
    "portrait_path",
)

_FALLBACK_AVATAR_REL_PATHS: tuple[str, ...] = (
    "assets/ui/avatar.png",
    "assets/ui/avatar.webp",
    "assets/ui/avatar.jpg",
    "assets/ui/avatar.jpeg",
    "assets/avatar.png",
    "assets/avatar.webp",
    "assets/avatar.jpg",
    "assets/avatar.jpeg",
    "assets/ui/icon.png",
    "assets/icon.png",
    "avatar.png",
    "icon.png",
)


def _compute_file_asset_key(abs_path: Path) -> tuple[str, str, int]:
    """Compute canonical ``(asset_key, sha256_hex, size_bytes)`` for an existing file."""
    data = abs_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", abs_path.name)
    safe_name = re.sub(r"\.\.+", "_", safe_name).lstrip(".") or "asset"
    key = validate_asset_key(f"{sha[:16]}_{safe_name}"[:128])
    return key, sha, len(data)


def _extract_unit_pack_manifest_doc(pack: Any) -> Mapping[str, Any] | None:
    """Load the operator manifest mapping from a ``PackRecord`` (inline contributions or source_path)."""
    contribs = getattr(pack, "contributions", None)
    if isinstance(contribs, Mapping):
        raw_mf = contribs.get("manifest")
        if isinstance(raw_mf, Mapping) and (raw_mf.get("operators") or raw_mf.get("characters")):
            return raw_mf

    src_path = getattr(pack, "source_path", None)
    if src_path is not None:
        try:
            p = Path(src_path)
            if p.is_file():
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    if isinstance(loaded.get("contributions"), Mapping) and isinstance(
                        loaded["contributions"].get("manifest"), Mapping
                    ):
                        cand_mf = loaded["contributions"]["manifest"]
                    elif isinstance(loaded.get("manifest"), Mapping):
                        cand_mf = loaded["manifest"]
                    else:
                        cand_mf = loaded
                    if isinstance(cand_mf, Mapping) and (
                        cand_mf.get("operators") or cand_mf.get("characters")
                    ):
                        return cand_mf
        except Exception:
            return None
    return None


def _extract_pack_require_ids(pack: Any) -> list[str]:
    req_ids: list[str] = []
    for req in getattr(pack, "requires", None) or ():
        if isinstance(req, str):
            target = req.strip()
        elif isinstance(req, Mapping):
            target = str(req.get("target") or req.get("id") or req.get("pack") or "").strip()
        else:
            target = str(getattr(req, "target", "") or "").strip()
        if target and target not in req_ids:
            req_ids.append(target)
    return req_ids


def _resolve_pack_base_dirs(pack: Any) -> list[Path]:
    dirs: list[Path] = []
    seen: set[Path] = set()
    raw_base = getattr(pack, "base_dir", None)
    if raw_base is not None:
        try:
            b = Path(raw_base).resolve()
            if b.is_dir() and b not in seen:
                seen.add(b)
                dirs.append(b)
        except OSError:
            pass
    raw_src = getattr(pack, "source_path", None)
    if raw_src is not None:
        try:
            parent = Path(raw_src).resolve().parent
            if parent.is_dir() and parent not in seen:
                seen.add(parent)
                dirs.append(parent)
        except OSError:
            pass
    return dirs


def _resolve_unit_avatar_file(
    raw_op: Mapping[str, Any],
    base_dirs: Sequence[Path],
    op_id: str,
) -> Path | None:
    """Resolve an operator's avatar image path from manifest fields or sibling ``assets/``."""
    for field in _AVATAR_FIELD_CANDIDATES:
        raw_val = str(raw_op.get(field) or "").strip()
        if not raw_val or is_foreign_wine_path(raw_val):
            continue
        cand_p = Path(raw_val)
        if cand_p.is_absolute():
            try:
                resolved = cand_p.resolve()
                if resolved.is_file():
                    return resolved
            except OSError:
                continue
        else:
            for bdir in base_dirs:
                try:
                    resolved = (bdir / cand_p).resolve()
                    if resolved.is_relative_to(bdir) and resolved.is_file():
                        return resolved
                except OSError:
                    continue

    # Sibling assets fallback (op_id-specific first, then generic avatar/icon)
    rel_fallbacks: list[str] = []
    if op_id and "/" not in op_id and "\\" not in op_id and ".." not in op_id:
        for ext in ("png", "webp", "jpg", "jpeg"):
            rel_fallbacks.append(f"assets/ui/{op_id}_avatar.{ext}")
            rel_fallbacks.append(f"assets/ui/{op_id}.{ext}")
            rel_fallbacks.append(f"assets/{op_id}_avatar.{ext}")
            rel_fallbacks.append(f"assets/{op_id}.{ext}")
    rel_fallbacks.extend(_FALLBACK_AVATAR_REL_PATHS)

    for bdir in base_dirs:
        for rel in rel_fallbacks:
            try:
                resolved = (bdir / rel).resolve()
                if resolved.is_relative_to(bdir) and resolved.is_file():
                    return resolved
            except OSError:
                continue
    return None


def discover_host_custom_unit_catalog(
    registry: Any = None,
    *,
    asset_base_url: str = "",
) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    """Discover host ``kind == "unit"`` custom operators along with SHA-256 keyed avatar assets.

    Returns ``(entries, avatar_assets_by_key)`` where every entry is strictly JSON-serializable,
    contains zero local filesystem paths, and formats ``avatar_url`` using the exact same
    convention as ``extract_bundle_custom_operators`` (``"{base}/pack-assets/{key}"`` when
    ``asset_base_url`` is set, or ``"/pack-assets/{key}"`` when empty).
    """
    if registry is None:
        from arkbattle.packs import PackRegistry

        registry = PackRegistry.default()

    packs = registry.list_packs(kind="unit") if hasattr(registry, "list_packs") else []
    out: list[dict[str, Any]] = []
    avatar_assets_by_key: dict[str, Path] = {}
    seen_char_ids: set[str] = set()
    clean_base = str(asset_base_url or "").rstrip("/")

    for pack in packs:
        if str(getattr(pack, "kind", "") or "").strip() != "unit":
            continue
        pack_id = str(getattr(pack, "id", "") or "").strip()
        if not pack_id:
            continue

        manifest_doc = _extract_unit_pack_manifest_doc(pack)
        if manifest_doc is None:
            continue

        req_ids = _extract_pack_require_ids(pack)
        base_dirs = _resolve_pack_base_dirs(pack)

        raw_op_by_id: dict[str, Mapping[str, Any]] = {}
        for sec in ("operators", "characters"):
            raw_list = manifest_doc.get(sec)
            if isinstance(raw_list, list):
                for raw_op in raw_list:
                    if isinstance(raw_op, Mapping):
                        rid = str(raw_op.get("id") or "").strip()
                        if rid and rid not in raw_op_by_id:
                            raw_op_by_id[rid] = raw_op

        for op in extract_bundle_custom_operators(manifest_doc):
            op_id = str(op.get("id") or "").strip()
            if not op_id or op_id in seen_char_ids:
                continue
            seen_char_ids.add(op_id)

            skills = [
                {
                    "index": int(sk.get("index", sk.get("skill_index", idx)) or 0),
                    "skill_index": int(sk.get("skill_index", sk.get("index", idx)) or 0),
                    "id": str(sk.get("id") or sk.get("skill_id") or f"skill_{idx + 1}"),
                    "skill_id": str(sk.get("skill_id") or sk.get("id") or f"skill_{idx + 1}"),
                    "name": str(sk.get("name") or f"技能{idx + 1}"),
                }
                for idx, sk in enumerate(op.get("skills") or ())
                if isinstance(sk, Mapping)
            ]

            avatar_asset_key = ""
            avatar_url = ""
            raw_op = raw_op_by_id.get(op_id)
            if raw_op is not None:
                avatar_path = _resolve_unit_avatar_file(raw_op, base_dirs, op_id)
                if avatar_path is not None:
                    try:
                        if avatar_path.stat().st_size <= MAX_SINGLE_ASSET_BYTES:
                            key, _sha, _size = _compute_file_asset_key(avatar_path)
                            avatar_assets_by_key[key] = avatar_path
                            avatar_asset_key = key
                            rel_url = f"/pack-assets/{quote(key, safe='')}"
                            avatar_url = f"{clean_base}{rel_url}" if clean_base else rel_url
                    except (OSError, ValueError):
                        pass

            out.append(
                {
                    "id": op_id,
                    "char_id": op_id,
                    "name": str(op.get("name") or op_id),
                    "profession": str(op.get("profession") or "SPECIAL"),
                    "profession_cn": str(op.get("profession_cn") or "特种"),
                    "rarity": int(op.get("rarity") or 6),
                    "skills": skills,
                    "pack_id": pack_id,
                    "requires": list(req_ids),
                    "is_custom": True,
                    "is_custom_unit": True,
                    "is_system_custom": False,
                    "modules": [],
                    "default_skill_index": max(0, len(skills) - 1) if skills else 0,
                    "default_uni_equip_id": "",
                    "avatar_asset_key": avatar_asset_key,
                    "avatar_url": avatar_url,
                }
            )

    out.sort(key=lambda item: (item["name"], item["char_id"]))
    return out, avatar_assets_by_key


def discover_custom_operator_units(registry: Any = None) -> list[dict[str, Any]]:
    """Discover registered custom operator units (`kind == "unit"`) from ``PackRegistry``.

    Returns deduplicated, deterministically sorted entries with zero local filesystem paths.
    """
    if registry is None:
        from arkbattle.packs import PackRegistry

        registry = PackRegistry.default()

    packs = registry.list_packs(kind="unit") if hasattr(registry, "list_packs") else []
    out: list[dict[str, Any]] = []
    seen_char_ids: set[str] = set()

    for pack in packs:
        if str(getattr(pack, "kind", "") or "").strip() != "unit":
            continue
        pack_id = str(getattr(pack, "id", "") or "").strip()
        if not pack_id:
            continue

        manifest_doc = _extract_unit_pack_manifest_doc(pack)
        if manifest_doc is None:
            continue

        req_ids = _extract_pack_require_ids(pack)

        for op in extract_bundle_custom_operators(manifest_doc):
            op_id = str(op.get("id") or "").strip()
            if not op_id or op_id in seen_char_ids:
                continue
            seen_char_ids.add(op_id)
            skills = [
                {
                    "skill_index": int(sk.get("skill_index", sk.get("index", idx)) or 0),
                    "skill_id": str(sk.get("skill_id") or sk.get("id") or f"skill_{idx + 1}"),
                    "name": str(sk.get("name") or f"技能{idx + 1}"),
                }
                for idx, sk in enumerate(op.get("skills") or ())
                if isinstance(sk, Mapping)
            ]
            out.append(
                {
                    "char_id": op_id,
                    "id": op_id,
                    "name": str(op.get("name") or op_id),
                    "profession": str(op.get("profession") or "SPECIAL"),
                    "profession_cn": str(op.get("profession_cn") or "特种"),
                    "rarity": int(op.get("rarity") or 6),
                    "is_custom_unit": True,
                    "is_system_custom": False,
                    "pack_id": pack_id,
                    "requires": list(req_ids),
                    "skills": skills,
                    "modules": [],
                    "default_skill_index": max(0, len(skills) - 1) if skills else 0,
                    "default_uni_equip_id": "",
                }
            )

    out.sort(key=lambda item: (item["name"], item["char_id"]))
    return out


_OFFICIAL_CHAR_IDS_LOCK = threading.Lock()
_OFFICIAL_CHAR_IDS_CACHE: frozenset[str] | None = None


def load_official_character_ids() -> frozenset[str]:
    """Return process-cached official ``character_table.json`` IDs (empty frozenset if unavailable)."""
    global _OFFICIAL_CHAR_IDS_CACHE
    with _OFFICIAL_CHAR_IDS_LOCK:
        if _OFFICIAL_CHAR_IDS_CACHE is not None:
            return _OFFICIAL_CHAR_IDS_CACHE
        ids: set[str] = set()
        try:
            from arkbattle._runtime_bridge import resolve_client_data_file

            ct_path = resolve_client_data_file("character_table.json")
            if ct_path is not None and Path(ct_path).is_file():
                raw = json.loads(Path(ct_path).read_text(encoding="utf-8"))
                ch_map = raw.get("Characters") or raw.get("characters") or raw
                if isinstance(ch_map, Mapping):
                    for k in ch_map.keys():
                        s = str(k or "").strip()
                        if s:
                            ids.add(s)
        except Exception:
            ids = set()
        _OFFICIAL_CHAR_IDS_CACHE = frozenset(ids)
        return _OFFICIAL_CHAR_IDS_CACHE


def resolve_implicit_unit_pack_refs(
    operator_ids: Iterable[Any],
    registry: Any = None,
) -> list[str]:
    """Map operator IDs (strings or squad/DIY dicts) to registered local unit pack IDs.

    Security invariant: ONLY maps ``char_id`` -> registered local ``PackRegistry`` ID;
    never accepts arbitrary filesystem paths from callers or remote clients.
    """
    if operator_ids is None:
        return []
    items: Iterable[Any] = [operator_ids] if isinstance(operator_ids, (str, bytes, Mapping)) else operator_ids
    wanted: list[str] = []
    seen_wanted: set[str] = set()
    for item in items:
        cid = ""
        if isinstance(item, str):
            cid = item.strip()
        elif isinstance(item, Mapping):
            cid = str(item.get("char_id") or item.get("id") or "").strip()
        if cid and cid not in seen_wanted:
            seen_wanted.add(cid)
            wanted.append(cid)
    if not wanted:
        return []

    by_char: dict[str, str] = {}
    for unit in discover_custom_operator_units(registry=registry):
        cid = str(unit.get("char_id") or "").strip()
        pid = str(unit.get("pack_id") or "").strip()
        if cid and pid and cid not in by_char:
            by_char[cid] = pid

    resolved: list[str] = []
    seen_packs: set[str] = set()
    for cid in wanted:
        pid = by_char.get(cid)
        if pid and pid not in seen_packs:
            seen_packs.add(pid)
            resolved.append(pid)
    resolved.sort()
    return resolved


class PackTrustRequiredError(ValueError):
    """Structured exception emitted as HTTP 403 when untrusted remote packs/scripts need user confirmation."""

    def __init__(
        self,
        *,
        room_address: str,
        pack_summaries: list[dict[str, Any]],
        pack_fingerprint: str,
        message: str = "该远程服务端挂载了未做安全沙箱限制的扩展包或自定义配置，请确认风险后再继续。",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.room_address = room_address
        self.pack_summaries = pack_summaries
        self.pack_fingerprint = pack_fingerprint

    def to_payload(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": "PACK_TRUST_REQUIRED",
            "error": self.message,
            "room_address": self.room_address,
            "pack_summaries": self.pack_summaries,
            "pack_fingerprint": self.pack_fingerprint,
        }


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects during remote pack asset downloads to prevent cross-origin SSRF."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise ValueError(f"安全限制：远程资源下载不允许重定向 (HTTP {code})")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32


_ReusableThreadingHTTPServer = ReusableThreadingHTTPServer


def read_bounded_json_response(resp: Any, max_bytes: int = MAX_JSON_RESP_BYTES) -> Any:
    """Read and parse a JSON HTTP response enforcing a strict upper byte bound."""
    raw = resp.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"远程响应体超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
    return json.loads(raw.decode("utf-8"))


def validate_asset_key(key: Any) -> str:
    clean = str(key or "").strip()
    if not clean or ".." in clean or not _ASSET_KEY_RE.match(clean):
        raise ValueError(f"非法的远程资源文件名：{key!r}")
    stem = clean.split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_NAMES:
        raise ValueError(f"非法的系统保留文件名：{key!r}")
    return clean


_validate_asset_key = validate_asset_key


def strip_internal_room_config(room_cfg: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(room_cfg, Mapping):
        return {}
    return {
        str(k): copy.deepcopy(v)
        for k, v in room_cfg.items()
        if str(k) not in _INTERNAL_ROOM_CFG_KEYS
    }


_strip_internal_room_config = strip_internal_room_config


def serve_pack_asset_bytes(
    asset_key: str,
    assets_by_key: Mapping[str, Path],
) -> tuple[str, bytes] | None:
    """Validate ``asset_key`` and return ``(content_type, raw_bytes)`` or ``None`` if absent."""
    clean = validate_asset_key(asset_key)
    path = assets_by_key.get(clean)
    if path is None or not path.is_file():
        return None
    ctype, _ = mimetypes.guess_type(str(path))
    return (ctype or "application/octet-stream"), path.read_bytes()


def build_pack_bundle_payload(assembled: Any) -> tuple[dict[str, Any], dict[str, Path]]:
    """Build portable pack bundle metadata + ``{asset_key: abs_path}`` from an ``AssembledLaunch``.

    Shared by BOTH AutoChess and Co-op hosts and lobby previews so ``pack_fingerprint`` stays
    identical before and after match start.
    """
    assets_by_key: dict[str, Path] = {}
    packs_meta: list[dict[str, Any]] = []
    manifest_doc: dict[str, Any] | None = None
    manifest_base_dir: Path | None = None
    assets_list: list[dict[str, Any]] = []

    if assembled is not None:
        mp = getattr(assembled, "mount_plan", None)
        if mp is not None:
            for p in getattr(mp, "packs", ()):
                pid = str(getattr(p, "id", "") or "")
                if not pid or pid.startswith("__inline_"):
                    continue
                packs_meta.append(
                    {
                        "id": pid,
                        "name": str(getattr(p, "name", "") or pid),
                        "version": str(getattr(p, "version", "") or "1.0.0"),
                        "description": str(getattr(p, "description", "") or ""),
                        "kind": str(getattr(p, "kind", "") or ""),
                    }
                )
        raw_doc = getattr(assembled, "merged_manifest_doc", None)
        raw_path = getattr(assembled, "merged_manifest_path", None)
        if isinstance(raw_doc, Mapping) and raw_doc:
            manifest_doc = copy.deepcopy(dict(raw_doc))
            if raw_path is not None:
                manifest_base_dir = Path(raw_path).resolve().parent

    if manifest_doc is not None:
        seen_keys: set[str] = set()

        def _bundle_asset(
            _label: str,
            raw_path_str: str,
            setter: Any,
            _sec: str,
            _kind: str,
            _uid: str,
        ) -> None:
            s = str(raw_path_str or "").strip()
            if not s:
                return
            if is_foreign_wine_path(s):
                raise FileNotFoundError(f"扩展包资源路径无效（无法打包外机路径）：{s}")
            p = Path(s)
            abs_p = (
                p.resolve()
                if p.is_absolute()
                else ((manifest_base_dir / p).resolve() if manifest_base_dir is not None else p.resolve())
            )
            if not abs_p.is_file():
                raise FileNotFoundError(f"扩展包引用的资源文件不存在：{s}")
            key, sha, size = _compute_file_asset_key(abs_p)
            assets_by_key[key] = abs_p
            setter(key)
            if key not in seen_keys:
                seen_keys.add(key)
                assets_list.append(
                    {
                        "key": key,
                        "filename": abs_p.name,
                        "sha256": sha,
                        "size": size,
                        "url": f"/pack-assets/{key}",
                    }
                )

        visit_manifest_asset_paths(manifest_doc, _bundle_asset)

    return (
        {
            "packs": packs_meta,
            "manifest_doc": manifest_doc,
            "assets": assets_list,
        },
        assets_by_key,
    )


def inspect_remote_pack_trust(info: Mapping[str, Any]) -> tuple[bool, str, list[dict[str, Any]]]:
    """Inspect remote ``join_info`` / lobby descriptor for any untrusted packs, manifests, maps, or Lua.

    Returns ``(requires_trust, pack_fingerprint, pack_summaries)`` where ``pack_fingerprint`` is a
    canonical 16-hex SHA-256 over ALL untrusted payloads.
    """
    room_cfg = info.get("room_config") if isinstance(info.get("room_config"), Mapping) else {}
    pack_bundle = info.get("pack_bundle") if isinstance(info.get("pack_bundle"), Mapping) else {}

    packs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for src in (
        pack_bundle.get("packs"),
        info.get("pack_summaries"),
        room_cfg.get("pack_summaries"),
    ):
        if isinstance(src, list):
            for item in src:
                if not isinstance(item, Mapping):
                    continue
                pid = str(item.get("id") or "").strip()
                if not pid or pid in seen_ids:
                    continue
                seen_ids.add(pid)
                summary_entry: dict[str, Any] = {
                    "id": pid,
                    "name": str(item.get("name") or pid),
                    "version": str(item.get("version") or "1.0.0"),
                    "description": str(item.get("description") or ""),
                }
                if item.get("kind"):
                    summary_entry["kind"] = str(item.get("kind"))
                if item.get("origin"):
                    summary_entry["origin"] = str(item.get("origin"))
                packs.append(summary_entry)

    for raw_pid_list in (info.get("pack_ids"), room_cfg.get("pack_ids")):
        if isinstance(raw_pid_list, list):
            for raw_pid in raw_pid_list:
                pid = str(raw_pid or "").strip()
                if pid and pid not in seen_ids:
                    seen_ids.add(pid)
                    packs.append({"id": pid, "name": pid, "version": "", "description": ""})

    manifest_doc = pack_bundle.get("manifest_doc")
    if not isinstance(manifest_doc, Mapping) or not manifest_doc:
        top_mf = info.get("manifest_doc")
        manifest_doc = top_mf if isinstance(top_mf, Mapping) and top_mf else None
    has_manifest = bool(manifest_doc)

    assets = pack_bundle.get("assets") if isinstance(pack_bundle.get("assets"), list) else []
    has_ep_rules = bool(isinstance(room_cfg.get("ep_rules"), Mapping) and room_cfg.get("ep_rules"))
    has_cat_ov = bool(
        isinstance(room_cfg.get("catalog_overrides"), Mapping) and room_cfg.get("catalog_overrides")
    )

    custom_level = info.get("custom_level")
    if not isinstance(custom_level, Mapping) or not custom_level:
        custom_level = room_cfg.get("custom_level") if isinstance(room_cfg.get("custom_level"), Mapping) else None
    custom_map = info.get("custom_map")
    if not isinstance(custom_map, Mapping) or not custom_map:
        custom_map = room_cfg.get("custom_map") if isinstance(room_cfg.get("custom_map"), Mapping) else None
    custom_map_sha = str(info.get("custom_map_sha256") or room_cfg.get("custom_map_sha256") or "").strip()
    has_custom_map = bool(custom_level or custom_map or custom_map_sha)
    if has_custom_map and "__custom_map__" not in seen_ids:
        seen_ids.add("__custom_map__")
        proj_label = str(info.get("project_name") or room_cfg.get("project_name") or "自定义地图").strip()
        packs.append(
            {
                "id": "__custom_map__",
                "name": f"自定义地图：{proj_label}",
                "version": "",
                "description": "房主下发的自定义关卡地形、波次与地图配置。",
            }
        )

    raw_extra = info.get("extra_pre_lua")
    extra_lua = str(raw_extra) if isinstance(raw_extra, str) else ""
    has_structured_ov = "client_overrides" in info and isinstance(info.get("client_overrides"), Mapping)
    raw_pre = info.get("pre_lua")
    pre_lua_str = str(raw_pre) if isinstance(raw_pre, str) else ""

    raw_script = ""
    if has_structured_ov:
        if extra_lua.strip():
            raw_script = extra_lua
    else:
        if extra_lua.strip():
            raw_script = extra_lua
        elif pre_lua_str.strip():
            raw_script = pre_lua_str
    has_raw_script = bool(raw_script.strip())
    raw_lua_sha256 = hashlib.sha256(raw_script.encode("utf-8")).hexdigest() if has_raw_script else ""

    if has_raw_script and "__raw_lua__" not in seen_ids:
        seen_ids.add("__raw_lua__")
        packs.append(
            {
                "id": "__raw_lua__",
                "name": "远端可执行 Lua 脚本",
                "version": "",
                "description": "服务端附加了自定义 Lua 脚本代码，将在客户端内直接执行。",
            }
        )

    requires_trust = bool(
        packs or has_manifest or assets or has_ep_rules or has_cat_ov or has_custom_map or has_raw_script
    )
    if not requires_trust:
        return False, "", []

    asset_tuples = sorted(
        (
            str(a.get("key") or ""),
            str(a.get("sha256") or "").lower(),
            int(a.get("size") or 0)
            if isinstance(a.get("size"), (int, float)) and not isinstance(a.get("size"), bool)
            else 0,
        )
        for a in assets
        if isinstance(a, Mapping)
    )
    fp_obj: dict[str, Any] = {
        "pack_ids": sorted(p["id"] for p in packs),
        "manifest_doc": manifest_doc,
        "assets": asset_tuples,
        "ep_rules": room_cfg.get("ep_rules") if has_ep_rules else None,
        "catalog_overrides": room_cfg.get("catalog_overrides") if has_cat_ov else None,
        "raw_lua_sha256": raw_lua_sha256,
    }
    if has_custom_map:
        if custom_map_sha:
            fp_obj["custom_map_sha256"] = custom_map_sha
        else:
            fp_obj["custom_map_sha256"] = hashlib.sha256(
                json.dumps(
                    {"level": custom_level, "map": custom_map},
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
    fp = hashlib.sha256(
        json.dumps(fp_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return True, fp, packs


def normalize_remote_base_url(address: str, *, default_port: int = 19101) -> str:
    """Normalize a room / server address into a base HTTP(S) URL (preserving reverse-proxy paths)."""
    raw = str(address or "").strip()
    if not raw:
        raise ValueError(f"请输入服务端 / 房间地址（例如 host:{default_port} 或 https://example.com/room）")
    has_explicit_scheme = "://" in raw
    url_str = raw if has_explicit_scheme else ("http://" + raw)
    parsed = urlparse(url_str)
    scheme = (parsed.scheme or "http").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"不支持的协议类型: {scheme}（仅支持 http / https）")
    host = parsed.hostname
    if not host:
        raise ValueError(f"无法解析服务端地址: {address}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("端口格式无效，请检查房间地址") from exc
    host_fmt = f"[{host}]" if (":" in host and not host.startswith("[")) else host

    if port is not None:
        netloc = f"{host_fmt}:{port}"
    elif has_explicit_scheme:
        netloc = host_fmt
    else:
        netloc = f"{host_fmt}:{default_port}"

    path = (parsed.path or "").rstrip("/")
    for suffix in _KNOWN_ENDPOINT_SUFFIXES:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return f"{scheme}://{netloc}{path}"


def sync_remote_pack_bundle(
    base_url: str,
    join_info: Mapping[str, Any],
    state_root: Path,
) -> Path | None:
    """Download any missing host pack assets (SHA-256 verified) and materialize a sanitized local manifest.

    Enforces strict SSRF protection (ignores remote ``url``, blocks HTTP redirects), asset key
    validation, single/total size caps, mandatory SHA-256 verification, unbundled path rejection,
    and C++ manifest allowlist sanitization.
    """
    pack_bundle = join_info.get("pack_bundle")
    manifest_doc: Any = None
    asset_entries: list[Mapping[str, Any]] = []
    if isinstance(pack_bundle, Mapping):
        manifest_doc = pack_bundle.get("manifest_doc")
        raw_assets = pack_bundle.get("assets")
        if raw_assets is not None:
            if not isinstance(raw_assets, list):
                raise ValueError("远程扩展包 assets 字段格式无效")
            for a in raw_assets:
                if not isinstance(a, Mapping):
                    raise ValueError("远程扩展包 assets 条目格式无效")
                asset_entries.append(a)
    if manifest_doc is None:
        manifest_doc = join_info.get("manifest_doc")

    if not isinstance(manifest_doc, Mapping) or not manifest_doc:
        return None

    if len(asset_entries) > MAX_ASSET_COUNT:
        raise ValueError(f"远程扩展包资源数量超过上限 ({MAX_ASSET_COUNT})")

    remote_root = (Path(state_root).resolve() / "remote-packs").resolve()
    assets_dir = (remote_root / "assets").resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)

    opener = urllib.request.build_opener(_NoRedirectHandler())
    downloaded_map: dict[str, Path] = {}
    clean_base = base_url.rstrip("/")
    total_bytes = 0

    for item in asset_entries:
        key = validate_asset_key(item.get("key") or "")
        expected_sha = str(item.get("sha256") or "").strip().lower()
        if not _SHA256_HEX_RE.match(expected_sha):
            raise ValueError(f"远程资源缺少有效的 SHA-256 校验值：{key}")
        raw_decl_size = item.get("size")
        if raw_decl_size is not None:
            if isinstance(raw_decl_size, bool) or not isinstance(raw_decl_size, (int, float)):
                raise ValueError(f"远程资源声明的大小字段无效：{key}")
            if int(raw_decl_size) < 0 or int(raw_decl_size) > MAX_SINGLE_ASSET_BYTES:
                raise ValueError(
                    f"远程资源大小超过单文件上限 ({MAX_SINGLE_ASSET_BYTES // (1024 * 1024)} MB)：{key}"
                )

        dst = (assets_dir / key).resolve()
        if not dst.is_relative_to(assets_dir):
            raise ValueError(f"非法的远程资源写入路径：{key}")

        need_dl = True
        asset_size = 0
        if dst.is_file():
            existing_size = dst.stat().st_size
            if existing_size <= MAX_SINGLE_ASSET_BYTES:
                h_cur = hashlib.sha256()
                with dst.open("rb") as efh:
                    while True:
                        buf = efh.read(65536)
                        if not buf:
                            break
                        h_cur.update(buf)
                if h_cur.hexdigest().lower() == expected_sha:
                    need_dl = False
                    asset_size = existing_size

        if need_dl:
            url = f"{clean_base}/pack-assets/{quote(key, safe='')}"
            tmp_path = assets_dir / f".{key}.{os.getpid()}.{threading.get_ident()}.tmp"
            h_dl = hashlib.sha256()
            dl_size = 0
            try:
                with opener.open(url, timeout=30) as resp, tmp_path.open("wb") as tfh:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        dl_size += len(chunk)
                        if dl_size > MAX_SINGLE_ASSET_BYTES:
                            raise ValueError(
                                f"远程资源下载超过单文件大小上限 ({MAX_SINGLE_ASSET_BYTES // (1024 * 1024)} MB)：{key}"
                            )
                        if total_bytes + dl_size > MAX_TOTAL_BUNDLE_BYTES:
                            raise ValueError(
                                f"远程扩展包总大小超过上限 ({MAX_TOTAL_BUNDLE_BYTES // (1024 * 1024)} MB)"
                            )
                        h_dl.update(chunk)
                        tfh.write(chunk)
                got_sha = h_dl.hexdigest().lower()
                if got_sha != expected_sha:
                    raise RuntimeError(
                        f"远程资源校验失败（{key}）：期望 {expected_sha[:12]}，实际 {got_sha[:12]}"
                    )
                os.replace(tmp_path, dst)
                asset_size = dl_size
                logger.info("Synced remote pack asset %s (%d bytes)", key, dl_size)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

        total_bytes += asset_size
        if total_bytes > MAX_TOTAL_BUNDLE_BYTES:
            raise ValueError(
                f"远程扩展包总大小超过上限 ({MAX_TOTAL_BUNDLE_BYTES // (1024 * 1024)} MB)"
            )
        downloaded_map[key] = dst

    sanitized_doc: dict[str, Any] = {}
    for mk, mv in manifest_doc.items():
        if isinstance(mk, str) and mk in _ALLOWED_MANIFEST_KEYS:
            sanitized_doc[mk] = copy.deepcopy(mv)

    if "scripts" in sanitized_doc and sanitized_doc["scripts"] is not None:
        raw_scripts = sanitized_doc["scripts"]
        if not isinstance(raw_scripts, list):
            raise ValueError("远程清单 scripts 字段必须是数组")
        for s_entry in raw_scripts:
            if not isinstance(s_entry, Mapping):
                raise ValueError("远程清单 scripts 条目必须是对象")
            if "source_file" in s_entry:
                raise ValueError("安全限制：远程清单脚本不允许引用 source_file 本地文件路径")

    def _rewrite_local(raw_path_str: str, _sec: str, _kind: str) -> str:
        s = str(raw_path_str or "").strip()
        if not s:
            return s
        if s not in downloaded_map:
            raise ValueError(f"远程清单包含未随包下发的本地路径：{s}")
        return f"assets/{s}"

    local_doc = rewrite_manifest_paths(sanitized_doc, _rewrite_local)
    raw_bytes = (json.dumps(local_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if len(raw_bytes) > MAX_MANIFEST_BYTES:
        raise ValueError(f"远程清单体积超过上限 ({MAX_MANIFEST_BYTES // (1024 * 1024)} MB)")
    digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
    out_path = remote_root / f"remote_manifest_{digest}.json"
    if not out_path.is_file() or out_path.read_bytes() != raw_bytes:
        tmp_mf = remote_root / f".remote_manifest_{digest}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            tmp_mf.write_bytes(raw_bytes)
            os.replace(tmp_mf, out_path)
        except BaseException:
            tmp_mf.unlink(missing_ok=True)
            raise
    return out_path


def detect_lan_ip() -> str:
    """Return this machine's preferred LAN IPv4 address (falls back to 127.0.0.1)."""
    for target in (("223.5.5.5", 80), ("8.8.8.8", 80), ("1.1.1.1", 80)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(target)
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
        except OSError:
            pass
        finally:
            sock.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def _json_signature(obj: Any) -> str:
    if not obj:
        return ""
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class RoomPackSyncHost:
    """Thread-safe mode-agnostic server-side room pack assembly, caching, freeze, and asset manager.

    Usable by ``AutoChessLanLobby`` / ``AutoChessLanHost``, ``CooperateLanHost``, and future
    dedicated servers to guarantee identical pack resolution, origin tagging, custom-unit
    advertisement, avatar serving, and lobby-to-match trust fingerprint stability.
    """

    def __init__(
        self,
        *,
        mode: str,
        out_dir: Path | None = None,
        registry: Any | None = None,
        validate_assets: bool = True,
        strict_modes: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self.mode: str = str(mode or "standard").strip() or "standard"
        self.out_dir: Path | None = Path(out_dir).resolve() if out_dir is not None else None
        self._registry: Any | None = registry
        self._effective_registry: Any | None = registry
        self.validate_assets: bool = bool(validate_assets)
        self.strict_modes: bool = bool(strict_modes)

        self._catalog_units: list[dict[str, Any]] = []
        self._catalog_avatar_assets: dict[str, Path] = {}

        self._assembled: Any | None = None
        self._raw_pack_bundle: dict[str, Any] = {"packs": [], "manifest_doc": None, "assets": []}
        self._pack_bundle: dict[str, Any] = {"packs": [], "manifest_doc": None, "assets": []}
        self._bundle_assets: dict[str, Path] = {}
        self._served_assets: dict[str, Path] = {}
        self._explicit_pack_ids: list[str] = []
        self._implicit_unit_pack_ids: list[str] = []
        self._extra_pre_lua: str = ""
        self._last_cache_sig: Any = None
        self._frozen: bool = False

        self.refresh_unit_catalog()

    def _get_registry_locked(self) -> Any:
        if self._registry is not None:
            return self._registry
        if self._effective_registry is None:
            from arkbattle.packs import PackRegistry

            self._effective_registry = PackRegistry.default()
        return self._effective_registry

    def refresh_unit_catalog(self) -> list[dict[str, Any]]:
        """Re-scan host ``kind == "unit"`` packs & avatar assets and refresh served asset map."""
        with self._lock:
            if self._registry is None:
                from arkbattle.packs import PackRegistry

                self._effective_registry = PackRegistry.default()
            reg = self._get_registry_locked()
            entries, avatar_assets = discover_host_custom_unit_catalog(registry=reg, asset_base_url="")
            self._catalog_units = entries
            self._catalog_avatar_assets = dict(avatar_assets)
            self._served_assets = {**self._catalog_avatar_assets, **self._bundle_assets}
            return copy.deepcopy(self._catalog_units)

    def freeze(self) -> None:
        """Freeze the active pack bundle snapshot (e.g. at match start) so non-forced sync is a no-op."""
        with self._lock:
            self._frozen = True

    def unfreeze(self) -> None:
        """Unfreeze the pack sync manager so subsequent ``sync()`` calls update normally."""
        with self._lock:
            self._frozen = False

    @property
    def is_frozen(self) -> bool:
        with self._lock:
            return self._frozen

    @property
    def assembled(self) -> Any | None:
        with self._lock:
            return self._assembled

    @property
    def pack_bundle(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._pack_bundle)

    @property
    def pack_summaries(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(list(self._pack_bundle.get("packs") or ()))

    @property
    def pack_ids(self) -> list[str]:
        with self._lock:
            return [
                str(p.get("id") or "").strip()
                for p in (self._pack_bundle.get("packs") or ())
                if isinstance(p, Mapping) and str(p.get("id") or "").strip()
            ]

    @property
    def explicit_pack_ids(self) -> list[str]:
        with self._lock:
            return list(self._explicit_pack_ids)

    @property
    def implicit_unit_pack_ids(self) -> list[str]:
        with self._lock:
            return list(self._implicit_unit_pack_ids)

    @property
    def assets_by_key(self) -> dict[str, Path]:
        with self._lock:
            return dict(self._served_assets)

    def _build_snapshot_locked(self) -> dict[str, Any]:
        pack_bundle = copy.deepcopy(self._pack_bundle)
        pack_summaries = copy.deepcopy(list(pack_bundle.get("packs") or ()))
        pack_ids = [
            str(p.get("id") or "").strip()
            for p in pack_summaries
            if isinstance(p, Mapping) and str(p.get("id") or "").strip()
        ]
        return {
            "assembled": self._assembled,
            "pack_bundle": pack_bundle,
            "pack_summaries": pack_summaries,
            "pack_ids": pack_ids,
            "explicit_pack_ids": list(self._explicit_pack_ids),
            "implicit_unit_pack_ids": list(self._implicit_unit_pack_ids),
            "assets_by_key": dict(self._served_assets),
            "extra_pre_lua": self._extra_pre_lua,
        }

    @staticmethod
    def _annotate_bundle_origins(
        raw_bundle: Mapping[str, Any],
        *,
        explicit_set: set[str],
        implicit_unit_set: set[str],
    ) -> dict[str, Any]:
        annotated = copy.deepcopy(dict(raw_bundle))
        raw_packs = annotated.get("packs")
        if isinstance(raw_packs, list):
            for item in raw_packs:
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("id") or "").strip()
                if pid in explicit_set:
                    item["origin"] = "explicit"
                elif pid in implicit_unit_set:
                    item["origin"] = "implicit_unit"
                else:
                    item["origin"] = "dependency"
        return annotated

    def sync(
        self,
        *,
        explicit_pack_ids: Sequence[str] = (),
        referenced_unit_ids: Sequence[Any] = (),
        extra_pack_refs: Sequence[str | Path] = (),
        ep_rules: Mapping[str, Any] | None = None,
        inline_autochess_balance_overrides: Mapping[str, Any] | None = None,
        inline_autochess_client_overrides: Mapping[str, Any] | None = None,
        assembled_override: Any | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Resolve, assemble (with signature memoization), origin-tag, and merge served assets."""
        with self._lock:
            if self._frozen and not force:
                return self._build_snapshot_locked()

            reg = self._get_registry_locked()

            # 1. Clean explicit pack IDs and resolve implicit unit pack refs
            clean_explicit: list[str] = []
            seen_explicit: set[str] = set()
            for raw_pid in explicit_pack_ids or ():
                pid = str(raw_pid or "").strip()
                if pid and pid not in seen_explicit:
                    seen_explicit.add(pid)
                    clean_explicit.append(pid)

            raw_implicit = resolve_implicit_unit_pack_refs(referenced_unit_ids, registry=reg)
            clean_implicit = [pid for pid in raw_implicit if pid not in seen_explicit]
            seen_implicit = set(clean_implicit)

            # 2. Build deduplicated combined pack_refs preserving order
            combined_refs: list[str | Path] = []
            combined_refs_str: list[str] = []
            seen_refs: set[str] = set()
            for ref in (*clean_explicit, *clean_implicit, *(extra_pack_refs or ())):
                if isinstance(ref, Path):
                    res_p = ref.resolve()
                    ref_key = str(res_p)
                    if ref_key not in seen_refs:
                        seen_refs.add(ref_key)
                        combined_refs.append(res_p)
                        combined_refs_str.append(ref_key)
                else:
                    s = str(ref or "").strip()
                    if s and s not in seen_refs:
                        seen_refs.add(s)
                        combined_refs.append(s)
                        combined_refs_str.append(s)

            clean_ep = dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None
            clean_bal = (
                dict(inline_autochess_balance_overrides)
                if isinstance(inline_autochess_balance_overrides, Mapping) and inline_autochess_balance_overrides
                else None
            )
            clean_cli = (
                dict(inline_autochess_client_overrides)
                if isinstance(inline_autochess_client_overrides, Mapping) and inline_autochess_client_overrides
                else None
            )

            # 3-6. Assemble or reuse cached result
            if assembled_override is not None:
                if getattr(assembled_override, "ok", True) is False:
                    from arkbattle.packs import PackResolutionError

                    errs = list(getattr(assembled_override, "errors", ()) or ())
                    msgs = list(getattr(assembled_override, "error_messages", ()) or ())
                    raise PackResolutionError("; ".join(msgs) or "扩展包装配失败", errs)
                assembled = assembled_override
                raw_bundle, bundle_assets = build_pack_bundle_payload(assembled)
                new_cache_sig: Any = None
            elif not combined_refs and not clean_ep and not clean_bal and not clean_cli:
                assembled = None
                raw_bundle = {"packs": [], "manifest_doc": None, "assets": []}
                bundle_assets = {}
                new_cache_sig = (self.mode, (), "", "", "")
            else:
                new_cache_sig = (
                    self.mode,
                    tuple(combined_refs_str),
                    _json_signature(clean_ep),
                    _json_signature(clean_bal),
                    _json_signature(clean_cli),
                )
                if not force and self._last_cache_sig == new_cache_sig and self._assembled is not None:
                    assembled = self._assembled
                    raw_bundle = self._raw_pack_bundle
                    bundle_assets = self._bundle_assets
                else:
                    from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackResolutionError

                    req_kwargs: dict[str, Any] = {
                        "mode": self.mode,
                        "pack_refs": combined_refs,
                        "inline_ep_rules": clean_ep,
                        "inline_autochess_balance_overrides": clean_bal,
                        "inline_autochess_client_overrides": clean_cli,
                        "validate_assets": self.validate_assets,
                        "strict_modes": self.strict_modes,
                    }
                    if self.out_dir is not None:
                        req_kwargs["out_dir"] = self.out_dir

                    assembled = LaunchAssembler(reg).assemble(AssemblyRequest(**req_kwargs))
                    if not assembled.ok:
                        raise PackResolutionError("; ".join(assembled.error_messages), assembled.errors)
                    raw_bundle, bundle_assets = build_pack_bundle_payload(assembled)

            # 7. Annotate origins
            annotated_bundle = self._annotate_bundle_origins(
                raw_bundle,
                explicit_set=seen_explicit,
                implicit_unit_set=seen_implicit,
            )

            # 8. Commit state and merge served assets (catalog avatars + active bundle assets)
            self._assembled = assembled
            self._raw_pack_bundle = copy.deepcopy(raw_bundle)
            self._pack_bundle = annotated_bundle
            self._bundle_assets = dict(bundle_assets)
            self._served_assets = {**self._catalog_avatar_assets, **self._bundle_assets}
            self._explicit_pack_ids = clean_explicit
            self._implicit_unit_pack_ids = clean_implicit
            self._extra_pre_lua = str(getattr(assembled, "extra_pre_lua", "") or "") if assembled is not None else ""
            self._last_cache_sig = new_cache_sig

            # 9. Return snapshot
            return self._build_snapshot_locked()

    def get_asset_path(self, asset_key: str) -> Path | None:
        """Return the resolved local ``Path`` for a validated asset key, or ``None``."""
        try:
            clean = validate_asset_key(asset_key)
        except ValueError:
            return None
        with self._lock:
            p = self._served_assets.get(clean)
        return p if (p is not None and p.is_file()) else None

    def serve_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        """Validate ``asset_key`` (raising ``ValueError`` on traversal) and serve asset bytes."""
        clean = validate_asset_key(asset_key)
        with self._lock:
            assets_snapshot = dict(self._served_assets)
        return serve_pack_asset_bytes(clean, assets_snapshot)

    def get_available_custom_units(self, *, asset_base_url: str = "") -> list[dict[str, Any]]:
        """Return deduplicated host-discovered custom units merged with active bundle custom units."""
        clean_base = str(asset_base_url or "").rstrip("/")
        with self._lock:
            catalog_copy = copy.deepcopy(self._catalog_units)
            active_ops = extract_bundle_custom_operators(
                self._pack_bundle.get("manifest_doc"),
                assets_by_key=self._served_assets,
                asset_base_url=clean_base,
            )

        by_id: dict[str, dict[str, Any]] = {}
        for item in catalog_copy:
            cid = str(item.get("char_id") or item.get("id") or "").strip()
            if not cid:
                continue
            key = str(item.get("avatar_asset_key") or "").strip()
            if key:
                rel_url = f"/pack-assets/{quote(key, safe='')}"
                item["avatar_url"] = f"{clean_base}{rel_url}" if clean_base else rel_url
            else:
                item["avatar_url"] = ""
            by_id[cid] = item

        for op in active_ops:
            cid = str(op.get("id") or op.get("char_id") or "").strip()
            if not cid:
                continue
            existing = by_id.get(cid)
            if existing is not None:
                if not existing.get("avatar_asset_key") and op.get("avatar_asset_key"):
                    existing["avatar_asset_key"] = str(op["avatar_asset_key"])
                    existing["avatar_url"] = str(op.get("avatar_url") or "")
            else:
                skills = [
                    {
                        "index": int(sk.get("index", sk.get("skill_index", idx)) or 0),
                        "skill_index": int(sk.get("skill_index", sk.get("index", idx)) or 0),
                        "id": str(sk.get("id") or sk.get("skill_id") or f"skill_{idx + 1}"),
                        "skill_id": str(sk.get("skill_id") or sk.get("id") or f"skill_{idx + 1}"),
                        "name": str(sk.get("name") or f"技能{idx + 1}"),
                    }
                    for idx, sk in enumerate(op.get("skills") or ())
                    if isinstance(sk, Mapping)
                ]
                by_id[cid] = {
                    "id": cid,
                    "char_id": cid,
                    "name": str(op.get("name") or cid),
                    "profession": str(op.get("profession") or "SPECIAL"),
                    "profession_cn": str(op.get("profession_cn") or "特种"),
                    "rarity": int(op.get("rarity") or 6),
                    "skills": skills,
                    "pack_id": "",
                    "requires": [],
                    "is_custom": True,
                    "is_custom_unit": True,
                    "is_system_custom": False,
                    "modules": [],
                    "default_skill_index": max(0, len(skills) - 1) if skills else 0,
                    "default_uni_equip_id": "",
                    "avatar_asset_key": str(op.get("avatar_asset_key") or ""),
                    "avatar_url": str(op.get("avatar_url") or ""),
                }

        merged = list(by_id.values())
        merged.sort(key=lambda item: (str(item.get("name") or ""), str(item.get("char_id") or "")))
        return merged

    def get_active_custom_units(self, *, asset_base_url: str = "") -> list[dict[str, Any]]:
        """Return only custom operators present in the currently assembled ``pack_bundle``."""
        clean_base = str(asset_base_url or "").rstrip("/")
        with self._lock:
            active_ops = extract_bundle_custom_operators(
                self._pack_bundle.get("manifest_doc"),
                assets_by_key=self._served_assets,
                asset_base_url=clean_base,
            )
            cat_meta = {
                str(item.get("char_id") or item.get("id") or ""): item
                for item in self._catalog_units
                if isinstance(item, Mapping)
            }
        out: list[dict[str, Any]] = []
        for op in active_ops:
            cid = str(op.get("id") or op.get("char_id") or "").strip()
            rec = copy.deepcopy(dict(op))
            rec["is_custom_unit"] = True
            meta = cat_meta.get(cid)
            if meta is not None:
                rec.setdefault("pack_id", str(meta.get("pack_id") or ""))
                rec.setdefault("requires", list(meta.get("requires") or ()))
            out.append(rec)
        return out

    def validate_remote_unit_ids(self, unit_ids: Iterable[Any]) -> list[str]:
        """Return sorted unknown operator IDs not present in official tables or this host's custom units.

        Gracefully returns an empty list if official ``character_table.json`` is unavailable
        (e.g. minimal headless test environments without client data).
        """
        if unit_ids is None:
            return []
        items: Iterable[Any] = [unit_ids] if isinstance(unit_ids, (str, bytes, Mapping)) else unit_ids
        wanted: list[str] = []
        seen: set[str] = set()
        for item in items:
            cid = ""
            if isinstance(item, str):
                cid = item.strip()
            elif isinstance(item, Mapping):
                cid = str(item.get("char_id") or item.get("id") or "").strip()
            if cid and cid not in seen:
                seen.add(cid)
                wanted.append(cid)
        if not wanted:
            return []

        official_ids = load_official_character_ids()
        if not official_ids:
            return []

        allowed: set[str] = set(official_ids)
        with self._lock:
            for item in self._catalog_units:
                if isinstance(item, Mapping):
                    cid = str(item.get("char_id") or item.get("id") or "").strip()
                    if cid:
                        allowed.add(cid)
            manifest_doc = self._pack_bundle.get("manifest_doc")
            if isinstance(manifest_doc, Mapping):
                for sec in ("operators", "characters"):
                    raw_ops = manifest_doc.get(sec)
                    if isinstance(raw_ops, list):
                        for op in raw_ops:
                            if isinstance(op, Mapping):
                                cid = str(op.get("id") or "").strip()
                                if cid:
                                    allowed.add(cid)

        return sorted(cid for cid in wanted if cid not in allowed)

    def compute_trust(
        self,
        *,
        room_config: Mapping[str, Any] | None = None,
        custom_level: Mapping[str, Any] | None = None,
        custom_map: Mapping[str, Any] | None = None,
        custom_map_sha256: str = "",
        extra_pre_lua: str | None = None,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        """Compute canonical ``(requires_trust, pack_fingerprint, pack_summaries)`` for current state."""
        with self._lock:
            info: dict[str, Any] = {
                "pack_bundle": copy.deepcopy(self._pack_bundle),
                "pack_summaries": copy.deepcopy(list(self._pack_bundle.get("packs") or ())),
                "pack_ids": self.pack_ids,
            }
            if isinstance(room_config, Mapping) and room_config:
                info["room_config"] = strip_internal_room_config(room_config)
            if isinstance(custom_level, Mapping) and custom_level:
                info["custom_level"] = custom_level
            if isinstance(custom_map, Mapping) and custom_map:
                info["custom_map"] = custom_map
            if custom_map_sha256:
                info["custom_map_sha256"] = str(custom_map_sha256).strip()
            eff_lua = self._extra_pre_lua if extra_pre_lua is None else str(extra_pre_lua)
            if eff_lua.strip():
                info["extra_pre_lua"] = eff_lua
        return inspect_remote_pack_trust(info)


# ---------------------------------------------------------------------------
# Shared Remote HTTP, Error Translation, Asset Proxy & Lobby Watcher Helpers
# ---------------------------------------------------------------------------

DEFAULT_REMOTE_ERROR_MESSAGES: dict[str, str] = {
    "lobby_full": "房间已满",
    "match_already_started": "该房间已经开始对局",
    "member_not_found": "你已被房主移出房间",
    "payload_too_large": "提交的配置数据过大",
    "not_found": "远程服务端接口不存在，请检查房间地址",
    "not_started": "远程对局尚未开始",
    "asset_not_found": "远程扩展包资源缺失",
    "invalid_asset_key": "非法的远程资源文件名",
}


def translate_remote_error(
    code_or_msg: Any,
    extra_messages: Mapping[str, str] | None = None,
) -> str:
    """Translate structured remote server error codes into user-facing Chinese messages."""
    raw = str(code_or_msg or "").strip()
    if not raw:
        return "远程服务端返回未知错误"
    if isinstance(extra_messages, Mapping) and raw in extra_messages:
        return str(extra_messages[raw])
    return DEFAULT_REMOTE_ERROR_MESSAGES.get(raw, raw)


def format_remote_net_error(exc: Exception) -> str:
    """Format urllib/socket/JSON network errors into user-friendly Chinese messages."""
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "连接远程房间超时，请检查网络或确认房间已开放"
        if isinstance(reason, ConnectionRefusedError):
            return "远程房间拒绝连接，请确认房主已开放房间且端口可达"
        if isinstance(reason, socket.gaierror):
            return "无法解析远程服务端域名，请检查房间地址"
        return "无法连接到远程房间，请检查地址与网络连通性"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "连接远程房间超时，请检查网络或确认房间已开放"
    if isinstance(exc, json.JSONDecodeError):
        return "远程服务端返回的数据格式无效"
    return "无法连接到远程房间，请检查地址与网络连通性"


def remote_get_json(
    url: str,
    *,
    timeout: float = 8.0,
    extra_errors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Perform a bounded HTTP GET JSON request against a remote room server."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = read_bounded_json_response(resp, MAX_JSON_RESP_BYTES)
    except urllib.error.HTTPError as exc:
        err_msg = ""
        try:
            err_obj = read_bounded_json_response(exc, 65536)
            if isinstance(err_obj, Mapping) and err_obj.get("error"):
                err_msg = translate_remote_error(err_obj.get("error"), extra_errors)
        except Exception:
            pass
        if err_msg:
            raise ValueError(f"远程房间返回错误：{err_msg}") from exc
        raise ValueError(f"远程房间请求失败（HTTP {exc.code}）") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(format_remote_net_error(exc)) from exc
    if not isinstance(data, dict) or not data.get("ok"):
        err_detail = (
            translate_remote_error(data.get("error"), extra_errors)
            if isinstance(data, Mapping)
            else "响应格式无效"
        )
        raise ValueError(f"远程房间返回异常：{err_detail}")
    return data


def remote_post_json(
    url: str,
    body: Mapping[str, Any],
    *,
    timeout: float = 8.0,
    extra_errors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Perform a bounded HTTP POST JSON request against a remote room server."""
    req = urllib.request.Request(
        url,
        data=json.dumps(dict(body), ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = read_bounded_json_response(resp, MAX_JSON_RESP_BYTES)
    except urllib.error.HTTPError as exc:
        err_msg = ""
        try:
            err_obj = read_bounded_json_response(exc, 65536)
            if isinstance(err_obj, Mapping) and err_obj.get("error"):
                err_msg = translate_remote_error(err_obj.get("error"), extra_errors)
        except Exception:
            pass
        if err_msg:
            raise ValueError(f"操作失败：{err_msg}") from exc
        raise ValueError(f"远程房间请求失败（HTTP {exc.code}）") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(format_remote_net_error(exc)) from exc
    if not isinstance(data, dict):
        raise ValueError("远程房间返回格式无效")
    return data


def proxy_remote_pack_asset(
    base_url: str,
    asset_key: str,
    *,
    max_bytes: int = 16 * 1024 * 1024,
    timeout: float = 15.0,
) -> tuple[str, bytes]:
    """Fetch a single remote ``/pack-assets/<key>`` with redirect blocking and strict size cap.

    Raises ``FileNotFoundError`` on HTTP 404 and ``ValueError`` on invalid keys, redirects,
    oversized payloads, or other HTTP/network errors.
    """
    clean_key = validate_asset_key(asset_key)
    clean_base = str(base_url or "").strip().rstrip("/")
    parsed = urlparse(clean_base)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"无效的远程服务端地址：{base_url!r}")
    limit = int(max_bytes)
    if limit <= 0:
        raise ValueError("max_bytes 必须为正整数")

    url = f"{clean_base}/pack-assets/{quote(clean_key, safe='')}"
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        with opener.open(url, timeout=timeout) as resp:
            data = resp.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f"远程资源超过大小限制 ({limit} 字节)")
            raw_ctype = resp.headers.get("Content-Type") if resp.headers is not None else None
            if isinstance(raw_ctype, str) and raw_ctype.strip():
                ctype = raw_ctype.split(";", 1)[0].strip()
            else:
                ctype = mimetypes.guess_type(clean_key)[0] or "application/octet-stream"
            return ctype, data
    except urllib.error.HTTPError as exc:
        if exc.code == HTTPStatus.NOT_FOUND:
            raise FileNotFoundError(f"远程资源不存在：{clean_key}") from exc
        raise ValueError(f"获取远程资源失败（HTTP {exc.code}）") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(format_remote_net_error(exc)) from exc


def rewrite_custom_unit_avatar_urls(
    units: Any,
    *,
    route_prefix: str,
) -> list[dict[str, Any]]:
    """Safely rewrite custom unit ``avatar_url`` entries onto a same-origin proxy ``route_prefix``.

    Works on Co-op ``room_custom_operators`` as well as AutoChess ``host_custom_units`` and
    ``diy_candidates``. Validates ``avatar_asset_key`` strictly and strips invalid/untrusted URLs.
    """
    if not isinstance(units, Sequence) or isinstance(units, (str, bytes)):
        return []
    clean_prefix = str(route_prefix or "").rstrip("/")
    out: list[dict[str, Any]] = []
    for item in units:
        if not isinstance(item, Mapping):
            continue
        rec = copy.deepcopy(dict(item))
        raw_key = str(rec.get("avatar_asset_key") or "").strip()
        raw_url = str(rec.get("avatar_url") or "").strip()
        key = ""
        had_invalid_ref = False

        if raw_key:
            try:
                key = validate_asset_key(raw_key)
            except ValueError:
                had_invalid_ref = True

        if not key and "/pack-assets/" in raw_url:
            cand = unquote(raw_url.split("/pack-assets/", 1)[1].split("?", 1)[0])
            try:
                key = validate_asset_key(cand)
            except ValueError:
                had_invalid_ref = True

        if key:
            rec["avatar_asset_key"] = key
            rec["avatar_url"] = f"{clean_prefix}/{quote(key, safe='')}"
        elif had_invalid_ref or (
            raw_url
            and (
                raw_url.lower().startswith(("http://", "https://", "javascript:", "data:", "//"))
                or bool(rec.get("is_custom") or rec.get("is_custom_unit"))
            )
        ):
            rec["avatar_asset_key"] = ""
            rec["avatar_url"] = ""
        out.append(rec)
    return out


def _default_is_lobby_started(cur: Mapping[str, Any]) -> bool:
    return bool(cur.get("started") or cur.get("phase") == "started")


class RemoteLobbyWatcher:
    """Background daemon watcher handling lobby polling, heartbeat, kick detection, and trust gating."""

    def __init__(
        self,
        *,
        client: RemotePackSyncClient,
        poll_url: str,
        uid: str,
        token: str = "",
        heartbeat_url: str | None = None,
        join_info_url: str | None = None,
        trust_remote_packs: bool = False,
        trusted_pack_fingerprint: str = "",
        is_started: Callable[[Mapping[str, Any]], bool] | None = None,
        on_lobby_update: Callable[[dict[str, Any], bool, str, list[dict[str, Any]]], None] | None = None,
        on_awaiting_trust: Callable[[dict[str, Any], str, list[dict[str, Any]]], None] | None = None,
        on_ready_to_launch: Callable[[dict[str, Any], str, list[dict[str, Any]]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        poll_interval: float = 1.0,
        heartbeat_interval: float = 3.0,
        max_consecutive_errors: int = 4,
        poll_timeout: float = 5.0,
        heartbeat_timeout: float = 4.0,
        join_info_timeout: float = 8.0,
        thread_name: str = "ark-remote-lobby-watch",
    ) -> None:
        self._lock = threading.RLock()
        self._client = client
        self._poll_url = str(poll_url)
        self._uid = str(uid)
        self._token = str(token or "")
        self._heartbeat_url = str(heartbeat_url) if heartbeat_url else None
        self._join_info_url = str(join_info_url) if join_info_url else None
        self._trust_remote_packs = bool(trust_remote_packs)
        self._trusted_pack_fingerprint = str(trusted_pack_fingerprint or "").strip()
        self._is_started = is_started if is_started is not None else _default_is_lobby_started
        self._on_lobby_update = on_lobby_update
        self._on_awaiting_trust = on_awaiting_trust
        self._on_ready_to_launch = on_ready_to_launch
        self._on_error = on_error
        self._poll_interval = max(0.01, float(poll_interval))
        self._heartbeat_interval = max(0.01, float(heartbeat_interval))
        self._max_consecutive_errors = max(1, int(max_consecutive_errors))
        self._poll_timeout = float(poll_timeout)
        self._heartbeat_timeout = float(heartbeat_timeout)
        self._join_info_timeout = float(join_info_timeout)
        self._thread_name = str(thread_name or "ark-remote-lobby-watch")

        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def stop_event(self) -> threading.Event:
        return self._stop_evt

    @property
    def is_alive(self) -> bool:
        t = self._thread
        return bool(t is not None and t.is_alive())

    def start(self) -> RemoteLobbyWatcher:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop_evt.clear()
            t = threading.Thread(target=self._run, name=self._thread_name, daemon=True)
            self._thread = t
            t.start()
        return self

    def stop(self, *, timeout: float = 2.0) -> None:
        self._stop_evt.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=timeout)

    def _emit_error(self, message: str) -> None:
        if self._on_error is not None and not self._stop_evt.is_set():
            self._on_error(message)

    def _run(self) -> None:
        last_hb = time.monotonic()
        consec_err = 0

        while not self._stop_evt.is_set():
            self._stop_evt.wait(self._poll_interval)
            if self._stop_evt.is_set():
                return

            if self._heartbeat_url and (time.monotonic() - last_hb >= self._heartbeat_interval):
                try:
                    hb = self._client.post_json(
                        self._heartbeat_url,
                        {"uid": self._uid, "token": self._token},
                        timeout=self._heartbeat_timeout,
                    )
                    if hb.get("ok") is False and hb.get("error") == "member_not_found":
                        self._emit_error("你已被房主移出房间")
                        return
                except Exception:
                    pass
                last_hb = time.monotonic()

            try:
                cur = self._client.get_json(self._poll_url, timeout=self._poll_timeout)
                consec_err = 0
            except Exception:
                consec_err += 1
                if consec_err < self._max_consecutive_errors:
                    continue
                self._emit_error("与远程服务端断开连接，房间可能已关闭")
                return

            if self._stop_evt.is_set():
                return

            if self._is_started(cur):
                if self._join_info_url:
                    try:
                        join_info = self._client.get_json(self._join_info_url, timeout=self._join_info_timeout)
                    except Exception as exc:
                        self._emit_error(f"获取对局信息失败：{exc}")
                        return
                else:
                    join_info = cur

                if self._stop_evt.is_set():
                    return

                started_uids = {
                    str(p.get("uid"))
                    for p in (join_info.get("players") or ())
                    if isinstance(p, Mapping) and p.get("uid") is not None
                }
                if self._uid not in started_uids:
                    self._emit_error("你不在本局玩家名单中（可能已被移出房间）")
                    return

                needs_rec, cur_fp, cur_packs = self._client.needs_reconfirm(
                    join_info,
                    trust_remote_packs=self._trust_remote_packs,
                    trusted_pack_fingerprint=self._trusted_pack_fingerprint,
                )
                if self._stop_evt.is_set():
                    return
                if needs_rec:
                    if self._on_awaiting_trust is not None:
                        self._on_awaiting_trust(join_info, cur_fp, cur_packs)
                    return
                if self._on_ready_to_launch is not None:
                    self._on_ready_to_launch(join_info, cur_fp, cur_packs)
                return

            cur_members = list(cur.get("members") or ())
            member_uids = {
                str(m.get("uid"))
                for m in cur_members
                if isinstance(m, Mapping) and m.get("uid") is not None
            }
            if self._uid not in member_uids:
                self._emit_error("你已被房主移出房间")
                return

            cur_req_trust, cur_fp, cur_packs = inspect_remote_pack_trust(cur)
            if not self._stop_evt.is_set() and self._on_lobby_update is not None:
                self._on_lobby_update(cur, cur_req_trust, cur_fp, cur_packs)


class RemotePackSyncClient:
    """Shared client-side remote room inspection, trust enforcement, bundle sync, and lobby watcher."""

    def __init__(
        self,
        *,
        default_port: int = 19101,
        extra_error_messages: Mapping[str, str] | None = None,
        state_root: Path | None = None,
    ) -> None:
        self.default_port: int = int(default_port)
        self.extra_error_messages: dict[str, str] = (
            {str(k): str(v) for k, v in extra_error_messages.items()}
            if isinstance(extra_error_messages, Mapping)
            else {}
        )
        self.state_root: Path | None = Path(state_root).resolve() if state_root is not None else None

    def normalize_url(self, address: str) -> str:
        return normalize_remote_base_url(address, default_port=self.default_port)

    def translate_error(self, code_or_msg: Any) -> str:
        return translate_remote_error(code_or_msg, self.extra_error_messages or None)

    def get_json(self, url: str, timeout: float = 8.0) -> dict[str, Any]:
        return remote_get_json(url, timeout=timeout, extra_errors=self.extra_error_messages or None)

    def post_json(self, url: str, body: Mapping[str, Any], timeout: float = 8.0) -> dict[str, Any]:
        return remote_post_json(url, body, timeout=timeout, extra_errors=self.extra_error_messages or None)

    def inspect(
        self,
        address: str,
        *,
        endpoint: str = "/join-info",
        timeout: float = 8.0,
    ) -> dict[str, Any]:
        base_url = self.normalize_url(address)
        clean_ep = "/" + str(endpoint or "/join-info").lstrip("/")
        info = self.get_json(f"{base_url}{clean_ep}", timeout=timeout)
        requires_trust, pack_fp, pack_summaries = inspect_remote_pack_trust(info)
        room_address = str(
            info.get("room_address") or base_url.removeprefix("http://").removeprefix("https://")
        )
        return {
            "base_url": base_url,
            "room_address": room_address,
            "info": info,
            "requires_pack_trust": requires_trust,
            "pack_fingerprint": pack_fp,
            "pack_summaries": pack_summaries,
        }

    def needs_reconfirm(
        self,
        info: Mapping[str, Any],
        *,
        trust_remote_packs: bool,
        trusted_pack_fingerprint: str,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        requires_trust, pack_fp, pack_summaries = inspect_remote_pack_trust(info)
        eff_fp = str(trusted_pack_fingerprint or "").strip()
        needs = bool(requires_trust and (not bool(trust_remote_packs) or not eff_fp or eff_fp != pack_fp))
        return needs, pack_fp, pack_summaries

    def assert_trust(
        self,
        info: Mapping[str, Any],
        *,
        room_address: str,
        trust_remote_packs: bool,
        trusted_pack_fingerprint: str,
    ) -> tuple[bool, str, list[dict[str, Any]]]:
        requires_trust, pack_fp, pack_summaries = inspect_remote_pack_trust(info)
        eff_fp = str(trusted_pack_fingerprint or "").strip()
        if requires_trust and (not bool(trust_remote_packs) or not eff_fp or eff_fp != pack_fp):
            raise PackTrustRequiredError(
                room_address=room_address,
                pack_summaries=pack_summaries,
                pack_fingerprint=pack_fp,
            )
        return requires_trust, pack_fp, pack_summaries

    def sync_bundle(
        self,
        base_url: str,
        join_info: Mapping[str, Any],
        *,
        state_root: Path | None = None,
    ) -> tuple[Path | None, int]:
        eff_root = state_root if state_root is not None else self.state_root
        if eff_root is None:
            from arkbattle._runtime_bridge import STATE

            eff_root = STATE
        manifest_path = sync_remote_pack_bundle(base_url, join_info, Path(eff_root))
        pack_bundle = join_info.get("pack_bundle")
        asset_count = (
            len(pack_bundle.get("assets") or ())
            if (manifest_path is not None and isinstance(pack_bundle, Mapping) and isinstance(pack_bundle.get("assets"), list))
            else 0
        )
        return manifest_path, asset_count

    def proxy_asset(
        self,
        base_url: str,
        asset_key: str,
        *,
        max_bytes: int = 16 * 1024 * 1024,
        timeout: float = 15.0,
    ) -> tuple[str, bytes]:
        return proxy_remote_pack_asset(base_url, asset_key, max_bytes=max_bytes, timeout=timeout)

    def start_lobby_watcher(
        self,
        *,
        poll_url: str,
        uid: str,
        token: str = "",
        heartbeat_url: str | None = None,
        join_info_url: str | None = None,
        trust_remote_packs: bool = False,
        trusted_pack_fingerprint: str = "",
        is_started: Callable[[Mapping[str, Any]], bool] | None = None,
        on_lobby_update: Callable[[dict[str, Any], bool, str, list[dict[str, Any]]], None] | None = None,
        on_awaiting_trust: Callable[[dict[str, Any], str, list[dict[str, Any]]], None] | None = None,
        on_ready_to_launch: Callable[[dict[str, Any], str, list[dict[str, Any]]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        poll_interval: float = 1.0,
        heartbeat_interval: float = 3.0,
        max_consecutive_errors: int = 4,
        poll_timeout: float = 5.0,
        heartbeat_timeout: float = 4.0,
        join_info_timeout: float = 8.0,
        thread_name: str = "ark-remote-lobby-watch",
    ) -> RemoteLobbyWatcher:
        watcher = RemoteLobbyWatcher(
            client=self,
            poll_url=poll_url,
            uid=uid,
            token=token,
            heartbeat_url=heartbeat_url,
            join_info_url=join_info_url,
            trust_remote_packs=trust_remote_packs,
            trusted_pack_fingerprint=trusted_pack_fingerprint,
            is_started=is_started,
            on_lobby_update=on_lobby_update,
            on_awaiting_trust=on_awaiting_trust,
            on_ready_to_launch=on_ready_to_launch,
            on_error=on_error,
            poll_interval=poll_interval,
            heartbeat_interval=heartbeat_interval,
            max_consecutive_errors=max_consecutive_errors,
            poll_timeout=poll_timeout,
            heartbeat_timeout=heartbeat_timeout,
            join_info_timeout=join_info_timeout,
            thread_name=thread_name,
        )
        return watcher.start()


__all__ = [
    "DEFAULT_REMOTE_ERROR_MESSAGES",
    "MAX_ASSET_COUNT",
    "MAX_SINGLE_ASSET_BYTES",
    "MAX_TOTAL_BUNDLE_BYTES",
    "MAX_MANIFEST_BYTES",
    "MAX_JSON_RESP_BYTES",
    "MAX_LOBBY_POST_BYTES",
    "PackTrustRequiredError",
    "RemoteLobbyWatcher",
    "RemotePackSyncClient",
    "ReusableThreadingHTTPServer",
    "RoomPackSyncHost",
    "_ReusableThreadingHTTPServer",
    "_NoRedirectHandler",
    "_ALLOWED_MANIFEST_KEYS",
    "_ASSET_KEY_RE",
    "_SHA256_HEX_RE",
    "_validate_asset_key",
    "validate_asset_key",
    "_strip_internal_room_config",
    "strip_internal_room_config",
    "read_bounded_json_response",
    "serve_pack_asset_bytes",
    "build_pack_bundle_payload",
    "discover_custom_operator_units",
    "discover_host_custom_unit_catalog",
    "extract_bundle_custom_operators",
    "format_remote_net_error",
    "inspect_remote_pack_trust",
    "load_official_character_ids",
    "normalize_remote_base_url",
    "proxy_remote_pack_asset",
    "remote_get_json",
    "remote_post_json",
    "resolve_implicit_unit_pack_refs",
    "rewrite_custom_unit_avatar_urls",
    "sync_remote_pack_bundle",
    "translate_remote_error",
    "detect_lan_ip",
]
