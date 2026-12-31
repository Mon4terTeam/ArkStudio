"""Co-op (双人协作 CooperateGameMode) Web Host/Join Room REST routes & lifecycle manager.

Exposes:
  - ``GET  /api/cooperate/catalog``             : featured stages, saved projects, co-op packs, defaults, LAN IP/ports
  - ``GET  /api/cooperate/stages?q=...&limit=`` : searchable official stage index (excluding training/story/hard dupes)
  - ``GET  /api/cooperate/status``              : unified phase/role/lobby/remote/relay/players status snapshot
  - ``GET  /api/cooperate/pack-asset/<key>``    : same-origin host pack asset proxy (custom operator avatars)
  - ``GET  /api/cooperate/remote-asset/<key>``  : safe remote room pack asset proxy (SSRF/redirect-blocked)
  - ``POST /api/cooperate/lobby/open``          : host a 2-player LAN/remote Co-op room (official stage or custom project)
  - ``POST /api/cooperate/lobby/update``        : live-update room stage/project/packs/rules/host squad
  - ``POST /api/cooperate/lobby/kick``          : kick seated guest before match start
  - ``POST /api/cooperate/lobby/start``         : start TCP lockstep relay & spawn Host P1 GUI client
  - ``POST /api/cooperate/remote/inspect``      : inspect remote room `/lobby` & compute pack/map trust fingerprint
  - ``POST /api/cooperate/remote/join``         : join remote room (enforcing PackTrustRequiredError -> HTTP 403)
  - ``POST /api/cooperate/remote/update``       : update guest nick/squad/ready state live in remote lobby
  - ``POST /api/cooperate/remote/confirm-packs``: confirm mid-lobby pack/map changes and proceed to sync & launch
  - ``POST /api/cooperate/remote/leave``        : leave remote room cleanly
  - ``POST /api/cooperate/stop``                : stop host lobby/relay, remote watcher, and local player cleanly
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from http import HTTPStatus
import os
from pathlib import Path
import socket
import sys
import threading
import time
from typing import Any
from urllib.parse import quote, unquote

from map_editor._paths import (
    DEFAULT_MERGED_MANIFESTS_DIR,
    DEFAULT_PLAY_RUNTIME_DIR,
    REPO_ROOT,
    ensure_sys_paths,
    resolve_repo_manifest_path,
)
from map_editor.project import compile_project
from map_editor.project.models import CompiledProject, normalize_scene_name
from map_editor.routes import query_int, query_str

ensure_sys_paths()

from arkbattle.client_tables import STATE, load_stage_index  # noqa: E402
from arkbattle.cooperate.lan_server import (  # noqa: E402
    DEFAULT_COOP_HTTP_PORT,
    DEFAULT_COOP_TCP_PORT,
    CooperateLanHost,
    build_remote_cooperate_descriptor,
    normalize_squad,
)
from arkbattle.cooperate.launcher import (  # noqa: E402
    DEFAULT_COOP_STAGE,
    build_cooperate_battle_spec,
)
from arkbattle.packs import PackRegistry, PackResolutionError  # noqa: E402
from arkbattle.prepare import prepare_battle_config  # noqa: E402
from arkbattle.remote_packs import (  # noqa: E402
    PackTrustRequiredError,
    RemoteLobbyWatcher,
    RemotePackSyncClient,
    detect_lan_ip,
    inspect_remote_pack_trust,
    resolve_implicit_unit_pack_refs,
    rewrite_custom_unit_avatar_urls,
    serve_pack_asset_bytes,
    validate_asset_key,
)
from arkbattle.sandbox import resolve_stage_spec  # noqa: E402
from arkbattle.wine_runner import PlayerLaunchSpec, PlayerProcessHandle, WinePlayerRunner  # noqa: E402
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

_MAX_PROXY_ASSET_BYTES = 16 * 1024 * 1024

_REMOTE_ERROR_MESSAGES: dict[str, str] = {
    "lobby_full": "房间已满（双人协作最多 2 人）",
    "match_already_started": "该房间已经开始对局",
    "member_not_found": "你已被房主移出房间",
    "payload_too_large": "提交的配置数据过大",
    "not_found": "远程服务端接口不存在，请检查房间地址",
    "not_started": "远程对局尚未开始",
    "asset_not_found": "远程扩展包资源缺失",
    "invalid_asset_key": "非法的远程资源文件名",
}


def _resolve_display(display_override: str | None = None) -> str | None:
    if sys.platform in ("darwin", "win32"):
        return "native"
    cand = (display_override or os.environ.get("DISPLAY") or "").strip()
    return cand or None


def _is_playable_base_stage(row: Mapping[str, Any]) -> bool:
    if not row.get("levelId"):
        return False
    if int(row.get("difficulty", 1) or 1) != 1:
        return False
    st_type = str(row.get("stageTypeName") or "").upper()
    if st_type in ("GUIDE", "TRAINING"):
        return False
    sid = str(row.get("stageId") or "")
    code = str(row.get("code") or "")
    if sid.startswith("tr_") or code.upper().startswith("TR-"):
        return False
    return True


def _stage_variant_rank(stage_id: str) -> int:
    sid = stage_id.lower()
    if sid.startswith("main_"):
        return 0
    if sid.startswith("hard_"):
        return 1
    if sid.startswith("act"):
        return 2
    if sid.startswith("wk_"):
        return 3
    if sid.startswith("tough_"):
        return 4
    if sid.startswith("easy_"):
        return 5
    return 3


def _format_stage_entry(row: Mapping[str, Any], stages_idx: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    hard_id = str(row.get("hardStagedId") or "")
    return {
        "stage_id": str(row["stageId"]),
        "code": str(row.get("code") or ""),
        "name": str(row.get("name") or ""),
        "level_id": str(row.get("levelId") or ""),
        "has_challenge": bool(hard_id and hard_id in stages_idx),
    }


def _resolve_scene_name_for_project(
    project: Mapping[str, Any],
    map_cfg: Mapping[str, Any],
    compiled: CompiledProject | None = None,
) -> str:
    opts = project.get("options") if isinstance(project.get("options"), Mapping) else {}
    explicit_theme_override = bool(opts.get("explicit_theme_override", False))
    candidates = [
        compiled.scene_name if compiled is not None else "",
        project.get("scene_name"),
        "" if explicit_theme_override else (opts.get("native_scene_name") or opts.get("stage_scene_id")),
        map_cfg.get("scene_name"),
    ]
    for cand in candidates:
        norm = normalize_scene_name(cand)
        if norm:
            return norm
    return EMPTY_BATTLE_SCENE


class CooperateWebManager:
    """Thread-safe lifecycle manager for Web-launched Co-op Host & Join rooms."""

    def __init__(
        self,
        *,
        host_slot: str = "coop_host",
        remote_slot: str = "coop_remote",
        play_runtime_dir: Path = DEFAULT_PLAY_RUNTIME_DIR,
        window_size: tuple[int, int] = (1280, 720),
    ) -> None:
        self._lock = threading.RLock()
        self.host_slot = str(host_slot).strip() or "coop_host"
        self.remote_slot = str(remote_slot).strip() or "coop_remote"
        self.play_runtime_dir = Path(play_runtime_dir).resolve()
        self.window_size = (int(window_size[0]), int(window_size[1]))

        self._remote_sync = RemotePackSyncClient(
            default_port=DEFAULT_COOP_HTTP_PORT,
            extra_error_messages=_REMOTE_ERROR_MESSAGES,
            state_root=STATE,
        )

        self._role: str | None = None  # None | "host" | "join"
        self._error: str | None = None
        self._lan_host: CooperateLanHost | None = None
        self._handle: PlayerProcessHandle | None = None
        self._player_meta: dict[str, Any] | None = None
        self._dedicated_only: bool = False
        self._active_inline_project: dict[str, Any] | None = None

        self._remote: dict[str, Any] | None = None
        self._remote_watcher: RemoteLobbyWatcher | None = None
        self._remote_cancel_evt: threading.Event | None = None
        self._remote_launch_thread: threading.Thread | None = None
        self._pending_remote_start: dict[str, Any] | None = None
        self._last_inspected_base_url: str | None = None

    # ------------------------------------------------------------------
    # Catalog & Stage Search
    # ------------------------------------------------------------------

    def catalog_payload(self, editor_state: Any) -> dict[str, Any]:
        projects: list[dict[str, Any]] = []
        if editor_state is not None and hasattr(editor_state, "list_projects"):
            proj_data = editor_state.list_projects()
            if isinstance(proj_data, Mapping) and isinstance(proj_data.get("projects"), list):
                projects = list(proj_data["projects"])

        registry = PackRegistry.default()
        packs = [p.to_summary_dict(repo_root=REPO_ROOT) for p in registry.list_packs(mode="cooperate")]

        return {
            "ok": True,
            "featured_stages": [],
            "projects": projects,
            "packs": packs,
            "default_p1_operators": [],
            "default_p2_operators": [],
            "lan_ip": detect_lan_ip(),
            "default_tcp_port": DEFAULT_COOP_TCP_PORT,
            "default_http_port": DEFAULT_COOP_HTTP_PORT,
        }

    def search_stages_payload(self, *, q: str = "", limit: int = 50) -> dict[str, Any]:
        stages_idx = load_stage_index(STATE)
        q_clean = str(q or "").strip().lower()
        eff_limit = max(1, min(200, int(limit or 50)))

        matches: list[tuple[tuple[int, int, str, str], dict[str, Any]]] = []
        for row in stages_idx.values():
            if not _is_playable_base_stage(row):
                continue
            sid = str(row["stageId"])
            code = str(row.get("code") or "")
            name = str(row.get("name") or "")
            lid = str(row.get("levelId") or "")
            sid_l = sid.lower()
            code_l = code.lower()
            name_l = name.lower()
            lid_l = lid.lower()

            if q_clean:
                if code_l == q_clean or sid_l == q_clean:
                    match_rank = 0
                elif code_l.startswith(q_clean) or sid_l.startswith(q_clean):
                    match_rank = 1
                elif q_clean in code_l or q_clean in name_l:
                    match_rank = 2
                elif q_clean in sid_l or q_clean in lid_l:
                    match_rank = 3
                else:
                    continue
            else:
                match_rank = 0

            sort_key = (match_rank, _stage_variant_rank(sid), code_l, sid_l)
            matches.append((sort_key, _format_stage_entry(row, stages_idx)))

        matches.sort(key=lambda pair: pair[0])
        total = len(matches)
        return {
            "ok": True,
            "total": total,
            "stages": [entry for _, entry in matches[:eff_limit]],
        }

    # ------------------------------------------------------------------
    # Status & Clean Stop
    # ------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        lan_to_stop: CooperateLanHost | None = None
        with self._lock:
            proc_running = False
            exit_code: int | None = None
            pid: int | None = None

            if self._handle is not None:
                rc = self._handle.wine_proc.poll()
                pid = int(self._handle.wine_proc.pid)
                if rc is None:
                    proc_running = True
                else:
                    exit_code = int(rc)
                    self._handle = None
                    if self._player_meta is not None:
                        self._player_meta["alive"] = False
                        self._player_meta["exit_code"] = exit_code
                    if self._role == "host" and self._lan_host is not None and not self._dedicated_only:
                        lan_to_stop = self._lan_host
                        self._lan_host = None
                        self._role = None
                    elif self._role == "join" and self._remote is not None and self._remote.get("state") == "playing":
                        self._remote = None
                        self._role = None

            dedicated_running = bool(
                self._role == "host"
                and self._lan_host is not None
                and self._lan_host.started
                and self._dedicated_only
            )
            running = proc_running or dedicated_running
            lobby_open = bool(
                self._role == "host"
                and self._lan_host is not None
                and not self._lan_host.started
                and not running
            )
            remote_waiting = bool(
                self._role == "join"
                and self._remote is not None
                and not running
                and self._remote.get("state")
                in ("waiting", "awaiting_pack_trust", "syncing", "launching", "error")
            )

            if running:
                phase = "running"
            elif lobby_open:
                phase = "lobby"
            elif remote_waiting:
                phase = "remote_lobby"
            else:
                phase = "idle"

            lobby_snap: dict[str, Any] | None = None
            server_snap: dict[str, Any] | None = None
            room_config: dict[str, Any] | None = None

            if self._lan_host is not None:
                lobby_snap = self._lan_host.build_lobby_snapshot()
                rewritten_host_ops = rewrite_custom_unit_avatar_urls(
                    lobby_snap.get("room_custom_operators"),
                    route_prefix="/api/cooperate/pack-asset",
                )
                lobby_snap["room_custom_operators"] = rewritten_host_ops
                lobby_snap["join_address"] = lobby_snap.get("room_address") or ""
                lobby_snap["http_url"] = (
                    f"http://{lobby_snap['room_address']}"
                    if lobby_snap.get("room_address") and "://" not in str(lobby_snap.get("room_address"))
                    else str(lobby_snap.get("lobby_url") or "")
                )
                room_config = copy.deepcopy(lobby_snap.get("room_config") or {})
                room_config["room_custom_operators"] = rewritten_host_ops
                lobby_snap["room_config"] = copy.deepcopy(room_config)
                if self._lan_host.started and self._lan_host.relay_server is not None:
                    server_snap = self._lan_host.relay_server.get_status()

            remote_snap: dict[str, Any] | None = None
            if self._remote is not None:
                remote_snap = copy.deepcopy(self._remote)
                remote_snap.pop("token", None)
                rewritten_remote_ops = rewrite_custom_unit_avatar_urls(
                    remote_snap.get("room_custom_operators"),
                    route_prefix="/api/cooperate/remote-asset",
                )
                remote_snap["room_custom_operators"] = rewritten_remote_ops
                remote_snap["nick_name"] = str(remote_snap.get("nick") or remote_snap.get("nick_name") or "")
                rem_state = str(remote_snap.get("state") or "")
                remote_snap["connected"] = rem_state in (
                    "waiting",
                    "awaiting_pack_trust",
                    "syncing",
                    "launching",
                    "playing",
                    "running",
                )
                remote_snap["started"] = rem_state in (
                    "awaiting_pack_trust",
                    "syncing",
                    "launching",
                    "playing",
                    "running",
                )
                remote_snap["last_error"] = remote_snap.get("error")
                rem_cfg = copy.deepcopy(remote_snap.get("room_config") or {})
                rem_cfg["room_custom_operators"] = rewritten_remote_ops
                remote_snap["room_config"] = rem_cfg
                if room_config is None:
                    room_config = copy.deepcopy(rem_cfg)

            players_map: dict[str, dict[str, Any]] = {}
            if self._player_meta is not None and (proc_running or exit_code is not None):
                p_info = copy.deepcopy(self._player_meta)
                p_info["pid"] = pid
                p_info["alive"] = proc_running
                p_info["exit_code"] = exit_code
                side_key = "p1" if int(p_info.get("side") or 1) == 1 else "p2"
                players_map[side_key] = p_info

            err_msg = self._error
            if err_msg is None and remote_snap is not None and remote_snap.get("error"):
                err_msg = str(remote_snap["error"])

            role_out = self._role if phase != "idle" else None

            res = {
                "ok": True,
                "phase": phase,
                "role": role_out,
                "running": running,
                "error": err_msg,
                "room_config": room_config,
                "lobby": lobby_snap,
                "remote": remote_snap,
                "server": server_snap,
                "players": players_map,
            }

        if lan_to_stop is not None:
            try:
                lan_to_stop.stop()
            except Exception:
                pass
        return res

    def stop(self) -> dict[str, Any]:
        """Cleanly stop host lobby/relay, remote watcher, and spawned player without holding locks."""
        with self._lock:
            watcher = self._remote_watcher
            cancel_evt = self._remote_cancel_evt
            launch_thread = self._remote_launch_thread
            rem_leave: tuple[str, str, str] | None = None
            if (
                self._remote is not None
                and self._remote.get("base_url")
                and self._remote.get("uid")
                and self._remote.get("token")
            ):
                rem_leave = (
                    str(self._remote["base_url"]),
                    str(self._remote["uid"]),
                    str(self._remote["token"]),
                )
            handle = self._handle
            lan_host = self._lan_host

            self._remote_watcher = None
            self._remote_cancel_evt = None
            self._remote_launch_thread = None
            self._remote = None
            self._pending_remote_start = None
            self._handle = None
            self._player_meta = None
            self._active_inline_project = None
            self._lan_host = None
            self._role = None
            self._dedicated_only = False
            self._error = None

            if cancel_evt is not None:
                cancel_evt.set()
            if watcher is not None:
                watcher.stop_event.set()

        if rem_leave is not None:
            base_url, uid, token = rem_leave
            try:
                self._remote_sync.post_json(
                    f"{base_url}/lobby/leave",
                    {"uid": uid, "token": token},
                    timeout=2.0,
                )
            except Exception:
                pass

        if watcher is not None:
            watcher.stop(timeout=3.0)

        if launch_thread is not None and launch_thread.is_alive() and launch_thread is not threading.current_thread():
            launch_thread.join(timeout=3.0)

        if handle is not None:
            try:
                handle.terminate()
            except Exception:
                pass

        if lan_host is not None:
            try:
                lan_host.stop()
            except Exception:
                pass

        return self.status()

    # ------------------------------------------------------------------
    # Host Pack / Project Assembly Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _collect_squad_pack_refs(raw_ops: Any) -> list[str | Path]:
        """Collect only ad-hoc unregistered manifest/pack refs from host squads.

        Registered ``kind == "unit"`` packs (e.g. ``char_krst`` -> ``unit.char_krst``) are
        dynamically resolved by ``RoomPackSyncHost`` from seated P1+P2 ``m.operators`` so
        they mount and unmount cleanly with ``origin == "implicit_unit"``.
        """
        refs: list[str | Path] = []
        if not isinstance(raw_ops, Sequence) or isinstance(raw_ops, (str, bytes)):
            return refs
        for item in raw_ops:
            if not isinstance(item, Mapping):
                continue
            try:
                if resolve_implicit_unit_pack_refs([item]):
                    continue
            except Exception:
                pass
            raw_pid = str(item.get("pack_id") or "").strip()
            if raw_pid and raw_pid not in refs:
                refs.append(raw_pid)
            raw_mf = str(item.get("manifest_path") or "").strip()
            if raw_mf:
                rp = resolve_repo_manifest_path(raw_mf)
                if rp not in refs:
                    refs.append(rp)
        return refs

    def _resolve_host_room_inputs(
        self,
        editor_state: Any,
        body: Mapping[str, Any],
        *,
        extra_squad_ops: Sequence[Any] = (),
    ) -> dict[str, Any]:
        raw_stage_source = str(body.get("stage_source") or "official").strip().lower()
        if raw_stage_source not in ("official", "project", "editor"):
            raise ValueError(f"不支持的关卡来源: {raw_stage_source!r}（仅支持 official、project 或 editor）")

        challenge = bool(body.get("challenge", False))
        six_star = bool(body.get("six_star", False))
        shared_cost = bool(body.get("shared_cost", False))
        shared_deploy_limit = bool(body.get("shared_deploy_limit", False))
        raw_char_limit = body.get("character_limit")
        character_limit = int(raw_char_limit) if (raw_char_limit is not None and str(raw_char_limit) != "") else None
        seed = int(body.get("seed", 123456) or 123456)
        pre_lua = str(body.get("pre_lua") or "")

        raw_ep = body.get("ep_rules")
        ep_rules = dict(raw_ep) if isinstance(raw_ep, Mapping) and raw_ep else None

        raw_pack_ids = body.get("pack_ids")
        pack_ids = (
            [str(x).strip() for x in raw_pack_ids if str(x or "").strip()]
            if isinstance(raw_pack_ids, list)
            else []
        )

        raw_p1 = body.get("p1_operators") if "p1_operators" in body else body.get("operators")
        raw_p2 = body.get("p2_operators")

        # (a) Extra non-explicit pack refs (project manifests, project pack_ids, ad-hoc unregistered unit manifests)
        pack_refs: list[str | Path] = []
        seen_ref_keys: set[str] = set(pack_ids)

        def _add_ref(ref: str | Path) -> None:
            key = str(ref.resolve()) if isinstance(ref, Path) else str(ref).strip()
            if key and key not in seen_ref_keys:
                seen_ref_keys.add(key)
                pack_refs.append(ref.resolve() if isinstance(ref, Path) else key)

        stage_source = "project" if raw_stage_source in ("project", "editor") else "official"
        stage = ""
        stage_code = ""
        stage_name = ""
        project_name = ""
        custom_level: dict[str, Any] | None = None
        custom_map: dict[str, Any] | None = None
        scene_name = str(body.get("scene_name") or "").strip()
        rune_packages: list[dict[str, Any]] | None = None
        inline_project_doc: dict[str, Any] | None = None

        if raw_stage_source in ("project", "editor"):
            raw_inline = body.get("project")
            proj_doc: dict[str, Any] | None = None
            if isinstance(raw_inline, Mapping) and raw_inline:
                proj_doc = copy.deepcopy(dict(raw_inline))
                inline_project_doc = copy.deepcopy(proj_doc)
                project_name = str(body.get("project_name") or proj_doc.get("name") or "未命名地图").strip() or "未命名地图"
            elif raw_stage_source == "editor":
                with self._lock:
                    cached = copy.deepcopy(self._active_inline_project) if self._active_inline_project else None
                if cached is None:
                    raise ValueError("缺少当前地图编辑器项目数据，请先在地图编辑器打开或导入关卡")
                proj_doc = cached
                inline_project_doc = copy.deepcopy(cached)
                project_name = str(body.get("project_name") or proj_doc.get("name") or "未命名地图").strip() or "未命名地图"
            else:
                project_name = str(body.get("project_name") or "").strip()
                if not project_name:
                    raise ValueError("自定义地图模式缺少 project_name")
                if editor_state is None or not hasattr(editor_state, "load_project"):
                    raise ValueError("当前服务端未初始化地图项目存储")
                proj_doc = editor_state.load_project(project_name)

            theme_root = getattr(editor_state, "theme_packs_root", None)
            compile_kwargs: dict[str, Any] = {
                "difficulty": "FOUR_STAR" if challenge else "NORMAL",
            }
            if theme_root is not None:
                compile_kwargs["theme_packs_root"] = theme_root
            raw_sel_affixes = body.get("selected_affix_ids")
            if isinstance(raw_sel_affixes, list):
                compile_kwargs["selected_affix_ids"] = [str(x) for x in raw_sel_affixes]
            compiled = compile_project(proj_doc, **compile_kwargs)
            if compiled.errors:
                raise ValueError("; ".join(compiled.errors))

            custom_level = copy.deepcopy(compiled.level_doc)
            custom_map = None if compiled.use_native_scene else copy.deepcopy(compiled.map_config)
            scene_name = _resolve_scene_name_for_project(proj_doc, compiled.map_config, compiled=compiled)
            rune_packages = copy.deepcopy(compiled.rune_packages) if compiled.rune_packages else None
            stage = project_name
            stage_code = "CUSTOM"
            stage_name = str(proj_doc.get("name") or project_name)

            # (b) Compiled project custom_manifests & pack_ids
            extra_proj_mfs = body.get("project_custom_manifests")
            extra_mfs_list = extra_proj_mfs if isinstance(extra_proj_mfs, list) else ()
            for mf_raw in (*compiled.manifest_paths, *(proj_doc.get("custom_manifests") or ()), *extra_mfs_list):
                s = str(mf_raw or "").strip()
                if s:
                    _add_ref(resolve_repo_manifest_path(s))
            for proj_pid in proj_doc.get("pack_ids") or ():
                s = str(proj_pid or "").strip()
                if s:
                    _add_ref(s)
        else:
            raw_stage = str(body.get("stage") or body.get("stage_id") or DEFAULT_COOP_STAGE).strip()
            stages_idx = load_stage_index(STATE)
            st = resolve_stage_spec(stages_idx, raw_stage, challenge=challenge, six_star=six_star)
            stage = str(st["stageId"])
            stage_code = str(st.get("code") or stage)
            stage_name = str(st.get("name") or stage_code)

        # (c) Any unregistered ad-hoc manifest_path / pack_id in host & guest squads
        for ref in self._collect_squad_pack_refs(raw_p1):
            _add_ref(ref)
        for ref in self._collect_squad_pack_refs(raw_p2):
            _add_ref(ref)
        if extra_squad_ops:
            for ref in self._collect_squad_pack_refs(extra_squad_ops):
                _add_ref(ref)

        host_ops = normalize_squad(raw_p1, allow_local_refs=False) if raw_p1 is not None else None
        guest_ops = normalize_squad(raw_p2, allow_local_refs=False) if raw_p2 is not None else None

        return {
            "stage_source": stage_source,
            "stage": stage,
            "stage_code": stage_code,
            "stage_name": stage_name,
            "project_name": project_name,
            "custom_level": custom_level,
            "custom_map": custom_map,
            "challenge": challenge,
            "six_star": six_star,
            "scene_name": scene_name,
            "rune_packages": rune_packages,
            "shared_cost": shared_cost,
            "shared_deploy_limit": shared_deploy_limit,
            "character_limit": character_limit,
            "seed": seed,
            "pack_ids": pack_ids,
            "pack_refs": pack_refs,
            "ep_rules": ep_rules,
            "pre_lua": pre_lua,
            "host_operators": host_ops,
            "default_guest_operators": guest_ops,
            "inline_project_doc": inline_project_doc,
        }

    # ------------------------------------------------------------------
    # Host Lobby Operations
    # ------------------------------------------------------------------

    def open_lobby(self, editor_state: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        cfg = self._resolve_host_room_inputs(editor_state, body)
        nick = str(body.get("nick") or body.get("nick_name") or "房主").strip() or "房主"
        dedicated_only = bool(body.get("dedicated_only", False))
        raw_http = body.get("http_port") if "http_port" in body else body.get("lan_http_port", DEFAULT_COOP_HTTP_PORT)
        http_port = int(DEFAULT_COOP_HTTP_PORT if raw_http is None else raw_http)
        raw_tcp = body.get("tcp_port") if "tcp_port" in body else body.get("lan_port", DEFAULT_COOP_TCP_PORT)
        tcp_port = int(DEFAULT_COOP_TCP_PORT if raw_tcp is None else raw_tcp)
        advertise_host = str(body.get("advertise_host") or "").strip() or None
        raw_adv_tcp = body.get("advertise_tcp_port")
        advertise_tcp_port = int(raw_adv_tcp) if raw_adv_tcp else None
        public_base_url = str(body.get("public_base_url") or "").strip() or None

        def _make_host(p_http: int) -> CooperateLanHost:
            return CooperateLanHost(
                host="0.0.0.0",
                http_port=p_http,
                tcp_port=tcp_port,
                advertise_host=advertise_host,
                advertise_tcp_port=advertise_tcp_port,
                public_base_url=public_base_url,
                stage_source=cfg["stage_source"],
                stage=cfg["stage"],
                stage_code=cfg["stage_code"],
                stage_name=cfg["stage_name"],
                project_name=cfg["project_name"],
                custom_level=cfg["custom_level"],
                custom_map=cfg["custom_map"],
                challenge=cfg["challenge"],
                six_star=cfg["six_star"],
                scene_name=cfg["scene_name"],
                rune_packages=cfg["rune_packages"],
                shared_cost=cfg["shared_cost"],
                shared_deploy_limit=cfg["shared_deploy_limit"],
                character_limit=cfg["character_limit"],
                seed=cfg["seed"],
                pack_ids=cfg["pack_ids"],
                pack_refs=cfg["pack_refs"],
                ep_rules=cfg["ep_rules"],
                pre_lua=cfg["pre_lua"],
                out_dir=DEFAULT_MERGED_MANIFESTS_DIR,
                state=STATE,
                include_host_seat=not dedicated_only,
                host_nick=nick,
                host_operators=cfg["host_operators"] if cfg["host_operators"] is not None else [],
                default_guest_operators=(
                    cfg["default_guest_operators"] if cfg["default_guest_operators"] is not None else []
                ),
            )

        # Construct & validate packs via RoomPackSyncHost before tearing down any active session
        lan_host = _make_host(http_port)
        self.stop()
        try:
            lan_host.start()
        except OSError:
            lan_host.stop()
            if http_port != 0:
                lan_host.requested_http_port = 0
                lan_host.start()
            else:
                raise

        with self._lock:
            self._role = "host"
            self._lan_host = lan_host
            self._dedicated_only = dedicated_only
            self._active_inline_project = cfg.get("inline_project_doc")
            self._error = None
        return self.status()

    def update_lobby(self, editor_state: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            lan_host = self._lan_host
            if self._role != "host" or lan_host is None:
                raise ValueError("当前没有开放中的协作联机大厅")
            if lan_host.started:
                raise ValueError("对局已开始，无法再修改房间配置")
            cur_cfg = lan_host.build_room_config()
            cached_inline = copy.deepcopy(self._active_inline_project) if self._active_inline_project else None

        merged_body: dict[str, Any] = {
            "stage_source": cur_cfg.get("stage_source", "official"),
            "stage": cur_cfg.get("stage", DEFAULT_COOP_STAGE),
            "project_name": cur_cfg.get("project_name", ""),
            "challenge": cur_cfg.get("challenge", False),
            "six_star": cur_cfg.get("six_star", False),
            "scene_name": cur_cfg.get("scene_name", ""),
            "shared_cost": cur_cfg.get("shared_cost", False),
            "shared_deploy_limit": cur_cfg.get("shared_deploy_limit", False),
            "character_limit": cur_cfg.get("character_limit"),
            "seed": cur_cfg.get("seed", 123456),
            "pack_ids": (
                cur_cfg.get("explicit_pack_ids")
                if "explicit_pack_ids" in cur_cfg
                else (cur_cfg.get("pack_ids") or [])
            ),
            "ep_rules": cur_cfg.get("ep_rules"),
        }
        if cached_inline is not None and "project" not in body:
            next_src = str(body.get("stage_source") or merged_body["stage_source"]).strip().lower()
            next_pname = str(body.get("project_name") if "project_name" in body else merged_body["project_name"]).strip()
            if next_src in ("editor", "project") and (next_src == "editor" or next_pname == str(cur_cfg.get("project_name") or "")):
                merged_body["project"] = cached_inline
        merged_body.update(dict(body))
        extra_member_ops: list[Any] = []
        has_p1_in_body = ("p1_operators" in body) or ("operators" in body)
        has_p2_in_body = "p2_operators" in body
        for m in lan_host.get_members():
            if m.is_host and not has_p1_in_body:
                extra_member_ops.extend(m.operators)
            elif (not m.is_host) and not has_p2_in_body:
                extra_member_ops.extend(m.operators)
        cfg = self._resolve_host_room_inputs(editor_state, merged_body, extra_squad_ops=extra_member_ops)
        nick = str(body.get("nick") or body.get("nick_name") or "").strip() or None
        with self._lock:
            self._active_inline_project = cfg.get("inline_project_doc")

        lan_host.update_room(
            stage_source=cfg["stage_source"],
            stage=cfg["stage"],
            stage_code=cfg["stage_code"],
            stage_name=cfg["stage_name"],
            project_name=cfg["project_name"],
            custom_level=cfg["custom_level"],
            custom_map=cfg["custom_map"],
            challenge=cfg["challenge"],
            six_star=cfg["six_star"],
            scene_name=cfg["scene_name"],
            rune_packages=cfg["rune_packages"],
            shared_cost=cfg["shared_cost"],
            shared_deploy_limit=cfg["shared_deploy_limit"],
            character_limit=cfg["character_limit"],
            clear_character_limit=cfg["character_limit"] is None,
            seed=cfg["seed"],
            pack_ids=cfg["pack_ids"],
            pack_refs=cfg["pack_refs"],
            ep_rules=cfg["ep_rules"],
            clear_ep_rules=cfg["ep_rules"] is None,
            pre_lua=cfg["pre_lua"] if "pre_lua" in body else None,
            host_nick=nick,
            host_operators=cfg["host_operators"],
        )
        return self.status()

    def kick_lobby_member(self, uid: str = "") -> dict[str, Any]:
        with self._lock:
            if self._role == "host" and self._lan_host is not None and not self._lan_host.started:
                self._lan_host.kick_member(uid.strip() or None)
        return self.status()

    def _spawn_coop_player(
        self,
        *,
        spec: Any,
        slot: str,
        label: str,
        player_uid: str,
        player_side: int,
        headless: bool = False,
        dev_port: int | None = None,
        display_override: str | None = None,
    ) -> tuple[PlayerProcessHandle, dict[str, Any]]:
        eff_display = _resolve_display(display_override)
        if not headless and not eff_display:
            raise ValueError("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")

        run_id = f"coop_{label}_{int(time.time())}_{os.getpid()}"
        run_dir = (self.play_runtime_dir / run_id).resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        runtime_dir = (STATE / "runtimes" / slot).resolve()
        wineprefix = (STATE.parent / "wineprefixes" / slot).resolve()
        records_dir = (STATE / "records").resolve()
        records_dir.mkdir(parents=True, exist_ok=True)

        config_path, _prep_meta, _n2i, stage_obj = prepare_battle_config(
            spec,
            state=STATE,
            runtime_dir=runtime_dir,
            slot=slot,
        )

        unity_log = run_dir / "unity-player.log"
        wine_log = run_dir / "wine-stderr.log"
        runner = WinePlayerRunner(wineprefix, runtime_dir)
        handle = runner.spawn_player(
            PlayerLaunchSpec(
                wineprefix=wineprefix,
                runtime_dir=runtime_dir,
                config_path=config_path,
                records_dir=records_dir,
                unity_log=unity_log,
                wine_log=wine_log,
                headless=bool(headless),
                offscreen_gpu=False,
                window_size=self.window_size,
                renderer="vulkan",
                pause_on_start=False,
                display=None if (headless or sys.platform in ("darwin", "win32")) else eff_display,
                use_xvfb=False,
                use_virtual_desktop=False,
                software_gl=False,
                dev_port=dev_port,
                slot=slot,
                state_dir=STATE,
                detached=True,
            )
        )
        pmeta = {
            "slot": slot,
            "role": label,
            "uid": player_uid,
            "side": int(player_side),
            "stage": stage_obj,
            "unity_log": str(unity_log),
            "started_at": time.time(),
            "alive": True,
            "exit_code": None,
        }
        return handle, pmeta

    def start_lobby(self, editor_state: Any, body: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            lan_host = self._lan_host
            if self._role != "host" or lan_host is None:
                raise ValueError("当前没有等待中的联机大厅，请先创建房间")
            if lan_host.started:
                return self.status()
            dedicated_only = bool(body.get("dedicated_only", self._dedicated_only or not lan_host.include_host_seat))

        headless = bool(body.get("headless", False))
        dry_run = bool(body.get("dry_run", False))
        raw_dev_port = body.get("dev_port")
        dev_port = int(raw_dev_port) if raw_dev_port else None
        display_override = str(body.get("display") or "").strip() or None

        if not dedicated_only and not dry_run and not headless:
            if not _resolve_display(display_override):
                raise ValueError("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")

        # Apply any last-second host config / squad updates before starting & freezing packs
        update_keys = {
            "stage_source",
            "stage",
            "stage_id",
            "project_name",
            "project",
            "project_custom_manifests",
            "selected_affix_ids",
            "challenge",
            "pack_ids",
            "ep_rules",
            "p1_operators",
            "p2_operators",
            "operators",
            "shared_cost",
            "shared_deploy_limit",
            "character_limit",
            "seed",
            "nick",
            "nick_name",
        }
        if any(k in body for k in update_keys):
            self.update_lobby(editor_state, body)

        join_info = lan_host.start_match()
        if dry_run:
            return self.status()

        if not dedicated_only:
            members = lan_host.get_members()
            host_member = next((m for m in members if m.is_host), members[0])
            desc = lan_host.descriptor
            assert desc is not None
            local_tcp = f"127.0.0.1:{lan_host.tcp_port}"
            spec_p1 = build_cooperate_battle_spec(
                desc,
                player_uid=host_member.uid,
                server_address=local_tcp,
            )
            try:
                handle, pmeta = self._spawn_coop_player(
                    spec=spec_p1,
                    slot=self.host_slot,
                    label="host",
                    player_uid=host_member.uid,
                    player_side=host_member.side,
                    headless=headless,
                    dev_port=dev_port,
                    display_override=display_override,
                )
            except Exception as exc:
                # Roll back relay server & unfreeze packs if host client failed to spawn
                lan_host.rollback_start()
                with self._lock:
                    self._error = str(exc)
                raise

            with self._lock:
                self._handle = handle
                self._player_meta = pmeta
                self._dedicated_only = False
                self._error = None
        else:
            with self._lock:
                self._dedicated_only = True
                self._error = None

        st = self.status()
        st["join_info"] = {
            "tcp_address": join_info.get("tcp_address"),
            "stage_id": join_info.get("stage_id"),
            "scene_id": join_info.get("scene_id"),
        }
        return st

    # ------------------------------------------------------------------
    # Remote Guest Operations (Inspect -> Join -> Watch -> Confirm -> Launch)
    # ------------------------------------------------------------------

    def inspect_remote(self, address: str) -> dict[str, Any]:
        """Fetch ``GET <base_url>/lobby`` and evaluate trust fingerprint + custom operators."""
        res = self._remote_sync.inspect(address, endpoint="/lobby")
        base_url = res["base_url"]
        room_address = res["room_address"]
        info = res["info"]
        requires_trust = bool(res["requires_pack_trust"])
        pack_fp = str(res["pack_fingerprint"] or "")
        pack_summaries = list(res["pack_summaries"] or ())
        room_cfg = info.get("room_config") if isinstance(info.get("room_config"), Mapping) else {}
        started = bool(info.get("started") or info.get("phase") == "started")
        has_custom_map = bool(
            info.get("has_custom_map")
            or room_cfg.get("has_custom_map")
            or room_cfg.get("custom_map_sha256")
            or info.get("custom_map_sha256")
        )
        custom_ops = rewrite_custom_unit_avatar_urls(
            info.get("room_custom_operators"),
            route_prefix="/api/cooperate/remote-asset",
        )
        with self._lock:
            self._last_inspected_base_url = base_url

        room_cfg_out = copy.deepcopy(dict(room_cfg))
        room_cfg_out["room_custom_operators"] = custom_ops
        return {
            "ok": True,
            "base_url": base_url,
            "room_address": room_address,
            "phase": str(info.get("phase") or ("started" if started else "lobby")),
            "started": started,
            "members": list(info.get("members") or info.get("players") or ()),
            "max_players": int(info.get("max_players") or 2),
            "room_config": room_cfg_out,
            "requires_pack_trust": requires_trust,
            "pack_fingerprint": pack_fp,
            "pack_summaries": pack_summaries,
            "has_custom_map": has_custom_map,
            "room_custom_operators": custom_ops,
        }

    def _spawn_remote_player(
        self,
        base_url: str,
        join_info: Mapping[str, Any],
        *,
        uid: str,
        headless: bool = False,
        dev_port: int | None = None,
        display_override: str | None = None,
    ) -> tuple[PlayerProcessHandle, dict[str, Any], Path | None, int]:
        eff_display = _resolve_display(display_override)
        if not headless and not eff_display:
            raise ValueError("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")

        synced_manifest_path, asset_count = self._remote_sync.sync_bundle(base_url, join_info)

        descriptor = build_remote_cooperate_descriptor(
            join_info,
            synced_manifest_path=synced_manifest_path,
            state_root=STATE,
        )
        me, _partner = descriptor.player_pair(player_uid=uid)
        spec = build_cooperate_battle_spec(
            descriptor,
            player_uid=me.uid,
            server_address=str(join_info["tcp_address"]),
        )
        handle, pmeta = self._spawn_coop_player(
            spec=spec,
            slot=self.remote_slot,
            label="remote",
            player_uid=me.uid,
            player_side=me.side,
            headless=headless,
            dev_port=dev_port,
            display_override=display_override,
        )
        return handle, pmeta, synced_manifest_path, asset_count

    def _finish_remote_launch(
        self,
        *,
        base_url: str,
        join_info: Mapping[str, Any],
        uid: str,
        stop_evt: threading.Event | None,
        headless: bool,
        dev_port: int | None,
        display_override: str | None,
    ) -> None:
        _, cur_fp, cur_packs = inspect_remote_pack_trust(join_info)
        with self._lock:
            if self._remote is None or (stop_evt is not None and stop_evt.is_set()):
                return
            self._remote["state"] = "syncing"
            self._remote["tcp_address"] = str(join_info.get("tcp_address") or "")
            self._remote["pack_summaries"] = cur_packs
            self._remote["pack_fingerprint"] = cur_fp
            self._remote["pack_trust_pending"] = None
            self._remote["room_config"] = dict(join_info.get("room_config") or {})

        try:
            handle, pmeta, mf_path, asset_cnt = self._spawn_remote_player(
                base_url,
                join_info,
                uid=uid,
                headless=headless,
                dev_port=dev_port,
                display_override=display_override,
            )
        except Exception as exc:
            with self._lock:
                if self._remote is not None:
                    self._remote["state"] = "error"
                    self._remote["error"] = f"同步扩展包或启动游戏失败：{exc}"
                self._error = f"同步扩展包或启动游戏失败：{exc}"
            return

        with self._lock:
            if stop_evt is not None and stop_evt.is_set():
                try:
                    handle.terminate()
                except Exception:
                    pass
                return
            self._handle = handle
            self._player_meta = pmeta
            if self._remote is not None:
                self._remote["state"] = "playing"
                self._remote["synced_asset_count"] = asset_cnt
                self._remote["manifest_path"] = str(mf_path) if mf_path else None
                self._remote["error"] = None
            self._error = None

    def join_remote(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Join a remote 2-player Co-op room, enforcing PackTrustRequiredError on untrusted packs/maps."""
        address = str(body.get("address") or "").strip()
        base_url = self._remote_sync.normalize_url(address)
        nick = str(body.get("nick") or body.get("nick_name") or "").strip() or socket.gethostname()
        raw_ops = body.get("operators") if "operators" in body else body.get("p2_operators")
        cleaned_ops = normalize_squad(raw_ops, allow_local_refs=False) if raw_ops is not None else []
        ready = bool(body.get("ready", True))
        trust_remote_packs = bool(body.get("trust_remote_packs", False))
        trusted_pack_fp = str(body.get("trusted_pack_fingerprint") or "").strip()
        headless = bool(body.get("headless", False))
        raw_dev_port = body.get("dev_port")
        dev_port = int(raw_dev_port) if raw_dev_port else None
        display_override = str(body.get("display") or "").strip() or None

        info = self._remote_sync.get_json(f"{base_url}/lobby")
        room_address = str(
            info.get("room_address") or base_url.removeprefix("http://").removeprefix("https://")
        )
        requires_trust, pack_fp, pack_summaries = self._remote_sync.assert_trust(
            info,
            room_address=room_address,
            trust_remote_packs=trust_remote_packs,
            trusted_pack_fingerprint=trusted_pack_fp,
        )
        eff_trusted_fp = trusted_pack_fp if (trust_remote_packs and trusted_pack_fp) else ""

        self.stop()

        started = bool(info.get("started") or info.get("phase") == "started")
        if not started:
            joined = self._remote_sync.post_json(
                f"{base_url}/lobby/join",
                {
                    "nick": nick,
                    "operators": cleaned_ops,
                    "ready": ready,
                },
            )
            if not joined.get("ok"):
                raise ValueError(f"加入远程房间失败：{self._remote_sync.translate_error(joined.get('error'))}")

            uid = str(joined["uid"])
            side = int(joined.get("side") or 2)
            token = str(joined.get("token") or "")
            eff_ops = list(joined.get("operators") or cleaned_ops)
            encoded_uid = quote(uid, safe="")

            cancel_evt = threading.Event()
            with self._lock:
                self._role = "join"
                self._error = None
                self._last_inspected_base_url = base_url
                self._remote_cancel_evt = cancel_evt
                self._remote = {
                    "state": "waiting",
                    "base_url": base_url,
                    "room_address": room_address,
                    "uid": uid,
                    "side": side,
                    "token": token,
                    "nick": str(joined.get("nick") or nick),
                    "operators": copy.deepcopy(eff_ops),
                    "ready": bool(joined.get("ready", ready)),
                    "tcp_address": None,
                    "requires_pack_trust": requires_trust,
                    "pack_fingerprint": pack_fp,
                    "pack_summaries": pack_summaries,
                    "trust_remote_packs": trust_remote_packs,
                    "trusted_pack_fingerprint": eff_trusted_fp,
                    "pack_trust_pending": None,
                    "synced_asset_count": 0,
                    "room_config": dict(info.get("room_config") or {}),
                    "members": list(info.get("members") or ()),
                    "room_custom_operators": list(info.get("room_custom_operators") or ()),
                    "has_custom_map": bool(info.get("has_custom_map")),
                    "error": None,
                }

            def _on_lobby_update(
                cur: dict[str, Any],
                cur_req_trust: bool,
                cur_fp: str,
                cur_packs: list[dict[str, Any]],
            ) -> None:
                with self._lock:
                    if self._remote is not None and not cancel_evt.is_set():
                        self._remote["room_config"] = dict(cur.get("room_config") or {})
                        self._remote["members"] = list(cur.get("members") or ())
                        self._remote["room_custom_operators"] = list(cur.get("room_custom_operators") or ())
                        self._remote["has_custom_map"] = bool(cur.get("has_custom_map"))
                        self._remote["pack_summaries"] = cur_packs
                        self._remote["requires_pack_trust"] = cur_req_trust
                        self._remote["pack_fingerprint"] = cur_fp

            def _on_awaiting_trust(
                join_info: dict[str, Any],
                cur_fp: str,
                cur_packs: list[dict[str, Any]],
            ) -> None:
                with self._lock:
                    if self._remote is None or cancel_evt.is_set():
                        return
                    self._remote["state"] = "awaiting_pack_trust"
                    self._remote["tcp_address"] = str(join_info.get("tcp_address") or "")
                    self._remote["requires_pack_trust"] = True
                    self._remote["pack_fingerprint"] = cur_fp
                    self._remote["pack_summaries"] = cur_packs
                    self._remote["room_config"] = dict(join_info.get("room_config") or {})
                    self._remote["room_custom_operators"] = list(join_info.get("room_custom_operators") or ())
                    self._remote["has_custom_map"] = bool(join_info.get("has_custom_map"))
                    self._remote["pack_trust_pending"] = {
                        "room_address": room_address,
                        "pack_fingerprint": cur_fp,
                        "pack_summaries": cur_packs,
                    }
                    self._pending_remote_start = {
                        "base_url": base_url,
                        "join_info": join_info,
                        "uid": uid,
                        "room_address": room_address,
                        "headless": headless,
                        "dev_port": dev_port,
                        "display_override": display_override,
                        "pack_fingerprint": cur_fp,
                    }

            def _on_ready_to_launch(
                join_info: dict[str, Any],
                _cur_fp: str,
                _cur_packs: list[dict[str, Any]],
            ) -> None:
                self._finish_remote_launch(
                    base_url=base_url,
                    join_info=join_info,
                    uid=uid,
                    stop_evt=cancel_evt,
                    headless=headless,
                    dev_port=dev_port,
                    display_override=display_override,
                )

            def _on_error(err_msg: str) -> None:
                with self._lock:
                    if self._remote is not None and not cancel_evt.is_set():
                        self._remote["state"] = "error"
                        self._remote["error"] = err_msg
                        self._error = err_msg

            watcher = self._remote_sync.start_lobby_watcher(
                poll_url=f"{base_url}/lobby",
                uid=uid,
                token=token,
                heartbeat_url=f"{base_url}/lobby/heartbeat",
                join_info_url=f"{base_url}/join-info?uid={encoded_uid}",
                trust_remote_packs=trust_remote_packs,
                trusted_pack_fingerprint=eff_trusted_fp,
                on_lobby_update=_on_lobby_update,
                on_awaiting_trust=_on_awaiting_trust,
                on_ready_to_launch=_on_ready_to_launch,
                on_error=_on_error,
                poll_interval=1.0,
                heartbeat_interval=3.0,
                max_consecutive_errors=4,
                poll_timeout=5.0,
                heartbeat_timeout=4.0,
                join_info_timeout=8.0,
                thread_name="ark-coop-remote-watch",
            )
            with self._lock:
                if cancel_evt.is_set():
                    watcher.stop_event.set()
                else:
                    self._remote_watcher = watcher
            return self.status()

        # Joining an already-started room directly (e.g. dedicated CLI server or reconnect)
        join_info = self._remote_sync.get_json(f"{base_url}/join-info")
        req_t2, fp2, packs2 = self._remote_sync.assert_trust(
            join_info,
            room_address=room_address,
            trust_remote_packs=trust_remote_packs,
            trusted_pack_fingerprint=trusted_pack_fp,
        )

        raw_players = join_info.get("players") or []
        if not isinstance(raw_players, list) or len(raw_players) != 2:
            raise ValueError("该远程房间对局信息无效")
        req_uid = str(body.get("uid") or "").strip()
        target_p = next(
            (p for p in raw_players if isinstance(p, Mapping) and str(p.get("uid")) == req_uid),
            None,
        )
        if target_p is None:
            target_p = next(
                (p for p in raw_players if isinstance(p, Mapping) and int(p.get("side") or 0) == 2),
                raw_players[-1],
            )
        uid = str(target_p["uid"])
        side = int(target_p.get("side") or 2)

        handle, pmeta, mf_path, asset_cnt = self._spawn_remote_player(
            base_url,
            join_info,
            uid=uid,
            headless=headless,
            dev_port=dev_port,
            display_override=display_override,
        )
        with self._lock:
            self._role = "join"
            self._handle = handle
            self._player_meta = pmeta
            self._last_inspected_base_url = base_url
            self._error = None
            self._remote = {
                "state": "playing",
                "base_url": base_url,
                "room_address": room_address,
                "uid": uid,
                "side": side,
                "token": "",
                "nick": str(target_p.get("nick") or nick),
                "operators": list(target_p.get("operators") or cleaned_ops),
                "ready": True,
                "tcp_address": str(join_info.get("tcp_address") or ""),
                "requires_pack_trust": req_t2,
                "pack_fingerprint": fp2,
                "pack_summaries": packs2,
                "trust_remote_packs": trust_remote_packs,
                "trusted_pack_fingerprint": eff_trusted_fp,
                "pack_trust_pending": None,
                "synced_asset_count": asset_cnt,
                "manifest_path": str(mf_path) if mf_path else None,
                "room_config": dict(join_info.get("room_config") or {}),
                "members": list(join_info.get("members") or raw_players),
                "room_custom_operators": list(join_info.get("room_custom_operators") or ()),
                "has_custom_map": bool(join_info.get("has_custom_map")),
                "error": None,
            }
        return self.status()

    def update_remote_loadout(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Push updated Guest nick / squad / ready state live to the Host lobby."""
        with self._lock:
            rem = self._remote
            if self._role != "join" or rem is None or rem.get("state") != "waiting":
                return self.status()
            prev_nick = rem.get("nick")
            prev_ops = copy.deepcopy(rem.get("operators") or [])
            prev_ready = rem.get("ready")
            payload: dict[str, Any] = {
                "uid": rem["uid"],
                "token": rem["token"],
            }
            if body.get("nick") or body.get("nick_name"):
                new_nick = str(body.get("nick") or body.get("nick_name")).strip()
                if new_nick:
                    payload["nick"] = new_nick
                    rem["nick"] = new_nick
            raw_ops = body.get("operators") if "operators" in body else body.get("p2_operators")
            if raw_ops is not None:
                cleaned_ops = normalize_squad(raw_ops, allow_local_refs=False)
                payload["operators"] = cleaned_ops
                rem["operators"] = copy.deepcopy(cleaned_ops)
            if "ready" in body:
                payload["ready"] = bool(body["ready"])
                rem["ready"] = bool(body["ready"])
            base_url = str(rem["base_url"])

        resp: dict[str, Any] | None = None
        try:
            resp = self._remote_sync.post_json(f"{base_url}/lobby/heartbeat", payload, timeout=4.0)
        except Exception:
            resp = None
        if isinstance(resp, Mapping) and resp.get("ok") is False:
            with self._lock:
                if self._remote is not None:
                    self._remote["nick"] = prev_nick
                    self._remote["operators"] = prev_ops
                    self._remote["ready"] = prev_ready
            raise ValueError(self._remote_sync.translate_error(resp.get("error")))
        return self.status()

    def confirm_remote_packs(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Confirm untrusted/changed remote packs or custom map and proceed to sync & launch."""
        with self._lock:
            pending = self._pending_remote_start
            rem = self._remote
            if pending is None or rem is None or rem.get("state") != "awaiting_pack_trust":
                raise ValueError("当前没有等待确认扩展包的远程协作对局")
            req_fp = str(body.get("trusted_pack_fingerprint") or "").strip()
            expected_fp = str(pending.get("pack_fingerprint") or "").strip()
            if not req_fp or req_fp != expected_fp:
                raise ValueError("服务端扩展包或地图清单已变动或缺少有效指纹，请重新确认后再继续")
            self._pending_remote_start = None
            cancel_evt = self._remote_cancel_evt
            rem["trust_remote_packs"] = True
            rem["trusted_pack_fingerprint"] = req_fp
            rem["pack_trust_pending"] = None
            rem["state"] = "syncing"

        t = threading.Thread(
            target=self._finish_remote_launch,
            kwargs={
                "base_url": str(pending["base_url"]),
                "join_info": pending["join_info"],
                "uid": str(pending["uid"]),
                "stop_evt": cancel_evt,
                "headless": bool(pending.get("headless", False)),
                "dev_port": pending.get("dev_port"),
                "display_override": pending.get("display_override"),
            },
            name="ark-coop-remote-confirm-launch",
            daemon=True,
        )
        with self._lock:
            self._remote_launch_thread = t
        t.start()
        return self.status()

    def leave_remote(self) -> dict[str, Any]:
        return self.stop()

    # ------------------------------------------------------------------
    # Same-origin Pack Asset Helpers (Custom Operator Icons)
    # ------------------------------------------------------------------

    def get_host_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        with self._lock:
            lh = self._lan_host
        if lh is None:
            return None
        return serve_pack_asset_bytes(asset_key, lh.get_pack_assets_map())

    def get_remote_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        clean_key = validate_asset_key(asset_key)
        with self._lock:
            lh = self._lan_host
            base_url = (
                str(self._remote["base_url"])
                if (self._remote is not None and self._remote.get("base_url"))
                else self._last_inspected_base_url
            )
        if lh is not None:
            local = serve_pack_asset_bytes(clean_key, lh.get_pack_assets_map())
            if local is not None:
                return local
        if not base_url:
            return None
        try:
            return self._remote_sync.proxy_asset(
                base_url,
                clean_key,
                max_bytes=_MAX_PROXY_ASSET_BYTES,
                timeout=10.0,
            )
        except FileNotFoundError:
            return None


def _ensure_manager(state: Any) -> CooperateWebManager:
    mgr = getattr(state, "cooperate_manager", None)
    if mgr is None:
        mgr = CooperateWebManager()
        state.cooperate_manager = mgr
    return mgr


def _release_preview_worker(state: Any) -> None:
    jobs = getattr(state, "preview_jobs", None)
    if jobs is not None and hasattr(jobs, "restart_engine"):
        try:
            jobs.restart_engine()
        except Exception:
            pass


def handle_cooperate_get(
    handler: Any,
    state: Any,
    path: str,
    qs: Mapping[str, Sequence[str]] | None = None,
) -> bool:
    """Handle GET `/api/cooperate/*` routes. Returns True if handled."""
    if path == "/api/cooperate/catalog":
        handler._send_json(_ensure_manager(state).catalog_payload(state))
        return True

    if path == "/api/cooperate/stages":
        params = qs or {}
        q = query_str(params, "q")
        lim = query_int(params, "limit", 50) or 50
        handler._send_json(_ensure_manager(state).search_stages_payload(q=q, limit=lim))
        return True

    if path == "/api/cooperate/status":
        handler._send_json(_ensure_manager(state).status())
        return True

    if path.startswith("/api/cooperate/pack-asset/"):
        key = unquote(path[len("/api/cooperate/pack-asset/") :]).strip("/")
        try:
            served = _ensure_manager(state).get_host_pack_asset(key)
        except ValueError as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        if served is None:
            handler._send_json({"ok": False, "error": f"未找到资源：{key}"}, HTTPStatus.NOT_FOUND)
            return True
        ctype, data = served
        handler._send_bytes(data, ctype, cache_control="public, max-age=3600")
        return True

    if path.startswith("/api/cooperate/remote-asset/"):
        key = unquote(path[len("/api/cooperate/remote-asset/") :]).strip("/")
        try:
            served = _ensure_manager(state).get_remote_pack_asset(key)
        except ValueError as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        if served is None:
            handler._send_json({"ok": False, "error": f"未找到远程资源：{key}"}, HTTPStatus.NOT_FOUND)
            return True
        ctype, data = served
        handler._send_bytes(data, ctype, cache_control="public, max-age=3600")
        return True

    return False


def handle_cooperate_post(
    handler: Any,
    state: Any,
    path: str,
    body: Mapping[str, Any],
) -> bool:
    """Handle POST `/api/cooperate/*` routes. Returns True if handled."""
    if not path.startswith("/api/cooperate/"):
        return False

    mgr = _ensure_manager(state)

    try:
        if path == "/api/cooperate/stop":
            handler._send_json(mgr.stop())
            return True

        if path == "/api/cooperate/lobby/open":
            handler._send_json(mgr.open_lobby(state, body))
            return True

        if path == "/api/cooperate/lobby/update":
            handler._send_json(mgr.update_lobby(state, body))
            return True

        if path == "/api/cooperate/lobby/kick":
            uid = str(body.get("uid") or "").strip()
            handler._send_json(mgr.kick_lobby_member(uid))
            return True

        if path == "/api/cooperate/lobby/start":
            if not bool(body.get("dry_run", False)):
                _release_preview_worker(state)
            handler._send_json(mgr.start_lobby(state, body))
            return True

        if path == "/api/cooperate/remote/inspect":
            handler._send_json(mgr.inspect_remote(str(body.get("address") or "")))
            return True

        if path == "/api/cooperate/remote/join":
            _release_preview_worker(state)
            handler._send_json(mgr.join_remote(body))
            return True

        if path == "/api/cooperate/remote/update":
            handler._send_json(mgr.update_remote_loadout(body))
            return True

        if path == "/api/cooperate/remote/confirm-packs":
            handler._send_json(mgr.confirm_remote_packs(body))
            return True

        if path == "/api/cooperate/remote/leave":
            handler._send_json(mgr.leave_remote())
            return True

        return False
    except PackTrustRequiredError as exc:
        handler._send_json(exc.to_payload(), HTTPStatus.FORBIDDEN)
        return True
    except FileNotFoundError as exc:
        handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
        return True
    except (ValueError, TypeError, OverflowError, OSError, PackResolutionError) as exc:
        handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return True
