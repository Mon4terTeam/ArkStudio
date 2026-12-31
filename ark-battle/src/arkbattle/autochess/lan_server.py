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
from arkbattle.autochess.server import (
    DEFAULT_PLAYER_AVATAR_IDS,
    AutoChessServerConfig,
    AutoChessServerThread,
)
from arkbattle.remote_packs import (
    MAX_ASSET_COUNT,
    MAX_JSON_RESP_BYTES,
    MAX_LOBBY_POST_BYTES,
    MAX_MANIFEST_BYTES,
    MAX_SINGLE_ASSET_BYTES,
    MAX_TOTAL_BUNDLE_BYTES,
    PackTrustRequiredError,
    ReusableThreadingHTTPServer,
    RoomPackSyncHost,
    _ALLOWED_MANIFEST_KEYS,
    _ASSET_KEY_RE,
    _NoRedirectHandler,
    _ReusableThreadingHTTPServer,
    _SHA256_HEX_RE,
    _strip_internal_room_config,
    _validate_asset_key,
    build_pack_bundle_payload,
    detect_lan_ip,
    inspect_remote_pack_trust,
    normalize_remote_base_url as _normalize_remote_base_url,
    read_bounded_json_response,
    resolve_implicit_unit_pack_refs,
    serve_pack_asset_bytes,
    sync_remote_pack_bundle,
)

logger = logging.getLogger(__name__)

DEFAULT_LAN_HTTP_PORT = 19101


def normalize_remote_base_url(address: str, *, default_port: int = DEFAULT_LAN_HTTP_PORT) -> str:
    """Normalize an AutoChess room / server address into a base HTTP(S) URL."""
    return _normalize_remote_base_url(address, default_port=default_port)


# Backward-compatible alias
normalize_lan_base_url = normalize_remote_base_url


