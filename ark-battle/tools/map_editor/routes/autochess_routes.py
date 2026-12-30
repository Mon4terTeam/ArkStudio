"""Local AutoChess (卫戍协议 act3autochess) Web Launcher & Status REST routes.

Exposes:
  - ``GET  /api/autochess/catalog`` : modes, stages, bands, bonds, bosses, default balance, modding presets
  - ``GET  /api/autochess/status``  : live server match state, player HUD summary, audit tail, player PID
  - ``POST /api/autochess/launch``  : start local TCP server + interactive ArkStudioPlayer (or dry_run validate)
  - ``POST /api/autochess/stop``    : terminate ArkStudioPlayer and local AutoChess TCP server cleanly
"""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

from map_editor._paths import DEFAULT_MERGED_MANIFESTS_DIR, DEFAULT_PLAY_RUNTIME_DIR, REPO_ROOT, ensure_sys_paths

ensure_sys_paths()

from arkbattle.autochess.catalog import AutoChessCatalog, AutoChessCatalogError  # noqa: E402
from arkbattle.autochess.lan_server import AutoChessLanHost, AutoChessLanLobby  # noqa: E402
from arkbattle.autochess.launcher import build_autochess_battle_spec  # noqa: E402
from arkbattle.autochess.server import AutoChessServerConfig, AutoChessServerThread  # noqa: E402
from arkbattle.client_tables import STATE, load_level_data  # noqa: E402
from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackRegistry  # noqa: E402
from arkbattle.prepare import prepare_battle_config  # noqa: E402
from arkbattle.wine_runner import PlayerLaunchSpec, PlayerProcessHandle, WinePlayerRunner  # noqa: E402


AUTOCHESS_PRESETS: list[dict[str, Any]] = [
    {
        "id": "standard_solo_20",
        "name": "规程 20",
        "description": "14/15 回合单人最高难度。",
        "mode_id": "mode_single_20",
        "stage_id": "act3autochess_m01",
        "band_id": "band_amiya",
        "sandbox_overrides": {"enabled": False},
        "rule_overrides": [],
        "client_overrides": {},
    },
    {
        "id": "standard_funny",
        "name": "极速模拟（9 回合）",
        "description": "9 回合单人快速局。",
        "mode_id": "mode_single_funny",
        "stage_id": "act3autochess_m01",
        "band_id": "band_amiya",
        "sandbox_overrides": {"enabled": False},
        "rule_overrides": [],
        "client_overrides": {},
    },
    {
        "id": "sandbox_rich",
        "name": "沙盒模式",
        "description": "每回合 +30 资金、资金保留、免费刷新、不扣耐久。",
        "mode_id": "mode_single_20",
        "stage_id": "act3autochess_m01",
        "band_id": "band_amiya",
        "sandbox_overrides": {
            "enabled": True,
            "bonus_gold": 30,
            "coin_carry_over": True,
            "infinite_refresh": True,
            "free_upgrade": False,
            "god_mode_no_hp_loss": True,
            "start_shop_level": 2,
        },
        "rule_overrides": [],
        "client_overrides": {},
    },
]


_TRAP_LABELS: dict[str, str] = {
    "trap_1105_accrate": "阻隔工事",
    "trap_1106_achplat": "射击台",
    "trap_013_blower": "源石流发生装置",
    "trap_098_mire": "沼泽控制",
    "trap_196_cnnon": "盐坨子炮",
}

_SPECIAL_TILE_LABELS: dict[str, str] = {
    "tile_infection": "活性源石",
    "tile_mire": "沼泽地形",
    "tile_duel_grassland": "隐匿草丛",
    "tile_speedup": "疾行加速带",
}


