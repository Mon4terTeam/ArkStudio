"""Interactive playable ``ArkStudioPlayer`` session launcher for custom projects, official stages, and Crisis Contracts."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import copy
import inspect
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

from map_editor._paths import (
    DEFAULT_MERGED_MANIFESTS_DIR,
    DEFAULT_PLAY_RUNTIME_DIR,
    REPO_ROOT,
    ensure_sys_paths,
    rel_to_repo,
    resolve_repo_manifest_path,
)
from map_editor.catalogs.affixes import compile_crisis_contracts
from map_editor.catalogs.custom_units import list_custom_operators
from map_editor.catalogs.official_game import list_official_operators
from map_editor.project.models import CompiledProject, normalize_scene_name

ensure_sys_paths()

from arkbattle.client_tables import (  # noqa: E402
    STATE,
    load_roguelike_stages,
    load_stage_index,
)
from arkbattle.packs import (  # noqa: E402
    AssembledLaunch,
    AssemblyRequest,
    LaunchAssembler,
    PackRegistry,
)
from arkbattle.prepare import BattleSpec, prepare_battle_config  # noqa: E402
from arkbattle.remote_packs import (  # noqa: E402
    discover_custom_operator_units,
    resolve_implicit_unit_pack_refs,
)
from arkbattle.sandbox import resolve_stage_spec  # noqa: E402
from arkbattle.wine_runner import (  # noqa: E402
    PlayerLaunchSpec,
    PlayerProcessHandle,
    WinePlayerRunner,
)
from custom_map_kit.runtime_helpers import EMPTY_BATTLE_SCENE  # noqa: E402

MAX_SQUAD_SIZE = 12
VALID_PLAY_TARGETS: frozenset[str] = frozenset({"project", "official", "crisis"})


def assemble_play_packs(
    manifest_paths: Sequence[str | Path],
    out_dir: Path = DEFAULT_MERGED_MANIFESTS_DIR,
    *,
    pack_refs: Sequence[str] = (),
    mode: str = "standard",
    selected_operator_skills: Mapping[str, int] | None = None,
    only_operator_ids: set[str] | None = None,
    inline_ep_rules: Mapping[str, Any] | None = None,
) -> AssembledLaunch:
    """Validate explicit manifests & pack IDs, resolve DAG dependencies, and materialize via ``LaunchAssembler``."""
    resolved_refs: list[str | Path] = []
    seen_paths: set[Path] = set()
    for raw in manifest_paths:
        if raw is None or not str(raw).strip():
            continue
        rp = resolve_repo_manifest_path(raw)
        if rp not in seen_paths:
            seen_paths.add(rp)
            resolved_refs.append(rp)
    for pid in pack_refs:
        s = str(pid or "").strip()
        if s and s not in resolved_refs:
            resolved_refs.append(s)

    assembler = LaunchAssembler(PackRegistry.default())
    return assembler.assemble(
        AssemblyRequest(
            mode=mode,
            pack_refs=resolved_refs,
            only_operator_ids=only_operator_ids,
            selected_operator_skills=selected_operator_skills,
            inline_ep_rules=inline_ep_rules,
            out_dir=Path(out_dir).resolve(),
            validate_assets=True,
        )
    )


def merge_explicit_manifests(
    manifest_paths: Sequence[str | Path],
    out_dir: Path = DEFAULT_MERGED_MANIFESTS_DIR,
    *,
    selected_operator_skills: Mapping[str, int] | None = None,
    only_operator_ids: set[str] | None = None,
) -> Path | None:
    """Validate workspace containment, resolve pack dependencies, and materialize merged manifest."""
    if not any(raw is not None and str(raw).strip() for raw in manifest_paths):
        return None
    assembled = assemble_play_packs(
        manifest_paths,
        out_dir=out_dir,
        selected_operator_skills=selected_operator_skills,
        only_operator_ids=only_operator_ids,
    )
    if not assembled.ok:
        raise ValueError("; ".join(assembled.error_messages))
    return assembled.merged_manifest_path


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


def _normalize_play_difficulty(difficulty: str | None) -> str:
    d = str(difficulty or "NORMAL").strip().upper()
    if d in ("CHALLENGE", "HARD"):
        return "FOUR_STAR"
    if d not in ("NORMAL", "FOUR_STAR"):
        raise ValueError(f"不支持的难度模式: {difficulty!r}（仅支持 NORMAL 或 FOUR_STAR）")
    return d


def _normalize_play_target(target: str | None) -> str:
    t = str(target or "project").strip().lower()
    if t not in VALID_PLAY_TARGETS:
        raise ValueError(f"不支持的启动目标: {target!r}（仅支持 project / official / crisis）")
    return t


def _resolve_official_stage(stage_id: str | None, *, difficulty: str) -> tuple[dict[str, Any], str]:
    """Resolve an official stage (code, stageId, levelId, or IS roguelike stageId) for ``BattleSpec``."""
    raw = str(stage_id or "").strip()
    if not raw:
        raise ValueError("官方关卡模式缺少 stage_id")
    stages_idx = load_stage_index(STATE)
    try:
        resolved = resolve_stage_spec(stages_idx, raw, challenge=(difficulty == "FOUR_STAR"))
        battle_stage_arg = (
            str(resolved["stageId"]) if str(resolved["stageId"]) in stages_idx else str(resolved["levelId"])
        )
        return resolved, battle_stage_arg
    except ValueError as orig_exc:
        rl_stages = load_roguelike_stages(STATE)
        raw_low = raw.lower()
        found_rl: Mapping[str, Any] | None = rl_stages.get(raw)
        if found_rl is None:
            for rsid, rrow in rl_stages.items():
                if rsid.lower() == raw_low or str(rrow.get("levelId") or "").lower() == raw_low:
                    found_rl = rrow
                    break
        if found_rl is None or not found_rl.get("levelId"):
            raise orig_exc
        rl_lid = str(found_rl["levelId"])
        resolved = {
            "stageId": str(found_rl.get("stageId") or raw),
            "levelId": rl_lid,
            "code": str(found_rl.get("code") or raw),
            "name": str(found_rl.get("name") or raw),
            "difficulty": 2 if difficulty == "FOUR_STAR" else 1,
            "difficultyName": difficulty,
        }
        return resolved, rl_lid


def _invoke_compile_project(
    compile_project_fn: Callable[..., CompiledProject],
    project: Mapping[str, Any],
    *,
    difficulty: str,
    selected_affix_ids: Sequence[str] | None,
) -> CompiledProject:
    sig = inspect.signature(compile_project_fn)
    has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs: dict[str, Any] = {}
    if has_varkw or "difficulty" in sig.parameters:
        kwargs["difficulty"] = difficulty
    if has_varkw or "selected_affix_ids" in sig.parameters:
        kwargs["selected_affix_ids"] = selected_affix_ids
    return compile_project_fn(project, **kwargs)


class PlaySessionLauncher:
    """Validates and launches an interactive playable ``ArkStudioPlayer`` session."""

    def __init__(
        self,
        *,
        slot: str = "editor_play",
        merged_manifests_dir: Path = DEFAULT_MERGED_MANIFESTS_DIR,
        play_runtime_dir: Path = DEFAULT_PLAY_RUNTIME_DIR,
        window_size: tuple[int, int] = (1280, 720),
    ) -> None:
        self.slot = str(slot).strip() or "editor_play"
        self.merged_manifests_dir = Path(merged_manifests_dir).resolve()
        self.play_runtime_dir = Path(play_runtime_dir).resolve()
        self.window_size = (int(window_size[0]), int(window_size[1]))

        self._lock = threading.RLock()
        self._handle: PlayerProcessHandle | None = None
        self._state: dict[str, Any] = {
            "running": False,
            "mode": None,
            "target": None,
            "difficulty": None,
            "active_affix_count": 0,
            "total_score": 0.0,
            "pid": None,
            "display": None,
            "stage": None,
            "operators": None,
            "manifests": None,
            "started_at": None,
            "exit_code": None,
            "error": None,
            "unity_log": None,
        }

    def _refresh_handle_locked(self) -> None:
        if self._handle is None:
            return
        rc = self._handle.poll()
        if rc is not None:
            self._state["running"] = False
            self._state["exit_code"] = int(rc)
            self._handle = None

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._refresh_handle_locked()
            snap = copy.deepcopy(self._state)
            snap["display_available"] = (
                True if sys.platform in ("darwin", "win32") else bool(os.environ.get("DISPLAY"))
            )
            snap["env_display"] = os.environ.get("DISPLAY") or (
                "windows-native"
                if sys.platform == "win32"
                else ("macos-metal" if sys.platform == "darwin" else None)
            )
            return snap

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._refresh_handle_locked()
            if self._handle is not None:
                self._handle.terminate(wait_timeout=0.05)
                self._handle = None
            self._state["running"] = False
            self._state["pid"] = None
            return self.status()

    @staticmethod
    def _resolve_display(display_override: str | None) -> str | None:
        if display_override is not None:
            return str(display_override).strip() or None
        return str(os.environ.get("DISPLAY") or "").strip() or (
            "windows-native"
            if sys.platform == "win32"
            else ("macos-metal" if sys.platform == "darwin" else None)
        )

    def _prepare_squad_and_manifests(
        self,
        *,
        squad: Sequence[Mapping[str, Any]],
        extra_manifest_paths: Sequence[str],
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        mode: str = "standard",
        warnings: list[str],
        errors: list[str],
    ) -> tuple[
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[str],
        list[str],
        list[str],
        AssembledLaunch | None,
    ]:
        official_index = {op["id"]: op for op in list_official_operators()}
        custom_entries = list_custom_operators()
        custom_by_key = {(c["id"], c["manifest_path"]): c for c in custom_entries}
        custom_by_id: dict[str, dict[str, Any]] = {}
        for c in custom_entries:
            custom_by_id.setdefault(c["id"], c)

        if len(squad) == 0:
            errors.append("编队为空，请至少选择 1 名干员")
        if len(squad) > MAX_SQUAD_SIZE:
            errors.append(f"编队人数超过上限（最多 {MAX_SQUAD_SIZE} 名，当前 {len(squad)} 名）")

        official_ops: list[dict[str, Any]] = []
        custom_ops: list[dict[str, Any]] = []
        squad_manifest_rels: list[str] = []
        implicit_unit_pack_ids: list[str] = []
        registered_units_by_id: dict[str, dict[str, Any]] = {
            str(u["char_id"]): u for u in discover_custom_operator_units() if u.get("char_id")
        }
        seen_op_ids: set[str] = set()
        selected_custom_skills: dict[str, int] = {}

        for raw_slot in squad[:MAX_SQUAD_SIZE]:
            if not isinstance(raw_slot, Mapping):
                continue
            op_id = str(raw_slot.get("id") or "").strip()
            if not op_id:
                continue
            if op_id in seen_op_ids:
                warnings.append(f"已忽略重复干员: {op_id}")
                continue
            seen_op_ids.add(op_id)

            raw_skill_slot = raw_slot.get("skill_slot", raw_slot.get("skillSlot", 1))
            try:
                skill_slot = max(1, min(3, int(raw_skill_slot)))
            except (TypeError, ValueError):
                skill_slot = 1

            is_custom = bool(raw_slot.get("is_custom", False)) or bool(raw_slot.get("manifest_path"))
            if not is_custom and op_id not in official_index:
                if resolve_implicit_unit_pack_refs([op_id]):
                    is_custom = True

            if is_custom:
                mf_rel = str(raw_slot.get("manifest_path") or "").strip()
                if mf_rel:
                    try:
                        mf_abs = resolve_repo_manifest_path(mf_rel)
                        mf_norm_rel = rel_to_repo(mf_abs)
                    except (FileNotFoundError, PermissionError, ValueError) as exc:
                        errors.append(f"自定义干员 {op_id} 清单无效: {exc}")
                        continue

                    meta = custom_by_key.get((op_id, mf_norm_rel)) or custom_by_id.get(op_id)
                    if meta is None:
                        mf_doc = json.loads(mf_abs.read_text(encoding="utf-8"))
                        mf_ops = list(mf_doc.get("operators") or []) + list(mf_doc.get("characters") or [])
                        found = next((o for o in mf_ops if isinstance(o, Mapping) and o.get("id") == op_id), None)
                        if found is None:
                            errors.append(f"清单 {mf_norm_rel} 中未找到自定义干员 {op_id}")
                            continue
                        op_name = str(found.get("name") or op_id)
                    else:
                        op_name = str(meta.get("name") or op_id)

                    if mf_norm_rel not in squad_manifest_rels:
                        squad_manifest_rels.append(mf_norm_rel)
                    selected_custom_skills[op_id] = skill_slot
                    custom_ops.append(
                        {
                            "id": op_id,
                            "name": op_name,
                            "skill_slot": skill_slot,
                            "manifest_path": mf_norm_rel,
                        }
                    )
                else:
                    implicit_pids = resolve_implicit_unit_pack_refs([op_id])
                    if not implicit_pids:
                        errors.append(f"自定义干员 {op_id} 未在扩展包注册且缺少显式 manifest_path")
                        continue
                    unit_pid = implicit_pids[0]
                    if unit_pid not in implicit_unit_pack_ids:
                        implicit_unit_pack_ids.append(unit_pid)
                    reg_meta = registered_units_by_id.get(op_id) or custom_by_id.get(op_id)
                    op_name = str(reg_meta.get("name") or op_id) if isinstance(reg_meta, Mapping) else op_id
                    selected_custom_skills[op_id] = skill_slot
                    custom_ops.append(
                        {
                            "id": op_id,
                            "name": op_name,
                            "skill_slot": skill_slot,
                            "pack_id": unit_pid,
                            "manifest_path": None,
                        }
                    )
            else:
                meta = official_index.get(op_id)
                if meta is None:
                    errors.append(f"未知官方干员: {op_id}")
                    continue
                max_ev = int(meta.get("max_evolve", 2))
                max_lv = int(meta.get("max_level", 90))
                try:
                    ev = max(0, min(max_ev, int(raw_slot.get("evolve", raw_slot.get("phase", max_ev)))))
                except (TypeError, ValueError):
                    ev = max_ev
                try:
                    lv = max(1, min(max_lv, int(raw_slot.get("level", max_lv))))
                except (TypeError, ValueError):
                    lv = max_lv
                skills_list = meta.get("skills") or []
                if skills_list:
                    eff_slot = max(1, min(len(skills_list), skill_slot))
                    skill_index = eff_slot - 1
                else:
                    eff_slot = 0
                    skill_index = -1

                default_skill_lv = 10 if (skill_index >= 0 and ev >= 2) else (7 if skill_index >= 0 else 1)
                raw_skill_lv = raw_slot.get("skill_level", raw_slot.get("skillLevel"))
                try:
                    eff_skill_lv = (
                        max(1, min(10, int(raw_skill_lv))) if raw_skill_lv is not None else default_skill_lv
                    )
                except (TypeError, ValueError):
                    eff_skill_lv = default_skill_lv

                mod_id = str(raw_slot.get("module_id") or "").strip() or None
                raw_mod_lv = raw_slot.get("module_level", 3)
                try:
                    mod_lv = max(1, min(3, int(raw_mod_lv)))
                except (TypeError, ValueError):
                    mod_lv = 3

                avail_modules = {m["id"]: m for m in (meta.get("modules") or []) if isinstance(m, Mapping) and m.get("id")}
                if mod_id:
                    if avail_modules and mod_id not in avail_modules:
                        errors.append(f"干员 {meta['name']} ({op_id}) 不支持模组 {mod_id}")
                        continue
                    mod_meta = avail_modules.get(mod_id)
                    if mod_meta is not None:
                        mod_lv = max(1, min(int(mod_meta.get("max_level") or 3), mod_lv))
                        req_phase = int(mod_meta.get("unlock_phase") or 2)
                        req_level = int(mod_meta.get("unlock_level") or 0)
                        if ev < req_phase or (ev == req_phase and lv < req_level):
                            warnings.append(
                                f"干员 {meta['name']} 当前为 E{ev} Lv{lv}，低于模组「{mod_meta['name']}」解锁要求（E{req_phase} Lv{req_level}），模组特性/天赋可能不会生效"
                            )

                raw_pot_rank = raw_slot.get("potential_rank")
                raw_pot = raw_slot.get("potential")
                max_pot = max(1, min(6, int(meta.get("max_potential") or 6)))
                if raw_pot_rank is not None:
                    try:
                        pot_rank = max(0, min(max_pot - 1, int(raw_pot_rank)))
                    except (TypeError, ValueError):
                        pot_rank = 0
                elif raw_pot is not None:
                    try:
                        pot_rank = max(0, min(max_pot - 1, int(raw_pot) - 1))
                    except (TypeError, ValueError):
                        pot_rank = 0
                else:
                    pot_rank = 0

                raw_favor_phase = raw_slot.get("favor_battle_phase")
                raw_favor_pct = raw_slot.get("favor_percent")
                if raw_favor_phase is not None:
                    try:
                        favor_phase = max(0, min(100, int(raw_favor_phase)))
                    except (TypeError, ValueError):
                        favor_phase = 50
                elif raw_favor_pct is not None:
                    try:
                        favor_phase = max(0, min(200, int(raw_favor_pct))) // 2
                    except (TypeError, ValueError):
                        favor_phase = 50
                else:
                    # Default to 100% trust (battle_phase=50) matching standard player roster.
                    favor_phase = 50

                avail_masters = {
                    m["id"]: m for m in (meta.get("battle_masters") or []) if isinstance(m, Mapping) and m.get("id")
                }
                raw_bms = raw_slot.get("battle_masters")
                parsed_bms: list[dict[str, Any]] = []
                if isinstance(raw_bms, Mapping):
                    items_iter = [(str(k), v) for k, v in raw_bms.items()]
                elif isinstance(raw_bms, list):
                    items_iter = [
                        (str(r.get("id") or ""), r.get("level", 0))
                        for r in raw_bms
                        if isinstance(r, Mapping)
                    ]
                else:
                    items_iter = []
                for bm_id, bm_raw_lv in items_iter:
                    bm_id = bm_id.strip()
                    try:
                        bm_lv = int(bm_raw_lv or 0)
                    except (TypeError, ValueError):
                        bm_lv = 0
                    if not bm_id or bm_lv <= 0:
                        continue
                    if avail_masters and bm_id not in avail_masters:
                        errors.append(f"干员 {meta['name']} ({op_id}) 不支持战斗精通 {bm_id}")
                        continue
                    max_bm_lv = int((avail_masters.get(bm_id) or {}).get("max_level") or 3)
                    parsed_bms.append({"id": bm_id, "level": max(1, min(max_bm_lv, bm_lv))})

                op_record: dict[str, Any] = {
                    "id": op_id,
                    "name": meta["name"],
                    "phase": ev,
                    "level": lv,
                    "potential_rank": pot_rank,
                    "favor_battle_phase": favor_phase,
                    "skill_slot": eff_slot,
                    "skill_index": skill_index,
                    "skill_level": eff_skill_lv,
                }
                if mod_id:
                    op_record["module"] = {"id": mod_id, "level": mod_lv}
                if parsed_bms:
                    op_record["battle_masters"] = parsed_bms
                official_ops.append(op_record)

        # Explicit project/caller manifests (zero implicit scanning)
        project_manifest_rels: list[str] = []
        for pm in extra_manifest_paths:
            s = str(pm or "").strip()
            if not s:
                continue
            try:
                p_rel = rel_to_repo(resolve_repo_manifest_path(s))
                if p_rel not in project_manifest_rels:
                    project_manifest_rels.append(p_rel)
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                errors.append(f"关卡自定义清单无效 ({s}): {exc}")

        combined_manifest_rels: list[str] = []
        for rel in project_manifest_rels + squad_manifest_rels:
            if rel not in combined_manifest_rels:
                combined_manifest_rels.append(rel)

        assembled: AssembledLaunch | None = None
        clean_pack_ids: list[str] = []
        seen_pack_ids: set[str] = set()
        for raw_pid in (*pack_ids, *implicit_unit_pack_ids):
            pid = str(raw_pid or "").strip()
            if pid and pid not in seen_pack_ids:
                seen_pack_ids.add(pid)
                clean_pack_ids.append(pid)
        clean_ep_rules = dict(ep_rules) if isinstance(ep_rules, Mapping) and ep_rules else None
        if (combined_manifest_rels or clean_pack_ids or clean_ep_rules) and not errors:
            try:
                only_ops: set[str] | None = {c["id"] for c in custom_ops} if squad else None
                assembled = assemble_play_packs(
                    combined_manifest_rels,
                    out_dir=self.merged_manifests_dir,
                    pack_refs=clean_pack_ids,
                    mode=mode,
                    selected_operator_skills=selected_custom_skills or None,
                    only_operator_ids=only_ops,
                    inline_ep_rules=clean_ep_rules,
                )
                warnings.extend(assembled.warning_messages)
                if not assembled.ok:
                    errors.extend(assembled.error_messages)
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                errors.append(f"装配扩展包与清单失败: {exc}")

        return (
            official_ops,
            custom_ops,
            project_manifest_rels,
            squad_manifest_rels,
            combined_manifest_rels,
            assembled,
        )

    def _prepare_plan(
        self,
        *,
        project: Mapping[str, Any],
        squad: Sequence[Mapping[str, Any]],
        project_custom_manifests: Sequence[str],
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        compile_project_fn: Callable[..., CompiledProject],
        mode: str,
        display_override: str | None = None,
        difficulty: str = "NORMAL",
        selected_affix_ids: Sequence[str] | None = None,
    ) -> tuple[dict[str, Any], CompiledProject, AssembledLaunch | None]:
        errors: list[str] = []
        warnings: list[str] = []

        eff_difficulty = _normalize_play_difficulty(difficulty)
        compiled = _invoke_compile_project(
            compile_project_fn,
            project,
            difficulty=eff_difficulty,
            selected_affix_ids=selected_affix_ids,
        )
        if not isinstance(compiled, CompiledProject):
            raise TypeError(
                f"compile_project_fn must return CompiledProject, got {type(compiled).__name__}"
            )
        if compiled.errors:
            raise ValueError("; ".join(compiled.errors))
        warnings.extend(compiled.warnings)

        (
            official_ops,
            custom_ops,
            project_manifest_rels,
            squad_manifest_rels,
            combined_manifest_rels,
            assembled,
        ) = self._prepare_squad_and_manifests(
            squad=squad,
            extra_manifest_paths=(*compiled.manifest_paths, *project_custom_manifests),
            pack_ids=pack_ids,
            ep_rules=ep_rules,
            mode="standard",
            warnings=warnings,
            errors=errors,
        )
        merged_path = assembled.merged_manifest_path if assembled is not None else None

        proj_name = str(project.get("name") or "untitled").strip() or "untitled"
        mat = (compiled.level_doc.get("mapData") or {}).get("map") or []
        height = len(mat) if mat else int(project.get("height", 8) or 8)
        width = len(mat[0]) if (mat and mat[0]) else int(project.get("width", 12) or 12)
        scene_name = _resolve_scene_name_for_project(project, compiled.map_config, compiled=compiled)
        eff_display = self._resolve_display(display_override)

        plan: dict[str, Any] = {
            "ok": len(errors) == 0,
            "mode": mode,
            "target": "project",
            "difficulty": eff_difficulty,
            "active_affix_count": compiled.active_affix_count,
            "total_score": compiled.total_score,
            "rune_package_count": len(compiled.rune_packages),
            "stage": {
                "name": proj_name,
                "width": width,
                "height": height,
                "theme_id": str(project.get("theme_id") or ""),
                "scene_name": scene_name,
                "use_native_scene": bool(compiled.use_native_scene),
            },
            "operators": {
                "total": len(official_ops) + len(custom_ops),
                "official": official_ops,
                "custom": custom_ops,
            },
            "manifests": {
                "project": project_manifest_rels,
                "squad": squad_manifest_rels,
                "all_explicit": combined_manifest_rels,
                "merged_path": str(merged_path) if merged_path is not None else None,
                "merged_rel_path": rel_to_repo(merged_path) if merged_path is not None else None,
            },
            "mount_plan": assembled.summary(repo_root=REPO_ROOT) if assembled is not None else None,
            "display_available": eff_display is not None,
            "display": eff_display,
            "warnings": warnings,
            "errors": errors,
        }
        return plan, compiled, assembled

    def _prepare_official_plan(
        self,
        *,
        stage_id: str | None,
        squad: Sequence[Mapping[str, Any]],
        project_custom_manifests: Sequence[str],
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        mode: str,
        display_override: str | None = None,
        difficulty: str = "NORMAL",
    ) -> tuple[dict[str, Any], str, AssembledLaunch | None]:
        errors: list[str] = []
        warnings: list[str] = []

        eff_difficulty = _normalize_play_difficulty(difficulty)
        resolved, battle_stage_arg = _resolve_official_stage(stage_id, difficulty=eff_difficulty)

        (
            official_ops,
            custom_ops,
            project_manifest_rels,
            squad_manifest_rels,
            combined_manifest_rels,
            assembled,
        ) = self._prepare_squad_and_manifests(
            squad=squad,
            extra_manifest_paths=project_custom_manifests,
            pack_ids=pack_ids,
            ep_rules=ep_rules,
            mode="standard",
            warnings=warnings,
            errors=errors,
        )
        merged_path = assembled.merged_manifest_path if assembled is not None else None
        eff_display = self._resolve_display(display_override)

        plan: dict[str, Any] = {
            "ok": len(errors) == 0,
            "mode": mode,
            "target": "official",
            "difficulty": eff_difficulty,
            "active_affix_count": 0,
            "total_score": 0.0,
            "rune_package_count": 0,
            "stage": {
                "stage_id": str(resolved["stageId"]),
                "level_id": str(resolved["levelId"]),
                "code": str(resolved["code"]),
                "name": str(resolved["name"]),
                "difficulty": str(resolved.get("difficultyName") or eff_difficulty),
            },
            "operators": {
                "total": len(official_ops) + len(custom_ops),
                "official": official_ops,
                "custom": custom_ops,
            },
            "manifests": {
                "project": project_manifest_rels,
                "squad": squad_manifest_rels,
                "all_explicit": combined_manifest_rels,
                "merged_path": str(merged_path) if merged_path is not None else None,
                "merged_rel_path": rel_to_repo(merged_path) if merged_path is not None else None,
            },
            "mount_plan": assembled.summary(repo_root=REPO_ROOT) if assembled is not None else None,
            "display_available": eff_display is not None,
            "display": eff_display,
            "warnings": warnings,
            "errors": errors,
        }
        return plan, battle_stage_arg, assembled

    def _prepare_crisis_plan(
        self,
        *,
        stage_id: str | None,
        squad: Sequence[Mapping[str, Any]],
        project_custom_manifests: Sequence[str],
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        mode: str,
        display_override: str | None = None,
        difficulty: str = "NORMAL",
        selected_affix_ids: Sequence[str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], AssembledLaunch | None]:
        errors: list[str] = []
        warnings: list[str] = []

        if not str(stage_id or "").strip():
            raise ValueError("危机合约模式缺少 stage_id")

        eff_difficulty = _normalize_play_difficulty(difficulty)
        crisis_stage, active_contracts, rune_packages, total_score = compile_crisis_contracts(
            str(stage_id),
            selected_affix_ids=selected_affix_ids,
        )

        (
            official_ops,
            custom_ops,
            project_manifest_rels,
            squad_manifest_rels,
            combined_manifest_rels,
            assembled,
        ) = self._prepare_squad_and_manifests(
            squad=squad,
            extra_manifest_paths=project_custom_manifests,
            pack_ids=pack_ids,
            ep_rules=ep_rules,
            mode="crisis",
            warnings=warnings,
            errors=errors,
        )
        merged_path = assembled.merged_manifest_path if assembled is not None else None
        eff_display = self._resolve_display(display_override)

        plan: dict[str, Any] = {
            "ok": len(errors) == 0,
            "mode": mode,
            "target": "crisis",
            "difficulty": eff_difficulty,
            "active_affix_count": len(active_contracts),
            "total_score": total_score,
            "rune_package_count": len(rune_packages),
            "selected_contract_ids": [str(c["id"]) for c in active_contracts],
            "rune_packages": rune_packages,
            "stage": {
                "stage_id": str(crisis_stage["stage_id"]),
                "level_id": str(crisis_stage["level_id"]),
                "season_id": str(crisis_stage["season_id"]),
                "name": str(crisis_stage["name"]),
                "source_name": str(crisis_stage["source_name"]),
                "junior_score": int(crisis_stage["junior_score"]),
                "senior_score": int(crisis_stage["senior_score"]),
            },
            "operators": {
                "total": len(official_ops) + len(custom_ops),
                "official": official_ops,
                "custom": custom_ops,
            },
            "manifests": {
                "project": project_manifest_rels,
                "squad": squad_manifest_rels,
                "all_explicit": combined_manifest_rels,
                "merged_path": str(merged_path) if merged_path is not None else None,
                "merged_rel_path": rel_to_repo(merged_path) if merged_path is not None else None,
            },
            "mount_plan": assembled.summary(repo_root=REPO_ROOT) if assembled is not None else None,
            "display_available": eff_display is not None,
            "display": eff_display,
            "warnings": warnings,
            "errors": errors,
        }
        return plan, crisis_stage, rune_packages, assembled

    def launch(
        self,
        *,
        target: str = "project",
        project: Mapping[str, Any] | None = None,
        stage_id: str | None = None,
        squad: Sequence[Mapping[str, Any]] = (),
        compile_project_fn: Callable[..., CompiledProject] | None = None,
        project_custom_manifests: Sequence[str] = (),
        pack_ids: Sequence[str] = (),
        ep_rules: Mapping[str, Any] | None = None,
        mode: str = "playable_window",
        display: str | None = None,
        seed: int = 123456,
        difficulty: str = "NORMAL",
        selected_affix_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        eff_target = _normalize_play_target(target)
        eff_mode = str(mode or "playable_window").strip().lower()
        if eff_mode not in ("playable_window", "validate_dry_run"):
            return {
                "ok": False,
                "mode": eff_mode,
                "target": eff_target,
                "errors": [f"不支持的启动模式: {eff_mode}"],
                "warnings": [],
            }

        eff_difficulty = _normalize_play_difficulty(difficulty)

        compiled: CompiledProject | None = None
        official_stage_arg: str | None = None
        crisis_stage: dict[str, Any] | None = None
        crisis_rune_packages: list[dict[str, Any]] = []
        assembled: AssembledLaunch | None = None

        if eff_target == "project":
            if not isinstance(project, Mapping):
                raise ValueError("缺少当前地图项目数据")
            if compile_project_fn is None:
                from map_editor.project import compile_project as default_compile_project

                compile_fn: Callable[..., CompiledProject] = default_compile_project
            else:
                compile_fn = compile_project_fn
            plan, compiled, assembled = self._prepare_plan(
                project=project,
                squad=squad,
                project_custom_manifests=project_custom_manifests,
                pack_ids=pack_ids,
                ep_rules=ep_rules,
                compile_project_fn=compile_fn,
                mode=eff_mode,
                display_override=display,
                difficulty=eff_difficulty,
                selected_affix_ids=selected_affix_ids,
            )
        elif eff_target == "official":
            plan, official_stage_arg, assembled = self._prepare_official_plan(
                stage_id=stage_id,
                squad=squad,
                project_custom_manifests=project_custom_manifests,
                pack_ids=pack_ids,
                ep_rules=ep_rules,
                mode=eff_mode,
                display_override=display,
                difficulty=eff_difficulty,
            )
        else:  # eff_target == "crisis"
            plan, crisis_stage, crisis_rune_packages, assembled = self._prepare_crisis_plan(
                stage_id=stage_id,
                squad=squad,
                project_custom_manifests=project_custom_manifests,
                pack_ids=pack_ids,
                ep_rules=ep_rules,
                mode=eff_mode,
                display_override=display,
                difficulty=eff_difficulty,
                selected_affix_ids=selected_affix_ids,
            )

        if eff_mode == "validate_dry_run" or not plan["ok"]:
            return plan

        eff_display = plan.get("display")
        if not eff_display:
            plan["ok"] = False
            plan["errors"].append("未检测到可用图形显示 (DISPLAY 未设置)，无法打开游玩窗口")
            return plan

        with self._lock:
            self.stop()

            run_id = f"play_{int(time.time())}_{os.getpid()}"
            run_dir = (self.play_runtime_dir / run_id).resolve()
            run_dir.mkdir(parents=True, exist_ok=True)

            official_specs = [
                {
                    "id": op["id"],
                    "phase": op["phase"],
                    "level": op["level"],
                    "potential_rank": op.get("potential_rank", 0),
                    "favor_battle_phase": op.get("favor_battle_phase", 50),
                    "skill_index": op["skill_index"],
                    "skill_level": op["skill_level"],
                    **({"module": op["module"]} if op.get("module") else {}),
                    **({"battle_masters": op["battle_masters"]} if op.get("battle_masters") else {}),
                }
                for op in plan["operators"]["official"]
            ]

            runtime_dir = (STATE / "runtimes" / self.slot).resolve()
            wineprefix = (STATE.parent / "wineprefixes" / self.slot).resolve()
            records_dir = (STATE / "records").resolve()
            records_dir.mkdir(parents=True, exist_ok=True)

            if eff_target == "project":
                assert compiled is not None
                lvl_path = run_dir / "custom_level.json"
                lvl_path.write_text(
                    json.dumps(compiled.level_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8",
                )
                battle_spec = BattleSpec(
                    stage=plan["stage"]["name"],
                    custom_level=lvl_path,
                    custom_map=(None if compiled.use_native_scene else compiled.map_config),
                    challenge=(eff_difficulty == "FOUR_STAR"),
                    scene_name=plan["stage"]["scene_name"],
                    operators=official_specs,
                    rune_packages=compiled.rune_packages or None,
                    seed=int(seed),
                    skip_avg=True,
                    fast_opening=False,
                )
            elif eff_target == "official":
                assert official_stage_arg is not None
                battle_spec = BattleSpec(
                    stage=official_stage_arg,
                    challenge=(eff_difficulty == "FOUR_STAR"),
                    operators=official_specs,
                    seed=int(seed),
                    skip_avg=True,
                    fast_opening=False,
                )
            else:  # eff_target == "crisis"
                assert crisis_stage is not None
                battle_spec = BattleSpec(
                    stage=str(crisis_stage["level_id"]),
                    rune_packages=crisis_rune_packages or None,
                    operators=official_specs,
                    seed=int(seed),
                    skip_avg=True,
                    fast_opening=False,
                )

            if assembled is not None:
                battle_spec = assembled.apply_to_battle_spec(battle_spec)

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

            self._handle = handle
            self._state = {
                "running": True,
                "mode": eff_mode,
                "target": eff_target,
                "difficulty": eff_difficulty,
                "active_affix_count": plan["active_affix_count"],
                "total_score": plan["total_score"],
                "pid": int(handle.wine_proc.pid),
                "display": eff_display,
                "stage": plan["stage"],
                "operators": plan["operators"],
                "manifests": plan["manifests"],
                "started_at": time.time(),
                "exit_code": None,
                "error": None,
                "unity_log": str(unity_log),
            }
            plan["running"] = True
            plan["pid"] = int(handle.wine_proc.pid)
            plan["unity_log"] = str(unity_log)
            return plan
