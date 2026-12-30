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
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import secrets
import signal
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any

from arkbattle.autochess.catalog import AutoChessCatalog
from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.autochess.launcher import (
    build_client_override_lua,
    collect_mode_wave_levels,
    collect_shop_preload_operators,
    collect_shop_preload_traps,
)
from arkbattle.autochess.server import AutoChessServerConfig, AutoChessServerThread

logger = logging.getLogger(__name__)


def detect_lan_ip() -> str:
    """Return this machine's preferred LAN IPv4 address (falls back to 127.0.0.1)."""
    for target in (("192.168.1.1", 80), ("10.0.0.1", 80), ("8.8.8.8", 80)):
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
    ) -> None:
        self.host = host
        self.requested_port = int(port)
        self.requested_http_port = http_port
        self.advertise_host = (advertise_host or "").strip() or (
            detect_lan_ip() if host in ("0.0.0.0", "::", "") else host
        )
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
                eff_client = {**dict(self.assembled.autochess_client_overrides), **eff_client}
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
            server_token=server_token,
            skin_id=skin_id,
            enemy_types=enemy_types,
            balance_overrides=eff_balance or None,
            rule_overrides=eff_rules,
            squad_overrides=squad_overrides,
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
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

    @property
    def tcp_port(self) -> int:
        return self.server.port

    @property
    def advertised_tcp_address(self) -> str:
        return f"{self.advertise_host}:{self.tcp_port}"

    def build_join_info(self, *, player_index: int | None = None) -> dict[str, Any]:
        """Build complete JSON descriptor allowing any remote LAN client to boot & join."""
        match = self.server.controller.match
        stage_spec = self.catalog.stages[match.stage_id]
        wave_levels = collect_mode_wave_levels(
            self.catalog,
            self.config.mode_id,
            boss_id=match.boss_id,
            hidden_boss_id=match.hidden_boss_id,
        )
        trap_keys = collect_shop_preload_traps(self.catalog) if self.preload_traps else []
        operators = (
            collect_shop_preload_operators(
                self.catalog,
                self.config.mode_id,
                active_bonds=match.active_bond_ids,
                squad_overrides=self.config.squad_overrides,
                diy_selections=self.config.diy_selections,
            )
            if self.preload_all_shop_operators
            else []
        )

        # Build client override Lua (resolving DIY slots if requested player has them)
        merged_client: dict[str, Any] = {}
        if self.catalog.default_client_overrides:
            merged_client.update(self.catalog.default_client_overrides)
        if self._eff_client_overrides:
            merged_client.update(self._eff_client_overrides)
        p_idx = player_index if (player_index is not None and player_index in match.players) else 0
        p_obj = match.players.get(p_idx)
        if p_obj is not None and p_obj.diy_slots:
            ch_g = dict(merged_client.get("char_chess_garrisons") or {})
            ch_b = dict(merged_client.get("char_chess_bonds") or {})
            for slot_cid, diy_cfg in p_obj.diy_slots.items():
                gold_cid = self.catalog.resolve_golden_chess_id(slot_cid)
                if diy_cfg.garrison_ids:
                    ch_g[slot_cid] = list(diy_cfg.garrison_ids)
                    if gold_cid:
                        ch_g[gold_cid] = list(diy_cfg.golden_garrison_ids or diy_cfg.garrison_ids)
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
            "pre_lua": "\n".join(pre_lua_parts),
            "manifest_doc": (
                dict(self.assembled.merged_manifest_doc)
                if self.assembled is not None
                and isinstance(getattr(self.assembled, "merged_manifest_doc", None), Mapping)
                and self.assembled.merged_manifest_doc
                else None
            ),
            "pack_ids": list(self.pack_ids),
            "join_url": (
                f"http://{self.advertise_host}:{self.http_port}/join-info"
                if self.http_port is not None
                else None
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
                def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
                    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    self.send_response(int(status))
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    self.wfile.write(raw)

                def do_GET(self) -> None:  # noqa: N802
                    path = self.path.split("?", 1)[0]
                    if path in ("/join-info", "/api/join-info"):
                        self._send_json(host_ref.build_join_info())
                    elif path in ("/status", "/api/status", "/"):
                        self._send_json(host_ref.build_status())
                    else:
                        self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    logger.debug("LanHttp: " + format, *args)

            srv = ThreadingHTTPServer((self.host, int(self.requested_http_port)), _LanHttpHandler)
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


class AutoChessLanLobby:
    """Dynamic 1-4 player LAN waiting lobby that starts the match with whoever connects.

    Exposes a single persistent HTTP endpoint (``0.0.0.0:<http_port>``):
      - ``GET  /join-info``       : returns ``phase="lobby"`` while assembling, or full
                                    ``phase="started"`` match descriptor once launched.
      - ``GET  /status``          : returns lobby roster or live match status.
      - ``POST /lobby/join``      : claims next available seat (up to 4) & returns ``uid`` + ``token``.
      - ``POST /lobby/heartbeat`` : refreshes member liveness while waiting for host to start.
      - ``POST /lobby/leave``     : releases seat cleanly when a waiting client exits.
    """

    MAX_PLAYERS = 4
    STALE_TIMEOUT_SEC = 15.0

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        http_port: int = 19101,
        advertise_host: str | None = None,
        mode_id: str = "mode_multi_abyss",
        stage_id: str = "act3autochess_m01",
        band_id: str = "band_amiya",
        include_host_seat: bool = True,
        host_nick_name: str = "房主",
        host_uid: str = "100001",
    ) -> None:
        self._lock = threading.RLock()
        self.host = host
        self.requested_http_port = int(http_port)
        self.advertise_host = (advertise_host or "").strip() or (
            detect_lan_ip() if host in ("0.0.0.0", "::", "") else host
        )
        self.mode_id = mode_id
        self.stage_id = stage_id
        self.default_band_id = band_id
        self.include_host_seat = bool(include_host_seat)
        self.created_at = time.time()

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
                )
            )
            self._next_uid_num = 100002

        self._lan_host: AutoChessLanHost | None = None
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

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
        if self.http_port is None:
            return None
        return f"http://{self.advertise_host}:{self.http_port}/join-info"

    @property
    def status_url(self) -> str | None:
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
        remote_ip: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            if self._lan_host is not None:
                return {"ok": False, "error": "match_already_started"}

            req_uid = requested_uid.strip()
            if req_uid:
                for idx, m in enumerate(self._members):
                    if m.uid == req_uid and not m.is_host:
                        m.last_seen = time.time()
                        if nick_name.strip():
                            m.nick_name = nick_name.strip()
                        if band_id.strip():
                            m.band_id = band_id.strip()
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
                token=secrets.token_hex(8),
                joined_at=now,
                last_seen=now,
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

    def heartbeat_member(self, *, uid: str = "", token: str = "") -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            now = time.time()
            for m in self._members:
                if (token and m.token == token) or (uid and m.uid == uid):
                    m.last_seen = now
                    return {"ok": True, "phase": self.phase, "uid": m.uid}
            return {"ok": False, "phase": self.phase, "error": "member_not_found"}

    def leave_member(self, *, uid: str = "", token: str = "") -> dict[str, Any]:
        with self._lock:
            if self._lan_host is not None:
                return {"ok": True, "phase": "started"}
            before = len(self._members)
            self._members = [
                m for m in self._members
                if m.is_host or not ((token and m.token == token) or (uid and m.uid == uid))
            ]
            return {"ok": True, "removed": before - len(self._members)}

    def kick_member(self, uid: str) -> dict[str, Any]:
        return self.leave_member(uid=uid)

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
                "join_url": jurl,
                "status_url": self.status_url,
                "mode_id": self.mode_id,
                "stage_id": self.stage_id,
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
                        "is_host": m.is_host,
                        "remote_ip": m.remote_ip,
                        "joined_at": m.joined_at,
                    }
                    for idx, m in enumerate(self._members)
                ],
                "windows_join_cmd": (
                    f'E:\\Games\\ArkTest\\lan-client\\join_lan.cmd --join-url "{jurl}"'
                    if jurl
                    else None
                ),
                "mac_join_cmd": (
                    f'PYTHONPATH=src .venv/bin/python tools/autochess_lan_client.py --join-url "{jurl}" --slot lan_p2'
                    if jurl
                    else None
                ),
            }

    def build_join_info(self) -> dict[str, Any]:
        with self._lock:
            if self._lan_host is not None:
                info = self._lan_host.build_join_info()
                info["phase"] = "started"
                if self.join_url:
                    info["join_url"] = self.join_url
                return info
            snap = self.build_lobby_snapshot()
            snap["players"] = snap["members"]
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

        class _LobbyHttpHandler(BaseHTTPRequestHandler):
            def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(int(status))
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(raw)

            def _read_json_body(self) -> dict[str, Any]:
                try:
                    n = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    n = 0
                if n <= 0:
                    return {}
                raw = self.rfile.read(min(n, 65536))
                try:
                    obj = json.loads(raw.decode("utf-8"))
                    return obj if isinstance(obj, dict) else {}
                except Exception:
                    return {}

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path in ("/join-info", "/api/join-info"):
                    self._send_json(lobby_ref.build_join_info())
                elif path in ("/status", "/api/status", "/"):
                    self._send_json(lobby_ref.build_status())
                else:
                    self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                body = self._read_json_body()
                client_ip = str(self.client_address[0]) if self.client_address else ""
                if path == "/lobby/join":
                    res = lobby_ref.join_member(
                        nick_name=str(body.get("nick_name") or ""),
                        band_id=str(body.get("band_id") or ""),
                        requested_uid=str(body.get("uid") or ""),
                        remote_ip=client_ip,
                    )
                    self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.CONFLICT)
                elif path == "/lobby/heartbeat":
                    res = lobby_ref.heartbeat_member(
                        uid=str(body.get("uid") or ""),
                        token=str(body.get("token") or ""),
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

        srv = ThreadingHTTPServer((self.host, self.requested_http_port), _LobbyHttpHandler)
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
    parser = argparse.ArgumentParser(description="Standalone Arknights AutoChess Dedicated LAN Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind IP (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=19100, help="AutoChess TCP game port (0 = ephemeral)")
    parser.add_argument("--http-port", type=int, default=19101, help="HTTP join-info/status port (-1 to disable)")
    parser.add_argument("--advertise-host", default="", help="Override LAN IP advertised in /join-info")
    parser.add_argument("--version", default="", help="AutoChess version_id (default: latest)")
    parser.add_argument("--mode", default="mode_multi_abyss", help="AutoChess mode_id (default: mode_multi_abyss)")
    parser.add_argument("--stage", default="act3autochess_m01", help="AutoChess stage_id")
    parser.add_argument("--players", type=int, default=2, help="Number of player slots (1-4)")
    parser.add_argument("--uids", default="", help="Comma-separated player UIDs (e.g. 100001,100002)")
    parser.add_argument("--nicks", default="", help="Comma-separated player nicknames")
    parser.add_argument("--bands", default="", help="Comma-separated player band_ids")
    parser.add_argument("--seed", type=int, default=0, help="Match RNG seed (0 = random)")
    parser.add_argument("--packs", default="", help="Comma-separated pack IDs to mount")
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

    lan = AutoChessLanHost(
        host=args.host,
        port=args.port,
        http_port=None if args.http_port < 0 else args.http_port,
        advertise_host=args.advertise_host or None,
        version_id=args.version or None,
        mode_id=args.mode,
        stage_id=args.stage,
        seed=seed,
        player_count=args.players,
        player_uids=uids,
        nick_names=nicks,
        band_ids=bands,
        banned_bond_ids=[] if args.no_ban else None,
        pack_ids=packs,
        preload_all_shop_operators=not args.no_preload_ops,
    )
    tcp_addr, http_port = lan.start()
    print(f"[AutoChess LAN Server] TCP={tcp_addr} mode={lan.config.mode_id} players={len(lan.config.player_uids or ())}", flush=True)
    if http_port is not None:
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
