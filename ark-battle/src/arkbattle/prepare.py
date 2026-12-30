"""Battle specification, SSOT config materialization, and dependency-atom fast preparation."""

from __future__ import annotations

from collections.abc import Mapping
import copy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Any

from arkbattle._runtime_bridge import STATE
from arkbattle.client_tables import STAGE_TYPE_FROM_NAME, load_material_catalog, load_stage_index
from arkbattle.custom_ops.manifest_io import (
    is_foreign_wine_path,
    is_windows_drive_path,
    rewrite_manifest_paths,
)
from arkbattle.rune_packages import (
    normalize_blackboard_list,
    normalize_rune_packages,
    parse_difficulty_mask,
)
from arkbattle.sandbox import (
    LARGE_MAP_CAMERA_PLUGIN_ASSET,
    SCRIPTED_CAMERA_MOVE_ASSETS,
    extract_custom_map_deps,
    prepare_sandbox_battle,
    resolve_explicit_camera_type,
    resolve_operator_spec,
    resolve_stage_spec,
)
from arkbattle.wine_runner import to_wine_path

_DEFAULT_SANDBOX_OPERATORS: tuple[str, ...] = ("维什戴尔", "凛御银灰", "假日威龙陈", "凯尔希")

_EARLY_SKIP_AVG_LUA = (
    "__ark_lab_early_skip_avg = true\n"
    "if not __ark_lab_early_skip_avg_hooked then\n"
    "  __ark_lab_early_skip_avg_hooked = true\n"
    "  require('xlua.util').hotfix_ex(CS.Torappu.AVG.AVG, 'StartStory', function(self, a, b, c)\n"
    "    if __ark_lab_early_skip_avg then if b ~= nil then pcall(function() b(nil) end) end return end\n"
    "    if c ~= nil then self:StartStory(a, b, c) else self:StartStory(a, b) end\n"
    "  end)\n"
    "end"
)


@dataclass
class BattleSpec:
    """Declarative specification for preparing and running an Arknights sandbox battle."""

    stage: str = ""
    custom_level: str | Path | dict[str, Any] | None = None
    custom_map: str | Path | dict[str, Any] | None = None
    challenge: bool = False
    six_star: bool = False
    mode: str = "DEFAULT"
    game_tag: str = ""
    stage_type: str | int | None = None
    scene_name: str = ""
    external_scene_bundle: str | Path | None = None
    external_dep_bundles: list[str | Path] | None = None
    operators: list[str | dict[str, Any]] | None = None
    custom_operators: list[dict[str, Any]] | None = None
    custom_tokens: list[dict[str, Any]] | None = None
    custom_traps: list[dict[str, Any]] | None = None
    custom_enemies: list[dict[str, Any]] | None = None
    custom_scripts: list[dict[str, str]] | None = None
    custom_manifest: dict[str, Any] | None = None
    custom_manifest_path: str | Path | None = None
    pack_ids: list[str] | None = None
    extra_enemies: list[str] | None = None
    extra_skills: list[str] | None = None
    extra_buffs: list[str] | None = None
    extra_tokens: list[str] | None = None
    extra_projectiles: list[str] | None = None
    extra_effects: list[str] | None = None
    extra_skins: list[str] | None = None
    extra_skill_icons: list[str] | None = None
    extra_tiles: list[str] | None = None
    extra_bgm: list[str] | None = None
    level_overrides: dict[str, Any] | None = None
    rune_packages: list[dict[str, Any]] | None = None
    roguelike: dict[str, Any] | None = None
    autochess: dict[str, Any] | None = None
    pre_lua: str = ""
    seed: int = 123456
    skip_avg: bool = True
    fast_opening: bool = False


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _walk_audio_strings(value: Any, out: set[str], field: str = "") -> None:
    """Exact string walk mirroring Planner.collect_audio_identities (including SerializedState JSON)."""
    if isinstance(value, str):
        if value:
            out.add(value)
            if field.endswith(".SerializedState") or field == "SerializedState":
                try:
                    parsed = json.loads(value)
                except ValueError:
                    return
                _walk_audio_strings(parsed, out, "")
    elif isinstance(value, dict):
        for k, v in value.items():
            _walk_audio_strings(v, out, f"{field}.{k}" if field else str(k))
    elif isinstance(value, list):
        for item in value:
            _walk_audio_strings(item, out, field)


def _file_identity(path: str | Path) -> tuple[str, int, int]:
    p = Path(path).resolve()
    st = p.stat() if p.is_file() else None
    return (str(p), st.st_mtime_ns if st else 0, st.st_size if st else 0)


def _write_if_changed(path: Path, data: bytes) -> None:
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)


def _custom_map_uses_native_scene(custom_map: str | Path | Mapping[str, Any] | None) -> bool:
    """Return True if a custom_map payload explicitly requests preserving the official native scene."""
    if isinstance(custom_map, Mapping):
        return bool(custom_map.get("use_native_scene"))
    if isinstance(custom_map, (str, Path)):
        try:
            p = Path(custom_map)
            if p.is_file():
                data = json.loads(p.read_bytes())
                return isinstance(data, Mapping) and bool(data.get("use_native_scene"))
        except (OSError, ValueError):
            pass
    return False