def _extract_diy_char_ids(diy_selections: Any) -> list[str]:
    """Collect deduplicated operator IDs from per-player or flat DIY selection containers."""
    ids: list[str] = []
    seen: set[str] = set()

    def _consume(seq: Any) -> None:
        if not isinstance(seq, Sequence) or isinstance(seq, (str, bytes)):
            return
        for item in seq:
            if isinstance(item, str):
                cid = item.strip()
            elif isinstance(item, Mapping):
                cid = str(item.get("char_id") or item.get("id") or "").strip()
            else:
                cid = ""
            if cid and cid not in seen:
                seen.add(cid)
                ids.append(cid)

    if isinstance(diy_selections, Mapping):
        for lst in diy_selections.values():
            _consume(lst)
    else:
        _consume(diy_selections)
    return ids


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
        avatar_types: Sequence[str] | None = None,
        avatar_ids: Sequence[str] | None = None,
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
        pack_sync: RoomPackSyncHost | None = None,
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
        self.preload_all_shop_operators = bool(preload_all_shop_operators)
        self.preload_traps = bool(preload_traps)

        raw_pack_ids = [str(p).strip() for p in pack_ids if str(p).strip()]
        diy_char_ids = _extract_diy_char_ids(diy_selections)
        if isinstance(room_config, Mapping) and isinstance(room_config.get("explicit_pack_ids"), list):
            explicit_pack_ids = [
                str(p).strip() for p in room_config["explicit_pack_ids"] if str(p).strip()
            ]
        else:
            try:
                implicit_from_diy = (
                    set(resolve_implicit_unit_pack_refs(diy_char_ids)) if diy_char_ids else set()
                )
            except Exception:
                implicit_from_diy = set()
            explicit_pack_ids = [p for p in raw_pack_ids if p not in implicit_from_diy]

        eff_balance = dict(balance_overrides) if balance_overrides else {}
        eff_rules = list(rule_overrides)
        eff_client = dict(client_overrides) if client_overrides else {}
        eff_catalog_ov: dict[str, Any] = {}
        eff_extra_pre_lua = str(extra_pre_lua or "")

        self._pack_sync: RoomPackSyncHost = (
            pack_sync if pack_sync is not None else RoomPackSyncHost(mode="autochess")
        )
        if assembled is not None:
            sync_snap = self._pack_sync.sync(
                explicit_pack_ids=explicit_pack_ids,
                referenced_unit_ids=diy_char_ids,
                assembled_override=assembled,
                force=True,
            )
            self._pack_sync.freeze()
            self.assembled = sync_snap["assembled"]
        else:
            sync_snap = self._pack_sync.sync(
                explicit_pack_ids=explicit_pack_ids,
                referenced_unit_ids=diy_char_ids,
                ep_rules=ep_rules,
                inline_autochess_balance_overrides=eff_balance or None,
                inline_autochess_client_overrides=eff_client or None,
            )
            self._pack_sync.freeze()
            self.assembled = sync_snap["assembled"]

        self.pack_ids = list(sync_snap["pack_ids"])

        if self.assembled is not None:
            eff_balance = dict(self.assembled.autochess_balance_overrides or eff_balance)
            eff_rules = [*list(self.assembled.autochess_rule_overrides or ()), *eff_rules]
            eff_catalog_ov = dict(self.assembled.autochess_catalog_overrides or {})
            if assembled is not None:
                if self.assembled.autochess_client_overrides:
                    eff_client = _deep_merge(dict(self.assembled.autochess_client_overrides), eff_client)
            else:
                eff_client = dict(self.assembled.autochess_client_overrides or eff_client)
            if self.assembled.extra_pre_lua:
                eff_extra_pre_lua = (
                    f"{self.assembled.extra_pre_lua}\n{eff_extra_pre_lua}"
                    if eff_extra_pre_lua
                    else str(self.assembled.extra_pre_lua)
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

        if avatar_types:
            av_types = tuple(str(t).strip() or "ICON" for t in avatar_types)
            if len(av_types) < p_cnt:
                av_types = av_types + tuple("ICON" for _ in range(p_cnt - len(av_types)))
        else:
            av_types = tuple("ICON" for _ in range(p_cnt))

        if avatar_ids:
            av_ids = tuple(
                str(a).strip() or DEFAULT_PLAYER_AVATAR_IDS[i % len(DEFAULT_PLAYER_AVATAR_IDS)]
                for i, a in enumerate(avatar_ids)
            )
            if len(av_ids) < p_cnt:
                av_ids = av_ids + tuple(
                    DEFAULT_PLAYER_AVATAR_IDS[i % len(DEFAULT_PLAYER_AVATAR_IDS)]
                    for i in range(len(av_ids), p_cnt)
                )
        else:
            av_ids = tuple(
                DEFAULT_PLAYER_AVATAR_IDS[i % len(DEFAULT_PLAYER_AVATAR_IDS)]
                for i in range(p_cnt)
            )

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
            avatar_type=av_types[0],
            avatar_id=av_ids[0],
            avatar_types=av_types,
            avatar_ids=av_ids,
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
        self._room_config["explicit_pack_ids"] = list(self._pack_sync.explicit_pack_ids)
        self._room_config["pack_ids"] = list(self._pack_sync.pack_ids)
        self._room_config["pack_summaries"] = self._pack_sync.pack_summaries
        self._pack_bundle_payload: dict[str, Any] = self._pack_sync.pack_bundle
        self._pack_assets_by_key: dict[str, Path] = self._pack_sync.assets_by_key
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

    @property
    def pack_sync(self) -> RoomPackSyncHost:
        return self._pack_sync

    def get_pack_asset_path(self, asset_key: str) -> Path | None:
        return self._pack_sync.get_asset_path(asset_key)

    def get_pack_assets_map(self) -> dict[str, Path]:
        return self._pack_sync.assets_by_key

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
            av_type = (
                self.config.avatar_types[idx]
                if (self.config.avatar_types and idx < len(self.config.avatar_types))
                else self.config.avatar_type
            )
            av_id = (
                self.config.avatar_ids[idx]
                if (self.config.avatar_ids and idx < len(self.config.avatar_ids))
                else DEFAULT_PLAYER_AVATAR_IDS[idx % len(DEFAULT_PLAYER_AVATAR_IDS)]
            )
            players_info.append(
                {
                    "index": idx,
                    "wire_index": idx + 1,
                    "uid": p.uid,
                    "nick_name": nick,
                    "avatar_type": av_type,
                    "avatar_id": av_id,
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
                        try:
                            served = host_ref._pack_sync.serve_asset(key)
                        except ValueError:
                            self._send_json({"ok": False, "error": "invalid_asset_key"}, HTTPStatus.BAD_REQUEST)
                            return
                        if served is None:
                            self._send_json({"ok": False, "error": "asset_not_found"}, HTTPStatus.NOT_FOUND)
                            return
                        ctype, data = served
                        try:
                            self.send_response(int(HTTPStatus.OK))
                            self.send_header("Content-Type", ctype)
                            self.send_header("Content-Length", str(len(data)))
                            self.send_header("Access-Control-Allow-Origin", "*")
                            self.end_headers()
                            if self.command != "HEAD":
                                self.wfile.write(data)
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
    avatar_type: str = "ICON"
    avatar_id: str = ""
    diy_selections: list[dict[str, Any]] = field(default_factory=list)
    squad_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)

    def resolved_avatar_id(self, seat_idx: int) -> str:
        clean = str(self.avatar_id or "").strip()
        if clean:
            return clean
        return DEFAULT_PLAYER_AVATAR_IDS[seat_idx % len(DEFAULT_PLAYER_AVATAR_IDS)]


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
        host_avatar_type: str = "ICON",
        host_avatar_id: str = "",
        host_diy_selections: list[dict[str, Any]] | None = None,
        host_squad_overrides: dict[str, dict[str, Any]] | None = None,
        room_config: Mapping[str, Any] | None = None,
        pack_sync: RoomPackSyncHost | None = None,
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
        self._pack_sync: RoomPackSyncHost = (
            pack_sync if pack_sync is not None else RoomPackSyncHost(mode="autochess")
        )
        self._room_config: dict[str, Any] = copy.deepcopy(dict(room_config)) if isinstance(room_config, Mapping) else {}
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
                    avatar_type=str(host_avatar_type or "ICON").strip() or "ICON",
                    avatar_id=str(host_avatar_id or "").strip() or DEFAULT_PLAYER_AVATAR_IDS[0],
                    diy_selections=list(host_diy_selections or ()),
                    squad_overrides=dict(host_squad_overrides or {}),
                )
            )
            self._next_uid_num = 100002

        self._lan_host: AutoChessLanHost | None = None
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

        self._recompute_lobby_pack_sync_locked()

    @property
    def pack_sync(self) -> RoomPackSyncHost:
        return self._pack_sync

    def get_pack_assets_map(self) -> dict[str, Path]:
        with self._lock:
            if self._lan_host is not None:
                return self._lan_host.get_pack_assets_map()
            return self._pack_sync.assets_by_key

    def serve_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        with self._lock:
            lh = self._lan_host
            ps = self._pack_sync
        if lh is not None:
            return lh.pack_sync.serve_asset(asset_key)
        return ps.serve_asset(asset_key)

    def _extract_explicit_pack_ids_locked(self) -> list[str]:
        raw_explicit = self._room_config.get("explicit_pack_ids")
        if isinstance(raw_explicit, list):
            return [str(p).strip() for p in raw_explicit if str(p).strip()]

        raw_packs = self._room_config.get("pack_ids")
        if not isinstance(raw_packs, list) or not raw_packs:
            return []

        unit_pack_ids = {
            str(u.get("pack_id") or "").strip()
            for u in self._pack_sync.get_available_custom_units(asset_base_url="")
            if isinstance(u, Mapping) and str(u.get("pack_id") or "").strip()
        }
        non_explicit_from_summary: set[str] = set()
        raw_summaries = self._room_config.get("pack_summaries")
        if isinstance(raw_summaries, list):
            for s in raw_summaries:
                if not isinstance(s, Mapping):
                    continue
                sid = str(s.get("id") or "").strip()
                origin = str(s.get("origin") or "").strip()
                kind = str(s.get("kind") or "").strip()
                if sid and (kind == "unit" or origin in ("implicit_unit", "dependency")):
                    non_explicit_from_summary.add(sid)

        out: list[str] = []
        seen: set[str] = set()
        for raw_pid in raw_packs:
            pid = str(raw_pid or "").strip()
            if not pid or pid in seen:
                continue
            if pid.startswith("unit.") or pid in unit_pack_ids or pid in non_explicit_from_summary:
                continue
            seen.add(pid)
            out.append(pid)
        return out

    def _collect_all_member_diy_ids_locked(self) -> list[str]:
        ids: list[str] = []
        seen: set[str] = set()
        for m in self._members:
            for cid in _extract_diy_char_ids(m.diy_selections):
                if cid not in seen:
                    seen.add(cid)
                    ids.append(cid)
        return ids

    def _enrich_host_custom_units_locked(self) -> None:
        avail_units = self._pack_sync.get_available_custom_units(asset_base_url="")
        avail_by_cid: dict[str, dict[str, Any]] = {}
        for u in avail_units:
            cid = str(u.get("char_id") or u.get("id") or "").strip()
            if cid:
                avail_by_cid[cid] = u

        existing = self._room_config.get("host_custom_units")
        if isinstance(existing, list) and existing:
            enriched: list[dict[str, Any]] = []
            seen_cids: set[str] = set()
            for raw_item in existing:
                if not isinstance(raw_item, Mapping):
                    continue
                item = copy.deepcopy(dict(raw_item))
                cid = str(item.get("char_id") or item.get("id") or "").strip()
                if not cid or cid in seen_cids:
                    continue
                seen_cids.add(cid)
                au = avail_by_cid.get(cid)
                if au is not None:
                    if au.get("avatar_asset_key"):
                        item["avatar_asset_key"] = str(au["avatar_asset_key"])
                    if au.get("avatar_url"):
                        item["avatar_url"] = str(au["avatar_url"])
                    if not item.get("pack_id") and au.get("pack_id"):
                        item["pack_id"] = str(au["pack_id"])
                    if not item.get("requires") and au.get("requires"):
                        item["requires"] = list(au["requires"])
                enriched.append(item)
            for cid, au in avail_by_cid.items():
                if cid in seen_cids:
                    continue
                seen_cids.add(cid)
                rec = copy.deepcopy(au)
                rec.setdefault("bond_ids", ["emptyShip"])
                enriched.append(rec)
            self._room_config["host_custom_units"] = enriched
        elif avail_units:
            populated: list[dict[str, Any]] = []
            for au in avail_units:
                rec = copy.deepcopy(au)
                rec.setdefault("bond_ids", ["emptyShip"])
                populated.append(rec)
            self._room_config["host_custom_units"] = populated

    def _recompute_lobby_pack_sync_locked(self) -> dict[str, Any]:
        if self._lan_host is not None:
            return {
                "pack_ids": list(self._lan_host.pack_sync.pack_ids),
                "pack_summaries": self._lan_host.pack_sync.pack_summaries,
                "pack_bundle": self._lan_host.pack_sync.pack_bundle,
            }
        explicit_pack_ids = self._extract_explicit_pack_ids_locked()
        self._room_config["explicit_pack_ids"] = list(explicit_pack_ids)
        all_diy_ids = self._collect_all_member_diy_ids_locked()
        raw_ep = self._room_config.get("ep_rules")
        ep_rules = dict(raw_ep) if isinstance(raw_ep, Mapping) and raw_ep else None

        snap = self._pack_sync.sync(
            explicit_pack_ids=explicit_pack_ids,
            referenced_unit_ids=all_diy_ids,
            ep_rules=ep_rules,
        )
        self._room_config["pack_ids"] = list(snap["pack_ids"])
        self._room_config["pack_summaries"] = list(snap["pack_summaries"])
        self._room_config["pack_bundle_preview"] = snap["pack_bundle"]
        self._room_config["extra_pre_lua"] = str(snap.get("extra_pre_lua") or "")
        assembled = snap.get("assembled")
        if assembled is not None and getattr(assembled, "autochess_catalog_overrides", None):
            self._room_config["catalog_overrides"] = copy.deepcopy(dict(assembled.autochess_catalog_overrides))
        else:
            self._room_config["catalog_overrides"] = {}
        self._enrich_host_custom_units_locked()
        return snap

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
        host_avatar_type: str | None = None,
        host_avatar_id: str | None = None,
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
                    if host_avatar_type is not None and host_avatar_type.strip():
                        m.avatar_type = host_avatar_type.strip()
                    if host_avatar_id is not None and host_avatar_id.strip():
                        m.avatar_id = host_avatar_id.strip()
                    if host_diy_selections is not None:
                        m.diy_selections = list(host_diy_selections)
                    if host_squad_overrides is not None:
                        m.squad_overrides = dict(host_squad_overrides)
                    break
            self._recompute_lobby_pack_sync_locked()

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
        before = len(self._members)
        self._members = [
            m for m in self._members
            if m.is_host or (now - m.last_seen) <= self.STALE_TIMEOUT_SEC
        ]
        if len(self._members) < before:
            try:
                self._recompute_lobby_pack_sync_locked()
            except Exception as exc:
                logger.warning("Lobby pack sync recompute after stale prune failed: %s", exc)

    def get_members(self) -> list[LobbyMember]:
        with self._lock:
            self._prune_stale_locked()
            return list(self._members)

    def join_member(
        self,
        *,
        nick_name: str = "",
        band_id: str = "",
        avatar_type: str = "",
        avatar_id: str = "",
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
            if diy_selections:
                unknown_diy = self._pack_sync.validate_remote_unit_ids(diy_selections)
                if unknown_diy:
                    return {
                        "ok": False,
                        "error": f"房主未安装自定义干员：{', '.join(unknown_diy)}（请仅选择官方干员或房主已开放的自定义干员）",
                    }
            if req_uid and req_tok:
                for idx, m in enumerate(self._members):
                    if m.uid == req_uid and not m.is_host and secrets.compare_digest(m.token, req_tok):
                        m.last_seen = time.time()
                        prev_diy = list(m.diy_selections)
                        if nick_name.strip():
                            m.nick_name = nick_name.strip()
                        if band_id.strip():
                            m.band_id = band_id.strip()
                        if avatar_type.strip():
                            m.avatar_type = avatar_type.strip()
                        if avatar_id.strip():
                            m.avatar_id = avatar_id.strip()
                        if diy_selections is not None:
                            unknown_diy = self._pack_sync.validate_remote_unit_ids(diy_selections)
                            if unknown_diy:
                                return {
                                    "ok": False,
                                    "phase": self.phase,
                                    "error": f"房主未安装自定义干员：{', '.join(unknown_diy)}（请仅选择官方干员或房主已开放的自定义干员）",
                                }
                            m.diy_selections = list(diy_selections)
                        if squad_overrides is not None:
                            m.squad_overrides = dict(squad_overrides)
                        try:
                            self._recompute_lobby_pack_sync_locked()
                        except Exception as exc:
                            m.diy_selections = prev_diy
                            return {"ok": False, "error": str(exc)}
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
            clean_av_type = avatar_type.strip() or "ICON"
            clean_av_id = (
                avatar_id.strip()
                or DEFAULT_PLAYER_AVATAR_IDS[seat_idx % len(DEFAULT_PLAYER_AVATAR_IDS)]
            )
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
                avatar_type=clean_av_type,
                avatar_id=clean_av_id,
                diy_selections=list(diy_selections or ()),
                squad_overrides=dict(squad_overrides or {}),
            )
            self._members.append(member)
            try:
                self._recompute_lobby_pack_sync_locked()
            except Exception as exc:
                self._members.pop()
                return {"ok": False, "error": str(exc)}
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
        avatar_type: str | None = None,
        avatar_id: str | None = None,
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
                        prev_diy = list(m.diy_selections)
                        if nick_name is not None and nick_name.strip():
                            m.nick_name = nick_name.strip()
                        if band_id is not None and band_id.strip():
                            m.band_id = band_id.strip()
                        if avatar_type is not None and avatar_type.strip():
                            m.avatar_type = avatar_type.strip()
                        if avatar_id is not None and avatar_id.strip():
                            m.avatar_id = avatar_id.strip()
                        if diy_selections is not None:
                            unknown_diy = self._pack_sync.validate_remote_unit_ids(diy_selections)
                            if unknown_diy:
                                return {
                                    "ok": False,
                                    "phase": self.phase,
                                    "error": f"房主未安装自定义干员：{', '.join(unknown_diy)}（请仅选择官方干员或房主已开放的自定义干员）",
                                }
                            m.diy_selections = list(diy_selections)
                        if squad_overrides is not None:
                            m.squad_overrides = dict(squad_overrides)
                        if diy_selections is not None:
                            try:
                                self._recompute_lobby_pack_sync_locked()
                            except Exception as exc:
                                m.diy_selections = prev_diy
                                return {"ok": False, "phase": self.phase, "error": str(exc)}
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
            try:
                self._recompute_lobby_pack_sync_locked()
            except Exception as exc:
                logger.warning("Lobby pack sync recompute after leave failed: %s", exc)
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
            removed = before - len(self._members)
            if removed > 0:
                try:
                    self._recompute_lobby_pack_sync_locked()
                except Exception as exc:
                    logger.warning("Lobby pack sync recompute after kick failed: %s", exc)
            return {"ok": True, "removed": removed}

    def attach_lan_host(self, lan_host: AutoChessLanHost) -> None:
        """Transition lobby seamlessly into active match on the same HTTP join-info port."""
        with self._lock:
            self._pack_sync.freeze()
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
                        "avatar_type": m.avatar_type,
                        "avatar_id": m.resolved_avatar_id(idx),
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
                    key = unquote(path.removeprefix("/pack-assets/"))
                    try:
                        served = lobby_ref.serve_pack_asset(key)
                    except ValueError:
                        self._send_json({"ok": False, "error": "invalid_asset_key"}, HTTPStatus.BAD_REQUEST)
                        return
                    if served is None:
                        self._send_json({"ok": False, "error": "asset_not_found"}, HTTPStatus.NOT_FOUND)
                        return
                    ctype, data = served
                    try:
                        self.send_response(int(HTTPStatus.OK))
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Access-Control-Allow-Origin", "*")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(data)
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
                        avatar_type=str(body.get("avatar_type") or ""),
                        avatar_id=str(body.get("avatar_id") or ""),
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
                        avatar_type=str(body["avatar_type"]) if "avatar_type" in body else None,
                        avatar_id=str(body["avatar_id"]) if "avatar_id" in body else None,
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
