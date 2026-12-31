"""Local AutoChess (卫戍协议 act3autochess) Web Launcher & Status REST routes.

Exposes:
  - ``GET  /api/autochess/catalog`` : modes, stages, bands, bonds, bosses, default balance, modding presets
  - ``GET  /api/autochess/status``  : live server match state, player HUD summary, audit tail, player PID
  - ``POST /api/autochess/launch``  : start local TCP server + interactive ArkStudioPlayer (or dry_run validate)
  - ``POST /api/autochess/stop``    : terminate ArkStudioPlayer and local AutoChess TCP server cleanly
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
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

from map_editor._paths import DEFAULT_MERGED_MANIFESTS_DIR, DEFAULT_PLAY_RUNTIME_DIR, REPO_ROOT, ensure_sys_paths

ensure_sys_paths()

from arkbattle.autochess.catalog import AutoChessCatalog, AutoChessCatalogError  # noqa: E402
from arkbattle.autochess.lan_server import (  # noqa: E402
    DEFAULT_LAN_HTTP_PORT,
    AutoChessLanHost,
    AutoChessLanLobby,
)
from arkbattle.remote_packs import (  # noqa: E402
    PackTrustRequiredError,
    RemoteLobbyWatcher,
    RemotePackSyncClient,
    RoomPackSyncHost,
    discover_host_custom_unit_catalog,
    inspect_remote_pack_trust,
    resolve_implicit_unit_pack_refs,
    rewrite_custom_unit_avatar_urls,
    serve_pack_asset_bytes,
    validate_asset_key,
)
from arkbattle.autochess.launcher import build_autochess_battle_spec, resolve_remote_pre_lua  # noqa: E402
from arkbattle.autochess.server import AutoChessServerConfig, AutoChessServerThread  # noqa: E402
from arkbattle.client_tables import STATE, load_level_data  # noqa: E402
from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackRegistry, PackResolutionError  # noqa: E402
from arkbattle.prepare import BattleSpec, prepare_battle_config  # noqa: E402
from arkbattle.wine_runner import PlayerLaunchSpec, PlayerProcessHandle, WinePlayerRunner  # noqa: E402


AUTOCHESS_PRESETS: list[dict[str, Any]] = [
    {
        "id": "standard",
        "name": "原版规则",
        "description": "默认经济与叠层规则",
        "mode_id": "mode_single_20",
        "stage_id": "act3autochess_m01",
        "band_id": "band_amiya",
        "sandbox_overrides": {"enabled": False},
        "rule_overrides": [],
        "client_overrides": {},
    },
    {
        "id": "sandbox_rich",
        "name": "沙盒测试",
        "description": "每回合 +30 金、免费刷新、免费升本、二合一、不扣耐久",
        "mode_id": "mode_single_20",
        "stage_id": "act3autochess_m01",
        "band_id": "band_amiya",
        "sandbox_overrides": {
            "enabled": True,
            "bonus_gold": 30,
            "coin_carry_over": True,
            "infinite_refresh": True,
            "free_upgrade": True,
            "char_merge_count": 2,
            "remove_bond_layer_cap": True,
            "extra_deploy_limit": 4,
            "god_mode_no_hp_loss": True,
            "start_shop_level": 2,
        },
        "rule_overrides": [],
        "client_overrides": {},
    },
]


BUILTIN_STAGE_PREVIEWS: dict[str, dict[str, Any]] = {
    "Activities/ACT3AUTOCHESS/level_act3autochess_m01": {
        "feature_tags": ["阻隔工事 ×3"],
        "feature_summary": "阻隔工事 ×3",
        "counts": {"road": 13, "fence": 9, "wall": 0, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m02": {
        "feature_tags": ["射击台 ×4"],
        "feature_summary": "射击台 ×4",
        "counts": {"road": 17, "fence": 4, "wall": 0, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m03": {
        "feature_tags": ["射击台 ×4", "阻隔工事 ×3"],
        "feature_summary": "射击台 ×4 · 阻隔工事 ×3",
        "counts": {"road": 13, "fence": 6, "wall": 0, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m04": {
        "feature_tags": ["活性源石 ×2", "阻隔工事 ×3"],
        "feature_summary": "活性源石 ×2 · 阻隔工事 ×3",
        "counts": {"road": 14, "fence": 3, "wall": 0, "special": 2},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m05": {
        "feature_tags": ["源石流发生装置 ×2", "高台 ×3"],
        "feature_summary": "源石流发生装置 ×2 · 高台 ×3",
        "counts": {"road": 13, "fence": 1, "wall": 3, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m06": {
        "feature_tags": ["沼泽地形 ×3", "阻隔工事 ×2", "高台 ×3"],
        "feature_summary": "沼泽地形 ×3 · 阻隔工事 ×2",
        "counts": {"road": 8, "fence": 5, "wall": 3, "special": 3},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m09": {
        "feature_tags": ["隐匿草丛 ×4", "阻隔工事 ×2"],
        "feature_summary": "隐匿草丛 ×4 · 阻隔工事 ×2",
        "counts": {"road": 15, "fence": 1, "wall": 1, "special": 4},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m10": {
        "feature_tags": ["盐坨子炮", "高台 ×3"],
        "feature_summary": "盐坨子炮 · 高台 ×3",
        "counts": {"road": 17, "fence": 4, "wall": 3, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m11": {
        "feature_tags": ["高台 ×1"],
        "feature_summary": "高台 ×1",
        "counts": {"road": 15, "fence": 6, "wall": 1, "special": 0},
    },
    "Activities/ACT3AUTOCHESS/level_act3autochess_m12": {
        "feature_tags": ["疾行加速带 ×3"],
        "feature_summary": "疾行加速带 ×3",
        "counts": {"road": 14, "fence": 4, "wall": 0, "special": 3},
    },
}

BUILTIN_ROUND_WAVE_SLOTS: dict[str, dict[str, Any]] = {
    "1": {"is_boss": False, "slots": 2, "total_template_units": 4, "fixed_groups": 1, "default_score": 20840, "avg_slot_score": 10420},
    "2": {"is_boss": False, "slots": 4, "total_template_units": 15, "fixed_groups": 0, "default_score": 73920, "avg_slot_score": 18480},
    "3": {"is_boss": False, "slots": 4, "total_template_units": 22, "fixed_groups": 0, "default_score": 139330, "avg_slot_score": 34833},
    "4": {"is_boss": False, "slots": 9, "total_template_units": 19, "fixed_groups": 0, "default_score": 148930, "avg_slot_score": 16548},
    "5": {"is_boss": False, "slots": 12, "total_template_units": 32, "fixed_groups": 0, "default_score": 235420, "avg_slot_score": 19618},
    "6": {"is_boss": False, "slots": 12, "total_template_units": 39, "fixed_groups": 0, "default_score": 295750, "avg_slot_score": 24646},
    "7": {"is_boss": False, "slots": 15, "total_template_units": 43, "fixed_groups": 0, "default_score": 377260, "avg_slot_score": 25151},
    "8": {"is_boss": False, "slots": 16, "total_template_units": 35, "fixed_groups": 0, "default_score": 353880, "avg_slot_score": 22118},
    "9": {"is_boss": False, "slots": 17, "total_template_units": 37, "fixed_groups": 0, "default_score": 326060, "avg_slot_score": 19180},
    "10": {"is_boss": False, "slots": 17, "total_template_units": 41, "fixed_groups": 0, "default_score": 405310, "avg_slot_score": 23842},
    "11": {"is_boss": False, "slots": 21, "total_template_units": 46, "fixed_groups": 0, "default_score": 498550, "avg_slot_score": 23740},
    "12": {"is_boss": False, "slots": 28, "total_template_units": 70, "fixed_groups": 0, "default_score": 791510, "avg_slot_score": 28268},
    "13": {"is_boss": False, "slots": 25, "total_template_units": 69, "fixed_groups": 0, "default_score": 908910, "avg_slot_score": 36356},
    "14": {"is_boss": True, "slots": 16, "total_template_units": 40, "fixed_groups": 1, "default_score": 229240, "avg_slot_score": 14328},
    "15": {"is_boss": True, "slots": 16, "total_template_units": 40, "fixed_groups": 1, "default_score": 229240, "avg_slot_score": 14328},
}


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


_REMOTE_ERROR_MESSAGES: dict[str, str] = {
    "lobby_full": "房间已满（最多 4 人）",
    "match_already_started": "该房间已经开始对局",
    "member_not_found": "你已被房主移出房间",
    "payload_too_large": "提交的配置数据过大",
    "not_found": "远程服务端接口不存在，请检查房间地址",
    "not_started": "远程对局尚未开始",
    "asset_not_found": "远程扩展包资源缺失",
}


def _resolve_display(display_override: str | None = None) -> str | None:
    if sys.platform in ("darwin", "win32"):
        return "native"
    cand = (display_override or os.environ.get("DISPLAY") or "").strip()
    return cand or None


def _collect_diy_char_ids(diy_selections: Any, lobby: Any = None) -> list[str]:
    """Collect deduplicated DIY operator char_ids from host payload AND every joined lobby member."""
    ids: list[str] = []
    seen: set[str] = set()

    def _consume(raw: Any) -> None:
        if raw is None:
            return
        if isinstance(raw, Mapping):
            if "char_id" in raw or "id" in raw:
                cid = str(raw.get("char_id") or raw.get("id") or "").strip()
                if cid and cid not in seen:
                    seen.add(cid)
                    ids.append(cid)
                return
            for val in raw.values():
                _consume(val)
            return
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            for item in raw:
                if isinstance(item, str):
                    cid = item.strip()
                elif isinstance(item, Mapping):
                    cid = str(item.get("char_id") or item.get("id") or "").strip()
                else:
                    cid = ""
                if cid and cid not in seen:
                    seen.add(cid)
                    ids.append(cid)

    _consume(diy_selections)
    if lobby is not None and hasattr(lobby, "get_members"):
        try:
            for member in lobby.get_members():
                _consume(getattr(member, "diy_selections", None))
        except Exception:
            pass
    return ids


def _merge_pack_ids_with_implicit_diy(
    pack_ids: Sequence[str] | None,
    diy_char_ids: Iterable[str],
) -> list[str]:
    """Append registered custom-unit pack IDs implicitly required by selected DIY operators."""
    merged: list[str] = []
    seen: set[str] = set()
    for raw in pack_ids or ():
        pid = str(raw or "").strip()
        if pid and pid not in seen:
            seen.add(pid)
            merged.append(pid)
    try:
        implicit_ids = resolve_implicit_unit_pack_refs(diy_char_ids)
    except Exception:
        implicit_ids = []
    for pid in implicit_ids:
        if pid and pid not in seen:
            seen.add(pid)
            merged.append(pid)
    return merged


def _sanitize_custom_diy_entry(cand: Mapping[str, Any]) -> dict[str, Any] | None:
    """Build a portable, path-free DIY custom unit entry safe to advertise in ``room_config``."""
    cid = str(cand.get("char_id") or cand.get("id") or "").strip()
    if not cid:
        return None
    skills_out: list[dict[str, Any]] = []
    raw_skills = cand.get("skills")
    if isinstance(raw_skills, list):
        for idx, sk in enumerate(raw_skills):
            if not isinstance(sk, Mapping):
                continue
            sk_idx = int(sk.get("skill_index", sk.get("index", idx)) or 0)
            sk_id = str(sk.get("skill_id") or sk.get("id") or f"skill_{idx + 1}").strip()
            sk_name = str(sk.get("name") or f"技能{idx + 1}").strip()
            skills_out.append({"skill_index": sk_idx, "skill_id": sk_id, "name": sk_name})
    modules_out: list[dict[str, Any]] = [
        {
            "equip_id": str(m.get("equip_id") or ""),
            "name": str(m.get("name") or ""),
            "type_icon": str(m.get("type_icon") or ""),
            "type_label": str(m.get("type_label") or ""),
        }
        for m in (cand.get("modules") or ())
        if isinstance(m, Mapping) and str(m.get("equip_id") or "").strip()
    ]
    bonds_out = [str(b).strip() for b in (cand.get("bond_ids") or ()) if str(b).strip()] or ["emptyShip"]
    entry: dict[str, Any] = {
        "char_id": cid,
        "name": str(cand.get("name") or cid),
        "profession": str(cand.get("profession") or ""),
        "profession_cn": str(cand.get("profession_cn") or ""),
        "is_system_custom": False,
        "is_custom_unit": True,
        "pack_id": str(cand.get("pack_id") or ""),
        "requires": [str(r).strip() for r in (cand.get("requires") or ()) if str(r).strip()],
        "bond_ids": bonds_out,
        "skills": skills_out,
        "modules": modules_out,
        "default_skill_index": int(
            cand.get("default_skill_index", max(0, len(skills_out) - 1) if skills_out else 0) or 0
        ),
        "default_uni_equip_id": str(cand.get("default_uni_equip_id") or ""),
    }
    if cand.get("custom_garrison_desc"):
        entry["custom_garrison_desc"] = str(cand["custom_garrison_desc"])
    if cand.get("custom_golden_garrison_desc"):
        entry["custom_golden_garrison_desc"] = str(cand["custom_golden_garrison_desc"])
    raw_avatar_key = str(cand.get("avatar_asset_key") or "").strip()
    avatar_key = ""
    if raw_avatar_key:
        try:
            avatar_key = validate_asset_key(raw_avatar_key)
        except ValueError:
            avatar_key = ""
    if not avatar_key:
        raw_avatar_url = str(cand.get("avatar_url") or "").strip()
        if "/pack-assets/" in raw_avatar_url:
            cand_key = unquote(raw_avatar_url.split("/pack-assets/", 1)[1].split("?", 1)[0])
            try:
                avatar_key = validate_asset_key(cand_key)
            except ValueError:
                avatar_key = ""
    if avatar_key:
        entry["avatar_asset_key"] = avatar_key
        entry["avatar_url"] = f"/pack-assets/{quote(avatar_key, safe='')}"
    return entry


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
        self._catalog_payload_cache: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
        self._stage_previews: dict[str, dict[str, Any] | None] = {}
        self._default_version_id: str | None = None
        self._lobby: AutoChessLanLobby | None = None
        self._lan_host: AutoChessLanHost | None = None
        self._server: AutoChessServerThread | None = None
        self._handle: PlayerProcessHandle | None = None
        self._remote_sync = RemotePackSyncClient(
            default_port=DEFAULT_LAN_HTTP_PORT,
            extra_error_messages=_REMOTE_ERROR_MESSAGES,
            state_root=STATE,
        )
        self._remote: dict[str, Any] | None = None
        self._remote_watcher: RemoteLobbyWatcher | None = None
        self._remote_stop_evt: threading.Event | None = None
        self._remote_thread: threading.Thread | None = None
        self._pending_remote_start: dict[str, Any] | None = None
        self._last_inspected_base_url: str | None = None
        self._meta: dict[str, Any] = {}

    def invalidate_catalog_cache(self) -> None:
        with self._lock:
            self._catalogs.clear()
            self._catalog_payload_cache.clear()
            self._stage_previews.clear()
            self._default_version_id = None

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
        pack_key = tuple(dict.fromkeys(str(p).strip() for p in (pack_ids or ()) if str(p).strip()))
        with self._lock:
            req_ver = str(version_id).strip() if version_id else (self._default_version_id or "")
            if req_ver:
                cached_payload = self._catalog_payload_cache.get((req_ver, pack_key))
                if cached_payload is not None:
                    return cached_payload

        cat = self.get_catalog(version_id=version_id)
        cache_key = (cat.version_id, pack_key)
        with self._lock:
            cached_payload = self._catalog_payload_cache.get(cache_key)
            if cached_payload is not None:
                return cached_payload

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

        # Only expose the two top-difficulty modes: solo 规程20 & multi 终极模拟
        allowed_modes = ("mode_single_20", "mode_multi_abyss")
        modes = []
        for mid in allowed_modes:
            m = cat.modes.get(mid)
            if m is None:
                continue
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
            if s.level_id in BUILTIN_STAGE_PREVIEWS:
                preview = BUILTIN_STAGE_PREVIEWS[s.level_id]
            else:
                if s.level_id not in self._stage_previews:
                    self._stage_previews[s.level_id] = _build_stage_preview(s.level_id)
                preview = self._stage_previews[s.level_id]
            stages.append(
                {
                    "stage_id": s.stage_id,
                    "name": cat.get_stage_display_name(s.stage_id),
                    "level_id": s.level_id,
                    "modes": list(s.modes),
                    "preview": preview,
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

        diy_candidates = [dict(c) for c in cat.get_diy_candidates()]
        try:
            host_custom_catalog, _ = discover_host_custom_unit_catalog(asset_base_url="")
            avatar_key_by_cid = {
                str(u.get("char_id") or u.get("id") or ""): str(u.get("avatar_asset_key") or "")
                for u in host_custom_catalog
                if u.get("avatar_asset_key")
            }
        except Exception:
            avatar_key_by_cid = {}
        if avatar_key_by_cid:
            for cand in diy_candidates:
                cid = str(cand.get("char_id") or "")
                ak = avatar_key_by_cid.get(cid, "")
                if ak:
                    cand["avatar_asset_key"] = ak
                    cand["avatar_url"] = f"/api/autochess/pack-asset/{quote(ak, safe='')}"
        preset_operators = cat.get_preset_operators()
        diy_limits = {
            str(k): int(v)
            for k, v in (cat.const_data.diy_char_limit_for_levels or {5: 2, 6: 2}).items()
        }

        default_round_gold = [cat.balance.get_round_gold("mode_single_20", r) for r in range(1, 16)]
        default_difficulty_curve = cat.compute_default_difficulty_curve("mode_single_20")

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

        payload: dict[str, Any] = {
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
            "default_round_gold": default_round_gold,
            "default_difficulty_curve": default_difficulty_curve,
            "default_round_wave_slots": BUILTIN_ROUND_WAVE_SLOTS,
            "presets": AUTOCHESS_PRESETS,
        }
        with self._lock:
            self._catalog_payload_cache[cache_key] = payload
        return payload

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
                    if self._remote is not None and self._remote.get("state") == "playing":
                        self._remote = None
                    self._handle = None

            dedicated_running = bool(
                self._lan_host is not None and self._handle is None and self._meta.get("dedicated_only")
            )
            running = proc_running or dedicated_running
            lobby_open = bool(self._lobby is not None and self._lan_host is None and not running)
            remote_waiting = bool(
                self._remote is not None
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
            lobby_snap = self._lobby.build_lobby_snapshot() if lobby_open and self._lobby is not None else None
            if lobby_snap is not None and isinstance(lobby_snap.get("room_config"), Mapping):
                lob_rc = copy.deepcopy(dict(lobby_snap["room_config"]))
                if isinstance(lob_rc.get("host_custom_units"), list):
                    lob_rc["host_custom_units"] = rewrite_custom_unit_avatar_urls(
                        lob_rc["host_custom_units"],
                        route_prefix="/api/autochess/pack-asset",
                    )
                lobby_snap["room_config"] = lob_rc

            remote_snap = copy.deepcopy(self._remote) if self._remote is not None else None
            if remote_snap is not None:
                remote_snap.pop("token", None)
                if isinstance(remote_snap.get("room_config"), Mapping):
                    rem_rc = copy.deepcopy(dict(remote_snap["room_config"]))
                    if isinstance(rem_rc.get("host_custom_units"), list):
                        rem_rc["host_custom_units"] = rewrite_custom_unit_avatar_urls(
                            rem_rc["host_custom_units"],
                            route_prefix="/api/autochess/remote-asset",
                        )
                    remote_snap["room_config"] = rem_rc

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
                    if lan.public_base_url:
                        join_url = f"{lan.public_base_url}/join-info"
                        status_url = f"{lan.public_base_url}/status"
                    else:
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
                        "room_address": lan.public_room_address,
                        "tcp_address": lan.advertised_tcp_address,
                        "tcp_port": lan.tcp_port,
                        "http_port": lan.http_port,
                        "join_url": join_url,
                        "status_url": status_url,
                        "player_count": len(m.players),
                        "online_count": len(ctrl._online_uid_indices),
                        "loading_ready_count": len(ctrl._loading_ready),
                    }
                audit_tail = ctrl.get_audit_log(20)

            return {
                "ok": True,
                "phase": phase,
                "running": running,
                "pid": pid,
                "exit_code": exit_code,
                "server_address": server_address or (remote_snap.get("tcp_address") if remote_snap else None),
                "lobby": lobby_snap,
                "lan": lan_snap,
                "remote": remote_snap,
                "meta": dict(self._meta),
                "match": match_snap,
                "audit_tail": audit_tail,
            }

    def _stop_remote_locked(self) -> None:
        watcher = self._remote_watcher
        self._remote_watcher = None
        evt = self._remote_stop_evt
        self._remote_stop_evt = None
        if evt is not None:
            evt.set()
        if watcher is not None:
            watcher.stop_event.set()
        rem = self._remote
        self._remote = None
        self._remote_thread = None
        self._pending_remote_start = None
        if rem is not None and rem.get("base_url") and rem.get("uid") and rem.get("token"):
            try:
                self._remote_sync.post_json(
                    f"{rem['base_url']}/lobby/leave",
                    {"uid": rem["uid"], "token": rem["token"]},
                    timeout=3.0,
                )
            except Exception:
                pass

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_remote_locked()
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

    def _build_room_config_snapshot(
        self,
        body: Mapping[str, Any],
        *,
        extra_diy_char_ids: Sequence[str] = (),
        pack_sync: RoomPackSyncHost | None = None,
    ) -> dict[str, Any]:
        version_id = str(body.get("version_id") or "").strip() or None
        mode_id = str(body.get("mode_id") or "mode_multi_abyss").strip()
        stage_id = str(body.get("stage_id") or "act3autochess_m01").strip()
        boss_id = str(body.get("boss_id") or "").strip() or None
        hidden_boss_id = str(body.get("hidden_boss_id") or "").strip() or None
        seed = int(body.get("seed", 42) or 42)
        default_potential_rank = max(0, min(5, int(body.get("default_potential_rank", 5))))
        ban_mode = str(body.get("ban_mode") or "standard").strip().lower()
        ban_seed = int(body.get("ban_seed", seed) or seed)
        ban_group_choice = int(body.get("ban_group_choice", 0) or 0)

        raw_enemy_types = body.get("enemy_types")
        enemy_types = (
            [str(x).strip() for x in raw_enemy_types if str(x).strip()]
            if isinstance(raw_enemy_types, list) and raw_enemy_types
            else []
        )

        raw_pack_ids = body.get("pack_ids")
        explicit_pack_ids: list[str] = []
        seen_explicit: set[str] = set()
        if isinstance(raw_pack_ids, list):
            for x in raw_pack_ids:
                pid = str(x or "").strip()
                if pid and pid not in seen_explicit:
                    seen_explicit.add(pid)
                    explicit_pack_ids.append(pid)

        diy_char_ids = _collect_diy_char_ids(body.get("diy_selections"))
        for cid in extra_diy_char_ids:
            c = str(cid or "").strip()
            if c and c not in diy_char_ids:
                diy_char_ids.append(c)

        raw_ep_rules = body.get("ep_rules")
        ep_rules = dict(raw_ep_rules) if isinstance(raw_ep_rules, Mapping) and raw_ep_rules else None
        raw_rules = body.get("rule_overrides")
        has_inline_rules = isinstance(raw_rules, list) and any(isinstance(r, Mapping) for r in raw_rules)
        raw_client_ov = body.get("client_overrides")
        has_inline_client_ov = isinstance(raw_client_ov, Mapping) and bool(raw_client_ov)

        sync_host = (
            pack_sync
            if pack_sync is not None
            else RoomPackSyncHost(mode="autochess", out_dir=DEFAULT_MERGED_MANIFESTS_DIR)
        )
        pack_snap = sync_host.sync(
            explicit_pack_ids=explicit_pack_ids,
            referenced_unit_ids=diy_char_ids,
            ep_rules=ep_rules,
        )
        resolved_pack_ids = list(pack_snap["pack_ids"])
        pack_summaries = list(pack_snap["pack_summaries"])
        pack_bundle_preview = pack_snap["pack_bundle"]
        extra_pre_lua_preview = str(pack_snap.get("extra_pre_lua") or "")
        assembled_preview = pack_snap.get("assembled")
        catalog_overrides: dict[str, Any] = (
            copy.deepcopy(dict(assembled_preview.autochess_catalog_overrides))
            if assembled_preview is not None and getattr(assembled_preview, "autochess_catalog_overrides", None)
            else {}
        )

        cat = self.get_catalog(version_id=version_id)
        if catalog_overrides:
            cat = cat.with_overrides(catalog_overrides)

        avail_custom_by_cid = {
            str(u.get("char_id") or u.get("id") or ""): u
            for u in sync_host.get_available_custom_units(asset_base_url="")
            if isinstance(u, Mapping) and (u.get("char_id") or u.get("id"))
        }
        host_custom_units: list[dict[str, Any]] = []
        for cand in cat.get_diy_candidates():
            if not cand.get("is_custom_unit"):
                continue
            sanitized = _sanitize_custom_diy_entry(cand)
            if sanitized is not None:
                au = avail_custom_by_cid.get(sanitized["char_id"])
                if au is not None and au.get("avatar_asset_key"):
                    sanitized["avatar_asset_key"] = str(au["avatar_asset_key"])
                    sanitized["avatar_url"] = str(au.get("avatar_url") or "")
                host_custom_units.append(sanitized)

        raw_banned = body.get("banned_bond_ids")
        if isinstance(raw_banned, list):
            banned_bond_ids = [str(b).strip() for b in raw_banned if cat.is_bond_bannable(str(b).strip())]
        elif ban_mode == "standard" and mode_id in cat.modes:
            plan = cat.generate_ban_plan(mode_id, ban_seed, group_choice=ban_group_choice)
            banned_bond_ids = [b for b in plan["banned_bonds"] if cat.is_bond_bannable(b)]
        else:
            banned_bond_ids = []

        raw_sb = body.get("sandbox_overrides")
        sandbox_overrides = dict(raw_sb) if isinstance(raw_sb, Mapping) else {"enabled": False}

        snap_cfg: dict[str, Any] = {
            "version_id": cat.version_id,
            "mode_id": mode_id,
            "stage_id": stage_id,
            "boss_id": boss_id,
            "hidden_boss_id": hidden_boss_id,
            "enemy_types": enemy_types,
            "seed": seed,
            "default_potential_rank": default_potential_rank,
            "ban_mode": ban_mode,
            "ban_seed": ban_seed,
            "ban_group_choice": ban_group_choice,
            "banned_bond_ids": banned_bond_ids,
            "explicit_pack_ids": explicit_pack_ids,
            "pack_ids": resolved_pack_ids,
            "pack_summaries": pack_summaries,
            "ep_rules": ep_rules,
            "sandbox_overrides": sandbox_overrides,
            "catalog_overrides": catalog_overrides,
            "host_custom_units": host_custom_units,
            "has_custom_overrides": bool(has_inline_rules or has_inline_client_ov),
            "pack_bundle_preview": pack_bundle_preview,
        }
        if extra_pre_lua_preview:
            snap_cfg["extra_pre_lua"] = extra_pre_lua_preview
        return snap_cfg

    @staticmethod
    def _clean_diy_list(raw_diy: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_diy, list) or not raw_diy:
            return []
        cleaned: list[dict[str, Any]] = []
        for item in raw_diy:
            if not isinstance(item, Mapping):
                continue
            cid = str(item.get("char_id") or "").strip()
            if not cid:
                continue
            cleaned.append(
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
        return cleaned

    @staticmethod
    def _clean_squad_overrides(raw_sq: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(raw_sq, Mapping):
            return {}
        return {str(k): dict(v) for k, v in raw_sq.items() if isinstance(v, Mapping)}

    def open_lobby(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Open a dynamic 1-4 player LAN lobby syncing full room config/bans/packs to joining teammates."""
        pack_sync = RoomPackSyncHost(mode="autochess", out_dir=DEFAULT_MERGED_MANIFESTS_DIR)
        room_cfg = self._build_room_config_snapshot(body, pack_sync=pack_sync)
        mode_id = str(room_cfg["mode_id"])
        stage_id = str(room_cfg["stage_id"])
        band_id = str(body.get("band_id") or "band_amiya").strip()
        nick_name = str(body.get("nick_name") or "房主").strip() or "房主"
        avatar_type = str(body.get("avatar_type") or "ICON").strip() or "ICON"
        avatar_id = str(body.get("avatar_id") or "").strip()
        dedicated_only = bool(body.get("dedicated_only", False))
        lan_http_port = int(body.get("lan_http_port", 19101) or 0)
        advertise_host = str(body.get("advertise_host") or "").strip() or None
        public_base_url = str(body.get("public_base_url") or "").strip() or None
        host_diy = self._clean_diy_list(body.get("diy_selections"))
        host_sq = self._clean_squad_overrides(body.get("squad_overrides"))

        with self._lock:
            self.stop()

            def _make_lobby(p_http: int) -> AutoChessLanLobby:
                return AutoChessLanLobby(
                    host="0.0.0.0",
                    http_port=p_http,
                    advertise_host=advertise_host,
                    public_base_url=public_base_url,
                    mode_id=mode_id,
                    stage_id=stage_id,
                    band_id=band_id,
                    include_host_seat=not dedicated_only,
                    host_nick_name=nick_name,
                    host_avatar_type=avatar_type,
                    host_avatar_id=avatar_id,
                    host_diy_selections=host_diy,
                    host_squad_overrides=host_sq,
                    room_config=room_cfg,
                    pack_sync=pack_sync,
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

    def update_lobby(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Push updated host room settings (map/bans/seed/packs/loadout) live to lobby members."""
        with self._lock:
            cur_lobby = self._lobby if (self._lobby is not None and self._lan_host is None) else None
            guest_diy_ids: list[str] = []
            if cur_lobby is not None:
                for member in cur_lobby.get_members():
                    if not member.is_host:
                        for cid in _collect_diy_char_ids(member.diy_selections):
                            if cid not in guest_diy_ids:
                                guest_diy_ids.append(cid)
            shared_sync = cur_lobby.pack_sync if cur_lobby is not None else None
        room_cfg = self._build_room_config_snapshot(
            body,
            extra_diy_char_ids=guest_diy_ids,
            pack_sync=shared_sync,
        )
        with self._lock:
            if self._lobby is not None and self._lan_host is None:
                self._lobby.update_room_config(
                    room_cfg,
                    host_nick_name=str(body.get("nick_name") or "").strip() or None,
                    host_band_id=str(body.get("band_id") or "").strip() or None,
                    host_diy_selections=self._clean_diy_list(body.get("diy_selections")),
                    host_squad_overrides=self._clean_squad_overrides(body.get("squad_overrides")),
                )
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
            guest_diy_ids: list[str] = []
            for member in members:
                if not member.is_host:
                    for cid in _collect_diy_char_ids(member.diy_selections):
                        if cid not in guest_diy_ids:
                            guest_diy_ids.append(cid)
            # Refresh host's latest room_config + loadout onto the lobby before starting
            room_cfg = self._build_room_config_snapshot(
                body,
                extra_diy_char_ids=guest_diy_ids,
                pack_sync=self._lobby.pack_sync,
            )
            self._lobby.update_room_config(
                room_cfg,
                host_nick_name=str(body.get("nick_name") or "").strip() or None,
                host_band_id=str(body.get("band_id") or "").strip() or None,
                host_diy_selections=self._clean_diy_list(body.get("diy_selections")),
                host_squad_overrides=self._clean_squad_overrides(body.get("squad_overrides")),
            )
            return self._launch_impl(body, active_lobby=self._lobby, room_config_snapshot=room_cfg)

    # ------------------------------------------------------------------
    # ArkStudio as a Remote LAN Client (Inspect -> Join -> Auto-Sync Packs -> Auto-Launch)
    # ------------------------------------------------------------------

    def get_host_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        clean_key = validate_asset_key(asset_key)
        with self._lock:
            lobby = self._lobby
            lan_host = self._lan_host
        if lan_host is not None:
            served = serve_pack_asset_bytes(clean_key, lan_host.get_pack_assets_map())
            if served is not None:
                return served
        if lobby is not None:
            served = serve_pack_asset_bytes(clean_key, lobby.get_pack_assets_map())
            if served is not None:
                return served
        _, local_avatar_assets = discover_host_custom_unit_catalog(asset_base_url="")
        return serve_pack_asset_bytes(clean_key, local_avatar_assets)

    def get_remote_pack_asset(self, asset_key: str) -> tuple[str, bytes] | None:
        clean_key = validate_asset_key(asset_key)
        with self._lock:
            base_url = (
                str(self._remote["base_url"])
                if (self._remote is not None and self._remote.get("base_url"))
                else self._last_inspected_base_url
            )
        if not base_url:
            return None
        try:
            return self._remote_sync.proxy_asset(base_url, clean_key)
        except FileNotFoundError:
            return None

    def inspect_remote(self, address: str) -> dict[str, Any]:
        """Connect to a remote room/server address and return synced room_config, roster, and pack catalog overlays."""
        insp = self._remote_sync.inspect(address, endpoint="/join-info")
        base_url = str(insp["base_url"])
        info = insp["info"]
        room_cfg = info.get("room_config") if isinstance(info.get("room_config"), Mapping) else {}
        ver_id = str(room_cfg.get("version_id") or info.get("version_id") or "").strip() or None
        requires_trust = bool(insp["requires_pack_trust"])
        pack_fp = str(insp["pack_fingerprint"])
        pack_list = list(insp["pack_summaries"])
        room_address = str(insp["room_address"])

        with self._lock:
            self._last_inspected_base_url = base_url

        diy_candidates_overlay: list[dict[str, Any]] | None = None
        cat_ov = room_cfg.get("catalog_overrides")
        raw_host_custom = room_cfg.get("host_custom_units")
        sanitized_host_custom: list[dict[str, Any]] = []
        if isinstance(raw_host_custom, list):
            for raw_cu in raw_host_custom:
                if isinstance(raw_cu, Mapping):
                    san = _sanitize_custom_diy_entry(raw_cu)
                    if san is not None:
                        sanitized_host_custom.append(san)
        host_custom_units = rewrite_custom_unit_avatar_urls(
            sanitized_host_custom,
            route_prefix="/api/autochess/remote-asset",
        )
        has_cat_ov = isinstance(cat_ov, Mapping) and bool(cat_ov)
        try:
            try:
                cat = self.get_catalog(version_id=ver_id)
            except Exception:
                cat = self.get_catalog(version_id=None)
            if has_cat_ov:
                cat = cat.with_overrides(cat_ov)
            # Strip Guest's own local custom units so Guest can ONLY pick official units or
            # custom units advertised by this remote Host.
            base_candidates = [
                dict(c) for c in cat.get_diy_candidates() if not c.get("is_custom_unit")
            ]
            by_cid: dict[str, dict[str, Any]] = {
                str(c["char_id"]): c for c in base_candidates if c.get("char_id")
            }
            for hu in host_custom_units:
                by_cid[hu["char_id"]] = hu
            merged_cands = list(by_cid.values())
            merged_cands.sort(
                key=lambda x: (
                    not bool(x.get("is_custom_unit")),
                    bool(x.get("is_system_custom")),
                    x["bond_ids"][0] if x.get("bond_ids") else "zzz",
                    str(x.get("name") or ""),
                )
            )
            diy_candidates_overlay = merged_cands
        except Exception:
            diy_candidates_overlay = None

        room_cfg_out = copy.deepcopy(dict(room_cfg))
        room_cfg_out["host_custom_units"] = host_custom_units

        return {
            "ok": True,
            "base_url": base_url,
            "room_address": room_address,
            "phase": str(info.get("phase") or "started"),
            "room_config": room_cfg_out,
            "mode_id": str(room_cfg.get("mode_id") or info.get("mode_id") or "mode_multi_abyss"),
            "stage_id": str(room_cfg.get("stage_id") or info.get("stage_id") or "act3autochess_m01"),
            "version_id": ver_id,
            "members": list(info.get("members") or info.get("players") or ()),
            "max_players": int(info.get("max_players") or 4),
            "pack_summaries": pack_list,
            "requires_pack_trust": requires_trust,
            "pack_fingerprint": pack_fp,
            "diy_candidates_overlay": diy_candidates_overlay,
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
    ) -> tuple[PlayerProcessHandle, Path | None, int]:
        eff_display = _resolve_display(display_override)
        if not headless and not eff_display:
            raise ValueError("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")

        # Sync any host pack assets (SHA-256 verified) + materialize sanitized local C++ manifest
        custom_manifest_path, asset_count = self._remote_sync.sync_bundle(base_url, join_info)
        resolved_pre_lua, _has_raw_script = resolve_remote_pre_lua(join_info)

        spec = BattleSpec(
            stage=str(join_info["level_id"]),
            mode="AUTOCHESS",
            game_tag="autochess",
            stage_type="ACTIVITY",
            operators=list(join_info.get("preload_operators") or ()),
            custom_manifest_path=custom_manifest_path,
            autochess={
                "activity_id": str(join_info.get("activity_id") or "act3autochess"),
                "version_id": str(join_info.get("client_version_id") or join_info.get("version_id") or "V3_1_1"),
                "mode_id": str(join_info["mode_id"]),
                "scene_id": str(join_info["scene_id"]),
                "server_address": str(join_info["tcp_address"]),
                "server_token": str(join_info.get("server_token") or "lan_token"),
                "player_uid": uid,
                "skin_id": str(join_info.get("skin_id") or "ac_n_initial"),
                "enable_multi_player": bool(join_info.get("enable_multi_player", True)),
                "sync_timestamp": int(join_info.get("sync_timestamp") or 1798588800),
                "preload_waves": list(join_info.get("preload_waves") or ()),
                "preload_traps": list(join_info.get("preload_traps") or ()),
                "preload_enemies": list(join_info.get("preload_enemies") or ()),
            },
            pre_lua=resolved_pre_lua,
            seed=int(join_info.get("seed") or 42),
            skip_avg=True,
        )

        slot = self.slot
        run_id = f"autochess_remote_{int(time.time())}_{os.getpid()}"
        run_dir = (self.play_runtime_dir / run_id).resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        runtime_dir = (STATE / "runtimes" / slot).resolve()
        wineprefix = (STATE.parent / "wineprefixes" / slot).resolve()
        records_dir = (STATE / "records").resolve()
        records_dir.mkdir(parents=True, exist_ok=True)

        config_path, _prep_meta, _n2i, _stage_obj = prepare_battle_config(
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
        return handle, custom_manifest_path, asset_count

    def join_remote(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Join a remote room/server lobby (or already-started match) as an ArkStudio client."""
        address = str(body.get("address") or "").strip()
        nick_name = str(body.get("nick_name") or "").strip() or socket.gethostname()
        band_id = str(body.get("band_id") or "band_amiya").strip()
        diy_selections = self._clean_diy_list(body.get("diy_selections"))
        squad_overrides = self._clean_squad_overrides(body.get("squad_overrides"))
        trust_remote_packs = bool(body.get("trust_remote_packs", False))
        trusted_pack_fp = str(body.get("trusted_pack_fingerprint") or "").strip()
        headless = bool(body.get("headless", False))
        raw_dev_port = body.get("dev_port")
        dev_port = int(raw_dev_port) if raw_dev_port else None
        display_override = str(body.get("display") or "").strip() or None

        insp = self._remote_sync.inspect(address, endpoint="/join-info")
        base_url = str(insp["base_url"])
        info = insp["info"]
        room_address = str(insp["room_address"])
        requires_trust, pack_fp, pack_list = self._remote_sync.assert_trust(
            info,
            room_address=room_address,
            trust_remote_packs=trust_remote_packs,
            trusted_pack_fingerprint=trusted_pack_fp,
        )
        eff_trusted_fp = trusted_pack_fp if (trust_remote_packs and trusted_pack_fp) else ""

        with self._lock:
            self.stop()
            self._last_inspected_base_url = base_url

            if info.get("phase") == "lobby":
                joined = self._remote_sync.post_json(
                    f"{base_url}/lobby/join",
                    {
                        "nick_name": nick_name,
                        "band_id": band_id,
                        "diy_selections": diy_selections,
                        "squad_overrides": squad_overrides,
                    },
                )
                if not joined.get("ok"):
                    raise ValueError(
                        f"加入远程房间失败：{self._remote_sync.translate_error(joined.get('error'))}"
                    )

                uid = str(joined["uid"])
                wire_index = int(joined.get("wire_index") or 2)
                token = str(joined.get("token") or "")
                encoded_uid = quote(uid, safe="")
                self._remote = {
                    "state": "waiting",
                    "base_url": base_url,
                    "room_address": room_address,
                    "uid": uid,
                    "wire_index": wire_index,
                    "token": token,
                    "nick_name": str(joined.get("nick_name") or nick_name),
                    "band_id": str(joined.get("band_id") or band_id),
                    "diy_selections": copy.deepcopy(diy_selections),
                    "squad_overrides": copy.deepcopy(squad_overrides),
                    "tcp_address": None,
                    "synced_packs": pack_list,
                    "synced_asset_count": 0,
                    "requires_pack_trust": requires_trust,
                    "pack_fingerprint": pack_fp,
                    "trust_remote_packs": trust_remote_packs,
                    "trusted_pack_fingerprint": eff_trusted_fp,
                    "room_config": dict(info.get("room_config") or {}),
                    "members": list(info.get("members") or ()),
                    "max_players": int(info.get("max_players") or 4),
                    "error": None,
                }

                watcher_box: list[RemoteLobbyWatcher] = []

                def _on_lobby_update(
                    cur: dict[str, Any],
                    cur_req_trust: bool,
                    cur_fp: str,
                    cur_packs: list[dict[str, Any]],
                ) -> None:
                    with self._lock:
                        if self._remote is None or (watcher_box and self._remote_watcher is not watcher_box[0]):
                            return
                        self._remote["room_config"] = dict(cur.get("room_config") or {})
                        self._remote["members"] = list(cur.get("members") or ())
                        self._remote["synced_packs"] = cur_packs
                        self._remote["requires_pack_trust"] = cur_req_trust
                        self._remote["pack_fingerprint"] = cur_fp

                def _on_awaiting_trust(
                    cur: dict[str, Any],
                    cur_fp: str,
                    cur_packs: list[dict[str, Any]],
                ) -> None:
                    with self._lock:
                        if self._remote is None or (watcher_box and self._remote_watcher is not watcher_box[0]):
                            return
                        self._remote["state"] = "awaiting_pack_trust"
                        self._remote["tcp_address"] = str(cur["tcp_address"])
                        self._remote["synced_packs"] = cur_packs
                        self._remote["requires_pack_trust"] = True
                        self._remote["pack_fingerprint"] = cur_fp
                        self._remote["room_config"] = dict(cur.get("room_config") or {})
                        self._pending_remote_start = {
                            "base_url": base_url,
                            "join_info": cur,
                            "uid": uid,
                            "room_address": room_address,
                            "headless": headless,
                            "dev_port": dev_port,
                            "display_override": display_override,
                            "pack_fingerprint": cur_fp,
                        }

                def _on_ready_to_launch(
                    cur: dict[str, Any],
                    _cur_fp: str,
                    _cur_packs: list[dict[str, Any]],
                ) -> None:
                    with self._lock:
                        if watcher_box and self._remote_watcher is not watcher_box[0]:
                            return
                        stop_evt = self._remote_stop_evt
                    self._finish_remote_launch(
                        base_url=base_url,
                        join_info=cur,
                        uid=uid,
                        room_address=room_address,
                        stop_evt=stop_evt,
                        headless=headless,
                        dev_port=dev_port,
                        display_override=display_override,
                    )

                def _on_error(msg: str) -> None:
                    with self._lock:
                        if self._remote is not None and (
                            not watcher_box or self._remote_watcher is watcher_box[0]
                        ):
                            self._remote["state"] = "error"
                            self._remote["error"] = msg

                watcher = self._remote_sync.start_lobby_watcher(
                    poll_url=f"{base_url}/join-info?uid={encoded_uid}",
                    uid=uid,
                    token=token,
                    heartbeat_url=f"{base_url}/lobby/heartbeat",
                    join_info_url=None,
                    trust_remote_packs=trust_remote_packs,
                    trusted_pack_fingerprint=eff_trusted_fp,
                    is_started=lambda cur: cur.get("phase") == "started" and bool(cur.get("tcp_address")),
                    on_lobby_update=_on_lobby_update,
                    on_awaiting_trust=_on_awaiting_trust,
                    on_ready_to_launch=_on_ready_to_launch,
                    on_error=_on_error,
                    poll_interval=1.0,
                    heartbeat_interval=3.0,
                    max_consecutive_errors=4,
                    poll_timeout=5.0,
                    heartbeat_timeout=4.0,
                    thread_name="ark-autochess-remote-watch",
                )
                watcher_box.append(watcher)
                self._remote_watcher = watcher
                self._remote_stop_evt = watcher.stop_event
                return self.status()

            # Joining an already-started room directly (e.g. reconnect or standalone dedicated server)
            players = info.get("players") or []
            offline_players = [
                p for p in players if isinstance(p, Mapping) and not p.get("online") and p.get("uid") is not None
            ]
            if not offline_players:
                raise ValueError("该房间席位已满，暂无空闲位置")
            matched_p = offline_players[0]
            uid = str(matched_p["uid"])
            real_wire_index = int(matched_p.get("wire_index") or (int(matched_p.get("index") or 0) + 1))
            try:
                info = self._remote_sync.get_json(f"{base_url}/join-info?uid={quote(uid, safe='')}")
            except Exception:
                pass
            req_t2, fp2, packs2 = self._remote_sync.assert_trust(
                info,
                room_address=room_address,
                trust_remote_packs=trust_remote_packs,
                trusted_pack_fingerprint=trusted_pack_fp,
            )
            handle, mf_path, asset_cnt = self._spawn_remote_player(
                base_url,
                info,
                uid=uid,
                headless=headless,
                dev_port=dev_port,
                display_override=display_override,
            )
            self._handle = handle
            self._remote = {
                "state": "playing",
                "base_url": base_url,
                "room_address": room_address,
                "uid": uid,
                "wire_index": real_wire_index,
                "token": "",
                "nick_name": nick_name,
                "band_id": band_id,
                "diy_selections": copy.deepcopy(diy_selections),
                "squad_overrides": copy.deepcopy(squad_overrides),
                "tcp_address": str(info.get("tcp_address") or ""),
                "synced_packs": packs2,
                "synced_asset_count": asset_cnt,
                "requires_pack_trust": req_t2,
                "pack_fingerprint": fp2,
                "manifest_path": str(mf_path) if mf_path else None,
                "room_config": dict(info.get("room_config") or {}),
                "members": list(players),
                "max_players": 4,
                "error": None,
            }
            self._meta = {
                "mode_id": str(info.get("mode_id") or "mode_multi_abyss"),
                "stage_id": str(info.get("stage_id") or "act3autochess_m01"),
                "remote_client": True,
                "remote_room": room_address,
                "uid": uid,
                "started_at": time.time(),
            }
            return self.status()

    def _finish_remote_launch(
        self,
        *,
        base_url: str,
        join_info: Mapping[str, Any],
        uid: str,
        room_address: str,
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
            self._remote["tcp_address"] = str(join_info["tcp_address"])
            self._remote["synced_packs"] = cur_packs
            self._remote["pack_fingerprint"] = cur_fp
            self._remote["room_config"] = dict(join_info.get("room_config") or {})
        try:
            handle, mf_path, asset_cnt = self._spawn_remote_player(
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
            return
        with self._lock:
            if stop_evt is not None and stop_evt.is_set():
                try:
                    handle.terminate()
                except Exception:
                    pass
                return
            self._handle = handle
            if self._remote is not None:
                self._remote["state"] = "playing"
                self._remote["synced_asset_count"] = asset_cnt
                self._remote["manifest_path"] = str(mf_path) if mf_path else None
            self._meta = {
                "mode_id": str(join_info.get("mode_id") or "mode_multi_abyss"),
                "stage_id": str(join_info.get("stage_id") or "act3autochess_m01"),
                "remote_client": True,
                "remote_room": room_address,
                "uid": uid,
                "started_at": time.time(),
            }

    def confirm_remote_packs(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Confirm untrusted remote packs after a mid-lobby pack change and proceed to sync & launch."""
        with self._lock:
            pending = self._pending_remote_start
            rem = self._remote
            if pending is None or rem is None or rem.get("state") != "awaiting_pack_trust":
                raise ValueError("当前没有等待确认扩展包的远程对局")
            req_fp = str(body.get("trusted_pack_fingerprint") or "").strip()
            expected_fp = str(pending.get("pack_fingerprint") or "").strip()
            if not req_fp or req_fp != expected_fp:
                raise ValueError("服务端扩展包清单已变动或缺少有效指纹，请重新确认后再继续")
            self._pending_remote_start = None
            stop_evt = self._remote_stop_evt
            rem["trust_remote_packs"] = True
            rem["trusted_pack_fingerprint"] = req_fp
            rem["state"] = "syncing"

        t = threading.Thread(
            target=self._finish_remote_launch,
            kwargs={
                "base_url": str(pending["base_url"]),
                "join_info": pending["join_info"],
                "uid": str(pending["uid"]),
                "room_address": str(pending["room_address"]),
                "stop_evt": stop_evt,
                "headless": bool(pending.get("headless", False)),
                "dev_port": pending.get("dev_port"),
                "display_override": pending.get("display_override"),
            },
            name="ark-autochess-remote-confirm-launch",
            daemon=True,
        )
        self._remote_thread = t
        t.start()
        return self.status()

    def update_remote_loadout(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Update this remote client's own band / DIY / preset skill overrides while waiting in host lobby."""
        with self._lock:
            rem = self._remote
            if rem is None or rem.get("state") != "waiting":
                return self.status()
            prev_diy = copy.deepcopy(rem.get("diy_selections") or [])
            prev_sq = copy.deepcopy(rem.get("squad_overrides") or {})
            prev_nick = rem.get("nick_name")
            prev_band = rem.get("band_id")
            cleaned_diy = self._clean_diy_list(body.get("diy_selections"))
            cleaned_sq = self._clean_squad_overrides(body.get("squad_overrides"))
            rem["diy_selections"] = copy.deepcopy(cleaned_diy)
            rem["squad_overrides"] = copy.deepcopy(cleaned_sq)
            payload: dict[str, Any] = {
                "uid": rem["uid"],
                "token": rem["token"],
                "diy_selections": cleaned_diy,
                "squad_overrides": cleaned_sq,
            }
            if body.get("nick_name"):
                payload["nick_name"] = str(body["nick_name"]).strip()
                rem["nick_name"] = payload["nick_name"]
            if body.get("band_id"):
                payload["band_id"] = str(body["band_id"]).strip()
                rem["band_id"] = payload["band_id"]
            base_url = str(rem["base_url"])
        resp: dict[str, Any] | None = None
        try:
            resp = self._remote_sync.post_json(f"{base_url}/lobby/heartbeat", payload, timeout=4.0)
        except Exception:
            resp = None
        if isinstance(resp, Mapping) and resp.get("ok") is False:
            with self._lock:
                if self._remote is not None:
                    self._remote["diy_selections"] = prev_diy
                    self._remote["squad_overrides"] = prev_sq
                    self._remote["nick_name"] = prev_nick
                    self._remote["band_id"] = prev_band
            raise ValueError(self._remote_sync.translate_error(resp.get("error")))
        return self.status()

    def leave_remote(self) -> dict[str, Any]:
        return self.stop()

    def launch(self, body: Mapping[str, Any]) -> dict[str, Any]:
        return self._launch_impl(body, active_lobby=None)

    def _launch_impl(
        self,
        body: Mapping[str, Any],
        *,
        active_lobby: AutoChessLanLobby | None,
        room_config_snapshot: Mapping[str, Any] | None = None,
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
        explicit_pack_ids: list[str] = (
            [str(x).strip() for x in raw_pack_ids if str(x).strip()]
            if isinstance(raw_pack_ids, list)
            else []
        )
        all_diy_char_ids = _collect_diy_char_ids(body.get("diy_selections"), lobby=active_lobby)
        pack_ids = _merge_pack_ids_with_implicit_diy(explicit_pack_ids, all_diy_char_ids)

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
        avatar_types: tuple[str, ...] | None = None
        avatar_ids: tuple[str, ...] | None = None
        diy_for_lan: Any = diy_selections
        squad_by_player: dict[int, dict[str, dict[str, Any]]] | None = None
        if active_lobby is not None:
            members = active_lobby.get_members()
            if not members:
                raise ValueError("当前房间暂无已加入的玩家，请等待至少 1 名队友加入")
            player_count = len(members)
            player_uids = tuple(m.uid for m in members)
            nick_names = tuple(m.nick_name for m in members)
            avatar_types = tuple(m.avatar_type for m in members)
            avatar_ids = tuple(m.resolved_avatar_id(i) for i, m in enumerate(members))
            band_ids = tuple(
                m.band_id if m.band_id in catalog.bands else band_id
                for m in members
            )
            diy_by_p: dict[int, list[dict[str, Any]]] = {}
            sq_by_p: dict[int, dict[str, dict[str, Any]]] = {}
            for m_idx, m in enumerate(members):
                m_diy = diy_selections if (m.is_host and diy_selections) else m.diy_selections
                if m_diy:
                    diy_by_p[m_idx] = list(m_diy)
                m_sq = squad_overrides if (m.is_host and squad_overrides) else m.squad_overrides
                if m_sq:
                    sq_by_p[m_idx] = dict(m_sq)
            diy_for_lan = diy_by_p or None
            squad_by_player = sq_by_p or None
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
                advertise_host = str(body.get("advertise_host") or "").strip() or (
                    active_lobby.advertise_host if active_lobby is not None else None
                )
                raw_adv_tcp = body.get("advertise_tcp_port")
                advertise_tcp_port = int(raw_adv_tcp) if raw_adv_tcp else None
                public_base_url = str(body.get("public_base_url") or "").strip() or (
                    active_lobby.public_base_url if active_lobby is not None else None
                )

                def _make_lan_host(p_tcp: int, p_http: int | None) -> AutoChessLanHost:
                    return AutoChessLanHost(
                        host="0.0.0.0",
                        port=p_tcp,
                        http_port=p_http,
                        advertise_host=advertise_host,
                        advertise_tcp_port=advertise_tcp_port,
                        public_base_url=public_base_url,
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
                        avatar_types=avatar_types,
                        avatar_ids=avatar_ids,
                        banned_bond_ids=banned_bond_ids,
                        diy_selections=diy_for_lan,
                        squad_overrides=squad_overrides,
                        squad_overrides_by_player=squad_by_player,
                        default_potential_rank=default_potential_rank,
                        enemy_types=enemy_types,
                        balance_overrides=eff_balance_overrides or None,
                        rule_overrides=eff_rule_overrides,
                        client_overrides=eff_client_overrides,
                        pack_ids=pack_ids,
                        catalog=catalog,
                        assembled=assembled,
                        room_config=room_config_snapshot,
                        pack_sync=active_lobby.pack_sync if active_lobby is not None else None,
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
                    headless_launch = bool(body.get("headless", False))
                    raw_dev_port = body.get("dev_port")
                    dev_port_launch = int(raw_dev_port) if raw_dev_port else None
                    handle = runner.spawn_player(
                        PlayerLaunchSpec(
                            wineprefix=wineprefix,
                            runtime_dir=runtime_dir,
                            config_path=config_path,
                            records_dir=records_dir,
                            unity_log=unity_log,
                            wine_log=wine_log,
                            headless=headless_launch,
                            offscreen_gpu=False,
                            window_size=self.window_size,
                            renderer="vulkan",
                            pause_on_start=False,
                            display=None if (headless_launch or sys.platform in ("darwin", "win32")) else eff_display,
                            use_xvfb=False,
                            use_virtual_desktop=False,
                            software_gl=False,
                            dev_port=dev_port_launch,
                            slot=self.slot,
                            state_dir=STATE,
                            detached=True,
                        )
                    )
            except Exception:
                if active_lobby is not None:
                    # Detach failed host but keep lobby open or close cleanly
                    active_lobby._lan_host = None
                    active_lobby.pack_sync.unfreeze()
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
        env_slot = os.environ.get("ARK_AUTOCHESS_SLOT", "").strip()
        port = int(getattr(state, "port", 8766) or 8766)
        slot = env_slot or ("ac_play" if port == 8766 else f"ac_play_{port}")
        mgr = AutoChessWebManager(slot=slot)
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
    if path.startswith("/api/autochess/pack-asset/"):
        key = unquote(path[len("/api/autochess/pack-asset/") :]).strip("/")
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
    if path.startswith("/api/autochess/remote-asset/"):
        key = unquote(path[len("/api/autochess/remote-asset/") :]).strip("/")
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


def handle_autochess_post(handler: Any, state: Any, path: str, body: Mapping[str, Any]) -> bool:
    if path == "/api/autochess/stop":
        handler._send_json(_ensure_manager(state).stop())
        return True
    if path == "/api/autochess/lobby/open":
        try:
            res = _ensure_manager(state).open_lobby(body)
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/lobby/update":
        try:
            res = _ensure_manager(state).update_lobby(body)
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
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
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/remote/inspect":
        try:
            res = _ensure_manager(state).inspect_remote(str(body.get("address") or ""))
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/remote/join":
        _release_preview_worker(state)
        try:
            res = _ensure_manager(state).join_remote(body)
        except PackTrustRequiredError as exc:
            handler._send_json(exc.to_payload(), HTTPStatus.FORBIDDEN)
            return True
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/remote/update":
        try:
            res = _ensure_manager(state).update_remote_loadout(body)
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/remote/confirm-packs":
        try:
            res = _ensure_manager(state).confirm_remote_packs(body)
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    if path == "/api/autochess/remote/leave":
        handler._send_json(_ensure_manager(state).leave_remote())
        return True
    if path == "/api/autochess/launch":
        if not bool(body.get("dry_run", False)):
            _release_preview_worker(state)
        try:
            res = _ensure_manager(state).launch(body)
        except (ValueError, TypeError, OverflowError, OSError, AutoChessCatalogError, PackResolutionError) as exc:
            handler._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return True
        handler._send_json(res)
        return True
    return False