def _build_stage_preview(level_id: str) -> dict[str, Any] | None:
    """Extract Player 0's 9x4 combat board layout, tokens & gimmicks from a stage level JSON."""
    try:
        _, lv = load_level_data(level_id)
    except Exception:
        return None
    md = lv.get("mapData") or {}
    grid = md.get("map") or []
    tiles_meta = md.get("tiles") or []
    if not grid or not tiles_meta:
        return None

    h_total = len(grid)
    w_total = len(grid[0])
    # Player 0 combat board in 55x36 AutoChess arena: Unity rows 34..31 (top->bottom), cols 2..10 (left->right)
    row_top, row_bot = 34, 31
    col_left, col_right = 2, 10
    if h_total <= row_top or w_total <= col_right:
        return None

    board_tiles: list[list[str]] = []
    counts = {"road": 0, "fence": 0, "wall": 0, "special": 0}
    special_counts: dict[str, int] = {}

    for u_row in range(row_top, row_bot - 1, -1):
        arr_row = h_total - 1 - u_row
        row_keys: list[str] = []
        for col in range(col_left, col_right + 1):
            t_idx = grid[arr_row][col]
            tk = str(tiles_meta[t_idx].get("tileKey") or "tile_forbidden")
            row_keys.append(tk)
            if tk == "tile_road":
                counts["road"] += 1
            elif tk == "tile_fence_bound":
                counts["fence"] += 1
            elif tk == "tile_wall":
                counts["wall"] += 1
            elif tk in _SPECIAL_TILE_LABELS:
                counts["special"] += 1
                special_counts[tk] = special_counts.get(tk, 0) + 1
        board_tiles.append(row_keys)

    raw_tokens = (lv.get("predefines") or {}).get("tokenInsts") or []
    # Deduplicate co-located tokens (e.g. m02 has both accrate & achplat on the same tile)
    cell_tokens: dict[tuple[int, int], list[dict[str, Any]]] = {}
    env_traps: list[dict[str, Any]] = []
    for tok in raw_tokens:
        key = str((tok.get("inst") or {}).get("characterKey") or "")
        if not key or key == "trap_1112_acblzd":
            continue
        pos = tok.get("position") or {}
        ur = int(pos.get("row", -1))
        uc = int(pos.get("col", -1))
        if not (col_left <= uc <= col_right):
            continue
        local_c = uc - col_left
        if row_bot <= ur <= row_top:
            local_r = row_top - ur
            cell_tokens.setdefault((local_r, local_c), []).append(
                {
                    "key": key,
                    "name": _TRAP_LABELS.get(key, key),
                    "row": local_r,
                    "col": local_c,
                    "hidden": bool(tok.get("hidden", False)),
                    "direction": int(tok.get("direction", 0) or 0),
                }
            )
        elif ur == row_top + 1 and key in ("trap_013_blower", "trap_196_cnnon", "trap_098_mire"):
            env_traps.append(
                {
                    "key": key,
                    "name": _TRAP_LABELS.get(key, key),
                    "col": local_c,
                    "direction": int(tok.get("direction", 2) or 2),
                }
            )

    tokens_out: list[dict[str, Any]] = []
    achplat_cnt = 0
    accrate_cnt = 0
    for (_lr, _lc), lst in sorted(cell_tokens.items()):
        keys_here = {x["key"] for x in lst}
        if "trap_1106_achplat" in keys_here:
            base = next(x for x in lst if x["key"] == "trap_1106_achplat")
            if "trap_1105_accrate" in keys_here:
                base = {**base, "name": "升降射击台 / 阻隔工事"}
            tokens_out.append(base)
            achplat_cnt += 1
        else:
            tokens_out.append(lst[0])
            if lst[0]["key"] == "trap_1105_accrate":
                accrate_cnt += 1

    feature_tags: list[str] = []
    blower_cnt = sum(1 for e in env_traps if e["key"] == "trap_013_blower")
    cannon_cnt = sum(1 for e in env_traps if e["key"] == "trap_196_cnnon")
    if blower_cnt:
        feature_tags.append(f"源石流发生装置 ×{blower_cnt}")
    if cannon_cnt:
        feature_tags.append("盐坨子炮")
    for tk, label in _SPECIAL_TILE_LABELS.items():
        if special_counts.get(tk):
            feature_tags.append(f"{label} ×{special_counts[tk]}")
    if achplat_cnt:
        feature_tags.append(f"射击台 ×{achplat_cnt}")
    if accrate_cnt:
        feature_tags.append(f"阻隔工事 ×{accrate_cnt}")
    if counts["wall"] >= 3:
        feature_tags.append(f"高台 ×{counts['wall']}")
    elif counts["wall"] > 0 and not feature_tags:
        feature_tags.append(f"高台 ×{counts['wall']}")
    if not feature_tags:
        feature_tags.append(f"围栏交错 · 地面 ×{counts['road']}")

    return {
        "feature_tags": feature_tags,
        "feature_summary": " · ".join(feature_tags[:2]),
        "counts": counts,
    }


def _resolve_display(display_override: str | None = None) -> str | None:
    if sys.platform in ("darwin", "win32"):
        return "native"
    cand = (display_override or os.environ.get("DISPLAY") or "").strip()
    return cand or None


