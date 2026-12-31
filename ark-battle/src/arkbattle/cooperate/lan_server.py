"""Pure-Python LAN / Remote Room Host & Lobby for Arknights 2.8.01 2-player Co-op (`CooperateGameMode`).

Zero Unity / Wine / Map Editor UI dependency so it can run either:
  1. Embedded inside ArkStudio Map Editor (`routes/cooperate_routes.py`) as a 2-player Host Lobby, or
  2. Standalone as a dedicated headless Co-op server (`python -m arkbattle.cooperate.lan_server`).

Architecture:
  - Reuses the audited `arkbattle.remote_packs` security & transport layer (pack bundling,
    canonical 16-hex SHA-256 trust fingerprinting, SHA-256 verified asset serving/syncing,
    URL normalization, LAN IP detection, bounded HTTP JSON I/O).
  - Reuses `CooperateMatchDescriptor`, `CooperatePlayerDescriptor`, `build_cooperate_battle_spec`,
    `build_relay_config`, and `CooperateRelayServer` for deterministic TCP lockstep play.
  - Exposes a single persistent HTTP server (`0.0.0.0:19201` by default) serving:
      * ``GET  /lobby``             : waiting-room state, members, `room_config`, `pack_bundle`,
                                      `custom_map_sha256`, and `room_custom_operators`
      * ``GET  /join-info``         : full match descriptor + `tcp_address` + `custom_level`/`custom_map`
                                      once started (or lobby snapshot prior to start)
      * ``GET  /status``            : lobby snapshot or live `CooperateRelayServer` lockstep status
      * ``GET  /pack-assets/<key>`` : SHA-256-keyed pack assets (served both in lobby & started phases)
      * ``POST /lobby/join``        : claim seat 1 or 2 with nickname and sanitized squad
      * ``POST /lobby/heartbeat``   : refresh liveness and optionally update squad / ready state
      * ``POST /lobby/leave``       : release seat cleanly before match start

Example::

    PYTHONPATH=src python -m arkbattle.cooperate.lan_server \\
        --stage HS-8 --http-port 19201 --tcp-port 19200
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
import secrets
import signal
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from arkbattle._runtime_bridge import STATE
from arkbattle.client_tables import load_stage_index
from arkbattle.cooperate.launcher import (
    DEFAULT_COOP_STAGE,
    DEFAULT_P1_OPERATORS,
    DEFAULT_P2_OPERATORS,
    CooperateMatchDescriptor,
    CooperatePlayerDescriptor,
    build_cooperate_battle_spec,
    build_relay_config,
)
from arkbattle.cooperate.server import CooperateRelayServer
from arkbattle.packs import (
    AssembledLaunch,
    AssemblyRequest,
    LaunchAssembler,
    PackRegistry,
    PackResolutionError,
)
from arkbattle.remote_packs import (
    MAX_JSON_RESP_BYTES,
    MAX_LOBBY_POST_BYTES,
    PackTrustRequiredError,
    ReusableThreadingHTTPServer,
    RoomPackSyncHost,
    build_pack_bundle_payload,
    detect_lan_ip,
    extract_bundle_custom_operators,
    inspect_remote_pack_trust,
    normalize_remote_base_url,
    read_bounded_json_response,
    resolve_implicit_unit_pack_refs,
    serve_pack_asset_bytes,
    strip_internal_room_config,
    sync_remote_pack_bundle,
    validate_asset_key,
)
from arkbattle.sandbox import resolve_stage_spec

logger = logging.getLogger(__name__)

DEFAULT_COOP_TCP_PORT: int = 19200
DEFAULT_COOP_HTTP_PORT: int = 19201
MAX_COOP_SQUAD_SIZE: int = 12

def normalize_coop_base_url(
    address: str,
    *,
    default_port: int = DEFAULT_COOP_HTTP_PORT,
) -> str:
    """Normalize a Co-op room / server address into a base HTTP(S) URL."""
    return normalize_remote_base_url(address, default_port=default_port)


def compute_custom_map_sha256(
    custom_level: Mapping[str, Any] | None,
    custom_map: Mapping[str, Any] | None,
) -> str:
    """Compute canonical SHA-256 matching ``remote_packs.inspect_remote_pack_trust``."""
    lvl = custom_level if isinstance(custom_level, Mapping) and custom_level else None
    mp = custom_map if isinstance(custom_map, Mapping) and custom_map else None
    if lvl is None and mp is None:
        return ""
    raw = json.dumps(
        {"level": lvl, "map": mp},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def normalize_operator_item(
    item: Any,
    *,
    allow_local_refs: bool = False,
) -> str | dict[str, Any] | None:
    """Normalize a plain string or rich squad dict into an ``OperatorInput``-compatible entry.

    When ``allow_local_refs`` is False (mandatory for untrusted remote HTTP guests), any
    caller-supplied ``manifest_path`` / ``pack_id`` keys are stripped.
    """
    if isinstance(item, str):
        clean = item.strip()
        return clean or None
    if not isinstance(item, Mapping):
        return None
    op_id = str(item.get("id") or item.get("char_id") or "").strip()
    if not op_id:
        return None

    out: dict[str, Any] = {"id": op_id}

    if item.get("skill_index") is not None:
        try:
            out["skill_index"] = int(item["skill_index"])
        except (TypeError, ValueError):
            pass
    elif item.get("skill_slot") is not None or item.get("skillSlot") is not None:
        raw_slot = item.get("skill_slot") if item.get("skill_slot") is not None else item.get("skillSlot")
        try:
            slot_i = int(raw_slot)
            out["skill_index"] = max(-1, slot_i - 1)
        except (TypeError, ValueError):
            pass

    raw_sk_lv = item.get("skill_level") if item.get("skill_level") is not None else item.get("skillLevel")
    if raw_sk_lv is not None:
        try:
            out["skill_level"] = max(1, min(10, int(raw_sk_lv)))
        except (TypeError, ValueError):
            pass

    raw_phase = item.get("phase") if item.get("phase") is not None else item.get("evolve")
    if raw_phase is not None:
        try:
            out["phase"] = max(0, min(2, int(raw_phase)))
        except (TypeError, ValueError):
            pass

    if item.get("level") is not None:
        try:
            out["level"] = max(1, min(90, int(item["level"])))
        except (TypeError, ValueError):
            pass

    if item.get("potential_rank") is not None:
        try:
            out["potential_rank"] = max(0, min(5, int(item["potential_rank"])))
        except (TypeError, ValueError):
            pass
    elif item.get("potential") is not None:
        try:
            out["potential_rank"] = max(0, min(5, int(item["potential"]) - 1))
        except (TypeError, ValueError):
            pass

    if item.get("favor_battle_phase") is not None:
        try:
            out["favor_battle_phase"] = max(0, min(100, int(item["favor_battle_phase"])))
        except (TypeError, ValueError):
            pass
    elif item.get("favor_percent") is not None:
        try:
            out["favor_battle_phase"] = max(0, min(200, int(item["favor_percent"]))) // 2
        except (TypeError, ValueError):
            pass

    skin_id = str(item.get("skin_id") or "").strip()
    if skin_id:
        out["skin_id"] = skin_id

    tmpl_id = str(item.get("template_id") or "").strip()
    if tmpl_id:
        out["template_id"] = tmpl_id

    raw_mod = item.get("module")
    raw_mod_id = str(item.get("module_id") or "").strip()
    raw_mod_lv = item.get("module_level")
    if isinstance(raw_mod, Mapping) and str(raw_mod.get("id") or "").strip():
        try:
            mlv = max(1, min(3, int(raw_mod.get("level", 3) or 3)))
        except (TypeError, ValueError):
            mlv = 3
        out["module"] = {"id": str(raw_mod["id"]).strip(), "level": mlv}
    elif isinstance(raw_mod, str) and raw_mod.strip():
        try:
            mlv = max(1, min(3, int(raw_mod_lv if raw_mod_lv is not None else 3)))
        except (TypeError, ValueError):
            mlv = 3
        out["module"] = {"id": raw_mod.strip(), "level": mlv}
    elif raw_mod_id:
        try:
            mlv = max(1, min(3, int(raw_mod_lv if raw_mod_lv is not None else 3)))
        except (TypeError, ValueError):
            mlv = 3
        out["module"] = {"id": raw_mod_id, "level": mlv}

    raw_bms = item.get("battle_masters")
    if isinstance(raw_bms, Mapping) and raw_bms:
        out["battle_masters"] = {str(k): int(v) for k, v in raw_bms.items() if str(k).strip()}
    elif isinstance(raw_bms, list) and raw_bms:
        bms_clean: list[dict[str, Any]] = []
        for bm in raw_bms:
            if isinstance(bm, Mapping) and str(bm.get("id") or "").strip():
                try:
                    blv = max(1, min(3, int(bm.get("level", 1) or 1)))
                except (TypeError, ValueError):
                    blv = 1
                bms_clean.append({"id": str(bm["id"]).strip(), "level": blv})
        if bms_clean:
            out["battle_masters"] = bms_clean

    if allow_local_refs:
        if str(item.get("manifest_path") or "").strip():
            out["manifest_path"] = str(item["manifest_path"]).strip()
        if str(item.get("pack_id") or "").strip():
            out["pack_id"] = str(item["pack_id"]).strip()

    return out


def normalize_squad(
    items: Any,
    *,
    max_size: int = MAX_COOP_SQUAD_SIZE,
    allow_local_refs: bool = False,
) -> list[str | dict[str, Any]]:
    """Normalize and deduplicate a Co-op squad list into ``OperatorInput``-compatible entries."""
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return []
    out: list[str | dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        norm = normalize_operator_item(raw, allow_local_refs=allow_local_refs)
        if norm is None:
            continue
        key = norm if isinstance(norm, str) else str(norm["id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(norm)
        if len(out) >= max_size:
            break
    return out


def extract_room_custom_operators(
    manifest_doc: Mapping[str, Any] | None,
    *,
    assets_by_key: Mapping[str, Path] | None = None,
    asset_base_url: str = "",
) -> list[dict[str, Any]]:
    """Extract custom operator browse entries from a bundled manifest doc.

    Delegates to the shared mode-agnostic ``arkbattle.remote_packs.extract_bundle_custom_operators``.
    """
    return extract_bundle_custom_operators(
        manifest_doc,
        assets_by_key=assets_by_key,
        asset_base_url=asset_base_url,
    )


def assemble_cooperate_packs(
    *,
    pack_refs: Sequence[str | Path] = (),
    ep_rules: Mapping[str, Any] | None = None,
    out_dir: Path | None = None,
    validate_assets: bool = True,
    strict_modes: bool = True,
) -> tuple[AssembledLaunch | None, dict[str, Any], dict[str, Path]]:
    """Resolve and assemble Co-op packs + build portable ``pack_bundle`` + ``assets_by_key``."""
    clean_refs: list[str | Path] = []
    seen_str: set[str] = set()
    for ref in pack_refs:
        if isinstance(ref, Path):
            key = str(ref.resolve())
            if key not in seen_str:
                seen_str.add(key)
                clean_refs.append(ref.resolve())
        else:
            s = str(ref or "").strip()
            if s and s not in seen_str:
                seen_str.add(s)
                clean_refs.append(s)

    clean_ep = dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None
    if not clean_refs and not clean_ep:
        return None, {"packs": [], "manifest_doc": None, "assets": []}, {}

    req_kwargs: dict[str, Any] = {
        "mode": "cooperate",
        "pack_refs": clean_refs,
        "inline_ep_rules": clean_ep,
        "validate_assets": validate_assets,
        "strict_modes": strict_modes,
    }
    if out_dir is not None:
        req_kwargs["out_dir"] = Path(out_dir).resolve()

    assembled = LaunchAssembler(PackRegistry.default()).assemble(AssemblyRequest(**req_kwargs))
    if not assembled.ok:
        raise PackResolutionError("; ".join(assembled.error_messages), assembled.errors)

    pack_bundle, assets_by_key = build_pack_bundle_payload(assembled)
    return assembled, pack_bundle, assets_by_key


def localize_remote_custom_map(
    custom_map: Mapping[str, Any] | None,
    *,
    state_root: Path = STATE,
) -> dict[str, Any] | None:
    """Remap any host-specific ``asset_root`` or official ``StreamingAssets/AB`` paths on a Guest."""
    if not isinstance(custom_map, Mapping) or not custom_map:
        return None
    out = copy.deepcopy(dict(custom_map))
    state_res = Path(state_root).resolve()
    theme_packs_root = state_res / "theme_packs"

    raw_ar = str(out.get("asset_root") or "").strip()
    if raw_ar:
        ar_p = Path(raw_ar)
        if not ar_p.is_dir():
            norm_ar = raw_ar.replace("\\", "/")
            marker = "/theme_packs/"
            if marker in norm_ar:
                pack_tail = norm_ar.split(marker, 1)[1].strip("/")
                if pack_tail and ".." not in pack_tail.split("/"):
                    cand = (theme_packs_root / pack_tail).resolve()
                    if cand.is_relative_to(theme_packs_root.resolve()) and cand.is_dir():
                        out["asset_root"] = str(cand)

    # Remap official client StreamingAssets/AB bundle_path references if host OS/layout differs.
    local_ab_roots: list[Path] = []
    for base in (state_res.parent, state_res.parent.parent):
        cand_ab = base / "game" / "Arknights" / "Arknights_Data" / "StreamingAssets" / "AB"
        if cand_ab.is_dir():
            local_ab_roots.append(cand_ab.resolve())

    def _remap_bundle_paths(obj: Any) -> None:
        if isinstance(obj, dict):
            bp = obj.get("bundle_path")
            if isinstance(bp, str) and bp.strip() and not Path(bp).is_file():
                norm_bp = bp.replace("\\", "/")
                ab_marker = "StreamingAssets/AB/"
                if ab_marker in norm_bp:
                    rel_ab = norm_bp.split(ab_marker, 1)[1].lstrip("/")
                    if rel_ab and ".." not in rel_ab.split("/"):
                        for ab_root in local_ab_roots:
                            cand_f = (ab_root / rel_ab).resolve()
                            if cand_f.is_relative_to(ab_root) and cand_f.is_file():
                                obj["bundle_path"] = str(cand_f)
                                break
            for v in obj.values():
                _remap_bundle_paths(v)
        elif isinstance(obj, list):
            for item in obj:
                _remap_bundle_paths(item)

    if local_ab_roots:
        _remap_bundle_paths(out)
    return out


def build_remote_cooperate_descriptor(
    join_info: Mapping[str, Any],
    *,
    synced_manifest_path: Path | None = None,
    state_root: Path = STATE,
) -> CooperateMatchDescriptor:
    """Build a sanitized client-side ``CooperateMatchDescriptor`` from remote ``/join-info``.

    Always ignores host-local filesystem paths (``custom_manifest_path``, ``external_scene_bundle``,
    ``pack_ids``) and binds strictly to the Guest's SHA-256-verified ``synced_manifest_path``.
    """
    raw_players = join_info.get("players")
    if not isinstance(raw_players, list) or len(raw_players) != 2:
        raise ValueError("远程 /join-info 缺少有效的双人玩家列表")

    players: list[CooperatePlayerDescriptor] = []
    for p in raw_players:
        if not isinstance(p, Mapping) or not p.get("uid"):
            raise ValueError("远程玩家条目格式无效")
        side = int(p.get("side") or (len(players) + 1))
        players.append(
            CooperatePlayerDescriptor(
                uid=str(p["uid"]),
                nick=str(p.get("nick") or f"Player {side}"),
                side=side,
                operators=normalize_squad(p.get("operators"), allow_local_refs=False),
                avatar_type=str(p.get("avatar_type") or "ICON").strip() or "ICON",
                avatar_id=str(p.get("avatar_id") or "").strip(),
            )
        )

    raw_lvl = join_info.get("custom_level")
    custom_level = copy.deepcopy(dict(raw_lvl)) if isinstance(raw_lvl, Mapping) and raw_lvl else None
    raw_map = join_info.get("custom_map")
    custom_map = localize_remote_custom_map(raw_map if isinstance(raw_map, Mapping) else None, state_root=state_root)

    raw_runes = join_info.get("rune_packages")
    rune_packages = (
        [copy.deepcopy(dict(r)) for r in raw_runes if isinstance(r, Mapping)]
        if isinstance(raw_runes, list) and raw_runes
        else None
    )
    raw_lvl_ov = join_info.get("level_overrides")
    level_overrides = copy.deepcopy(dict(raw_lvl_ov)) if isinstance(raw_lvl_ov, Mapping) and raw_lvl_ov else None

    char_limit_raw = join_info.get("character_limit")
    char_limit = int(char_limit_raw) if char_limit_raw is not None else None

    return CooperateMatchDescriptor(
        stage=str(join_info.get("stage") or ""),
        custom_level=custom_level,
        custom_map=custom_map,
        challenge=bool(join_info.get("challenge", False)),
        six_star=bool(join_info.get("six_star", False)),
        stage_type=join_info.get("stage_type"),
        scene_name=str(join_info.get("scene_name") or ""),
        external_scene_bundle=None,
        external_dep_bundles=None,
        custom_manifest=None,
        custom_manifest_path=synced_manifest_path,
        pack_ids=None,
        rune_packages=rune_packages,
        level_overrides=level_overrides,
        character_limit=char_limit,
        activity_id=str(join_info.get("activity_id") or "act2multi"),
        scene_id=str(join_info.get("scene_id") or "coop_remote_1"),
        server_token=str(join_info.get("server_token") or "coop_token"),
        seed=int(join_info.get("seed", 123456) or 123456),
        sync_timestamp=int(join_info.get("sync_timestamp", 1798588800) or 1798588800),
        shared_cost=bool(join_info.get("shared_cost", False)),
        shared_deploy_limit=bool(join_info.get("shared_deploy_limit", False)),
        players=players,
        pre_lua=str(join_info.get("pre_lua") or join_info.get("extra_pre_lua") or ""),
        skip_avg=bool(join_info.get("skip_avg", True)),
        step_duration_ms=int(join_info.get("step_duration_ms", 66) or 66),
        check_interval_steps=int(join_info.get("check_interval_steps", 15) or 15),
    )


@dataclass
class CooperateLobbyMember:
    """Participant seated inside a 2-player Co-op waiting lobby."""

    uid: str
    side: int  # 1 = P1, 2 = P2
    nick: str
    operators: list[str | dict[str, Any]] = field(default_factory=list)
    avatar_type: str = "ICON"
    avatar_id: str = ""
    is_host: bool = False
    ready: bool = False
    remote_ip: str = ""
    token: str = ""
    joined_at: float = 0.0
    last_seen: float = 0.0

    def resolved_avatar_id(self) -> str:
        clean = str(self.avatar_id or "").strip()
        if clean:
            return clean
        return "avatar_def_02" if int(self.side) == 2 else "avatar_def_01"

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "uid": str(self.uid),
            "side": int(self.side),
            "nick": str(self.nick),
            "nick_name": str(self.nick),
            "avatar_type": str(self.avatar_type or "ICON").strip() or "ICON",
            "avatar_id": self.resolved_avatar_id(),
            "operators": copy.deepcopy(self.operators),
            "operator_count": len(self.operators),
            "is_host": bool(self.is_host),
            "ready": bool(self.ready),
            "online": True,
            "remote_ip": str(self.remote_ip),
            "joined_at": float(self.joined_at),
        }


class CooperateLanHost:
    """Self-contained 2-player Co-op LAN / Remote Room Server (HTTP lobby + TCP lockstep relay)."""

    MAX_PLAYERS = 2
    STALE_TIMEOUT_SEC = 18.0

    def __init__(
        self,
        *,
        host: str = "0.0.0.0",
        http_port: int = DEFAULT_COOP_HTTP_PORT,
        tcp_port: int = DEFAULT_COOP_TCP_PORT,
        advertise_host: str | None = None,
        advertise_tcp_port: int | None = None,
        public_base_url: str | None = None,
        stage_source: str = "official",
        stage: str = DEFAULT_COOP_STAGE,
        stage_code: str = "",
        stage_name: str = "",
        project_name: str = "",
        custom_level: Mapping[str, Any] | None = None,
        custom_map: Mapping[str, Any] | None = None,
        challenge: bool = False,
        six_star: bool = False,
        stage_type: str | int | None = None,
        scene_name: str = "",
        rune_packages: Sequence[Mapping[str, Any]] | None = None,
        level_overrides: Mapping[str, Any] | None = None,
        shared_cost: bool = False,
        shared_deploy_limit: bool = False,
        character_limit: int | None = None,
        seed: int = 123456,
        skip_avg: bool = True,
        step_duration_ms: int = 66,
        check_interval_steps: int = 15,
        activity_id: str = "act2multi",
        scene_id: str | None = None,
        server_token: str | None = None,
        pack_ids: Sequence[str] = (),
        pack_refs: Sequence[str | Path] | None = None,
        ep_rules: Mapping[str, Any] | None = None,
        assembled: AssembledLaunch | None = None,
        pre_lua: str = "",
        out_dir: Path | None = None,
        state: Path = STATE,
        include_host_seat: bool = True,
        host_uid: str = "100001",
        host_nick: str = "房主",
        host_operators: Sequence[str | dict[str, Any]] | None = DEFAULT_P1_OPERATORS,
        default_guest_operators: Sequence[str | dict[str, Any]] | None = DEFAULT_P2_OPERATORS,
        auto_start_when_full: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self.host = str(host or "0.0.0.0")
        self.requested_http_port = int(http_port)
        self.requested_tcp_port = int(tcp_port)
        self.state = Path(state).resolve()
        self.out_dir = Path(out_dir).resolve() if out_dir is not None else None

        env_adv_host = os.environ.get("ARK_COOP_ADVERTISE_HOST", "").strip()
        self.advertise_host = (advertise_host or "").strip() or env_adv_host or (
            detect_lan_ip() if self.host in ("0.0.0.0", "::", "") else self.host
        )
        env_adv_tcp = os.environ.get("ARK_COOP_ADVERTISE_TCP_PORT", "").strip()
        self.advertise_tcp_port: int | None = (
            int(advertise_tcp_port)
            if advertise_tcp_port
            else (int(env_adv_tcp) if env_adv_tcp.isdigit() else None)
        )
        env_pub_url = os.environ.get("ARK_COOP_PUBLIC_BASE_URL", "").strip()
        raw_pub = (public_base_url or "").strip() or env_pub_url
        self.public_base_url: str | None = raw_pub.rstrip("/") if raw_pub else None

        self.include_host_seat = bool(include_host_seat)
        self.auto_start_when_full = bool(auto_start_when_full)
        self.default_host_operators = (
            list(DEFAULT_P1_OPERATORS)
            if host_operators is None
            else normalize_squad(host_operators, allow_local_refs=False)
        )
        self.default_guest_operators = (
            list(DEFAULT_P2_OPERATORS)
            if default_guest_operators is None
            else normalize_squad(default_guest_operators, allow_local_refs=False)
        )

        self.created_at = time.time()
        self._started = False
        self._activity_id = str(activity_id or "act2multi")
        self._scene_id = str(scene_id or f"coop_lan_{int(self.created_at)}_{secrets.token_hex(3)}")
        self._server_token = str(server_token or secrets.token_hex(12))
        self._skip_avg = bool(skip_avg)
        self._step_duration_ms = int(step_duration_ms)
        self._check_interval_steps = int(check_interval_steps)

        self._members: list[CooperateLobbyMember] = []
        if self.include_host_seat:
            self._members.append(
                CooperateLobbyMember(
                    uid=str(host_uid or "100001"),
                    side=1,
                    nick=str(host_nick or "房主").strip() or "房主",
                    operators=copy.deepcopy(self.default_host_operators),
                    is_host=True,
                    ready=True,
                    remote_ip="127.0.0.1",
                    token="host",
                    joined_at=self.created_at,
                    last_seen=self.created_at,
                )
            )

        # Room config + pack state (initialized via _apply_room_state_locked)
        self._stage_source: str = "official"
        self._stage: str = DEFAULT_COOP_STAGE
        self._stage_code: str = ""
        self._stage_name: str = ""
        self._project_name: str = ""
        self._custom_level: dict[str, Any] | None = None
        self._custom_map: dict[str, Any] | None = None
        self._custom_map_sha256: str = ""
        self._challenge: bool = False
        self._six_star: bool = False
        self._stage_type: str | int | None = None
        self._scene_name: str = ""
        self._rune_packages: list[dict[str, Any]] | None = None
        self._base_rune_packages: list[dict[str, Any]] | None = None
        self._level_overrides: dict[str, Any] | None = None
        self._base_level_overrides: dict[str, Any] | None = None
        self._shared_cost: bool = False
        self._shared_deploy_limit: bool = False
        self._character_limit: int | None = None
        self._seed: int = 123456
        self._pack_sync = RoomPackSyncHost(
            mode="cooperate",
            out_dir=self.out_dir,
            validate_assets=True,
            strict_modes=True,
        )
        self._explicit_pack_ids: list[str] = []
        self._extra_pack_refs: list[str | Path] = []
        self._pack_ids: list[str] = []
        self._pack_refs: list[str | Path] = []
        self._ep_rules: dict[str, Any] | None = None
        self._assembled: AssembledLaunch | None = None
        self._pack_bundle_payload: dict[str, Any] = {"packs": [], "manifest_doc": None, "assets": []}
        self._pack_assets_by_key: dict[str, Path] = {}
        self._user_pre_lua: str = ""
        self._extra_pre_lua: str = ""
        self._combined_pre_lua: str = ""

        self._apply_room_state_locked(
            stage_source=stage_source,
            stage=stage,
            stage_code=stage_code,
            stage_name=stage_name,
            project_name=project_name,
            custom_level=custom_level,
            custom_map=custom_map,
            challenge=challenge,
            six_star=six_star,
            stage_type=stage_type,
            scene_name=scene_name,
            rune_packages=rune_packages,
            level_overrides=level_overrides,
            shared_cost=shared_cost,
            shared_deploy_limit=shared_deploy_limit,
            character_limit=character_limit,
            seed=seed,
            pack_ids=pack_ids,
            pack_refs=pack_refs,
            ep_rules=ep_rules,
            assembled=assembled,
            pre_lua=pre_lua,
        )

        self._descriptor: CooperateMatchDescriptor | None = None
        self._relay_server: CooperateRelayServer | None = None
        self._http_server: ThreadingHTTPServer | None = None
        self._http_thread: threading.Thread | None = None
        self.http_port: int | None = None

    def _sync_pack_host_locked(
        self,
        *,
        assembled_override: AssembledLaunch | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Synchronize active room pack bundle with explicit packs, extra refs, and seated P1+P2 squads."""
        seated_ops = [op for m in self._members for op in m.operators]
        snap = self._pack_sync.sync(
            explicit_pack_ids=self._explicit_pack_ids,
            referenced_unit_ids=seated_ops,
            extra_pack_refs=self._extra_pack_refs,
            ep_rules=self._ep_rules,
            assembled_override=assembled_override,
            force=force,
        )
        eff_assembled = snap["assembled"]
        pack_bundle = snap["pack_bundle"]
        assets_by_key = snap["assets_by_key"]

        resolved_pack_ids: list[str] = list(snap["pack_ids"])
        for pid in self._explicit_pack_ids:
            if pid not in resolved_pack_ids:
                resolved_pack_ids.append(pid)

        eff_runes: list[dict[str, Any]] = copy.deepcopy(self._base_rune_packages or [])
        if eff_assembled is not None and eff_assembled.rune_packages:
            eff_runes.extend(copy.deepcopy(r) for r in eff_assembled.rune_packages)

        eff_lvl_ov: dict[str, Any] = copy.deepcopy(self._base_level_overrides or {})
        if eff_assembled is not None and eff_assembled.level_overrides:
            for k, v in eff_assembled.level_overrides.items():
                if k == "options" and isinstance(v, Mapping):
                    opts = dict(eff_lvl_ov.get("options") or {})
                    opts.update(copy.deepcopy(dict(v)))
                    eff_lvl_ov["options"] = opts
                else:
                    eff_lvl_ov[k] = copy.deepcopy(v)

        asm_lua = str(snap.get("extra_pre_lua") or "").strip()
        user_lua = self._user_pre_lua
        combined_lua = "\n".join(part for part in (asm_lua, user_lua) if part)

        self._assembled = eff_assembled
        self._pack_bundle_payload = pack_bundle
        self._pack_assets_by_key = assets_by_key
        self._pack_ids = resolved_pack_ids
        self._pack_refs = [*self._explicit_pack_ids, *self._extra_pack_refs]
        self._rune_packages = eff_runes or None
        self._level_overrides = eff_lvl_ov or None
        self._extra_pre_lua = combined_lua
        self._combined_pre_lua = combined_lua
        return snap

    def _apply_room_state_locked(
        self,
        *,
        stage_source: str,
        stage: str,
        stage_code: str = "",
        stage_name: str = "",
        project_name: str = "",
        custom_level: Mapping[str, Any] | None = None,
        custom_map: Mapping[str, Any] | None = None,
        challenge: bool = False,
        six_star: bool = False,
        stage_type: str | int | None = None,
        scene_name: str = "",
        rune_packages: Sequence[Mapping[str, Any]] | None = None,
        level_overrides: Mapping[str, Any] | None = None,
        shared_cost: bool = False,
        shared_deploy_limit: bool = False,
        character_limit: int | None = None,
        seed: int = 123456,
        pack_ids: Sequence[str] = (),
        pack_refs: Sequence[str | Path] | None = None,
        ep_rules: Mapping[str, Any] | None = None,
        assembled: AssembledLaunch | None = None,
        pre_lua: str = "",
    ) -> None:
        src = str(stage_source or "official").strip().lower()
        if src not in ("official", "project"):
            raise ValueError(f"不支持的关卡来源: {stage_source!r}（仅支持 official 或 project）")

        clean_explicit_ids: list[str] = []
        seen_explicit: set[str] = set()
        for raw_pid in pack_ids:
            pid = str(raw_pid or "").strip()
            if pid and pid not in seen_explicit:
                seen_explicit.add(pid)
                clean_explicit_ids.append(pid)

        clean_extra_refs: list[str | Path] = []
        seen_extra: set[str] = set(seen_explicit)
        if pack_refs is not None:
            for ref in pack_refs:
                if isinstance(ref, Path):
                    res_p = ref.resolve()
                    rk = str(res_p)
                    if rk not in seen_extra:
                        seen_extra.add(rk)
                        clean_extra_refs.append(res_p)
                else:
                    s = str(ref or "").strip()
                    if s and s not in seen_extra:
                        seen_extra.add(s)
                        clean_extra_refs.append(s)

        clean_ep = dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None

        # Normalize stage & custom map
        eff_level = copy.deepcopy(dict(custom_level)) if isinstance(custom_level, Mapping) and custom_level else None
        eff_map = copy.deepcopy(dict(custom_map)) if isinstance(custom_map, Mapping) and custom_map else None
        eff_stage = str(stage or "").strip()
        eff_code = str(stage_code or "").strip()
        eff_name = str(stage_name or "").strip()
        eff_proj = str(project_name or "").strip()

        if src == "project":
            if eff_level is None:
                raise ValueError("自定义项目模式必须提供编译后的 custom_level")
            if not eff_stage:
                eff_stage = eff_proj or "custom_sandbox"
            if not eff_name:
                eff_name = eff_proj or eff_stage
            if not eff_code:
                eff_code = "CUSTOM"
        else:
            if not eff_stage:
                eff_stage = DEFAULT_COOP_STAGE
            if not eff_code or not eff_name:
                try:
                    stages_idx = load_stage_index(self.state)
                    st = resolve_stage_spec(stages_idx, eff_stage, challenge=challenge, six_star=six_star)
                    eff_stage = str(st["stageId"])
                    eff_code = str(st.get("code") or eff_stage)
                    eff_name = str(st.get("name") or eff_code)
                except Exception:
                    eff_code = eff_code or eff_stage
                    eff_name = eff_name or eff_stage

        base_runes: list[dict[str, Any]] = [
            copy.deepcopy(dict(r)) for r in (rune_packages or ()) if isinstance(r, Mapping)
        ]
        base_lvl_ov: dict[str, Any] = copy.deepcopy(dict(level_overrides)) if isinstance(level_overrides, Mapping) else {}
        user_lua = str(pre_lua or "").strip()

        # Snapshot mutable pack inputs so pack resolution errors roll back cleanly
        prev_explicit = list(self._explicit_pack_ids)
        prev_extra = list(self._extra_pack_refs)
        prev_ep = copy.deepcopy(self._ep_rules)
        prev_base_runes = copy.deepcopy(self._base_rune_packages)
        prev_base_lvl_ov = copy.deepcopy(self._base_level_overrides)
        prev_user_lua = self._user_pre_lua

        self._explicit_pack_ids = clean_explicit_ids
        self._extra_pack_refs = clean_extra_refs
        self._ep_rules = clean_ep
        self._base_rune_packages = base_runes or None
        self._base_level_overrides = base_lvl_ov or None
        self._user_pre_lua = user_lua
        try:
            self._sync_pack_host_locked(assembled_override=assembled)
        except BaseException:
            self._explicit_pack_ids = prev_explicit
            self._extra_pack_refs = prev_extra
            self._ep_rules = prev_ep
            self._base_rune_packages = prev_base_runes
            self._base_level_overrides = prev_base_lvl_ov
            self._user_pre_lua = prev_user_lua
            raise

        self._stage_source = src
        self._stage = eff_stage
        self._stage_code = eff_code
        self._stage_name = eff_name
        self._project_name = eff_proj
        self._custom_level = eff_level
        self._custom_map = eff_map
        self._custom_map_sha256 = compute_custom_map_sha256(eff_level, eff_map)
        self._challenge = bool(challenge)
        self._six_star = bool(six_star)
        self._stage_type = stage_type
        self._scene_name = str(scene_name or "")
        self._shared_cost = bool(shared_cost)
        self._shared_deploy_limit = bool(shared_deploy_limit)
        self._character_limit = int(character_limit) if character_limit is not None else None
        self._seed = int(seed)

    # ------------------------------------------------------------------
    # Properties & URL helpers
    # ------------------------------------------------------------------

    @property
    def phase(self) -> str:
        with self._lock:
            return "started" if self._started else "lobby"

    @property
    def started(self) -> bool:
        with self._lock:
            return self._started

    @property
    def tcp_port(self) -> int | None:
        with self._lock:
            return int(self._relay_server.port) if self._relay_server is not None else None

    @property
    def advertised_tcp_address(self) -> str | None:
        tp = self.tcp_port
        if tp is None:
            return None
        port_out = self.advertise_tcp_port if self.advertise_tcp_port else tp
        return f"{self.advertise_host}:{port_out}"

    @property
    def room_address(self) -> str | None:
        if self.public_base_url:
            return self.public_base_url
        if self.http_port is not None:
            return f"{self.advertise_host}:{self.http_port}"
        return self.advertised_tcp_address

    @property
    def _http_base_url(self) -> str:
        if self.public_base_url:
            return self.public_base_url
        if self.http_port is not None:
            return f"http://{self.advertise_host}:{self.http_port}"
        return ""

    @property
    def lobby_url(self) -> str | None:
        base = self._http_base_url
        return f"{base}/lobby" if base else None

    @property
    def join_url(self) -> str | None:
        base = self._http_base_url
        return f"{base}/join-info" if base else None

    @property
    def status_url(self) -> str | None:
        base = self._http_base_url
        return f"{base}/status" if base else None

    @property
    def descriptor(self) -> CooperateMatchDescriptor | None:
        with self._lock:
            return self._descriptor

    @property
    def relay_server(self) -> CooperateRelayServer | None:
        with self._lock:
            return self._relay_server

    def get_pack_assets_map(self) -> dict[str, Path]:
        with self._lock:
            return self._pack_sync.assets_by_key

    def serve_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        return self._pack_sync.serve_asset(asset_key)

    def get_room_custom_operators(self, *, asset_base_url: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            eff_base = self._http_base_url if asset_base_url is None else asset_base_url
            return self._pack_sync.get_available_custom_units(asset_base_url=eff_base)

    def build_room_config(self) -> dict[str, Any]:
        with self._lock:
            return strip_internal_room_config(
                {
                    "stage_source": self._stage_source,
                    "stage": self._stage,
                    "stage_code": self._stage_code,
                    "stage_name": self._stage_name,
                    "project_name": self._project_name,
                    "challenge": bool(self._challenge),
                    "six_star": bool(self._six_star),
                    "scene_name": self._scene_name,
                    "shared_cost": bool(self._shared_cost),
                    "shared_deploy_limit": bool(self._shared_deploy_limit),
                    "character_limit": self._character_limit,
                    "seed": int(self._seed),
                    "pack_ids": list(self._pack_ids),
                    "explicit_pack_ids": list(self._explicit_pack_ids),
                    "pack_summaries": copy.deepcopy(list(self._pack_bundle_payload.get("packs") or ())),
                    "ep_rules": copy.deepcopy(self._ep_rules) if self._ep_rules else None,
                    "has_custom_map": bool(self._custom_level or self._custom_map),
                    "custom_map_sha256": self._custom_map_sha256,
                }
            )

    # ------------------------------------------------------------------
    # Lobby Roster & Room Config Mutations
    # ------------------------------------------------------------------

    def _prune_stale_locked(self) -> None:
        if self._started:
            return
        now = time.time()
        before = len(self._members)
        self._members = [
            m
            for m in self._members
            if m.is_host or (now - m.last_seen) <= self.STALE_TIMEOUT_SEC
        ]
        if len(self._members) < before:
            try:
                self._sync_pack_host_locked()
            except Exception as exc:
                logger.warning("Failed to resync packs after pruning stale member: %s", exc)

    def get_members(self) -> list[CooperateLobbyMember]:
        with self._lock:
            self._prune_stale_locked()
            return sorted(self._members, key=lambda m: int(m.side))

    def update_room(
        self,
        *,
        stage_source: str | None = None,
        stage: str | None = None,
        stage_code: str | None = None,
        stage_name: str | None = None,
        project_name: str | None = None,
        custom_level: Mapping[str, Any] | None = None,
        custom_map: Mapping[str, Any] | None = None,
        challenge: bool | None = None,
        six_star: bool | None = None,
        stage_type: str | int | None = None,
        scene_name: str | None = None,
        rune_packages: Sequence[Mapping[str, Any]] | None = None,
        level_overrides: Mapping[str, Any] | None = None,
        shared_cost: bool | None = None,
        shared_deploy_limit: bool | None = None,
        character_limit: int | None = None,
        clear_character_limit: bool = False,
        seed: int | None = None,
        pack_ids: Sequence[str] | None = None,
        pack_refs: Sequence[str | Path] | None = None,
        ep_rules: Mapping[str, Any] | None = None,
        clear_ep_rules: bool = False,
        assembled: AssembledLaunch | None = None,
        pre_lua: str | None = None,
        host_nick: str | None = None,
        host_operators: Sequence[str | dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._started:
                raise ValueError("对局已开始，无法再修改房间配置")

            eff_source = self._stage_source if stage_source is None else stage_source
            eff_stage = self._stage if stage is None else stage
            eff_code = self._stage_code if stage_code is None else stage_code
            eff_name = self._stage_name if stage_name is None else stage_name
            eff_proj = self._project_name if project_name is None else project_name
            if stage_source == "official" and custom_level is None and custom_map is None:
                eff_level = None
                eff_map = None
                eff_proj = ""
                if stage_code is None:
                    eff_code = ""
                if stage_name is None:
                    eff_name = ""
            else:
                eff_level = self._custom_level if custom_level is None else custom_level
                eff_map = self._custom_map if custom_map is None else custom_map

            eff_char_limit = None if clear_character_limit else (
                self._character_limit if character_limit is None else character_limit
            )
            eff_ep = None if clear_ep_rules else (self._ep_rules if ep_rules is None else ep_rules)
            eff_pack_ids = list(self._explicit_pack_ids) if pack_ids is None else list(pack_ids)
            eff_pack_refs: Sequence[str | Path] = list(self._extra_pack_refs) if pack_refs is None else pack_refs

            host_member = next((m for m in self._members if m.is_host), None)
            prev_host_nick = host_member.nick if host_member is not None else None
            prev_host_ops = copy.deepcopy(host_member.operators) if host_member is not None else None
            if host_member is not None:
                if host_nick is not None and host_nick.strip():
                    host_member.nick = host_nick.strip()
                if host_operators is not None:
                    host_member.operators = normalize_squad(host_operators, allow_local_refs=False)

            try:
                self._apply_room_state_locked(
                    stage_source=eff_source,
                    stage=eff_stage,
                    stage_code=eff_code,
                    stage_name=eff_name,
                    project_name=eff_proj,
                    custom_level=eff_level,
                    custom_map=eff_map,
                    challenge=self._challenge if challenge is None else challenge,
                    six_star=self._six_star if six_star is None else six_star,
                    stage_type=self._stage_type if stage_type is None else stage_type,
                    scene_name=self._scene_name if scene_name is None else scene_name,
                    rune_packages=self._base_rune_packages if rune_packages is None else rune_packages,
                    level_overrides=self._base_level_overrides if level_overrides is None else level_overrides,
                    shared_cost=self._shared_cost if shared_cost is None else shared_cost,
                    shared_deploy_limit=(
                        self._shared_deploy_limit if shared_deploy_limit is None else shared_deploy_limit
                    ),
                    character_limit=eff_char_limit,
                    seed=self._seed if seed is None else seed,
                    pack_ids=eff_pack_ids,
                    pack_refs=eff_pack_refs,
                    ep_rules=eff_ep,
                    assembled=assembled,
                    pre_lua=self._user_pre_lua if pre_lua is None else pre_lua,
                )
            except BaseException:
                if host_member is not None and prev_host_nick is not None and prev_host_ops is not None:
                    host_member.nick = prev_host_nick
                    host_member.operators = prev_host_ops
                raise

            return self.build_lobby_snapshot()

    def join_member(
        self,
        *,
        nick: str = "",
        operators: Any = None,
        requested_uid: str = "",
        token: str = "",
        remote_ip: str = "",
        ready: bool = True,
    ) -> dict[str, Any]:
        should_auto_start = False
        with self._lock:
            self._prune_stale_locked()
            if self._started:
                return {"ok": False, "error": "match_already_started"}

            req_uid = str(requested_uid or "").strip()
            req_tok = str(token or "").strip()
            cleaned_ops = normalize_squad(operators, allow_local_refs=False) if operators is not None else None
            if cleaned_ops:
                unknown_ops = self._pack_sync.validate_remote_unit_ids(cleaned_ops)
                if unknown_ops:
                    return {
                        "ok": False,
                        "error": f"房主未安装自定义干员：{', '.join(unknown_ops)}（请仅选择官方干员或房主已开放的自定义干员）",
                    }

            if req_uid and req_tok:
                for m in self._members:
                    if m.uid == req_uid and not m.is_host and secrets.compare_digest(m.token, req_tok):
                        prev_nick = m.nick
                        prev_ops = copy.deepcopy(m.operators)
                        prev_ready = m.ready
                        m.last_seen = time.time()
                        if nick.strip():
                            m.nick = nick.strip()
                        if cleaned_ops is not None:
                            m.operators = cleaned_ops
                        m.ready = bool(ready)
                        try:
                            self._sync_pack_host_locked()
                        except PackResolutionError as exc:
                            m.nick = prev_nick
                            m.operators = prev_ops
                            m.ready = prev_ready
                            return {"ok": False, "error": str(exc)}
                        return {
                            "ok": True,
                            "phase": "lobby",
                            "uid": m.uid,
                            "side": m.side,
                            "nick": m.nick,
                            "operators": copy.deepcopy(m.operators),
                            "ready": m.ready,
                            "token": m.token,
                        }

            if len(self._members) >= self.MAX_PLAYERS:
                return {"ok": False, "error": "lobby_full"}

            used_sides = {int(m.side) for m in self._members}
            assigned_side = 1 if 1 not in used_sides else 2
            used_uids = {m.uid for m in self._members}
            default_uid = "100001" if assigned_side == 1 else "100002"
            if req_uid and req_uid not in used_uids:
                uid = req_uid
            elif default_uid not in used_uids:
                uid = default_uid
            else:
                uid = str(100000 + assigned_side + len(used_uids))

            eff_ops = cleaned_ops or (
                copy.deepcopy(self.default_host_operators)
                if assigned_side == 1
                else copy.deepcopy(self.default_guest_operators)
            )
            now = time.time()
            member = CooperateLobbyMember(
                uid=uid,
                side=assigned_side,
                nick=nick.strip() or f"Player {assigned_side}",
                operators=eff_ops,
                is_host=False,
                ready=bool(ready),
                remote_ip=str(remote_ip or ""),
                token=secrets.token_hex(12),
                joined_at=now,
                last_seen=now,
            )
            self._members.append(member)
            try:
                self._sync_pack_host_locked()
            except PackResolutionError as exc:
                self._members.pop()
                return {"ok": False, "error": str(exc)}
            res = {
                "ok": True,
                "phase": "lobby",
                "uid": member.uid,
                "side": member.side,
                "nick": member.nick,
                "operators": copy.deepcopy(member.operators),
                "ready": member.ready,
                "token": member.token,
            }
            if self.auto_start_when_full and len(self._members) == self.MAX_PLAYERS:
                should_auto_start = True

        if should_auto_start:
            try:
                self.start_match()
                res["phase"] = "started"
            except Exception as exc:
                logger.warning("Auto-start after lobby filled failed: %s", exc)
        return res

    def heartbeat_member(
        self,
        *,
        uid: str = "",
        token: str = "",
        nick: str | None = None,
        operators: Any = None,
        ready: bool | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            req_uid = str(uid or "").strip()
            req_tok = str(token or "").strip()
            if not req_uid or not req_tok:
                return {"ok": False, "phase": self.phase, "started": self._started, "error": "member_not_found"}
            now = time.time()
            for m in self._members:
                if m.uid == req_uid and not m.is_host and secrets.compare_digest(m.token, req_tok):
                    m.last_seen = now
                    if not self._started:
                        prev_nick = m.nick
                        prev_ops = copy.deepcopy(m.operators)
                        prev_ready = m.ready
                        if nick is not None and nick.strip():
                            m.nick = nick.strip()
                        if operators is not None:
                            cleaned_hb_ops = normalize_squad(operators, allow_local_refs=False)
                            unknown_ops = self._pack_sync.validate_remote_unit_ids(cleaned_hb_ops)
                            if unknown_ops:
                                m.nick = prev_nick
                                m.operators = prev_ops
                                m.ready = prev_ready
                                return {
                                    "ok": False,
                                    "phase": self.phase,
                                    "started": self._started,
                                    "error": f"房主未安装自定义干员：{', '.join(unknown_ops)}（请仅选择官方干员或房主已开放的自定义干员）",
                                }
                            m.operators = cleaned_hb_ops
                        if ready is not None:
                            m.ready = bool(ready)
                        if operators is not None:
                            try:
                                self._sync_pack_host_locked()
                            except PackResolutionError as exc:
                                m.nick = prev_nick
                                m.operators = prev_ops
                                m.ready = prev_ready
                                return {
                                    "ok": False,
                                    "phase": self.phase,
                                    "started": self._started,
                                    "error": str(exc),
                                }
                    return {
                        "ok": True,
                        "phase": self.phase,
                        "started": self._started,
                        "uid": m.uid,
                        "side": m.side,
                    }
            return {"ok": False, "phase": self.phase, "started": self._started, "error": "member_not_found"}

    def leave_member(self, *, uid: str = "", token: str = "") -> dict[str, Any]:
        with self._lock:
            if self._started:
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
            self._sync_pack_host_locked()
            return {"ok": True, "removed": removed}

    def kick_member(self, uid: str | None = None) -> dict[str, Any]:
        """Host-local kick (never exposed to unauthenticated HTTP callers)."""
        with self._lock:
            if self._started:
                return {"ok": True, "phase": "started"}
            req_uid = str(uid or "").strip()
            before = len(self._members)
            if req_uid:
                self._members = [m for m in self._members if m.is_host or m.uid != req_uid]
            else:
                self._members = [m for m in self._members if m.is_host]
            removed = before - len(self._members)
            if removed > 0:
                self._sync_pack_host_locked()
            return {"ok": True, "removed": removed}

    # ------------------------------------------------------------------
    # Snapshots & Match Start
    # ------------------------------------------------------------------

    def build_lobby_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._prune_stale_locked()
            ordered = sorted(self._members, key=lambda m: int(m.side))
            room_cfg = self.build_room_config()
            req_trust, pack_fp, _ = self._pack_sync.compute_trust(
                room_config=room_cfg,
                custom_level=self._custom_level,
                custom_map=self._custom_map,
                custom_map_sha256=self._custom_map_sha256,
                extra_pre_lua=self._extra_pre_lua,
            )
            return {
                "ok": True,
                "phase": self.phase,
                "started": self._started,
                "room_address": self.room_address,
                "advertise_host": self.advertise_host,
                "http_port": self.http_port,
                "tcp_port": self.tcp_port,
                "tcp_address": self.advertised_tcp_address if self._started else None,
                "lobby_url": self.lobby_url,
                "join_url": self.join_url,
                "status_url": self.status_url,
                "max_players": self.MAX_PLAYERS,
                "member_count": len(ordered),
                "include_host_seat": self.include_host_seat,
                "members": [m.to_public_dict() for m in ordered],
                "room_config": room_cfg,
                "pack_bundle": copy.deepcopy(self._pack_bundle_payload),
                "manifest_doc": copy.deepcopy(self._pack_bundle_payload.get("manifest_doc")),
                "pack_ids": list(self._pack_ids),
                "explicit_pack_ids": list(self._explicit_pack_ids),
                "pack_summaries": copy.deepcopy(list(self._pack_bundle_payload.get("packs") or ())),
                "requires_pack_trust": req_trust,
                "pack_fingerprint": pack_fp,
                "extra_pre_lua": self._extra_pre_lua,
                "pre_lua": self._combined_pre_lua,
                "project_name": self._project_name,
                "has_custom_map": bool(self._custom_level or self._custom_map),
                "custom_map_sha256": self._custom_map_sha256,
                "room_custom_operators": self.get_room_custom_operators(),
            }

    def start_match(self, *, sync_timestamp: int | None = None) -> dict[str, Any]:
        """Lock both seated players, spin up ``CooperateRelayServer``, and transition to ``started``."""
        with self._lock:
            self._prune_stale_locked()
            if self._started and self._relay_server is not None:
                return self.build_join_info()

            ordered = sorted(self._members, key=lambda m: int(m.side))
            if len(ordered) != 2:
                raise ValueError(f"双人协作需要 2 名玩家加入房间后才能开始（当前 {len(ordered)}/2 人）")
            p1, p2 = ordered[0], ordered[1]
            if not p1.operators:
                raise ValueError("房主 (P1) 编队为空，请至少选择 1 名干员")
            if not p2.operators:
                raise ValueError("队友 (P2) 编队为空，请等待对方选择至少 1 名干员")

            # Finalize & freeze active packs so lobby fingerprint == match-start /join-info fingerprint
            self._sync_pack_host_locked()

            eff_sync_ts = int(time.time()) if sync_timestamp is None else int(sync_timestamp)
            mf_path = self._assembled.merged_manifest_path if self._assembled is not None else None

            descriptor = CooperateMatchDescriptor(
                stage=self._stage,
                custom_level=copy.deepcopy(self._custom_level),
                custom_map=copy.deepcopy(self._custom_map),
                challenge=self._challenge,
                six_star=self._six_star,
                stage_type=self._stage_type,
                scene_name=self._scene_name,
                custom_manifest=None,
                custom_manifest_path=mf_path,
                pack_ids=None,
                rune_packages=copy.deepcopy(self._rune_packages),
                level_overrides=copy.deepcopy(self._level_overrides),
                character_limit=self._character_limit,
                activity_id=self._activity_id,
                scene_id=self._scene_id,
                server_token=self._server_token,
                seed=self._seed,
                sync_timestamp=eff_sync_ts,
                shared_cost=self._shared_cost,
                shared_deploy_limit=self._shared_deploy_limit,
                players=[
                    CooperatePlayerDescriptor(
                        uid=p1.uid,
                        nick=p1.nick,
                        side=1,
                        operators=copy.deepcopy(p1.operators),
                        avatar_type=p1.avatar_type,
                        avatar_id=p1.resolved_avatar_id(),
                    ),
                    CooperatePlayerDescriptor(
                        uid=p2.uid,
                        nick=p2.nick,
                        side=2,
                        operators=copy.deepcopy(p2.operators),
                        avatar_type=p2.avatar_type,
                        avatar_id=p2.resolved_avatar_id(),
                    ),
                ],
                pre_lua=self._combined_pre_lua,
                skip_avg=self._skip_avg,
                step_duration_ms=self._step_duration_ms,
                check_interval_steps=self._check_interval_steps,
            )

            relay_cfg = build_relay_config(
                descriptor,
                host=self.host,
                port=self.requested_tcp_port,
                state=self.state,
            )
            relay = CooperateRelayServer(relay_cfg)
            try:
                relay.start()
            except OSError:
                relay.stop()
                if self.requested_tcp_port != 0:
                    relay_cfg.port = 0
                    relay = CooperateRelayServer(relay_cfg)
                    relay.start()
                else:
                    raise

            self._pack_sync.freeze()
            self._descriptor = descriptor
            self._relay_server = relay
            self._started = True
            return self.build_join_info()

    def rollback_start(self) -> None:
        """Roll back a started match back to lobby state (e.g. if local host client failed to spawn)."""
        with self._lock:
            rs = self._relay_server
            self._relay_server = None
            self._descriptor = None
            self._started = False
            self._pack_sync.unfreeze()
        if rs is not None:
            try:
                rs.stop(timeout=3.0)
            except Exception:
                pass

    def build_join_info(self, *, player_uid: str | None = None) -> dict[str, Any]:
        del player_uid
        with self._lock:
            if not self._started or self._descriptor is None or self._relay_server is None:
                return self.build_lobby_snapshot()

            desc = self._descriptor
            ordered = sorted(self._members, key=lambda m: int(m.side))
            portable_desc = desc.to_dict()
            portable_desc["custom_manifest_path"] = None
            portable_desc["custom_manifest"] = None
            portable_desc["pack_ids"] = None
            portable_desc["external_scene_bundle"] = None
            portable_desc["external_dep_bundles"] = None
            room_cfg = self.build_room_config()
            req_trust, pack_fp, _ = self._pack_sync.compute_trust(
                room_config=room_cfg,
                custom_level=self._custom_level,
                custom_map=self._custom_map,
                custom_map_sha256=self._custom_map_sha256,
                extra_pre_lua=self._extra_pre_lua,
            )

            return {
                "ok": True,
                "phase": "started",
                "started": True,
                "room_address": self.room_address,
                "advertise_host": self.advertise_host,
                "http_port": self.http_port,
                "tcp_address": self.advertised_tcp_address,
                "tcp_port": self.tcp_port,
                "lobby_url": self.lobby_url,
                "join_url": self.join_url,
                "status_url": self.status_url,
                "activity_id": desc.activity_id,
                "scene_id": desc.scene_id,
                "server_token": desc.server_token,
                "seed": desc.seed,
                "sync_timestamp": desc.sync_timestamp,
                "stage_source": self._stage_source,
                "stage": desc.stage,
                "stage_id": self._relay_server.config.stage_id,
                "stage_code": self._stage_code,
                "stage_name": self._stage_name,
                "project_name": self._project_name,
                "challenge": bool(desc.challenge),
                "six_star": bool(desc.six_star),
                "stage_type": desc.stage_type,
                "scene_name": desc.scene_name,
                "custom_level": copy.deepcopy(self._custom_level),
                "custom_map": copy.deepcopy(self._custom_map),
                "custom_map_sha256": self._custom_map_sha256,
                "has_custom_map": bool(self._custom_level or self._custom_map),
                "rune_packages": copy.deepcopy(desc.rune_packages),
                "level_overrides": copy.deepcopy(desc.level_overrides),
                "character_limit": desc.character_limit,
                "shared_cost": bool(desc.shared_cost),
                "shared_deploy_limit": bool(desc.shared_deploy_limit),
                "skip_avg": bool(desc.skip_avg),
                "step_duration_ms": int(desc.step_duration_ms),
                "check_interval_steps": int(desc.check_interval_steps),
                "players": [p.to_dict() for p in desc.players],
                "members": [m.to_public_dict() for m in ordered],
                "descriptor": portable_desc,
                "pack_bundle": copy.deepcopy(self._pack_bundle_payload),
                "manifest_doc": copy.deepcopy(self._pack_bundle_payload.get("manifest_doc")),
                "pack_ids": list(self._pack_ids),
                "explicit_pack_ids": list(self._explicit_pack_ids),
                "pack_summaries": copy.deepcopy(list(self._pack_bundle_payload.get("packs") or ())),
                "requires_pack_trust": req_trust,
                "pack_fingerprint": pack_fp,
                "room_custom_operators": self.get_room_custom_operators(),
                "extra_pre_lua": self._extra_pre_lua,
                "pre_lua": desc.pre_lua,
                "room_config": room_cfg,
            }

    def build_status(self) -> dict[str, Any]:
        with self._lock:
            snap = self.build_lobby_snapshot()
            if self._started and self._relay_server is not None:
                snap["server"] = self._relay_server.get_status()
            else:
                snap["server"] = None
            return snap

    # ------------------------------------------------------------------
    # HTTP Server Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> int:
        """Start the persistent HTTP lobby & pack asset server and return the bound HTTP port."""
        with self._lock:
            if self._http_server is not None and self.http_port is not None:
                return self.http_port

            host_ref = self

            class _PayloadTooLargeError(ValueError):
                pass

            class _CoopLanHttpHandler(BaseHTTPRequestHandler):
                def setup(self) -> None:
                    super().setup()
                    self.request.settimeout(15.0)

                def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
                    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                    try:
                        self.send_response(int(status))
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Content-Length", str(len(raw)))
                        self.send_header("Cache-Control", "no-store")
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
                    if path in ("/lobby", "/api/lobby"):
                        self._send_json(host_ref.build_lobby_snapshot())
                    elif path in ("/join-info", "/api/join-info"):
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

                def do_POST(self) -> None:  # noqa: N802
                    path = self.path.split("?", 1)[0]
                    try:
                        body = self._read_json_body()
                    except _PayloadTooLargeError:
                        self._send_json(
                            {"ok": False, "error": "payload_too_large"},
                            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        )
                        return
                    client_ip = str(self.client_address[0]) if self.client_address else ""
                    if path == "/lobby/join":
                        res = host_ref.join_member(
                            nick=str(body.get("nick") or body.get("nick_name") or ""),
                            operators=body.get("operators"),
                            requested_uid=str(body.get("uid") or ""),
                            token=str(body.get("token") or ""),
                            remote_ip=client_ip,
                            ready=bool(body.get("ready", True)),
                        )
                        self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.CONFLICT)
                    elif path == "/lobby/heartbeat":
                        nick_val = (
                            str(body["nick"])
                            if "nick" in body
                            else (str(body["nick_name"]) if "nick_name" in body else None)
                        )
                        res = host_ref.heartbeat_member(
                            uid=str(body.get("uid") or ""),
                            token=str(body.get("token") or ""),
                            nick=nick_val,
                            operators=body.get("operators") if "operators" in body else None,
                            ready=bool(body["ready"]) if "ready" in body else None,
                        )
                        self._send_json(res)
                    elif path == "/lobby/leave":
                        res = host_ref.leave_member(
                            uid=str(body.get("uid") or ""),
                            token=str(body.get("token") or ""),
                        )
                        self._send_json(res)
                    else:
                        self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    logger.debug("CoopLanHttp: " + format, *args)

            srv = ReusableThreadingHTTPServer((self.host, self.requested_http_port), _CoopLanHttpHandler)
            self._http_server = srv
            self.http_port = int(srv.server_address[1])
            self._http_thread = threading.Thread(
                target=srv.serve_forever,
                kwargs={"poll_interval": 0.2},
                name=f"ark-coop-lan-http-{self.http_port}",
                daemon=True,
            )
            self._http_thread.start()
            return self.http_port

    def stop(self) -> None:
        with self._lock:
            hs = self._http_server
            ht = self._http_thread
            rs = self._relay_server
            self._http_server = None
            self._http_thread = None
            self._relay_server = None
            self._started = False
            self.http_port = None
            self._pack_sync.unfreeze()

        if hs is not None:
            try:
                hs.shutdown()
            except Exception:
                pass
            try:
                hs.server_close()
            except Exception:
                pass
        if ht is not None and ht.is_alive() and ht is not threading.current_thread():
            ht.join(timeout=3.0)
        if rs is not None:
            try:
                rs.stop(timeout=3.0)
            except Exception:
                pass

    def __enter__(self) -> CooperateLanHost:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# Standalone Dedicated CLI (`python -m arkbattle.cooperate.lan_server`)
# ---------------------------------------------------------------------------


def _parse_csv(raw: str) -> list[str]:
    return [tok.strip() for tok in str(raw or "").split(",") if tok.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(
        prog="python -m arkbattle.cooperate.lan_server",
        description="Standalone Arknights 2.8.01 Co-op Dedicated LAN / Remote Room Server",
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind IP (default: 0.0.0.0)")
    parser.add_argument("--http-port", type=int, default=DEFAULT_COOP_HTTP_PORT, help="HTTP lobby/join-info port (default: 19201)")
    parser.add_argument("--tcp-port", type=int, default=DEFAULT_COOP_TCP_PORT, help="Co-op TCP lockstep port (default: 19200)")
    parser.add_argument("--advertise-host", default="", help="Override LAN/public host advertised to remote clients")
    parser.add_argument("--advertise-tcp-port", type=int, default=0, help="Override mapped public TCP port (0 = local port)")
    parser.add_argument("--public-base-url", default="", help="Public/reverse-proxy base URL (e.g. https://example.com/coop)")
    parser.add_argument("--stage", default=DEFAULT_COOP_STAGE, help="Official stage code/ID (default: HS-8)")
    parser.add_argument("--challenge", action="store_true", help="Enable challenge (突袭) difficulty")
    parser.add_argument("--custom-level", default="", help="Optional custom LevelData JSON path")
    parser.add_argument("--custom-map", default="", help="Optional custom map_config JSON path")
    parser.add_argument("--scene-name", default="", help="Optional scene_name override for custom level")
    parser.add_argument("--pack", action="append", default=[], help="Pack ID or manifest path to mount (repeatable)")
    parser.add_argument("--packs", default="", help="Comma-separated pack IDs to mount")
    parser.add_argument("--p1-ops", default=",".join(DEFAULT_P1_OPERATORS), help="Default P1 operators CSV")
    parser.add_argument("--p2-ops", default=",".join(DEFAULT_P2_OPERATORS), help="Default P2 operators CSV")
    parser.add_argument("--shared-cost", action="store_true", help="Enable shared DP pool across both players")
    parser.add_argument("--shared-deploy-limit", action="store_true", help="Enable shared deploy limit")
    parser.add_argument("--character-limit", type=int, default=None, help="Override character_limit")
    parser.add_argument("--seed", type=int, default=123456, help="Deterministic battle RNG seed")
    parser.add_argument(
        "--start-immediately",
        action="store_true",
        help="Start TCP lockstep immediately with default P1/P2 seats instead of waiting in HTTP lobby",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    pack_refs: list[str] = []
    for p in [*args.pack, *_parse_csv(args.packs)]:
        if p and p not in pack_refs:
            pack_refs.append(p)

    custom_level_doc: dict[str, Any] | None = None
    custom_map_doc: dict[str, Any] | None = None
    stage_source = "official"
    proj_name = ""
    if args.custom_level:
        lp = Path(args.custom_level).resolve()
        custom_level_doc = json.loads(lp.read_text(encoding="utf-8"))
        stage_source = "project"
        proj_name = lp.stem
    if args.custom_map:
        mp = Path(args.custom_map).resolve()
        custom_map_doc = json.loads(mp.read_text(encoding="utf-8"))
        stage_source = "project"
        if not proj_name:
            proj_name = mp.stem

    lan = CooperateLanHost(
        host=args.host,
        http_port=args.http_port,
        tcp_port=args.tcp_port,
        advertise_host=args.advertise_host or None,
        advertise_tcp_port=args.advertise_tcp_port if args.advertise_tcp_port > 0 else None,
        public_base_url=args.public_base_url or None,
        stage_source=stage_source,
        stage="" if (stage_source == "project" and args.stage == DEFAULT_COOP_STAGE) else args.stage,
        project_name=proj_name,
        custom_level=custom_level_doc,
        custom_map=custom_map_doc,
        challenge=bool(args.challenge),
        scene_name=args.scene_name,
        shared_cost=bool(args.shared_cost),
        shared_deploy_limit=bool(args.shared_deploy_limit),
        character_limit=args.character_limit,
        seed=int(args.seed),
        pack_ids=pack_refs,
        pack_refs=pack_refs,
        include_host_seat=False,
        host_operators=_parse_csv(args.p1_ops),
        default_guest_operators=_parse_csv(args.p2_ops),
        auto_start_when_full=not bool(args.start_immediately),
    )

    http_port = lan.start()
    if args.start_immediately:
        lan.join_member(nick="Player 1", operators=_parse_csv(args.p1_ops), requested_uid="100001")
        lan.join_member(nick="Player 2", operators=_parse_csv(args.p2_ops), requested_uid="100002")
        info = lan.start_match()
        print(
            f"[Co-op LAN Server] STARTED TCP={info['tcp_address']} stage={info['stage_id']} "
            f"Room={lan.room_address}",
            flush=True,
        )
    else:
        print(
            f"[Co-op LAN Server] LOBBY listening on HTTP port={http_port} Room={lan.room_address} "
            f"(TCP port={args.tcp_port} opens when 2 players join)",
            flush=True,
        )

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


__all__ = [
    "DEFAULT_COOP_HTTP_PORT",
    "DEFAULT_COOP_TCP_PORT",
    "MAX_COOP_SQUAD_SIZE",
    "CooperateLanHost",
    "CooperateLobbyMember",
    "PackTrustRequiredError",
    "assemble_cooperate_packs",
    "build_cooperate_battle_spec",
    "build_remote_cooperate_descriptor",
    "compute_custom_map_sha256",
    "detect_lan_ip",
    "extract_room_custom_operators",
    "inspect_remote_pack_trust",
    "localize_remote_custom_map",
    "main",
    "normalize_coop_base_url",
    "normalize_operator_item",
    "normalize_squad",
    "read_bounded_json_response",
    "sync_remote_pack_bundle",
]


if __name__ == "__main__":
    raise SystemExit(main())
