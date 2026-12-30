"""Standalone Dedicated LAN / Remote Server for Arknights AutoChess (`act3autochess`).

Pure-Python (zero Unity / Wine / Web UI dependency) so it can be deployed on any
Linux, macOS, or Windows host as a dedicated 1-4 player AutoChess game server.

Starts:
  1. ``AutoChessServerThread`` (2.8.01 binary TCP wire protocol) on ``--host:--port``.
  2. Optional lightweight stdlib HTTP JSON server on ``--http-port`` serving:
       - ``GET /join-info`` : complete join & preload descriptor for thin LAN clients
       - ``GET /status``    : live match HUD, player online/ready states, audit tail

Example::

    PYTHONPATH=src python -m arkbattle.autochess.lan_server \\
        --host 0.0.0.0 --port 19100 --http-port 19101 \\
        --mode mode_multi_funny --players 2 --uids 100001,100002
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import copy
from dataclasses import dataclass, field
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse
import urllib.request

from arkbattle.autochess.catalog import AutoChessCatalog, _deep_merge
from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.autochess.launcher import (
    build_client_override_lua,
    build_sandbox_client_overrides,
    collect_mode_wave_levels,
    collect_shop_preload_operators,
    collect_shop_preload_traps,
    resolve_remote_pre_lua,
    validate_remote_client_overrides,
)
from arkbattle.autochess.server import AutoChessServerConfig, AutoChessServerThread
from arkbattle.custom_ops.manifest_io import (
    is_foreign_wine_path,
    rewrite_manifest_paths,
    visit_manifest_asset_paths,
)

logger = logging.getLogger(__name__)

DEFAULT_LAN_HTTP_PORT = 19101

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
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects during remote pack asset downloads to prevent cross-origin SSRF."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise ValueError(f"安全限制：远程资源下载不允许重定向 (HTTP {code})")


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32


def read_bounded_json_response(resp: Any, max_bytes: int = MAX_JSON_RESP_BYTES) -> Any:
    """Read and parse a JSON HTTP response enforcing a strict upper byte bound."""
    raw = resp.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"远程响应体超过大小限制 ({max_bytes // (1024 * 1024)} MB)")
    return json.loads(raw.decode("utf-8"))


def _validate_asset_key(key: Any) -> str:
    clean = str(key or "").strip()
    if not clean or ".." in clean or not _ASSET_KEY_RE.match(clean):
        raise ValueError(f"非法的远程资源文件名：{key!r}")
    stem = clean.split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_NAMES:
        raise ValueError(f"非法的系统保留文件名：{key!r}")
    return clean


def _strip_internal_room_config(room_cfg: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(room_cfg, Mapping):
        return {}
    return {
        str(k): copy.deepcopy(v)
        for k, v in room_cfg.items()
        if str(k) not in _INTERNAL_ROOM_CFG_KEYS
    }


def build_pack_bundle_payload(assembled: Any) -> tuple[dict[str, Any], dict[str, Path]]:
    """Build portable pack bundle metadata + ``{asset_key: abs_path}`` from an ``AssembledLaunch``.

    Shared by BOTH ``AutoChessLanHost._prepare_pack_bundle`` and lobby ``room_config`` previews so
    ``pack_fingerprint`` is identical before and after match start.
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
            data = abs_p.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", abs_p.name)
            safe_name = re.sub(r"\.\.+", "_", safe_name).lstrip(".") or "asset"
            key = _validate_asset_key(f"{sha[:16]}_{safe_name}"[:128])
            assets_by_key[key] = abs_p
            setter(key)
            if key not in seen_keys:
                seen_keys.add(key)
                assets_list.append(
                    {
                        "key": key,
                        "filename": abs_p.name,
                        "sha256": sha,
                        "size": len(data),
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
    """Inspect remote ``join_info`` for any untrusted packs, manifests, overrides, or raw Lua.

    Returns ``(requires_trust, pack_fingerprint, pack_summaries)`` where ``pack_fingerprint`` is a
    canonical 16-hex SHA-256 over ALL untrusted payloads (packs, full manifest_doc, assets,
    ep_rules, catalog_overrides, and raw Lua script hash).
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
                packs.append(
                    {
                        "id": pid,
                        "name": str(item.get("name") or pid),
                        "version": str(item.get("version") or "1.0.0"),
                        "description": str(item.get("description") or ""),
                    }
                )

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

    requires_trust = bool(packs or has_manifest or assets or has_ep_rules or has_cat_ov or has_raw_script)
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
    fp_obj = {
        "pack_ids": sorted(p["id"] for p in packs),
        "manifest_doc": manifest_doc,
        "assets": asset_tuples,
        "ep_rules": room_cfg.get("ep_rules") if has_ep_rules else None,
        "catalog_overrides": room_cfg.get("catalog_overrides") if has_cat_ov else None,
        "raw_lua_sha256": raw_lua_sha256,
    }
    fp = hashlib.sha256(
        json.dumps(fp_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return True, fp, packs


def normalize_remote_base_url(address: str, *, default_port: int = DEFAULT_LAN_HTTP_PORT) -> str:
    """Normalize a room / server address into a base HTTP(S) URL (preserving reverse-proxy paths).

    Accepts LAN IPs, public hostnames, explicit ports, and full reverse-proxied URLs:
      - ``host`` -> ``http://host:19101``
      - ``host:19101`` -> ``http://host:19101``
      - ``play.example.com:19101`` -> ``http://play.example.com:19101``
      - ``https://example.com`` -> ``https://example.com`` (keeps standard 443)
      - ``https://example.com/room/join-info`` -> ``https://example.com/room``
    """
    raw = str(address or "").strip()
    if not raw:
        raise ValueError("请输入服务端 / 房间地址（例如 host:19101 或 https://example.com/room）")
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
        # Respect standard 80/443 when the user pasted an explicit http(s):// URL (e.g., reverse proxy)
        netloc = host_fmt
    else:
        netloc = f"{host_fmt}:{default_port}"

    path = (parsed.path or "").rstrip("/")
    for suffix in _KNOWN_ENDPOINT_SUFFIXES:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return f"{scheme}://{netloc}{path}"


# Backward-compatible alias
normalize_lan_base_url = normalize_remote_base_url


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
        key = _validate_asset_key(item.get("key") or "")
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
            # Always ignore remote item["url"] to prevent SSRF; construct pinned same-origin URL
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

    # Sanitize top-level manifest keys (strip "pack", "file", etc.) and validate scripts section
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


class AutoChessLanHost:
    """Self-contained dedicated AutoChess LAN/remote room host (TCP game server + HTTP join-info)."""

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        port: int = 0,
        http_port: int | None = None,
        advertise_host: str | None = None,
        advertise_tcp_port: int | None = None,
        public_base_url: str | None = None,
        version_id: str | None = None,
        mode_id: str = "mode_multi_abyss",
        stage_id: str = "act3autochess_m01",
        boss_id: str | None = None,
        hidden_boss_id: str | None = None,
        seed: int = 42,
        player_count: int = 2,
        player_uids: Sequence[str] | None = None,
        nick_names: Sequence[str] | None = None,
        band_ids: Sequence[str] | None = None,
        banned_bond_ids: Sequence[str] | None = None,
        diy_selections: Any = None,
        squad_overrides: dict[str, dict[str, Any]] | None = None,
        squad_overrides_by_player: dict[int, dict[str, dict[str, Any]]] | None = None,
        default_potential_rank: int = 5,
        enemy_types: list[str] | None = None,
        balance_overrides: dict[str, Any] | None = None,
        rule_overrides: Sequence[EffectRuleOverride] = (),
        client_overrides: Mapping[str, Any] | None = None,
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        preload_all_shop_operators: bool = True,
        preload_traps: bool = True,
        scene_id: str | None = None,
        server_token: str = "lan_token",
        skin_id: str = "ac_n_initial",
        catalog: AutoChessCatalog | None = None,
        assembled: Any = None,
        extra_pre_lua: str = "",
        room_config: Mapping[str, Any] | None = None,
    ) -> None:
        self.host = host
        self.requested_port = int(port)
        self.requested_http_port = http_port
        env_adv_host = os.environ.get("ARK_AUTOCHESS_ADVERTISE_HOST", "").strip()
        self.advertise_host = (advertise_host or "").strip() or env_adv_host or (
            detect_lan_ip() if host in ("0.0.0.0", "::", "") else host
        )
        env_adv_tcp_port = os.environ.get("ARK_AUTOCHESS_ADVERTISE_TCP_PORT", "").strip()
        self.advertise_tcp_port: int | None = (
            int(advertise_tcp_port)
            if advertise_tcp_port
            else (int(env_adv_tcp_port) if env_adv_tcp_port.isdigit() else None)
        )
        env_pub_url = os.environ.get("ARK_AUTOCHESS_PUBLIC_BASE_URL", "").strip()
        raw_pub = (public_base_url or "").strip() or env_pub_url
        self.public_base_url: str | None = raw_pub.rstrip("/") if raw_pub else None
        self.pack_ids = [str(p).strip() for p in pack_ids if str(p).strip()]
        self.preload_all_shop_operators = bool(preload_all_shop_operators)
        self.preload_traps = bool(preload_traps)

        eff_balance = dict(balance_overrides) if balance_overrides else {}
        eff_rules = list(rule_overrides)
        eff_client = dict(client_overrides) if client_overrides else {}
        eff_catalog_ov: dict[str, Any] = {}
        eff_extra_pre_lua = str(extra_pre_lua or "")
        self.assembled = assembled

        if self.assembled is not None:
            eff_balance = dict(self.assembled.autochess_balance_overrides or eff_balance)
            eff_rules = [*list(self.assembled.autochess_rule_overrides or ()), *eff_rules]
            eff_catalog_ov = dict(self.assembled.autochess_catalog_overrides or {})
            if self.assembled.autochess_client_overrides:
                eff_client = _deep_merge(dict(self.assembled.autochess_client_overrides), eff_client)
            if self.assembled.extra_pre_lua:
                eff_extra_pre_lua = (
                    f"{self.assembled.extra_pre_lua}\n{eff_extra_pre_lua}"
                    if eff_extra_pre_lua
                    else str(self.assembled.extra_pre_lua)
                )
        elif self.pack_ids or ep_rules:
            from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackResolutionError

            assembled_new = LaunchAssembler().assemble(
                AssemblyRequest(
                    mode="autochess",
                    pack_refs=self.pack_ids,
                    inline_ep_rules=dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None,
                    inline_autochess_balance_overrides=eff_balance or None,
                    inline_autochess_client_overrides=eff_client or None,
                )
            )
            if not assembled_new.ok:
                raise PackResolutionError("; ".join(assembled_new.error_messages), assembled_new.errors)
            self.assembled = assembled_new
            eff_balance = assembled_new.autochess_balance_overrides
            eff_rules = [*assembled_new.autochess_rule_overrides, *eff_rules]
            eff_catalog_ov = assembled_new.autochess_catalog_overrides
            eff_client = dict(assembled_new.autochess_client_overrides)
            if assembled_new.extra_pre_lua:
                eff_extra_pre_lua = (
                    f"{assembled_new.extra_pre_lua}\n{eff_extra_pre_lua}"
                    if eff_extra_pre_lua
                    else str(assembled_new.extra_pre_lua)
                )

        if catalog is not None:
            self.catalog = catalog
        else:
            loaded_cat = AutoChessCatalog.load(
                balance_overrides=eff_balance or None,
                version_id=version_id,
            )
            if eff_catalog_ov:
                loaded_cat = loaded_cat.with_overrides(eff_catalog_ov)
            self.catalog = loaded_cat

        p_cnt = max(1, min(4, int(player_count)))
        if player_uids:
            uids = tuple(str(u).strip() for u in player_uids if str(u).strip())
            p_cnt = len(uids)
        else:
            uids = tuple(str(100001 + i) for i in range(p_cnt))

        if nick_names:
            nicks = tuple(str(n).strip() or f"Doctor #{i + 1}" for i, n in enumerate(nick_names))
            if len(nicks) < p_cnt:
                nicks = nicks + tuple(f"Doctor #{i + 1}" for i in range(len(nicks), p_cnt))
        else:
            nicks = tuple(f"Doctor #{i + 1}" for i in range(p_cnt))

        if band_ids:
            bands = tuple(str(b).strip() or "band_amiya" for b in band_ids)
            if len(bands) < p_cnt:
                bands = bands + tuple(bands[-1] for _ in range(p_cnt - len(bands)))
        else:
            bands = tuple("band_amiya" for _ in range(p_cnt))

        eff_server_token = (
            secrets.token_hex(12)
            if (not server_token or server_token == "lan_token")
            else str(server_token)
        )
        self.config = AutoChessServerConfig(
            version_id=self.catalog.version_id,
            mode_id=mode_id,
            stage_id=stage_id,
            band_id=bands[0],
            band_ids=bands,
            boss_id=boss_id,
            hidden_boss_id=hidden_boss_id,
            seed=int(seed),
            player_uid=uids[0],
            player_uids=uids,
            nick_name=nicks[0],
            nick_names=nicks,
            scene_id=scene_id or f"lan_ac_{int(time.time())}",
            server_token=eff_server_token,
            skin_id=skin_id,
            enemy_types=enemy_types,
            balance_overrides=eff_balance or None,
            rule_overrides=eff_rules,
            squad_overrides=squad_overrides,
            squad_overrides_by_player=squad_overrides_by_player,
            banned_bond_ids=list(banned_bond_ids) if banned_bond_ids is not None else None,
            diy_selections=diy_selections,
            default_potential_rank=default_potential_rank,
        )
        self.server = AutoChessServerThread(
            self.catalog,
            self.config,
            host=self.host,
            port=self.requested_port,
        )
        self._eff_client_overrides = eff_client
        self._extra_pre_lua = eff_extra_pre_lua
        self._room_config: dict[str, Any] = _strip_internal_room_config(room_config)
        if eff_catalog_ov and "catalog_overrides" not in self._room_config:
            self._room_config["catalog_overrides"] = copy.deepcopy(eff_catalog_ov)
        self._pack_assets_by_key: dict[str, Path] = {}
        self._pack_bundle_payload: dict[str, Any] = self._prepare_pack_bundle()
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

    def _prepare_pack_bundle(self) -> dict[str, Any]:
        """Collect portable C++ manifest + binary pack assets so clients lacking local packs auto-sync."""
        payload, assets_map = build_pack_bundle_payload(self.assembled)
        self._pack_assets_by_key = assets_map
        return payload

    def get_pack_asset_path(self, asset_key: str) -> Path | None:
        try:
            clean = _validate_asset_key(asset_key)
        except ValueError:
            return None
        return self._pack_assets_by_key.get(clean)

    @property
    def tcp_port(self) -> int:
        return self.server.port

    @property
    def advertised_tcp_address(self) -> str:
        port_out = self.advertise_tcp_port if self.advertise_tcp_port else self.tcp_port
        return f"{self.advertise_host}:{port_out}"

    @property
    def public_room_address(self) -> str | None:
        if self.public_base_url:
            return self.public_base_url
        if self.http_port is not None:
            return f"{self.advertise_host}:{self.http_port}"
        return self.advertised_tcp_address

    def build_join_info(
        self,
        *,
        player_index: int | None = None,
        player_uid: str | None = None,
    ) -> dict[str, Any]:
        """Build complete JSON descriptor allowing any remote LAN client to boot & join."""
        match = self.server.controller.match
        if player_index is None and player_uid:
            req_u = str(player_uid).strip()
            for idx, p in match.players.items():
                if p.uid == req_u:
                    player_index = idx
                    break
        stage_spec = self.catalog.stages[match.stage_id]
        wave_levels = collect_mode_wave_levels(
            self.catalog,
            self.config.mode_id,
            boss_id=match.boss_id,
            hidden_boss_id=match.hidden_boss_id,
        )
        trap_keys = collect_shop_preload_traps(self.catalog) if self.preload_traps else []
        # Merge all players' squad_overrides so preload includes every player's selected skill/module/skin
        merged_sq_ov: dict[str, dict[str, Any]] = dict(self.config.squad_overrides or {})
        if self.config.squad_overrides_by_player:
            for p_ov in self.config.squad_overrides_by_player.values():
                if isinstance(p_ov, Mapping):
                    for k, v in p_ov.items():
                        merged_sq_ov.setdefault(k, dict(v))
        operators = (
            collect_shop_preload_operators(
                self.catalog,
                self.config.mode_id,
                active_bonds=match.active_bond_ids,
                squad_overrides=merged_sq_ov or None,
                diy_selections=self.config.diy_selections,
            )
            if self.preload_all_shop_operators
            else []
        )

        # Build client override Lua (resolving DIY slots for the requested player or all players)
        merged_client: dict[str, Any] = {}
        if self.catalog.default_client_overrides:
            merged_client = _deep_merge(merged_client, copy.deepcopy(dict(self.catalog.default_client_overrides)))
        sb_client_ov = build_sandbox_client_overrides(self.catalog)
        if sb_client_ov:
            merged_client = _deep_merge(merged_client, copy.deepcopy(sb_client_ov))
        if self._eff_client_overrides:
            merged_client = _deep_merge(merged_client, copy.deepcopy(dict(self._eff_client_overrides)))
        p_idx = player_index if (player_index is not None and player_index in match.players) else 0
        p_obj = match.players.get(p_idx)
        diy_char_garrisons = merged_client.get("diy_char_garrisons")
        if p_obj is not None and p_obj.diy_slots:
            ch_g = dict(merged_client.get("char_chess_garrisons") or {})
            ch_b = dict(merged_client.get("char_chess_bonds") or {})
            for slot_cid, diy_cfg in p_obj.diy_slots.items():
                gold_cid = self.catalog.resolve_golden_chess_id(slot_cid)
                g_norm = list(diy_cfg.garrison_ids or ())
                g_gold = list(diy_cfg.golden_garrison_ids or ())
                if not g_norm and isinstance(diy_char_garrisons, Mapping) and diy_cfg.char_id in diy_char_garrisons:
                    entry = diy_char_garrisons[diy_cfg.char_id]
                    if isinstance(entry, Mapping):
                        g_norm = [str(x) for x in (entry.get("garrison_ids") or ()) if str(x).strip()]
                        g_gold = [str(x) for x in (entry.get("golden_garrison_ids") or ()) if str(x).strip()] or g_norm
                if g_norm:
                    ch_g[slot_cid] = g_norm
                    if gold_cid:
                        ch_g[gold_cid] = g_gold or g_norm
                if diy_cfg.bond_ids:
                    ch_b[slot_cid] = list(diy_cfg.bond_ids)
                    if gold_cid:
                        ch_b[gold_cid] = list(diy_cfg.bond_ids)
            if ch_g:
                merged_client["char_chess_garrisons"] = ch_g
            if ch_b:
                merged_client["char_chess_bonds"] = ch_b

        pre_lua_parts: list[str] = []
        if merged_client:
            pre_lua_parts.append(build_client_override_lua(merged_client))
        if self._extra_pre_lua:
            pre_lua_parts.append(self._extra_pre_lua)

        ctrl = self.server.controller
        players_info = []
        for idx, p in sorted(match.players.items()):
            nick = (
                self.config.nick_names[idx]
                if (self.config.nick_names and idx < len(self.config.nick_names))
                else f"Doctor #{idx + 1}"
            )
            players_info.append(
                {
                    "index": idx,
                    "wire_index": idx + 1,
                    "uid": p.uid,
                    "nick_name": nick,
                    "band_id": p.band_id,
                    "online": idx in ctrl._online_uid_indices,
                    "loading_ready": idx in ctrl._loading_ready,
                    "ready": bool(p.ready),
                    "alive": bool(p.alive),
                    "hp": p.hp,
                    "gold": p.gold,
                    "shop_level": p.shop_level,
                }
            )

        return {
            "ok": True,
            "phase": "started",
            "tcp_address": self.advertised_tcp_address,
            "tcp_port": self.tcp_port,
            "activity_id": "act3autochess",
            "version_id": self.catalog.version_id,
            "client_version_id": self.catalog.client_version_id,
            "mode_id": self.config.mode_id,
            "stage_id": match.stage_id,
            "level_id": stage_spec.level_id,
            "boss_id": match.boss_id,
            "hidden_boss_id": match.hidden_boss_id,
            "scene_id": self.config.scene_id,
            "server_token": self.config.server_token,
            "skin_id": self.config.skin_id,
            "sync_timestamp": self.server.controller.now_ts(),
            "seed": self.config.seed,
            "enable_multi_player": len(match.players) > 1 or self.config.mode_id.startswith("mode_multi_"),
            "preload_waves": wave_levels,
            "preload_traps": trap_keys,
            "preload_enemies": list(self.catalog.dynamic_enemy_keys),
            "preload_operators": operators,
            "client_overrides": merged_client,
            "extra_pre_lua": self._extra_pre_lua,
            "pre_lua": "\n".join(pre_lua_parts),
            "manifest_doc": self._pack_bundle_payload.get("manifest_doc"),
            "pack_bundle": self._pack_bundle_payload,
            "pack_ids": list(self.pack_ids),
            "pack_summaries": list(self._pack_bundle_payload.get("packs") or ()),
            "banned_bond_ids": list(match.banned_bond_ids),
            "room_config": _strip_internal_room_config(self._room_config),
            "room_address": self.public_room_address,
            "join_url": (
                f"{self.public_base_url}/join-info"
                if self.public_base_url
                else (
                    f"http://{self.advertise_host}:{self.http_port}/join-info"
                    if self.http_port is not None
                    else None
                )
            ),
            "state": match.state.name,
            "round": match.round_num,
            "players": players_info,
        }

    def build_status(self) -> dict[str, Any]:
        ctrl = self.server.controller
        match = ctrl.match
        ls = match.boss_lockstep
        return {
            "ok": True,
            "phase": "started",
            "tcp_address": self.advertised_tcp_address,
            "state": match.state.name,
            "round": match.round_num,
            "max_rounds": match.max_rounds,
            "mode_id": match.mode_id,
            "stage_id": match.stage_id,
            "online_count": len(ctrl._online_uid_indices),
            "loading_ready_count": len(ctrl._loading_ready),
            "player_count": len(match.players),
            "players": [
                {
                    "index": idx,
                    "wire_index": idx + 1,
                    "uid": p.uid,
                    "online": idx in ctrl._online_uid_indices,
                    "loading_ready": idx in ctrl._loading_ready,
                    "ready": p.ready,
                    "alive": p.alive,
                    "hp": p.hp,
                    "max_hp": p.max_hp,
                    "gold": p.gold,
                    "shop_level": p.shop_level,
                    "deployed": len(p.board_chesses()),
                    "hand": len(p.deck_chesses()),
                    "active_bonds": [
                        {"bond_id": bid, "count": b.count, "layer": b.layer + b.temp_layer}
                        for bid, b in sorted(p.bonds.items())
                        if b.active
                    ],
                }
                for idx, p in sorted(match.players.items())
            ],
            "boss_lockstep": (
                {
                    "boss_id": ls.boss_id,
                    "cur_hp": ls.cur_hp,
                    "max_hp": ls.max_hp,
                    "team_hp": ls.team_hp,
                    "frame_seq": ls.frame_seq,
                    "boss_dead": ls.boss_dead,
                    "damage_by_player": dict(ls.damage_by_player),
                }
                if ls is not None
                else None
            ),
            "audit_tail": ctrl.get_audit_log(30),
        }

    def start(self) -> tuple[str, int | None]:
        self.server.start()
        if self.requested_http_port is not None:
            host_ref = self

            class _LanHttpHandler(BaseHTTPRequestHandler):
                def setup(self) -> None:
                    super().setup()
                    self.request.settimeout(15.0)

                def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
                    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    try:
                        self.send_response(int(status))
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(raw)
                    except (BrokenPipeError, ConnectionResetError):
                        pass

                def do_OPTIONS(self) -> None:  # noqa: N802
                    try:
                        self.send_response(int(HTTPStatus.NO_CONTENT))
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
                        self.send_header("Access-Control-Allow-Headers", "Content-Type")
                        self.end_headers()
                    except (BrokenPipeError, ConnectionResetError):
                        pass

                def do_HEAD(self) -> None:  # noqa: N802
                    self.do_GET()

                def do_GET(self) -> None:  # noqa: N802
                    parsed = urlparse(self.path)
                    path = parsed.path
                    qs = parse_qs(parsed.query)
                    if path in ("/join-info", "/api/join-info"):
                        req_uid = (qs.get("uid") or [""])[0]
                        self._send_json(host_ref.build_join_info(player_uid=req_uid or None))
                    elif path in ("/status", "/api/status", "/"):
                        self._send_json(host_ref.build_status())
                    elif path.startswith("/pack-assets/"):
                        key = unquote(path.removeprefix("/pack-assets/"))
                        ap = host_ref.get_pack_asset_path(key)
                        if ap is None or not ap.is_file():
                            self._send_json({"ok": False, "error": "asset_not_found"}, HTTPStatus.NOT_FOUND)
                            return
                        try:
                            fsize = ap.stat().st_size
                            self.send_response(int(HTTPStatus.OK))
                            self.send_header("Content-Type", "application/octet-stream")
                            self.send_header("Content-Length", str(fsize))
                            self.send_header("Access-Control-Allow-Origin", "*")
                            self.end_headers()
                            if self.command != "HEAD":
                                with ap.open("rb") as fh:
                                    while True:
                                        chunk = fh.read(65536)
                                        if not chunk:
                                            break
                                        self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                    else:
                        self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    logger.debug("LanHttp: " + format, *args)

            srv = _ReusableThreadingHTTPServer((self.host, int(self.requested_http_port)), _LanHttpHandler)
            self._http_server = srv
            self.http_port = int(srv.server_address[1])
            self._http_thread = threading.Thread(
                target=srv.serve_forever,
                name="ark-autochess-lan-http",
                daemon=True,
            )
            self._http_thread.start()
        return self.advertised_tcp_address, self.http_port

    def stop(self) -> None:
        if self._http_server is not None:
            try:
                self._http_server.shutdown()
                self._http_server.server_close()
            except Exception:
                pass
            self._http_server = None
        self.server.stop()

    def __enter__(self) -> AutoChessLanHost:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


@dataclass
class LobbyMember:
    uid: str
    nick_name: str
    band_id: str
    is_host: bool
    remote_ip: str
    token: str
    joined_at: float
    last_seen: float
    diy_selections: list[dict[str, Any]] = field(default_factory=list)
    squad_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)


class AutoChessLanLobby:
    """Dynamic 1-4 player LAN waiting lobby that syncs room config/packs & starts with whoever connects.

    Exposes a single persistent HTTP endpoint (``0.0.0.0:<http_port>``):
      - ``GET  /join-info``           : returns ``phase="lobby"`` + synced ``room_config`` while assembling,
                                        or full ``phase="started"`` match descriptor once launched.
      - ``GET  /status``              : returns lobby roster or live match status.
      - ``GET  /pack-assets/<key>``   : downloads SHA-256 verified binary pack assets missing on client.
      - ``POST /lobby/join``          : claims next available seat (up to 4) with player's band/DIY/squad.
      - ``POST /lobby/heartbeat``     : refreshes member liveness (and optional loadout update) while waiting.
      - ``POST /lobby/leave``         : releases seat cleanly when a waiting client exits.
    """

    MAX_PLAYERS = 4
    STALE_TIMEOUT_SEC = 18.0

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        http_port: int = DEFAULT_LAN_HTTP_PORT,
        advertise_host: str | None = None,
        public_base_url: str | None = None,
        mode_id: str = "mode_multi_abyss",
        stage_id: str = "act3autochess_m01",
        band_id: str = "band_amiya",
        include_host_seat: bool = True,
        host_nick_name: str = "房主",
        host_uid: str = "100001",
        host_diy_selections: list[dict[str, Any]] | None = None,
        host_squad_overrides: dict[str, dict[str, Any]] | None = None,
        room_config: Mapping[str, Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.host = host
        self.requested_http_port = int(http_port)
        env_adv_host = os.environ.get("ARK_AUTOCHESS_ADVERTISE_HOST", "").strip()
        self.advertise_host = (advertise_host or "").strip() or env_adv_host or (
            detect_lan_ip() if host in ("0.0.0.0", "::", "") else host
        )
        env_pub_url = os.environ.get("ARK_AUTOCHESS_PUBLIC_BASE_URL", "").strip()
        raw_pub = (public_base_url or "").strip() or env_pub_url
        self.public_base_url: str | None = raw_pub.rstrip("/") if raw_pub else None
        self.mode_id = mode_id
        self.stage_id = stage_id
        self.default_band_id = band_id
        self.include_host_seat = bool(include_host_seat)
        self.created_at = time.time()
        self._room_config: dict[str, Any] = dict(room_config) if isinstance(room_config, Mapping) else {}
        self._room_config.setdefault("mode_id", mode_id)
        self._room_config.setdefault("stage_id", stage_id)

        self._members: list[LobbyMember] = []
        self._next_uid_num = 100001
        if self.include_host_seat:
            self._members.append(
                LobbyMember(
                    uid=host_uid,
                    nick_name=host_nick_name.strip() or "房主",
                    band_id=band_id,
                    is_host=True,
                    remote_ip="127.0.0.1",
                    token="host",
                    joined_at=self.created_at,
                    last_seen=self.created_at,
                    diy_selections=list(host_diy_selections or ()),
                    squad_overrides=dict(host_squad_overrides or {}),
                )
            )
            self._next_uid_num = 100002

        self._lan_host: AutoChessLanHost | None = None
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

    @property
    def room_address(self) -> str | None:
        if self.public_base_url:
            return self.public_base_url
        if self.http_port is None:
            return None
        return f"{self.advertise_host}:{self.http_port}"

    def update_room_config(
        self,
        room_config: Mapping[str, Any],
        *,
        host_nick_name: str | None = None,
        host_band_id: str | None = None,
        host_diy_selections: list[dict[str, Any]] | None = None,
        host_squad_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        with self._lock:
            self._room_config = copy.deepcopy(dict(room_config))
            if self._room_config.get("mode_id"):
                self.mode_id = str(self._room_config["mode_id"])
            if self._room_config.get("stage_id"):
                self.stage_id = str(self._room_config["stage_id"])
            for m in self._members:
                if m.is_host:
                    if host_nick_name is not None and host_nick_name.strip():
                        m.nick_name = host_nick_name.strip()
                    if host_band_id is not None and host_band_id.strip():
                        m.band_id = host_band_id.strip()
                    if host_diy_selections is not None:
                        m.diy_selections = list(host_diy_selections)
                    if host_squad_overrides is not None:
                        m.squad_overrides = dict(host_squad_overrides)
                    break

    @property
    def phase(self) -> str:
        with self._lock:
            return "started" if self._lan_host is not None else "lobby"

    @property
    def lan_host(self) -> AutoChessLanHost | None:
        with self._lock:
            return self._lan_host

    @property
    def join_url(self) -> str | None:
        if self.public_base_url:
            return f"{self.public_base_url}/join-info"
        if self.http_port is None:
            return None
        return f"http://{self.advertise_host}:{self.http_port}/join-info"

    @property
    def status_url(self) -> str | None:
        if self.public_base_url:
            return f"{self.public_base_url}/status"
        if self.http_port is None:
            return None
        return f"http://{self.advertise_host}:{self.http_port}/status"

    def _prune_stale_locked(self) -> None:
        if self._lan_host is not None:
            return
        now = time.time()
        self._members = [
            m for m in self._members
            if m.is_host or (now - m.last_seen) <= self.STALE_TIMEOUT_SEC
        ]

    def get_members(self) -> list[LobbyMember]:
        with self._lock:
            self._prune_stale_locked()
            return list(self._members)

    def join_member(
        self,
        *,
        nick_name: str = "",
        band_id: str = "",
        requested_uid: str = "",
        token: str = "",
        remote_ip: str = "",
        diy_selections: list[dict[str, Any]] | None = None,
        squad_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            if self._lan_host is not None:
                return {"ok": False, "error": "match_already_started"}

            req_uid = requested_uid.strip()
            req_tok = str(token or "").strip()
            if req_uid and req_tok:
                for idx, m in enumerate(self._members):
                    if m.uid == req_uid and not m.is_host and secrets.compare_digest(m.token, req_tok):
                        m.last_seen = time.time()
                        if nick_name.strip():
                            m.nick_name = nick_name.strip()
                        if band_id.strip():
                            m.band_id = band_id.strip()
                        if diy_selections is not None:
                            m.diy_selections = list(diy_selections)
                        if squad_overrides is not None:
                            m.squad_overrides = dict(squad_overrides)
                        return {
                            "ok": True,
                            "phase": "lobby",
                            "uid": m.uid,
                            "seat_index": idx,
                            "wire_index": idx + 1,
                            "nick_name": m.nick_name,
                            "band_id": m.band_id,
                            "token": m.token,
                        }

            if len(self._members) >= self.MAX_PLAYERS:
                return {"ok": False, "error": "lobby_full"}

            used_uids = {m.uid for m in self._members}
            if req_uid and req_uid not in used_uids:
                uid = req_uid
            else:
                while str(self._next_uid_num) in used_uids:
                    self._next_uid_num += 1
                uid = str(self._next_uid_num)
                self._next_uid_num += 1

            seat_idx = len(self._members)
            clean_nick = nick_name.strip() or f"队友 {seat_idx + 1}"
            clean_band = band_id.strip() or self.default_band_id
            now = time.time()
            member = LobbyMember(
                uid=uid,
                nick_name=clean_nick,
                band_id=clean_band,
                is_host=False,
                remote_ip=remote_ip,
                token=secrets.token_hex(12),
                joined_at=now,
                last_seen=now,
                diy_selections=list(diy_selections or ()),
                squad_overrides=dict(squad_overrides or {}),
            )
            self._members.append(member)
            return {
                "ok": True,
                "phase": "lobby",
                "uid": member.uid,
                "seat_index": seat_idx,
                "wire_index": seat_idx + 1,
                "nick_name": member.nick_name,
                "band_id": member.band_id,
                "token": member.token,
            }

    def heartbeat_member(
        self,
        *,
        uid: str = "",
        token: str = "",
        nick_name: str | None = None,
        band_id: str | None = None,
        diy_selections: list[dict[str, Any]] | None = None,
        squad_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            req_uid = str(uid or "").strip()
            req_tok = str(token or "").strip()
            if not req_uid or not req_tok:
                return {"ok": False, "phase": self.phase, "error": "member_not_found"}
            now = time.time()
            for m in self._members:
                if m.uid == req_uid and not m.is_host and secrets.compare_digest(m.token, req_tok):
                    m.last_seen = now
                    if self._lan_host is None:
                        if nick_name is not None and nick_name.strip():
                            m.nick_name = nick_name.strip()
                        if band_id is not None and band_id.strip():
                            m.band_id = band_id.strip()
                        if diy_selections is not None:
                            m.diy_selections = list(diy_selections)
                        if squad_overrides is not None:
                            m.squad_overrides = dict(squad_overrides)
                    return {"ok": True, "phase": self.phase, "uid": m.uid}
            return {"ok": False, "phase": self.phase, "error": "member_not_found"}

    def leave_member(self, *, uid: str = "", token: str = "") -> dict[str, Any]:
        with self._lock:
            if self._lan_host is not None:
                return {"ok": True, "phase": "started"}
            req_uid = str(uid or "").strip()
            req_tok = str(token or "").strip()
            if not req_uid or not req_tok:
                return {"ok": False, "error": "member_not_found"}
            before = len(self._members)
            self._members = [
                m
                for m in self._members
                if m.is_host or not (m.uid == req_uid and secrets.compare_digest(m.token, req_tok))
            ]
            removed = before - len(self._members)
            if removed == 0:
                return {"ok": False, "error": "member_not_found"}
            return {"ok": True, "removed": removed}

    def kick_member(self, uid: str) -> dict[str, Any]:
        """Host-local kick by UID (never exposed to unauthenticated HTTP callers)."""
        with self._lock:
            if self._lan_host is not None:
                return {"ok": True, "phase": "started"}
            req_uid = str(uid or "").strip()
            before = len(self._members)
            self._members = [
                m for m in self._members if m.is_host or m.uid != req_uid
            ]
            return {"ok": True, "removed": before - len(self._members)}

    def attach_lan_host(self, lan_host: AutoChessLanHost) -> None:
        """Transition lobby seamlessly into active match on the same HTTP join-info port."""
        with self._lock:
            self._lan_host = lan_host
            if self.http_port is not None:
                lan_host.http_port = self.http_port

    def build_lobby_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            jurl = self.join_url
            return {
                "ok": True,
                "phase": self.phase,
                "advertise_host": self.advertise_host,
                "http_port": self.http_port,
                "room_address": self.room_address,
                "join_url": jurl,
                "status_url": self.status_url,
                "mode_id": self.mode_id,
                "stage_id": self.stage_id,
                "room_config": _strip_internal_room_config(self._room_config),
                "max_players": self.MAX_PLAYERS,
                "member_count": len(self._members),
                "include_host_seat": self.include_host_seat,
                "members": [
                    {
                        "index": idx,
                        "wire_index": idx + 1,
                        "uid": m.uid,
                        "nick_name": m.nick_name,
                        "band_id": m.band_id,
                        "diy_count": len(m.diy_selections),
                        "diy_selections": copy.deepcopy(m.diy_selections),
                        "squad_overrides": copy.deepcopy(m.squad_overrides),
                        "is_host": m.is_host,
                        "remote_ip": m.remote_ip,
                        "joined_at": m.joined_at,
                    }
                    for idx, m in enumerate(self._members)
                ],
            }

    def build_join_info(self, *, player_uid: str | None = None) -> dict[str, Any]:
        with self._lock:
            if self._lan_host is not None:
                info = self._lan_host.build_join_info(player_uid=player_uid)
                info["phase"] = "started"
                if self.join_url:
                    info["join_url"] = self.join_url
                if self.room_address:
                    info["room_address"] = self.room_address
                return info
            snap = self.build_lobby_snapshot()
            snap["players"] = snap["members"]
            pb_preview = self._room_config.get("pack_bundle_preview")
            if isinstance(pb_preview, Mapping):
                pb_copy = copy.deepcopy(dict(pb_preview))
                snap["pack_bundle"] = pb_copy
                snap["manifest_doc"] = pb_copy.get("manifest_doc")
                snap["pack_summaries"] = list(pb_copy.get("packs") or ())
            else:
                snap["pack_bundle"] = {
                    "packs": list(snap["room_config"].get("pack_summaries") or ()),
                    "manifest_doc": None,
                    "assets": [],
                }
                snap["manifest_doc"] = None
                snap["pack_summaries"] = list(snap["room_config"].get("pack_summaries") or ())
            snap["pack_ids"] = list(snap["room_config"].get("pack_ids") or ())
            snap["client_overrides"] = {}
            snap["extra_pre_lua"] = str(self._room_config.get("extra_pre_lua") or "")
            return snap

    def build_status(self) -> dict[str, Any]:
        with self._lock:
            if self._lan_host is not None:
                st = self._lan_host.build_status()
                st["phase"] = "started"
                return st
            return self.build_lobby_snapshot()

    def start(self) -> int:
        lobby_ref = self

        class _PayloadTooLargeError(ValueError):
            pass

        class _LobbyHttpHandler(BaseHTTPRequestHandler):
            def setup(self) -> None:
                super().setup()
                self.request.settimeout(15.0)

            def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(int(status))
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_OPTIONS(self) -> None:  # noqa: N802
                try:
                    self.send_response(int(HTTPStatus.NO_CONTENT))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
                    self.send_header("Access-Control-Allow-Headers", "Content-Type")
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_HEAD(self) -> None:  # noqa: N802
                self.do_GET()

            def _read_json_body(self) -> dict[str, Any]:
                try:
                    n = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    n = 0
                if n <= 0:
                    return {}
                if n > MAX_LOBBY_POST_BYTES:
                    raise _PayloadTooLargeError("payload_too_large")
                raw = self.rfile.read(n)
                try:
                    obj = json.loads(raw.decode("utf-8"))
                    return obj if isinstance(obj, dict) else {}
                except Exception:
                    return {}

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                path = parsed.path
                qs = parse_qs(parsed.query)
                if path in ("/join-info", "/api/join-info"):
                    req_uid = (qs.get("uid") or [""])[0]
                    self._send_json(lobby_ref.build_join_info(player_uid=req_uid or None))
                elif path in ("/status", "/api/status", "/"):
                    self._send_json(lobby_ref.build_status())
                elif path.startswith("/pack-assets/"):
                    lh = lobby_ref.lan_host
                    if lh is None:
                        self._send_json({"ok": False, "error": "not_started"}, HTTPStatus.NOT_FOUND)
                        return
                    key = unquote(path.removeprefix("/pack-assets/"))
                    ap = lh.get_pack_asset_path(key)
                    if ap is None or not ap.is_file():
                        self._send_json({"ok": False, "error": "asset_not_found"}, HTTPStatus.NOT_FOUND)
                        return
                    try:
                        fsize = ap.stat().st_size
                        self.send_response(int(HTTPStatus.OK))
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(fsize))
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        if self.command != "HEAD":
                            with ap.open("rb") as fh:
                                while True:
                                    chunk = fh.read(65536)
                                    if not chunk:
                                        break
                                    self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                else:
                    self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                try:
                    body = self._read_json_body()
                except _PayloadTooLargeError:
                    self._send_json({"ok": False, "error": "payload_too_large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                    return
                client_ip = str(self.client_address[0]) if self.client_address else ""
                if path == "/lobby/join":
                    raw_diy = body.get("diy_selections")
                    diy_list = [dict(x) for x in raw_diy if isinstance(x, Mapping)] if isinstance(raw_diy, list) else None
                    raw_sq = body.get("squad_overrides")
                    sq_map = {str(k): dict(v) for k, v in raw_sq.items() if isinstance(v, Mapping)} if isinstance(raw_sq, Mapping) else None
                    res = lobby_ref.join_member(
                        nick_name=str(body.get("nick_name") or ""),
                        band_id=str(body.get("band_id") or ""),
                        requested_uid=str(body.get("uid") or ""),
                        token=str(body.get("token") or ""),
                        remote_ip=client_ip,
                        diy_selections=diy_list,
                        squad_overrides=sq_map,
                    )
                    self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.CONFLICT)
                elif path == "/lobby/heartbeat":
                    raw_diy = body.get("diy_selections")
                    diy_list = [dict(x) for x in raw_diy if isinstance(x, Mapping)] if isinstance(raw_diy, list) else None
                    raw_sq = body.get("squad_overrides")
                    sq_map = {str(k): dict(v) for k, v in raw_sq.items() if isinstance(v, Mapping)} if isinstance(raw_sq, Mapping) else None
                    res = lobby_ref.heartbeat_member(
                        uid=str(body.get("uid") or ""),
                        token=str(body.get("token") or ""),
                        nick_name=str(body["nick_name"]) if "nick_name" in body else None,
                        band_id=str(body["band_id"]) if "band_id" in body else None,
                        diy_selections=diy_list,
                        squad_overrides=sq_map,
                    )
                    self._send_json(res)
                elif path == "/lobby/leave":
                    res = lobby_ref.leave_member(
                        uid=str(body.get("uid") or ""),
                        token=str(body.get("token") or ""),
                    )
                    self._send_json(res)
                else:
                    self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                logger.debug("LanLobbyHttp: " + format, *args)

        srv = _ReusableThreadingHTTPServer((self.host, self.requested_http_port), _LobbyHttpHandler)
        self._http_server = srv
        self.http_port = int(srv.server_address[1])
        self._http_thread = threading.Thread(
            target=srv.serve_forever,
            name="ark-autochess-lan-lobby",
            daemon=True,
        )
        self._http_thread.start()
        return self.http_port

    def stop(self) -> None:
        with self._lock:
            lh = self._lan_host
            self._lan_host = None
            hs = self._http_server
            self._http_server = None
        if hs is not None:
            try:
                hs.shutdown()
                hs.server_close()
            except Exception:
                pass
        if lh is not None:
            try:
                lh.stop()
            except Exception:
                pass


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="Standalone Arknights AutoChess Dedicated LAN Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind IP (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=19100, help="AutoChess TCP game port (0 = ephemeral)")
    parser.add_argument("--http-port", type=int, default=19101, help="HTTP join-info/status port (-1 to disable)")
    parser.add_argument("--advertise-host", default="", help="Override LAN/public host advertised in /join-info")
    parser.add_argument("--advertise-tcp-port", type=int, default=0, help="Override mapped public TCP port (0 = local port)")
    parser.add_argument("--public-base-url", default="", help="Public/reverse-proxy base URL (e.g. https://example.com/room)")
    parser.add_argument("--version", default="", help="AutoChess version_id (default: latest)")
    parser.add_argument("--mode", default="mode_multi_abyss", help="AutoChess mode_id (default: mode_multi_abyss)")
    parser.add_argument("--stage", default="act3autochess_m01", help="AutoChess stage_id")
    parser.add_argument("--boss", default="", help="Optional primary boss_id override")
    parser.add_argument("--hidden-boss", default="", help="Optional hidden boss_id override")
    parser.add_argument("--players", type=int, default=2, help="Number of player slots (1-4)")
    parser.add_argument("--uids", default="", help="Comma-separated player UIDs (e.g. 100001,100002)")
    parser.add_argument("--nicks", default="", help="Comma-separated player nicknames")
    parser.add_argument("--bands", default="", help="Comma-separated player band_ids")
    parser.add_argument("--seed", type=int, default=0, help="Match RNG seed (0 = random)")
    parser.add_argument("--packs", default="", help="Comma-separated pack IDs to mount")
    parser.add_argument("--sandbox-json", default="", help="Inline JSON or path to JSON file for sandbox_overrides")
    parser.add_argument("--no-ban", action="store_true", help="Disable bond banning")
    parser.add_argument("--no-preload-ops", action="store_true", help="Skip shop operator preload list (fast test)")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    seed = args.seed if args.seed > 0 else int(time.time()) % 900000 + 1000
    uids = [x.strip() for x in args.uids.split(",") if x.strip()] or None
    nicks = [x.strip() for x in args.nicks.split(",") if x.strip()] or None
    bands = [x.strip() for x in args.bands.split(",") if x.strip()] or None
    packs = [x.strip() for x in args.packs.split(",") if x.strip()]

    balance_overrides: dict[str, Any] | None = None
    raw_sb_json = str(args.sandbox_json or "").strip()
    if raw_sb_json:
        cand_path = Path(raw_sb_json[1:] if raw_sb_json.startswith("@") else raw_sb_json)
        if cand_path.is_file():
            sb_obj = json.loads(cand_path.read_text(encoding="utf-8"))
        else:
            sb_obj = json.loads(raw_sb_json)
        if not isinstance(sb_obj, Mapping):
            raise SystemExit("--sandbox-json 必须是 JSON 对象")
        balance_overrides = {"sandbox_overrides": dict(sb_obj)}

    lan = AutoChessLanHost(
        host=args.host,
        port=args.port,
        http_port=None if args.http_port < 0 else args.http_port,
        advertise_host=args.advertise_host or None,
        advertise_tcp_port=args.advertise_tcp_port if args.advertise_tcp_port > 0 else None,
        public_base_url=args.public_base_url or None,
        version_id=args.version or None,
        mode_id=args.mode,
        stage_id=args.stage,
        boss_id=args.boss.strip() or None,
        hidden_boss_id=args.hidden_boss.strip() or None,
        seed=seed,
        player_count=args.players,
        player_uids=uids,
        nick_names=nicks,
        band_ids=bands,
        banned_bond_ids=[] if args.no_ban else None,
        balance_overrides=balance_overrides,
        pack_ids=packs,
        preload_all_shop_operators=not args.no_preload_ops,
    )
    tcp_addr, http_port = lan.start()
    print(f"[AutoChess LAN Server] TCP={tcp_addr} mode={lan.config.mode_id} players={len(lan.config.player_uids or ())}", flush=True)
    if lan.public_base_url:
        print(f"[AutoChess LAN Server] JoinInfo={lan.public_base_url}/join-info", flush=True)
    elif http_port is not None:
        print(f"[AutoChess LAN Server] JoinInfo=http://{lan.advertise_host}:{http_port}/join-info", flush=True)

    stop_evt = threading.Event()

    def _on_sig(*_a: Any) -> None:
        stop_evt.set()

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)
    try:
        while not stop_evt.is_set():
            stop_evt.wait(0.5)
    finally:
        lan.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