class AutoChessWebManager:
    """Thread-safe lifecycle manager for local Web-launched AutoChess matches."""

    def __init__(
        self,
        *,
        slot: str = "ac_play",
        play_runtime_dir: Path = DEFAULT_PLAY_RUNTIME_DIR,
        window_size: tuple[int, int] = (1280, 720),
    ) -> None:
        self._lock = threading.RLock()
        self.slot = slot
        self.play_runtime_dir = Path(play_runtime_dir)
        self.window_size = window_size
        self._catalogs: dict[str, AutoChessCatalog] = {}
        self._stage_previews: dict[str, dict[str, Any] | None] = {}
        self._default_version_id: str | None = None
        self._lobby: AutoChessLanLobby | None = None
        self._lan_host: AutoChessLanHost | None = None
        self._server: AutoChessServerThread | None = None
        self._handle: PlayerProcessHandle | None = None
        self._meta: dict[str, Any] = {}

    def get_catalog(self, version_id: str | None = None) -> AutoChessCatalog:
        with self._lock:
            req = str(version_id).strip() if version_id else ""
            if not req and self._default_version_id and self._default_version_id in self._catalogs:
                return self._catalogs[self._default_version_id]
            if req and req in self._catalogs:
                return self._catalogs[req]
            cat = AutoChessCatalog.load(version_id=req or None)
            self._catalogs[cat.version_id] = cat
            if not req:
                self._default_version_id = cat.version_id
            return cat

    def catalog_payload(
        self,
        version_id: str | None = None,
        pack_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        cat = self.get_catalog(version_id=version_id)
        if pack_ids:
            assembled_preview = LaunchAssembler(PackRegistry.default()).assemble(
                AssemblyRequest(
                    mode="autochess",
                    pack_refs=pack_ids,
                    validate_assets=False,
                )
            )
            if assembled_preview.ok and assembled_preview.autochess_catalog_overrides:
                cat = cat.with_overrides(assembled_preview.autochess_catalog_overrides)

        def _mode_sort_key(m_id: str) -> tuple[int, int, str]:
            m = cat.modes[m_id]
            if m_id == "mode_single_funny":
                return (0, 0, m_id)
            if m_id.startswith("mode_single_"):
                tail = m_id.removeprefix("mode_single_")
                return (1, int(tail) if tail.isdigit() else 999, m_id)
            if m_id.startswith("mode_multi_"):
                order = {"mode_multi_funny": 0, "mode_multi_normal": 1, "mode_multi_hard": 2, "mode_multi_abyss": 3}
                return (2, order.get(m_id, 10 + int(m.difficulty)), m_id)
            return (3 + int(m.mode_type), int(m.difficulty), m_id)

        modes = []
        for mid in sorted(cat.modes.keys(), key=_mode_sort_key):
            m = cat.modes[mid]
            if m.mode_type not in (1, 2):
                continue  # Single-player (1) & Multi-player (2) modes
            modes.append(
                {
                    "mode_id": m.mode_id,
                    "name": m.name or m.mode_id,
                    "code": m.code,
                    "mode_type": int(m.mode_type),
                    "is_multi": bool(m.mode_type == 2),
                    "difficulty": m.difficulty,
                    "max_rounds": cat.get_max_rounds(m.mode_id),
                    "active_bond_count": len(cat.get_mode_active_bonds(m.mode_id)),
                    "inactive_bonds": list(m.inactive_bond_ids),
                }
            )

        stages = []
        for s in sorted(cat.stages.values(), key=lambda x: x.stage_id):
            if s.level_id not in self._stage_previews:
                self._stage_previews[s.level_id] = _build_stage_preview(s.level_id)
            stages.append(
                {
                    "stage_id": s.stage_id,
                    "name": cat.get_stage_display_name(s.stage_id),
                    "level_id": s.level_id,
                    "modes": list(s.modes),
                    "preview": self._stage_previews[s.level_id],
                }
            )

        bands = []
        for b in sorted(cat.bands.values(), key=lambda x: (x.sort_id, x.band_id)):
            sk = cat.skills.get(b.effect_id)
            eff = cat.effects.get(b.effect_id)
            bands.append(
                {
                    "band_id": b.band_id,
                    "name": (eff.effect_name if eff and eff.effect_name else b.band_id),
                    "desc": b.desc,
                    "total_hp": b.total_hp,
                    "effect_id": b.effect_id,
                    "skill_type": sk.skill_type if sk else 1,
                    "skill_cost": sk.skill_cost if sk else 0,
                    "skill_desc": (sk.desc if sk and sk.desc else (eff.effect_desc if eff else "")),
                    "inactive_mode_ids": list(b.inactive_mode_ids),
                }
            )

        bonds = [
            {
                "bond_id": bo.bond_id,
                "name": bo.name,
                "desc": bo.desc,
                "active_count": bo.active_count,
                "max_layer": bo.max_layer,
                "is_power": bo.is_power,
                "weight": bo.weight,
                "no_select": bo.no_select,
                "bannable": cat.is_bond_bannable(bo.bond_id),
                "power_id_list": list(bo.power_id_list),
                "effect_id": bo.effect_id,
                "chess_count": len(bo.chess_id_list),
            }
            for bo in sorted(cat.bonds.values(), key=lambda x: (not x.is_power, x.identifier))
        ]

        r14_bosses = {
            e.boss_id
            for e in (cat.battle_data.get("mode_single_20", {}).get(14, ()))
            if e.boss_id
        }
        r15_bosses = {
            e.boss_id
            for e in (cat.battle_data.get("mode_single_20", {}).get(15, ()))
            if e.boss_id
        }

        def _boss_sort_key(bs_id: str) -> tuple[int, str]:
            parts = bs_id.split("_")
            return (int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 999, bs_id)

        bosses = [
            {
                "boss_id": bs.boss_id,
                "name": cat.get_boss_display_name(bs.boss_id),
                "enemy_id": bs.enemy_id,
                "is_hidden": (bs.boss_id in r15_bosses and bs.boss_id not in r14_bosses),
                "blood_by_mode": dict(bs.blood_by_mode),
            }
            for bs in sorted(cat.bosses.values(), key=lambda x: _boss_sort_key(x.boss_id))
        ]

        enemy_types = sorted(
            [
                dict(v)
                for v in cat.enemy_type_meta.values()
                if v.get("involve_random", True) and v.get("type") != "SPECIAL"
            ],
            key=lambda x: (x.get("sort_id", 99), x.get("type", "")),
        )

        diy_candidates = cat.get_diy_candidates()
        preset_operators = cat.get_preset_operators()
        diy_limits = {
            str(k): int(v)
            for k, v in (cat.const_data.diy_char_limit_for_levels or {5: 2, 6: 2}).items()
        }

        balance_path = Path(__file__).resolve().parents[3] / "src" / "arkbattle" / "autochess" / "server_balance.json"
        default_balance = json.loads(balance_path.read_text(encoding="utf-8")) if balance_path.is_file() else {}

        versions = [
            {
                "version_id": v.version_id,
                "client_version_id": v.client_version_id,
                "label": v.label,
                "season_name": v.season_name,
                "enroll_id": v.enroll_id,
                "sort_id": v.sort_id,
                "is_latest": v.is_latest,
            }
            for v in cat.available_versions
        ]

        return {
            "ok": True,
            "version_id": cat.version_id,
            "versions": versions,
            "counts": {
                "modes": len(modes),
                "stages": len(stages),
                "bands": len(bands),
                "bonds": len(bonds),
                "char_chesses": len(preset_operators),
                "diy_candidates": len(diy_candidates),
                "trap_chesses": len(cat.trap_chesses),
                "garrisons": len(cat.garrisons),
            },
            "modes": modes,
            "stages": stages,
            "bands": bands,
            "bonds": bonds,
            "bosses": bosses,
            "enemy_types": enemy_types,
            "diy_limits": diy_limits,
            "diy_candidates": diy_candidates,
            "preset_operators": preset_operators,
            "default_balance": default_balance,
            "presets": AUTOCHESS_PRESETS,
        }

    def ban_plan_payload(
        self,
        *,
        mode_id: str,
        seed: int,
        group_choice: int = 0,
        version_id: str | None = None,
    ) -> dict[str, Any]:
        cat = self.get_catalog(version_id=version_id)
        if mode_id not in cat.modes:
            raise ValueError(f"未知卫戍模式: {mode_id}")
        plan = cat.generate_ban_plan(mode_id, seed, group_choice=group_choice)
        return {"ok": True, "mode_id": mode_id, "seed": seed, **plan}

    def status(self) -> dict[str, Any]:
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
                    # Auto-stop TCP/LAN server & lobby once local player process exits cleanly
                    if self._lobby is not None:
                        try:
                            self._lobby.stop()
                        except Exception:
                            pass
                        self._lobby = None
                        self._lan_host = None
                        self._server = None
                    elif self._lan_host is not None:
                        try:
                            self._lan_host.stop()
                        except Exception:
                            pass
                        self._lan_host = None
                        self._server = None
                    elif self._server is not None:
                        try:
                            self._server.stop()
                        except Exception:
                            pass
                        self._server = None
                    self._handle = None

            dedicated_running = bool(
                self._lan_host is not None and self._handle is None and self._meta.get("dedicated_only")
            )
            running = proc_running or dedicated_running
            lobby_open = bool(self._lobby is not None and self._lan_host is None and not running)
            phase = "running" if running else ("lobby" if lobby_open else "idle")
            lobby_snap = self._lobby.build_lobby_snapshot() if lobby_open and self._lobby is not None else None

            srv = self._server
            lan = self._lan_host
            match_snap: dict[str, Any] | None = None
            lan_snap: dict[str, Any] | None = None
            audit_tail: list[dict[str, Any]] = []
            server_address: str | None = None
            if srv is not None:
                server_address = lan.advertised_tcp_address if lan is not None else srv.address
                ctrl = srv.controller
                m = ctrl.match
                p = m.players.get(0)
                ls = m.boss_lockstep
                nicks = ctrl.config.nick_names or (ctrl.config.nick_name,)
                players_list = [
                    {
                        "index": idx,
                        "wire_index": idx + 1,
                        "uid": pl.uid,
                        "nick_name": nicks[idx] if idx < len(nicks) else f"队友 {idx + 1}",
                        "online": idx in ctrl._online_uid_indices,
                        "loading_ready": idx in ctrl._loading_ready,
                        "ready": bool(pl.ready),
                        "alive": bool(pl.alive),
                        "hp": pl.hp,
                        "max_hp": pl.max_hp,
                        "gold": pl.gold,
                        "shop_level": pl.shop_level,
                        "deployed": len(pl.board_chesses()),
                        "max_deploy": pl.max_deploy_cnt,
                        "hand": len(pl.deck_chesses()),
                        "win_streak": pl.win_streak,
                        "active_bonds": [
                            {"bond_id": bid, "count": b.count, "layer": b.layer + b.temp_layer}
                            for bid, b in sorted(pl.bonds.items())
                            if b.active
                        ],
                    }
                    for idx, pl in sorted(m.players.items())
                ]
                match_snap = {
                    "version_id": ctrl.catalog.version_id,
                    "state": m.state.name,
                    "round": m.round_num,
                    "max_rounds": m.max_rounds,
                    "mode_id": m.mode_id,
                    "stage_id": m.stage_id,
                    "boss_id": m.boss_id,
                    "banned_bond_ids": list(m.banned_bond_ids),
                    "global_effects": list(m.global_effects),
                    "player_count": len(m.players),
                    "online_count": len(ctrl._online_uid_indices),
                    "loading_ready_count": len(ctrl._loading_ready),
                    "players": players_list,
                    "player": (
                        {
                            "hp": p.hp,
                            "max_hp": p.max_hp,
                            "gold": p.gold,
                            "shop_level": p.shop_level,
                            "deployed": len(p.board_chesses()),
                            "max_deploy": p.max_deploy_cnt,
                            "hand": len(p.deck_chesses()),
                            "win_streak": p.win_streak,
                            "active_bonds": [
                                {"bond_id": bid, "count": b.count, "layer": b.layer + b.temp_layer}
                                for bid, b in sorted(p.bonds.items())
                                if b.active
                            ],
                        }
                        if p is not None
                        else None
                    ),
                    "boss_lockstep": (
                        {
                            "boss_id": ls.boss_id,
                            "cur_hp": ls.cur_hp,
                            "max_hp": ls.max_hp,
                            "team_hp": ls.team_hp,
                            "frame_seq": ls.frame_seq,
                            "boss_dead": ls.boss_dead,
                        }
                        if ls is not None
                        else None
                    ),
                }
                if lan is not None:
                    join_url = (
                        f"http://{lan.advertise_host}:{lan.http_port}/join-info"
                        if lan.http_port is not None
                        else None
                    )
                    status_url = (
                        f"http://{lan.advertise_host}:{lan.http_port}/status"
                        if lan.http_port is not None
                        else None
                    )
                    lan_snap = {
                        "enabled": True,
                        "dedicated_only": bool(self._meta.get("dedicated_only")),
                        "advertise_host": lan.advertise_host,
                        "tcp_address": lan.advertised_tcp_address,
                        "tcp_port": lan.tcp_port,
                        "http_port": lan.http_port,
                        "join_url": join_url,
                        "status_url": status_url,
                        "player_count": len(m.players),
                        "online_count": len(ctrl._online_uid_indices),
                        "loading_ready_count": len(ctrl._loading_ready),
                        "windows_join_cmd": (
                            f'E:\\Games\\ArkTest\\lan-client\\join_lan.cmd --join-url "{join_url}"'
                            if join_url
                            else None
                        ),
                        "mac_join_cmd": (
                            f'PYTHONPATH=src .venv/bin/python tools/autochess_lan_client.py --join-url "{join_url}" --slot lan_p2'
                            if join_url
                            else None
                        ),
                    }
                audit_tail = ctrl.get_audit_log(20)

            return {
                "ok": True,
                "phase": phase,
                "running": running,
                "pid": pid,
                "exit_code": exit_code,
                "server_address": server_address,
                "lobby": lobby_snap,
                "lan": lan_snap,
                "meta": dict(self._meta),
                "match": match_snap,
                "audit_tail": audit_tail,
            }

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._handle is not None:
                try:
                    self._handle.terminate()
                except Exception:
                    pass
                self._handle = None
            if self._lobby is not None:
                try:
                    self._lobby.stop()
                except Exception:
                    pass
                self._lobby = None
                self._lan_host = None
                self._server = None
            elif self._lan_host is not None:
                try:
                    self._lan_host.stop()
                except Exception:
                    pass
                self._lan_host = None
                self._server = None
            elif self._server is not None:
                try:
                    self._server.stop()
                except Exception:
                    pass
                self._server = None
            self._meta["stopped_at"] = time.time()
            return self.status()

    def open_lobby(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Open a dynamic 1-4 player LAN lobby waiting for teammates to join before starting."""
        mode_id = str(body.get("mode_id") or "mode_multi_abyss").strip()
        stage_id = str(body.get("stage_id") or "act3autochess_m01").strip()
        band_id = str(body.get("band_id") or "band_amiya").strip()
        nick_name = str(body.get("nick_name") or "房主").strip() or "房主"
        dedicated_only = bool(body.get("dedicated_only", False))
        lan_http_port = int(body.get("lan_http_port", 19101) or 0)

        with self._lock:
            self.stop()

            def _make_lobby(p_http: int) -> AutoChessLanLobby:
                return AutoChessLanLobby(
                    host="0.0.0.0",
                    http_port=p_http,
                    mode_id=mode_id,
                    stage_id=stage_id,
                    band_id=band_id,
                    include_host_seat=not dedicated_only,
                    host_nick_name=nick_name,
                )

            lobby = _make_lobby(lan_http_port)
            try:
                lobby.start()
            except OSError:
                lobby.stop()
                lobby = _make_lobby(0)
                lobby.start()

            self._lobby = lobby
            self._meta = {
                "mode_id": mode_id,
                "stage_id": stage_id,
                "band_id": band_id,
                "dedicated_only": dedicated_only,
                "lobby_opened_at": time.time(),
            }
            return self.status()

    def kick_lobby_member(self, uid: str) -> dict[str, Any]:
        with self._lock:
            if self._lobby is not None and self._lan_host is None:
                self._lobby.kick_member(uid.strip())
            return self.status()

    def start_lobby(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Lock the currently connected lobby members (1-4) and start the match for everyone."""
        with self._lock:
            if self._lobby is None or self._lan_host is not None:
                raise ValueError("当前没有等待中的联机大厅，请先开放局域网房间")
            members = self._lobby.get_members()
            if not members:
                raise ValueError("当前房间暂无已加入的玩家，请等待至少 1 名队友加入")
            return self._launch_impl(body, active_lobby=self._lobby)

    def launch(self, body: Mapping[str, Any]) -> dict[str, Any]:
        return self._launch_impl(body, active_lobby=None)

    def _launch_impl(
        self,
        body: Mapping[str, Any],
        *,
        active_lobby: AutoChessLanLobby | None,
    ) -> dict[str, Any]:
        version_id = str(body.get("version_id") or "").strip() or None
        mode_id = str(body.get("mode_id") or "mode_single_20").strip()
        stage_id = str(body.get("stage_id") or "act3autochess_m01").strip()
        band_id = str(body.get("band_id") or "band_amiya").strip()
        boss_id = str(body.get("boss_id") or "").strip() or None
        hidden_boss_id = str(body.get("hidden_boss_id") or "").strip() or None
        seed = int(body.get("seed", 42) or 42)
        nick_name = str(body.get("nick_name") or "Doctor").strip() or "Doctor"
        dry_run = bool(body.get("dry_run", False))
        display_override = str(body.get("display") or "").strip() or None

        raw_pot = body.get("default_potential_rank")
        default_potential_rank = max(0, min(5, int(raw_pot))) if raw_pot is not None else 5

        raw_enemy_types = body.get("enemy_types")
        enemy_types: list[str] | None = (
            [str(x).strip() for x in raw_enemy_types if str(x).strip()]
            if isinstance(raw_enemy_types, list) and raw_enemy_types
            else None
        )

        raw_balance = body.get("balance_overrides")
        balance_overrides: dict[str, Any] = dict(raw_balance) if isinstance(raw_balance, Mapping) else {}
        raw_sb = body.get("sandbox_overrides")
        if isinstance(raw_sb, Mapping):
            balance_overrides["sandbox_overrides"] = dict(raw_sb)

        raw_rules = body.get("rule_overrides")
        inline_rules: list[Mapping[str, Any]] = (
            [r for r in raw_rules if isinstance(r, Mapping)] if isinstance(raw_rules, list) else []
        )
        raw_client_ov = body.get("client_overrides")
        inline_client_ov = dict(raw_client_ov) if isinstance(raw_client_ov, Mapping) else None

        raw_pack_ids = body.get("pack_ids")
        pack_ids: list[str] = (
            [str(x).strip() for x in raw_pack_ids if str(x).strip()]
            if isinstance(raw_pack_ids, list)
            else []
        )

        raw_ep_rules = body.get("ep_rules")
        inline_ep_rules: dict[str, Any] | None = (
            dict(raw_ep_rules) if isinstance(raw_ep_rules, Mapping) and raw_ep_rules else None
        )

        # Unified Pack + Dependency + Override Assembly (same state machine as Map Editor)
        assembler = LaunchAssembler(PackRegistry.default())
        assembled = assembler.assemble(
            AssemblyRequest(
                mode="autochess",
                pack_refs=pack_ids,
                inline_ep_rules=inline_ep_rules,
                inline_autochess_rules=inline_rules,
                inline_autochess_balance_overrides=balance_overrides or None,
                inline_autochess_client_overrides=inline_client_ov,
                out_dir=DEFAULT_MERGED_MANIFESTS_DIR,
            )
        )
        if not assembled.ok:
            raise ValueError("; ".join(assembled.error_messages))

        eff_balance_overrides = assembled.autochess_balance_overrides
        eff_rule_overrides = assembled.autochess_rule_overrides
        eff_client_overrides = assembled.autochess_client_overrides

        raw_squad_ov = body.get("squad_overrides")
        squad_overrides: dict[str, dict[str, Any]] | None = None
        if isinstance(raw_squad_ov, Mapping):
            cleaned_sq: dict[str, dict[str, Any]] = {}
            for k, v in raw_squad_ov.items():
                if isinstance(v, Mapping):
                    cleaned_sq[str(k)] = dict(v)
            if cleaned_sq:
                squad_overrides = cleaned_sq

        catalog = AutoChessCatalog.load(
            balance_overrides=eff_balance_overrides or None,
            version_id=version_id,
        )
        if assembled.autochess_catalog_overrides:
            catalog = catalog.with_overrides(assembled.autochess_catalog_overrides)
        if mode_id not in catalog.modes:
            raise ValueError(f"未知卫戍模式: {mode_id}")
        if stage_id not in catalog.stages:
            raise ValueError(f"未知卫戍地图: {stage_id}")
        if band_id not in catalog.bands:
            raise ValueError(f"未知卫戍策略(分队): {band_id}")
        if boss_id is not None and boss_id not in catalog.bosses:
            raise ValueError(f"未知卫戍 Boss: {boss_id}")
        if hidden_boss_id is not None and hidden_boss_id not in catalog.bosses:
            raise ValueError(f"未知隐秘核心 Boss: {hidden_boss_id}")

        # Resolve banned bonds: explicit list OR standard random plan
        raw_banned = body.get("banned_bond_ids")
        banned_bond_ids: list[str] | None = None
        if isinstance(raw_banned, list):
            banned_bond_ids = [str(b).strip() for b in raw_banned if catalog.is_bond_bannable(str(b).strip())]
        elif str(body.get("ban_mode") or "").strip().lower() == "standard":
            ban_seed = int(body.get("ban_seed", seed) or seed)
            ban_group = int(body.get("ban_group_choice", 0) or 0)
            plan = catalog.generate_ban_plan(mode_id, ban_seed, group_choice=ban_group)
            banned_bond_ids = [b for b in plan["banned_bonds"] if catalog.is_bond_bannable(b)]

        # Resolve & validate DIY selections (5阶<=2, 6阶<=2)
        raw_diy = body.get("diy_selections")
        diy_selections: list[dict[str, Any]] | None = None
        if isinstance(raw_diy, list) and raw_diy:
            cleaned_diy: list[dict[str, Any]] = []
            for item in raw_diy:
                if not isinstance(item, Mapping):
                    continue
                cid = str(item.get("char_id") or "").strip()
                if not cid:
                    continue
                cleaned_diy.append(
                    {
                        "tier": int(item.get("tier") or 6),
                        "char_id": cid,
                        "skill_index": int(item.get("skill_index", 0) or 0),
                        "current_equip": str(item.get("current_equip") or ""),
                        **(
                            {"potential_rank": max(0, min(5, int(item["potential_rank"])))}
                            if item.get("potential_rank") is not None
                            else {}
                        ),
                        **({"skin_id": str(item["skin_id"])} if item.get("skin_id") else {}),
                    }
                )
            if cleaned_diy:
                diy_selections = cleaned_diy

        mode_obj = catalog.modes[mode_id]
        is_multi_mode = (mode_obj.mode_type == 2) or mode_id.startswith("mode_multi_")
        lan_port = int(body.get("lan_port", 19100) or 0)
        lan_http_port = int(body.get("lan_http_port", 19101) or 0)

        player_uids: tuple[str, ...] | None = None
        if active_lobby is not None:
            members = active_lobby.get_members()
            if not members:
                raise ValueError("当前房间暂无已加入的玩家，请等待至少 1 名队友加入")
            player_count = len(members)
            player_uids = tuple(m.uid for m in members)
            nick_names = tuple(m.nick_name for m in members)
            band_ids = tuple(
                m.band_id if m.band_id in catalog.bands else band_id
                for m in members
            )
            host_lan = True
            dedicated_only = bool(body.get("dedicated_only", not active_lobby.include_host_seat))
        else:
            raw_pc = body.get("player_count")
            player_count = max(1, min(4, int(raw_pc))) if raw_pc is not None else (2 if is_multi_mode else 1)
            host_lan = bool(body.get("host_lan", player_count > 1 or is_multi_mode))
            dedicated_only = bool(body.get("dedicated_only", False))

            raw_nicks = body.get("nick_names")
            nick_names_list: list[str] = []
            if isinstance(raw_nicks, list):
                nick_names_list = [str(x).strip() for x in raw_nicks if str(x).strip()]
            if not nick_names_list:
                nick_names_list = [nick_name]
            while len(nick_names_list) < player_count:
                nick_names_list.append(f"队友 {len(nick_names_list) + 1}")
            nick_names = tuple(nick_names_list[:player_count])

            raw_bands = body.get("band_ids")
            band_ids_list: list[str] = []
            if isinstance(raw_bands, list):
                for rb in raw_bands:
                    bid_s = str(rb).strip()
                    if bid_s:
                        if bid_s not in catalog.bands:
                            raise ValueError(f"未知卫戍策略(分队): {bid_s}")
                        band_ids_list.append(bid_s)
            if not band_ids_list:
                band_ids_list = [band_id]
            while len(band_ids_list) < player_count:
                band_ids_list.append(band_id)
            band_ids = tuple(band_ids_list[:player_count])

        eff_display = _resolve_display(display_override)
        plan_summary = {
            "ok": True,
            "dry_run": dry_run,
            "version_id": catalog.version_id,
            "mode_id": mode_id,
            "is_multi": is_multi_mode,
            "player_count": player_count,
            "host_lan": host_lan,
            "dedicated_only": dedicated_only,
            "nick_names": list(nick_names),
            "stage_id": stage_id,
            "band_id": band_id,
            "boss_id": boss_id,
            "hidden_boss_id": hidden_boss_id,
            "enemy_types": enemy_types,
            "seed": seed,
            "default_potential_rank": default_potential_rank,
            "banned_bond_ids": banned_bond_ids or [],
            "diy_count": len(diy_selections or ()),
            "squad_override_count": len(squad_overrides or {}),
            "display_available": eff_display is not None,
            "sandbox_enabled": bool(catalog.balance.sandbox.enabled),
            "rule_override_count": len(eff_rule_overrides),
            "has_client_overrides": bool(eff_client_overrides),
            "pack_ids": list(pack_ids),
            "ep_rules": (
                dict(assembled.merged_manifest_doc["ep_rules"])
                if isinstance(assembled.merged_manifest_doc, Mapping)
                and isinstance(assembled.merged_manifest_doc.get("ep_rules"), Mapping)
                else None
            ),
            "mount_plan": assembled.summary(repo_root=REPO_ROOT),
        }
        if dry_run:
            return plan_summary
        if not dedicated_only and not eff_display:
            raise ValueError("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")

        with self._lock:
            if active_lobby is None:
                self.stop()

            lan_host: AutoChessLanHost | None = None
            server: AutoChessServerThread
            srv_cfg: AutoChessServerConfig
            local_tcp_address: str

            if host_lan or player_count > 1 or dedicated_only or active_lobby is not None:
                def _make_lan_host(p_tcp: int, p_http: int | None) -> AutoChessLanHost:
                    return AutoChessLanHost(
                        host="0.0.0.0",
                        port=p_tcp,
                        http_port=p_http,
                        version_id=catalog.version_id,
                        mode_id=mode_id,
                        stage_id=stage_id,
                        boss_id=boss_id,
                        hidden_boss_id=hidden_boss_id,
                        seed=seed,
                        player_count=player_count,
                        player_uids=player_uids,
                        nick_names=nick_names,
                        band_ids=band_ids,
                        banned_bond_ids=banned_bond_ids,
                        diy_selections=diy_selections,
                        squad_overrides=squad_overrides,
                        default_potential_rank=default_potential_rank,
                        enemy_types=enemy_types,
                        balance_overrides=eff_balance_overrides or None,
                        rule_overrides=eff_rule_overrides,
                        client_overrides=eff_client_overrides,
                        pack_ids=pack_ids,
                        catalog=catalog,
                        assembled=assembled,
                    )

                eff_http_port = None if active_lobby is not None else lan_http_port
                lan_host = _make_lan_host(lan_port, eff_http_port)
                try:
                    lan_host.start()
                except OSError:
                    lan_host.stop()
                    lan_host = _make_lan_host(0, None if active_lobby is not None else 0)
                    lan_host.start()
                if active_lobby is not None:
                    active_lobby.attach_lan_host(lan_host)
                server = lan_host.server
                srv_cfg = lan_host.config
                local_tcp_address = f"127.0.0.1:{lan_host.tcp_port}"
            else:
                srv_cfg = AutoChessServerConfig(
                    version_id=catalog.version_id,
                    mode_id=mode_id,
                    stage_id=stage_id,
                    band_id=band_id,
                    boss_id=boss_id,
                    hidden_boss_id=hidden_boss_id,
                    seed=seed,
                    nick_name=nick_name,
                    enemy_types=enemy_types,
                    balance_overrides=eff_balance_overrides or None,
                    rule_overrides=eff_rule_overrides,
                    squad_overrides=squad_overrides,
                    banned_bond_ids=banned_bond_ids,
                    diy_selections=diy_selections,
                    default_potential_rank=default_potential_rank,
                )
                server = AutoChessServerThread(catalog, srv_cfg, host="127.0.0.1", port=0)
                local_tcp_address = server.start()

            handle: PlayerProcessHandle | None = None
            unity_log: Path | None = None
            try:
                if not dedicated_only:
                    p0 = server.controller.match.players.get(0)
                    battle_spec = build_autochess_battle_spec(
                        catalog,
                        local_tcp_address,
                        srv_cfg,
                        stage_id=server.controller.match.stage_id,
                        boss_id=server.controller.match.boss_id,
                        hidden_boss_id=server.controller.match.hidden_boss_id,
                        active_bonds=server.controller.match.active_bond_ids,
                        preload_all_shop_operators=True,
                        preload_traps=True,
                        assembled=assembled,
                        player_diy_slots=p0.diy_slots if p0 is not None else None,
                        enable_multi_player=(player_count > 1 or is_multi_mode),
                        player_uid=srv_cfg.player_uids[0] if srv_cfg.player_uids else srv_cfg.player_uid,
                    )

                    run_id = f"autochess_{int(time.time())}_{os.getpid()}"
                    run_dir = (self.play_runtime_dir / run_id).resolve()
                    run_dir.mkdir(parents=True, exist_ok=True)
                    runtime_dir = (STATE / "runtimes" / self.slot).resolve()
                    wineprefix = (STATE.parent / "wineprefixes" / self.slot).resolve()
                    records_dir = (STATE / "records").resolve()
                    records_dir.mkdir(parents=True, exist_ok=True)

                    config_path, _prep_meta, _n2i, _stage_obj = prepare_battle_config(
                        battle_spec,
                        state=STATE,
                        runtime_dir=runtime_dir,
                        slot=self.slot,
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
                            headless=False,
                            offscreen_gpu=False,
                            window_size=self.window_size,
                            renderer="vulkan",
                            pause_on_start=False,
                            display=None if sys.platform in ("darwin", "win32") else eff_display,
                            use_xvfb=False,
                            use_virtual_desktop=False,
                            software_gl=False,
                            slot=self.slot,
                            state_dir=STATE,
                            detached=True,
                        )
                    )
            except Exception:
                if active_lobby is not None:
                    # Detach failed host but keep lobby open or close cleanly
                    active_lobby._lan_host = None
                if lan_host is not None:
                    lan_host.stop()
                else:
                    server.stop()
                raise

            if active_lobby is not None:
                self._lobby = active_lobby
            self._lan_host = lan_host
            self._server = server
            self._handle = handle
            self._meta = {
                "version_id": catalog.version_id,
                "mode_id": mode_id,
                "is_multi": is_multi_mode,
                "player_count": player_count,
                "host_lan": lan_host is not None,
                "dedicated_only": dedicated_only,
                "stage_id": server.controller.match.stage_id,
                "band_id": band_id,
                "boss_id": server.controller.match.boss_id,
                "seed": seed,
                "started_at": time.time(),
                "unity_log": str(unity_log) if unity_log is not None else "",
            }
            st = self.status()
            st["plan"] = plan_summary
            return st


def _ensure_manager(state: Any) -> AutoChessWebManager:
    mgr = getattr(state, "autochess_manager", None)
    if mgr is None:
        mgr = AutoChessWebManager()
        state.autochess_manager = mgr
    return mgr


def _release_preview_worker(state: Any) -> None:
    jobs = getattr(state, "preview_jobs", None)
    if jobs is not None and hasattr(jobs, "restart_engine"):
        try:
            jobs.restart_engine()
            return
        except Exception:
            pass


def handle_autochess_get(
    handler: Any,
    state: Any,
    path: str,
    qs: Mapping[str, list[str]] | None = None,
) -> bool:
    if path == "/api/autochess/catalog":
        version_id: str | None = None
        if qs and "version_id" in qs and qs["version_id"]:
            raw_v = str(qs["version_id"][0] or "").strip()
            version_id = raw_v or None
        pack_ids_q: list[str] = []
        if qs and "pack_ids" in qs:
            for raw_item in qs["pack_ids"]:
                for part in str(raw_item or "").split(","):
                    p = part.strip()
                    if p and p not in pack_ids_q:
                        pack_ids_q.append(p)
        try:
            handler._send_json(
                _ensure_manager(state).catalog_payload(
                    version_id=version_id,
                    pack_ids=pack_ids_q or None,
                )
            )
        except AutoChessCatalogError as exc:
            status = HTTPStatus.BAD_REQUEST if version_id and "Unknown AutoChess version_id" in str(exc) else HTTPStatus.SERVICE_UNAVAILABLE
            handler._send_json({"ok": False, "error": str(exc)}, status)
        return True
    if path == "/api/autochess/ban-plan":
        mode_id = str((qs or {}).get("mode_id", ["mode_single_20"])[0] or "mode_single_20").strip()
        seed_raw = (qs or {}).get("seed", ["42"])[0]
        grp_raw = (qs or {}).get("group_choice", ["0"])[0]
        ver_raw = ((qs or {}).get("version_id") or [""])[0]
        try:
            res = _ensure_manager(state).ban_plan_payload(
                mode_id=mode_id,
                seed=int(seed_raw or 42),
                group_choice=int(grp_raw or 0),
                version_id=str(ver_raw).strip() or None,
            )
        except (ValueError, AutoChessCatalogError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/status":
        handler._send_json(_ensure_manager(state).status())
        return True
    return False


def handle_autochess_post(handler: Any, state: Any, path: str, body: Mapping[str, Any]) -> bool:
    if path == "/api/autochess/stop":
        handler._send_json(_ensure_manager(state).stop())
        return True
    if path == "/api/autochess/lobby/open":
        try:
            res = _ensure_manager(state).open_lobby(body)
        except (ValueError, AutoChessCatalogError, OSError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/lobby/kick":
        uid = str(body.get("uid") or "").strip()
        handler._send_json(_ensure_manager(state).kick_lobby_member(uid))
        return True
    if path == "/api/autochess/lobby/start":
        if not bool(body.get("dry_run", False)):
            _release_preview_worker(state)
        try:
            res = _ensure_manager(state).start_lobby(body)
        except (ValueError, AutoChessCatalogError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/launch":
        if not bool(body.get("dry_run", False)):
            _release_preview_worker(state)
        try:
            res = _ensure_manager(state).launch(body)
        except (ValueError, AutoChessCatalogError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    return False