def materialize_battle_config(
    sandbox_config: Mapping[str, Any],
    *,
    material_version: str,
    resolved_operators: list[dict[str, Any]],
    sandbox_dir: Path,
    stage_id: str | None = None,
) -> tuple[Path, str, dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    """Normalize inline level/map/bundle fields and emit content-addressed battle config JSON.

    SSOT shared by both fast-prepare (zero-planner warm cache hit) and full planner deployment.
    Returns ``(config_path, config_hash, normalized_cfg, custom_level_data, custom_map_data)``.
    """
    sandbox_dir = Path(sandbox_dir).resolve()
    sandbox_dir.mkdir(parents=True, exist_ok=True)

    cfg: dict[str, Any] = dict(sandbox_config)
    cfg["schema"] = "ark-sandbox-battle-v1"
    cfg["material_version"] = material_version
    cfg["operators"] = resolved_operators
    if cfg.get("rune_packages") is not None:
        cfg["rune_packages"] = normalize_rune_packages(cfg["rune_packages"])

    custom_level_data: dict[str, Any] | None = None
    if "custom_level_json" in cfg and cfg["custom_level_json"] is not None:
        custom_level_data = cfg.pop("custom_level_json")
        raw_lvl = json.dumps(custom_level_data, ensure_ascii=False, indent=2).encode("utf-8")
        lvl_hash = hashlib.sha256(raw_lvl).hexdigest()[:16]
        lvl_file = sandbox_dir / f"custom-level-{lvl_hash}.json"
        _write_if_changed(lvl_file, raw_lvl)
        cfg["custom_level_json_path"] = to_wine_path(lvl_file)
    elif cfg.get("custom_level_json_path"):
        raw_lp = str(cfg["custom_level_json_path"])
        if not is_foreign_wine_path(raw_lp):
            p = Path(raw_lp)
            if p.is_file():
                custom_level_data = json.loads(p.read_bytes())
                cfg["custom_level_json_path"] = to_wine_path(p)

    custom_map_data: dict[str, Any] | None = None
    if "custom_map" in cfg and cfg["custom_map"] is not None:
        custom_map_data = cfg.pop("custom_map")
        raw_cm = json.dumps(custom_map_data, ensure_ascii=False, indent=2).encode("utf-8")
        cm_hash = hashlib.sha256(raw_cm).hexdigest()[:16]
        cm_file = sandbox_dir / f"custom-map-{cm_hash}.json"
        _write_if_changed(cm_file, raw_cm)
        cfg["custom_map_path"] = to_wine_path(cm_file)
    elif cfg.get("custom_map_path"):
        raw_cmp = str(cfg["custom_map_path"])
        if not is_foreign_wine_path(raw_cmp):
            cmp = Path(raw_cmp)
            if cmp.is_file():
                custom_map_data = json.loads(cmp.read_bytes())
                cfg["custom_map_path"] = to_wine_path(cmp)

    if cfg.get("external_scene_bundle"):
        sp = str(cfg["external_scene_bundle"])
        if not is_foreign_wine_path(sp):
            cfg["external_scene_bundle"] = to_wine_path(Path(sp).resolve())
    if cfg.get("external_dep_bundles"):
        cfg["external_dep_bundles"] = [
            str(dp) if is_foreign_wine_path(str(dp)) else to_wine_path(Path(dp).resolve())
            for dp in cfg["external_dep_bundles"]
        ]

    eff_stage_id = stage_id or str((cfg.get("stage") or {}).get("id") or "sandbox")
    config_bytes = (json.dumps(cfg, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    config_hash = hashlib.sha256(config_bytes).hexdigest()
    config_path = sandbox_dir / f"{eff_stage_id.replace('#', '_')}-{config_hash[:12]}.json"
    _write_if_changed(config_path, config_bytes)
    return config_path, config_hash, cfg, custom_level_data, custom_map_data


def extract_battle_dep_atoms(
    *,
    version: Any,
    sandbox_cfg: dict[str, Any],
    resolved_ops: list[dict[str, Any]],
    custom_level_data: dict[str, Any] | None,
    stage_obj: dict[str, Any],
    external_scene_bundle: str | Path | None,
    external_dep_bundles: list[str | Path] | None,
    custom_manifest_local_path: Path | None,
    all_extra_enemies: list[str],
    all_extra_skills: list[str],
    all_extra_buffs: list[str],
    all_extra_tokens: list[str],
    all_extra_projectiles: list[str],
    all_extra_effects: list[str],
    all_extra_skins: list[str],
    all_extra_skill_icons: list[str],
    all_extra_visual_operators: list[str | dict[str, Any]],
    custom_map_data: dict[str, Any] | None = None,
    all_extra_tiles: list[str] | None = None,
    all_extra_bgm: list[str] | None = None,
) -> set[tuple[Any, ...]]:
    """Compute exact monotonic resource-closure dependency atoms for a battle configuration.

    If every atom in ``new_atoms`` is already present in a warm session's deployed
    ``_deployed_dep_atoms``, then ``prepare_sandbox_battle(incremental=True)`` is
    guaranteed to produce ``new_files == 0`` and ``delta_path == None``.
    """
    atoms: set[tuple[Any, ...]] = set()
    atoms.add(("material", str(version.material_version), str(version.manifest_sha256)))
    atoms.add(("mode", str(sandbox_cfg.get("mode", "DEFAULT"))))
    atoms.add(("game_tag", str(sandbox_cfg.get("game_tag", ""))))

    raw_st_type = stage_obj.get("stage_type", 0)
    if isinstance(raw_st_type, str):
        st_type_int = int(STAGE_TYPE_FROM_NAME.get(raw_st_type, 0))
    else:
        st_type_int = int(raw_st_type or 0)
    atoms.add(("stage_type", st_type_int))
    atoms.add(("roguelike", _canonical_json(sandbox_cfg.get("roguelike") or {})))
    if sandbox_cfg.get("autochess"):
        ac_atom = dict(sandbox_cfg["autochess"])
        ac_atom.pop("server_address", None)
        ac_atom.pop("server_token", None)
        ac_atom.pop("scene_id", None)
        atoms.add(("autochess", _canonical_json(ac_atom)))

    for rp in sandbox_cfg.get("rune_packages") or []:
        atoms.add(("rune_pkg", _canonical_json(rp)))
    for op in resolved_ops:
        atoms.add(("operator", _canonical_json(op)))

    if external_scene_bundle:
        atoms.add(("ext_scene", *_file_identity(external_scene_bundle)))
    for dp in external_dep_bundles or []:
        atoms.add(("ext_dep", *_file_identity(dp)))
    if custom_manifest_local_path is not None:
        atoms.add(("custom_manifest", *_file_identity(custom_manifest_local_path)))
    elif sandbox_cfg.get("custom_manifest_path"):
        atoms.add(("custom_manifest_raw", str(sandbox_cfg["custom_manifest_path"])))

    for eid in all_extra_enemies:
        atoms.add(("extra_enemy", str(eid)))
    for sk in all_extra_skills:
        atoms.add(("extra_skill", str(sk)))
    for bf in all_extra_buffs:
        atoms.add(("extra_buff", str(bf)))
    for tk in all_extra_tokens:
        atoms.add(("extra_token", str(tk)))
    for pk in all_extra_projectiles:
        atoms.add(("extra_proj", str(pk)))
    for ef in all_extra_effects:
        atoms.add(("extra_effect", str(ef)))
    for skn in all_extra_skins:
        atoms.add(("extra_skin", str(skn)))
    for ski in all_extra_skill_icons:
        atoms.add(("extra_skill_icon", str(ski)))
    for vop in all_extra_visual_operators:
        atoms.add(("extra_visual_op", _canonical_json(vop)))

    overrides = sandbox_cfg.get("level_overrides") or {}
    for t in overrides.get("tiles") or []:
        if isinstance(t, dict) and t.get("tile_key"):
            atoms.add(("tile", str(t["tile_key"])))
    for gb in overrides.get("global_buffs") or []:
        if isinstance(gb, dict) and gb.get("prefab_key"):
            atoms.add(("global_buff", str(gb["prefab_key"])))
            cam_ef = gb.get("override_camera_effect", gb.get("overrideCameraEffect"))
            if isinstance(cam_ef, str) and cam_ef.strip():
                atoms.add(("extra_effect", cam_ef.strip()))
            if gb.get("blackboard"):
                try:
                    for row in normalize_blackboard_list(gb["blackboard"]):
                        lk = row["key"].casefold()
                        vs = row.get("valueStr")
                        if isinstance(vs, str) and vs:
                            if lk == "effect":
                                atoms.add(("extra_effect", vs))
                            elif gb["prefab_key"] == "create_buff_by_id" and lk == "buff_key":
                                atoms.add(("extra_buff", vs))
                except ValueError:
                    pass

    if custom_level_data is not None:
        difficulty_int = parse_difficulty_mask(stage_obj.get("difficulty", 1))
        atoms.add(("custom_difficulty", int(difficulty_int)))
        if not external_scene_bundle:
            sc_key = str(stage_obj.get("scene_name") or "").strip()
            if not sc_key:
                if custom_map_data is not None and not bool(custom_map_data.get("use_native_scene")):
                    sc_key = "empty_scene"
                else:
                    raw_lid = (custom_level_data.get("levelId") or custom_level_data.get("mapId") or "").lower()
                    if raw_lid and not raw_lid.startswith("custom/"):
                        sc_key = raw_lid
                    elif custom_map_data is not None:
                        sc_key = "empty_scene"
            atoms.add(("scene", sc_key))
        for ref in custom_level_data.get("enemyDbRefs") or []:
            if isinstance(ref, dict) and ref.get("id"):
                atoms.add((
                    "enemy_ref",
                    str(ref["id"]),
                    int(ref.get("level") or 0),
                    bool(ref.get("useDb", True)),
                    _canonical_json(ref.get("overwrittenData")),
                ))
        for row in custom_level_data.get("enemies") or []:
            if isinstance(row, dict) and row.get("key"):
                atoms.add((
                    "enemy_inline",
                    str(row["key"]),
                    str(row.get("alias") or ""),
                    int(row.get("levelType", 0)),
                    _canonical_json(row.get("skills")),
                    _canonical_json(row.get("talentBlackboard")),
                ))
        map_data_obj = custom_level_data.get("mapData") or {}
        for tile in map_data_obj.get("tiles") or []:
            if isinstance(tile, dict) and tile.get("tileKey"):
                atoms.add(("tile", str(tile["tileKey"])))
                for eff in tile.get("effects") or []:
                    if isinstance(eff, dict) and eff.get("key"):
                        atoms.add(("extra_effect", str(eff["key"])))
        for eff in map_data_obj.get("effects") or []:
            if isinstance(eff, dict) and eff.get("key"):
                atoms.add(("extra_effect", str(eff["key"])))
        for field in ("predefines", "hardPredefines"):
            section = custom_level_data.get(field) or {}
            for kind in ("tokenInsts", "tokenCards", "characterInsts", "characterCards"):
                for row in section.get(kind) or []:
                    if isinstance(row, dict):
                        inst = row.get("inst") or {}
                        atoms.add((
                            kind,
                            str(inst.get("characterKey") or ""),
                            str(inst.get("phase")),
                            row.get("skillIndex"),
                            row.get("mainSkillLvl", 0),
                            str(row.get("skinId") or ""),
                        ))
        for gb in custom_level_data.get("globalBuffs") or []:
            if isinstance(gb, dict) and gb.get("prefabKey"):
                atoms.add(("global_buff", str(gb["prefabKey"])))
                cam_ef = gb.get("overrideCameraEffect")
                if isinstance(cam_ef, str) and cam_ef.strip():
                    atoms.add(("extra_effect", cam_ef.strip()))
                if gb.get("blackboard"):
                    try:
                        for row in normalize_blackboard_list(gb["blackboard"]):
                            lk = row["key"].casefold()
                            vs = row.get("valueStr")
                            if isinstance(vs, str) and vs:
                                if lk == "effect":
                                    atoms.add(("extra_effect", vs))
                                elif gb["prefabKey"] == "create_buff_by_id" and lk == "buff_key":
                                    atoms.add(("extra_buff", vs))
                    except ValueError:
                        pass
        if custom_level_data.get("operaConfig"):
            atoms.add(("opera", str(custom_level_data["operaConfig"])))
        if custom_level_data.get("runes"):
            atoms.add(("level_runes", _canonical_json(custom_level_data["runes"])))
        audio_strs: set[str] = set()
        _walk_audio_strings(custom_level_data, audio_strs)
        for s in audio_strs:
            atoms.add(("level_str", s))
    else:
        atoms.add((
            "official_level",
            str(stage_obj.get("level_id") or ""),
            str(stage_obj.get("difficulty") or ""),
        ))
        if stage_obj.get("scene_name") and not external_scene_bundle:
            atoms.add(("scene", str(stage_obj["scene_name"])))

    eff_cam = resolve_explicit_camera_type(custom_map_data, custom_level_data)
    if eff_cam == "draggable":
        atoms.add(("camera_component", "draggable", LARGE_MAP_CAMERA_PLUGIN_ASSET))
    elif eff_cam == "scripted_move":
        atoms.add(("camera_component", "scripted_move", *SCRIPTED_CAMERA_MOVE_ASSETS))

    cm_deps = extract_custom_map_deps(custom_map_data)
    for tk in (*cm_deps["director_tiles"], *(all_extra_tiles or ())):
        if str(tk or "").strip():
            atoms.add(("tile", str(tk).strip()))
    for bgm in (*cm_deps["director_bgms"], *(all_extra_bgm or ())):
        if str(bgm or "").strip():
            atoms.add(("director_bgm", str(bgm).strip()))
    for se in cm_deps["director_ses"]:
        if str(se or "").strip():
            atoms.add(("director_se", str(se).strip()))
    return atoms


def _append_unique(dst: list[str], value: Any) -> None:
    s = str(value or "").strip()
    if s and s not in dst:
        dst.append(s)


def _rewrite_manifest_to_sandbox_wine_paths(manifest: dict[str, Any], *, state: Path) -> dict[str, Any]:
    units_base = state.parent / "custom_units"
    enemies_base = state.parent / "custom_enemies"

    def _transform(raw: str, section: str, _kind: str) -> str:
        s = str(raw or "").strip()
        if not s or is_foreign_wine_path(s):
            return s
        p = Path(s)
        if not p.is_absolute():
            bases = (enemies_base, units_base) if section == "enemies" else (units_base, enemies_base)
            resolved = next((base / p for base in bases if (base / p).exists()), None)
            p = resolved if resolved is not None else p.resolve()
        return to_wine_path(p)

    return rewrite_manifest_paths(manifest, _transform, in_place=True)


def resolve_battle_spec_packs(spec: BattleSpec, *, state: Path = STATE) -> BattleSpec:
    """Expand ``spec.pack_ids`` and any manifest declaring ``pack.requires`` via ``LaunchAssembler``."""
    needs_pack_assembly = bool(spec.pack_ids)
    if not needs_pack_assembly and spec.custom_manifest_path is not None:
        cand_mf = Path(spec.custom_manifest_path).resolve()
        if cand_mf.is_file():
            if cand_mf.name == "pack.json" or cand_mf.name.endswith(".pack.json"):
                needs_pack_assembly = True
            else:
                try:
                    raw_peek = json.loads(cand_mf.read_text(encoding="utf-8"))
                    p_meta = raw_peek.get("pack") if isinstance(raw_peek, Mapping) else None
                    if isinstance(p_meta, Mapping) and (p_meta.get("requires") or p_meta.get("optional_requires")):
                        needs_pack_assembly = True
                except (OSError, ValueError):
                    pass

    if not needs_pack_assembly:
        return spec

    from arkbattle.packs import AssemblyRequest, LaunchAssembler, PackRegistry, PackResolutionError
    from arkbattle.packs.loader import load_pack_dict

    refs: list[Any] = []
    if spec.custom_manifest_path is not None:
        refs.append(Path(spec.custom_manifest_path).resolve())
    if isinstance(spec.custom_manifest, Mapping) and spec.custom_manifest:
        refs.append(
            load_pack_dict(
                dict(spec.custom_manifest),
                default_id="__inline_custom_manifest",
            )
        )
    for pid in spec.pack_ids or ():
        s_pid = str(pid or "").strip()
        if s_pid and s_pid not in refs:
            refs.append(s_pid)
    assembled = LaunchAssembler(PackRegistry.default()).assemble(
        AssemblyRequest(
            mode=spec.mode,
            pack_refs=refs,
            out_dir=Path(state).resolve() / "sandbox" / "assembled_manifests",
        )
    )
    if not assembled.ok:
        raise PackResolutionError("; ".join(assembled.error_messages), assembled.errors)
    return assembled.apply_to_battle_spec(spec)


def prepare_battle_config(
    spec: BattleSpec,
    *,
    state: Path = STATE,
    runtime_dir: Path | None = None,
    slot: str | None = None,
    incremental: bool = False,
    deployed_files: dict[str, str] | None = None,
    satisfied_dep_atoms: set[tuple[Any, ...]] | None = None,
    progress=lambda *a, **k: None,
) -> tuple[Path, dict[str, Any], dict[str, str], dict[str, Any]]:
    """Prepare battle config & AB deployment closure from a ``BattleSpec``."""
    state = Path(state).resolve()
    spec = resolve_battle_spec_packs(spec, state=state)

    if spec.operators is None:
        operators: list[str | dict[str, Any]] = (
            []
            if (spec.custom_operators or spec.custom_manifest or spec.custom_manifest_path)
            else list(_DEFAULT_SANDBOX_OPERATORS)
        )
    else:
        operators = list(spec.operators)

    prepared_custom_bundles: list[dict[str, Any]] = []
    all_extra_enemies: list[str] = list(spec.extra_enemies or [])
    all_extra_skills: list[str] = list(spec.extra_skills or [])
    all_extra_buffs: list[str] = list(spec.extra_buffs or [])
    all_extra_tokens: list[str] = list(spec.extra_tokens or [])
    all_extra_projectiles: list[str] = list(spec.extra_projectiles or [])
    all_extra_effects: list[str] = list(spec.extra_effects or [])
    all_extra_skins: list[str] = list(spec.extra_skins or [])
    all_extra_skill_icons: list[str] = list(spec.extra_skill_icons or [])
    all_extra_visual_operators: list[str | dict[str, Any]] = []
    explicit_official_tokens: list[str] = list(spec.extra_tokens or [])
    manifest_base_tokens: set[str] = set()
    prepared_custom_tokens: list[dict[str, Any]] = []
    prepared_custom_traps: list[dict[str, Any]] = []

    def _register_tok_or_trap(tok_raw: dict[str, Any], *, is_trap_default: bool) -> None:
        tok = copy.deepcopy(tok_raw)
        if is_trap_default and "is_trap" not in tok:
            tok["is_trap"] = True
        bt = str(tok.get("base_token") or "")
        if bt:
            manifest_base_tokens.add(bt)
            _append_unique(all_extra_tokens, bt)
        tskin = str(tok.get("skin_id") or "")
        if tskin:
            if tskin.startswith(("token_", "trap_")):
                manifest_base_tokens.add(tskin)
                _append_unique(all_extra_tokens, tskin)
            else:
                _append_unique(all_extra_skins, tskin)
        if tok.get("is_trap"):
            prepared_custom_traps.append(tok)
        else:
            prepared_custom_tokens.append(tok)

    for tok_raw in spec.custom_tokens or []:
        _register_tok_or_trap(tok_raw, is_trap_default=False)
    for tr_raw in spec.custom_traps or []:
        _register_tok_or_trap(tr_raw, is_trap_default=True)

    for b_raw in spec.custom_operators or []:
        b = copy.deepcopy(b_raw)
        ch = b.get("chassis") or {}
        chassis_op = str(ch.get("base_operator") or "")
        skin_id = str(ch.get("skin_id") or "")
        if chassis_op:
            v_entry: str | dict[str, Any] = {"id": chassis_op, "skin_id": skin_id} if skin_id else chassis_op
            all_extra_visual_operators.append(v_entry)
        elif skin_id:
            _append_unique(all_extra_skins, skin_id)
        ab_deps = b.get("ab_dependencies") or {}
        for key, dst in (
            ("extra_skills", all_extra_skills),
            ("extra_enemies", all_extra_enemies),
            ("extra_buffs", all_extra_buffs),
            ("extra_tokens", all_extra_tokens),
            ("extra_projectiles", all_extra_projectiles),
            ("extra_effects", all_extra_effects),
            ("extra_skill_icons", all_extra_skill_icons),
            ("extra_skins", all_extra_skins),
        ):
            for val in ab_deps.get(key) or []:
                _append_unique(dst, val)
        for tr in b.get("traps") or []:
            _register_tok_or_trap({**tr, "token_or_host_key": tr.get("token_or_host_key") or b["id"]}, is_trap_default=True)
        for tk in b.get("tokens") or []:
            _register_tok_or_trap({**tk, "token_or_host_key": tk.get("token_or_host_key") or b["id"]}, is_trap_default=False)
        prepared_custom_bundles.append(b)

    prepared_custom_enemies: list[dict[str, Any]] = []
    for eb_raw in spec.custom_enemies or []:
        eb = copy.deepcopy(eb_raw)
        deps = eb.get("ab_dependencies") or {}
        ch_obj = eb.get("chassis") or {}
        ch_base = "" if ch_obj.get("external_spine") else ch_obj.get("base_enemy")
        for eid in [deps.get("base_enemy"), ch_base, *(deps.get("summon_enemies") or [])]:
            _append_unique(all_extra_enemies, eid)
        for key, dst in (
            ("extra_buffs", all_extra_buffs),
            ("extra_tokens", all_extra_tokens),
            ("extra_projectiles", all_extra_projectiles),
            ("extra_effects", all_extra_effects),
        ):
            for val in deps.get(key) or []:
                _append_unique(dst, val)
        for ctok in eb.get("tokens") or []:
            _register_tok_or_trap({"hidden": True, **ctok}, is_trap_default=False)
        prepared_custom_enemies.append(eb)

    resolved_manifest_file: Path | None = None
    if spec.custom_manifest_path is not None:
        resolved_manifest_file = Path(spec.custom_manifest_path).resolve()
        mf_doc = json.loads(resolved_manifest_file.read_text(encoding="utf-8"))
        preload_doc = mf_doc.get("preload") or {}
        for key, dst in (
            ("enemies", all_extra_enemies),
            ("projectiles", all_extra_projectiles),
            ("effects", all_extra_effects),
            ("skins", all_extra_skins),
            ("buffs", all_extra_buffs),
        ):
            for val in preload_doc.get(key) or []:
                _append_unique(dst, val)
        for op_doc in mf_doc.get("operators") or []:
            if op_doc.get("base_operator") and op_doc["base_operator"] not in all_extra_visual_operators:
                all_extra_visual_operators.append(str(op_doc["base_operator"]))
            for sk_doc in op_doc.get("skills") or []:
                _append_unique(all_extra_skill_icons, sk_doc.get("icon_id"))
        if mf_doc.get("operators") or mf_doc.get("tokens") or mf_doc.get("traps"):
            _append_unique(all_extra_skills, "sktok_empty")

    all_custom_deck_tokens = prepared_custom_tokens + prepared_custom_traps
    non_manifest_extra_tokens = [
        tk for tk in all_extra_tokens
        if (tk not in manifest_base_tokens) or (tk in explicit_official_tokens)
    ]

    custom_level = spec.custom_level
    if custom_level is not None:
        stage_obj: dict[str, Any] = {
            "id": spec.stage or (Path(custom_level).stem if isinstance(custom_level, (str, Path)) else "custom_sandbox"),
            "name": spec.stage or "custom_sandbox",
            "code": "SANDBOX",
            "level_id": "",
            "difficulty": "FOUR_STAR" if spec.challenge else ("SIX_STAR" if spec.six_star else "NORMAL"),
            "stage_type": spec.stage_type or "MAIN",
        }
        if spec.scene_name:
            stage_obj["scene_name"] = spec.scene_name
        elif (
            not spec.external_scene_bundle
            and spec.custom_map is not None
            and not _custom_map_uses_native_scene(spec.custom_map)
        ):
            stage_obj["scene_name"] = "empty_scene"
    else:
        if not spec.stage:
            raise ValueError("必须提供 stage 或 custom_level")
        stages = load_stage_index(state, progress=progress)
        st = resolve_stage_spec(stages, spec.stage, challenge=spec.challenge, six_star=spec.six_star)
        stage_obj = {
            "id": st["stageId"],
            "name": st["name"],
            "code": st["code"],
            "level_id": st["levelId"],
            "difficulty": st["difficulty"],
            "stage_type": st["stageType"],
        }
        if spec.scene_name:
            stage_obj["scene_name"] = spec.scene_name
        elif (
            not spec.external_scene_bundle
            and spec.custom_map is not None
            and not _custom_map_uses_native_scene(spec.custom_map)
        ):
            stage_obj["scene_name"] = "empty_scene"

    sandbox_cfg: dict[str, Any] = {
        "mode": spec.mode,
        "game_tag": spec.game_tag,
        "seed": spec.seed,
        "stage": stage_obj,
        "operators": list(operators),
    }
    if spec.external_scene_bundle:
        sandbox_cfg["external_scene_bundle"] = str(Path(spec.external_scene_bundle).resolve())
    if spec.external_dep_bundles:
        sandbox_cfg["external_dep_bundles"] = [str(Path(p).resolve()) for p in spec.external_dep_bundles]

    if isinstance(custom_level, (str, Path)):
        if non_manifest_extra_tokens:
            custom_level = json.loads(Path(custom_level).read_text(encoding="utf-8"))
        else:
            sandbox_cfg["custom_level_json_path"] = str(Path(custom_level).resolve())
    if isinstance(custom_level, dict):
        lvl_dict = copy.deepcopy(custom_level)
        if non_manifest_extra_tokens:
            predef = lvl_dict.setdefault("predefines", {})
            tcards = predef.setdefault("tokenCards", [])
            existing_tkeys = {
                (tc.get("inst") or {}).get("characterKey")
                for tc in tcards
                if isinstance(tc, dict) and not tc.get("alias")
            }
            for tk in non_manifest_extra_tokens:
                if tk not in existing_tkeys:
                    is_trap = tk.startswith("trap_")
                    tcards.append({
                        "initialCnt": 99,
                        "hidden": True,
                        "alias": None,
                        "uniEquipIds": None,
                        "showSpIllust": False,
                        "masterInfos": None,
                        "inst": {
                            "characterKey": tk,
                            "level": 1 if is_trap else 90,
                            "phase": 0 if is_trap else 2,
                            "favorPoint": 0,
                            "potentialRank": 0,
                        },
                        "skillIndex": 0,
                        "mainSkillLvl": 7,
                        "skinId": None,
                        "tmplId": None,
                        "overrideSkillBlackboard": None,
                        "overrideTalents": None,
                    })
        sandbox_cfg["custom_level_json"] = lvl_dict

    if isinstance(spec.custom_map, (str, Path)):
        sandbox_cfg["custom_map_path"] = str(Path(spec.custom_map).resolve())
    elif isinstance(spec.custom_map, dict):
        sandbox_cfg["custom_map"] = copy.deepcopy(spec.custom_map)
    if spec.level_overrides:
        sandbox_cfg["level_overrides"] = spec.level_overrides
    if spec.rune_packages:
        sandbox_cfg["rune_packages"] = normalize_rune_packages(spec.rune_packages)
    if spec.roguelike:
        sandbox_cfg["roguelike"] = dict(spec.roguelike)
    if spec.autochess:
        ac_cfg = dict(spec.autochess)
        sandbox_cfg["autochess"] = ac_cfg
        if sandbox_cfg.get("mode", "DEFAULT") == "DEFAULT":
            sandbox_cfg["mode"] = "AUTOCHESS"
        if not sandbox_cfg.get("game_tag"):
            sandbox_cfg["game_tag"] = "autochess"

    lua_parts: list[str] = []
    if spec.skip_avg:
        lua_parts.append(_EARLY_SKIP_AVG_LUA)

    manifest_local_path: Path | None = None
    has_inline_custom_content = bool(
        spec.custom_manifest is not None
        or prepared_custom_bundles
        or all_custom_deck_tokens
        or prepared_custom_enemies
        or spec.custom_scripts
    )
    if resolved_manifest_file is not None and not has_inline_custom_content:
        manifest_local_path = resolved_manifest_file
        sandbox_cfg["custom_manifest_path"] = to_wine_path(resolved_manifest_file)
    elif has_inline_custom_content:
        if spec.custom_manifest is not None:
            manifest_v2 = copy.deepcopy(spec.custom_manifest)
        else:
            from arkbattle.custom_ops.native_manifest import build_native_manifest_v2

            manifest_v2 = build_native_manifest_v2(
                operator_bundles=prepared_custom_bundles,
                token_bundles=prepared_custom_tokens,
                trap_bundles=prepared_custom_traps,
                enemy_bundles=prepared_custom_enemies,
                scripts=spec.custom_scripts,
            )

        _rewrite_manifest_to_sandbox_wine_paths(manifest_v2, state=state)
        m_bytes = (json.dumps(manifest_v2, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        m_hash = hashlib.sha256(m_bytes).hexdigest()[:12]
        m_dir = state / "sandbox" / "custom_manifests"
        m_dir.mkdir(parents=True, exist_ok=True)
        m_path = m_dir / f"manifest_{m_hash}.json"
        _write_if_changed(m_path, m_bytes)
        manifest_local_path = m_path
        sandbox_cfg["custom_manifest_path"] = to_wine_path(m_path)

    if spec.pre_lua:
        lua_parts.append(spec.pre_lua)
    if lua_parts:
        combined_lua = "\n".join(lua_parts)
        if len(combined_lua.encode("utf-8")) > 3500:
            lua_dir = state / "sandbox" / "lua"
            lua_dir.mkdir(parents=True, exist_ok=True)
            lua_bytes = combined_lua.encode("utf-8")
            lua_hash = hashlib.sha256(lua_bytes).hexdigest()[:16]
            lua_path = lua_dir / f"pre_battle_{lua_hash}.lua"
            _write_if_changed(lua_path, lua_bytes)
            sandbox_cfg["pre_battle_lua_path"] = to_wine_path(lua_path)
        else:
            sandbox_cfg["pre_battle_lua"] = combined_lua
    if spec.fast_opening:
        sandbox_cfg["fast_opening"] = True

    all_extra_tiles: list[str] = list(spec.extra_tiles or [])
    all_extra_bgm: list[str] = list(spec.extra_bgm or [])

    version_cached, common_ops = load_material_catalog(state)
    resolved_ops_fast = [resolve_operator_spec(op, common_ops) for op in operators]

    custom_level_data_for_atoms: dict[str, Any] | None = None
    if "custom_level_json" in sandbox_cfg and sandbox_cfg["custom_level_json"] is not None:
        custom_level_data_for_atoms = sandbox_cfg["custom_level_json"]
    elif sandbox_cfg.get("custom_level_json_path"):
        lp = Path(sandbox_cfg["custom_level_json_path"])
        if lp.is_file():
            custom_level_data_for_atoms = json.loads(lp.read_bytes())

    custom_map_data_for_atoms: dict[str, Any] | None = None
    if "custom_map" in sandbox_cfg and sandbox_cfg["custom_map"] is not None:
        custom_map_data_for_atoms = sandbox_cfg["custom_map"]
    elif sandbox_cfg.get("custom_map_path"):
        cmp = Path(sandbox_cfg["custom_map_path"])
        if cmp.is_file():
            custom_map_data_for_atoms = json.loads(cmp.read_bytes())

    dep_atoms = extract_battle_dep_atoms(
        version=version_cached,
        sandbox_cfg=sandbox_cfg,
        resolved_ops=resolved_ops_fast,
        custom_level_data=custom_level_data_for_atoms,
        stage_obj=stage_obj,
        external_scene_bundle=spec.external_scene_bundle,
        external_dep_bundles=spec.external_dep_bundles,
        custom_manifest_local_path=manifest_local_path,
        all_extra_enemies=all_extra_enemies,
        all_extra_skills=all_extra_skills,
        all_extra_buffs=all_extra_buffs,
        all_extra_tokens=all_extra_tokens,
        all_extra_projectiles=all_extra_projectiles,
        all_extra_effects=all_extra_effects,
        all_extra_skins=all_extra_skins,
        all_extra_skill_icons=all_extra_skill_icons,
        all_extra_visual_operators=all_extra_visual_operators,
        custom_map_data=custom_map_data_for_atoms,
        all_extra_tiles=all_extra_tiles,
        all_extra_bgm=all_extra_bgm,
    )

    can_fast_prepare = (
        incremental
        and bool(deployed_files)
        and satisfied_dep_atoms is not None
        and dep_atoms.issubset(satisfied_dep_atoms)
    )

    if can_fast_prepare:
        t_fast0 = time.monotonic()
        config_path, _cfg_hash, _norm_cfg, _, _ = materialize_battle_config(
            sandbox_cfg,
            material_version=version_cached.material_version,
            resolved_operators=resolved_ops_fast,
            sandbox_dir=state / "sandbox-inputs",
            stage_id=str(stage_obj.get("id") or "sandbox"),
        )
        prep_meta: dict[str, Any] = {
            "config_path": str(config_path),
            "packages": 0,
            "selected_paths": 0,
            "elapsed": time.monotonic() - t_fast0,
            "incremental": True,
            "delta_path": None,
            "new_files": 0,
            "deployed_files": dict(deployed_files or {}),
            "fast_cache_hit": True,
            "dep_atoms": dep_atoms,
        }
        resolved_cfg_ops = resolved_ops_fast
    else:
        config_path, prep_meta = prepare_sandbox_battle(
            sandbox_cfg,
            state=state,
            extra_enemies=all_extra_enemies or None,
            extra_skills=all_extra_skills or None,
            extra_buffs=all_extra_buffs or None,
            extra_tokens=all_extra_tokens or None,
            extra_projectiles=all_extra_projectiles or None,
            extra_effects=all_extra_effects or None,
            extra_skins=all_extra_skins or None,
            extra_skill_icons=all_extra_skill_icons or None,
            extra_visual_operators=all_extra_visual_operators or None,
            extra_tiles=all_extra_tiles or None,
            extra_bgm=all_extra_bgm or None,
            runtime_dir=runtime_dir if slot else None,
            incremental=incremental,
            deployed_files=deployed_files,
            progress=progress,
        )
        prep_meta["fast_cache_hit"] = False
        prep_meta["dep_atoms"] = dep_atoms
        final_cfg = json.loads(config_path.read_bytes())
        resolved_cfg_ops = final_cfg.get("operators", [])

    name_to_id: dict[str, str] = {}
    for raw_op, resolved in zip(operators, resolved_cfg_ops):
        cid = resolved.get("id")
        if not cid:
            continue
        name_to_id[cid] = cid
        if isinstance(raw_op, str):
            name_to_id[raw_op.strip()] = cid
        elif isinstance(raw_op, dict) and raw_op.get("id"):
            name_to_id[str(raw_op["id"]).strip()] = cid
    for b in prepared_custom_bundles:
        cid = b["id"]
        name_to_id[cid] = cid
        if b.get("name"):
            name_to_id[str(b["name"]).strip()] = cid
    for t in all_custom_deck_tokens:
        tid = str(t["id"])
        name_to_id[tid] = tid
        if t.get("name"):
            name_to_id[str(t["name"]).strip()] = tid
    return config_path, prep_meta, name_to_id, stage_obj


__all__ = [
    "BattleSpec",
    "extract_battle_dep_atoms",
    "materialize_battle_config",
    "prepare_battle_config",
]
