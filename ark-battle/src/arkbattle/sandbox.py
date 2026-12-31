"""Universal Arknights Battle Sandbox: any main/activity/challenge/campaign stage or custom LevelData."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import time
from typing import Any

from arkbattle.wine_runner import lock_file, unlock_file

from arkbattle._runtime_bridge import (
    CODEC_SOURCE,
    COMMON_EFFECTS,
    DEPENDENCIES,
    PYTHON_TOOLS,
    SERVICE_TABLE_STEMS,
    STATE,
    TABLE_STEMS,
    AssetManager,
    FileVerifier,
    atomic_json,
    deploy_resources,
    install_player_program,
    install_runtime_materials,
    inventory_record,
    load_context,
    material_directory,
    open_reference_index,
    planning_environment,
    prepare_selection,
    resolve_runtime_paths,
    resolve_unity_runtime,
    scene_for_level,
    shared_reference_identity,
)
from arkbattle.client_tables import (
    DIFFICULTY_FROM_NAME,
    DIFFICULTY_NAMES,
    STAGE_TYPE_FROM_NAME,
    STAGE_TYPE_NAMES,
    load_stage_index,
)
from arkbattle.rune_packages import (
    normalize_blackboard_list,
    normalize_rune_packages,
    parse_difficulty_mask,
)

# Official Tales Within the Sand draggable/zoomable large-map camera plugin prefab
# (lives in `ui/sandboxv2/[uc]common.8597db.ab`).
LARGE_MAP_CAMERA_PLUGIN_ASSET = "ui/sandboxv2/[uc]common/battle/sandbox_battle_camera_plugin"

# Official scripted multi-arena camera-move plugin prefabs (staged ONLY when
# `components.camera.type == "scripted_move"`).
SCRIPTED_CAMERA_MOVE_ASSETS = (
    "ui/levelrelatedcameraplugin/common_camera_move_plugin",
    "ui/levelrelatedcameraplugin/act55side_camera_move_plugin",
)

AUTOCHESS_PRELOAD_EFFECTS = (
    "trap_acgarm_buff_loop_01",
    "map_act1autochess_place_01",
    "map_act1autochess_gainchess_01",
    "map_act1autochess_target_01",
    "map_act1autochess_warning_01",
    "map_v079_buff01",
    "map_v079_buff02",
    "map_v079_buff03",
    "map_v079_buff04",
    "trap_acgarm_start_01_up_trail",
    "common_071_map_2pieceset_01",
)

COOPERATE_PRELOAD_EFFECTS = (
    "mapeff_multiplayer_01",
    "mapeff_multiplayer_02",
    "mapeff_multiplayer_indicator_01",
    "mapeff_multiplayer_reborn_01",
    "common_multiplayer_1_01",
    "common_multiplayer_1_02",
    "common_multiplayer_1_03",
    "common_multiplayer_1_04",
    "common_multiplayer_1_05",
    "common_multiplayer_1_06",
    "common_multiplayer_1_07",
    "common_multiplayer_2_01",
    "common_multiplayer_2_02",
    "common_multiplayer_2_03",
    "common_multiplayer_2_04",
    "common_multiplayer_2_05",
    "common_multiplayer_2_06",
    "common_multiplayer_2_07",
    "common_multiplayer_teleport_1",
    "common_multiplayer_teleport_2",
    "common_direction_hint_1",
    "common_direction_hint_2",
    "common_direction_hint_3",
    "map_bossrush_retreat_02",
)


PLAYER_AVATAR_PRELOAD_ASSETS: tuple[tuple[str, str, bool], ...] = (
    ("ui/playeravatar/player_avatar_item", "Player avatar view prefab", False),
    ("arts/ui/playeravatar/pic_hub", "Player avatar SpriteHub", False),
    (
        "arts/ui/playeravatar/avatar_def_01",
        "Player avatar spritepack (covers all official static avatars)",
        False,
    ),
    (
        "ui/[uc]namecardv2/prefabs/name_card_short_bg_image",
        "Player short namecard background",
        True,
    ),
)


def _collect_player_avatar_resources(
    planner: Any,
    *,
    avatar_ids: tuple[str, ...] | list[str] = (),
) -> None:
    """Preload player avatar prefab, SpriteHub, and default avatar spritepack."""
    for logical, reason, optional in PLAYER_AVATAR_PRELOAD_ASSETS:
        planner.add(logical, reason, optional=optional)
    for raw_id in avatar_ids:
        aid = str(raw_id or "").strip()
        if not aid or aid.startswith("avatar_def_"):
            continue
        try:
            planner.hub("arts/ui/playeravatar/pic_hub", aid, f"Player avatar[{aid}]")
        except Exception:
            pass


def _collect_cooperate_resources(planner: Any, cfg: Mapping[str, Any], stage: Mapping[str, Any]) -> None:
    """Plan minimal official AB closure for 2-player real-time Cooperate (`CooperateGameMode`)."""
    del stage
    coop = cfg.get("cooperate") if isinstance(cfg.get("cooperate"), Mapping) else {}

    # 1. Required runtime tables
    planner.service_table("gamedata/excel/activity_table", "Cooperate requires ActivityDB")
    planner.service_table(
        "gamedata/battle/cooperate_battle_table",
        "Cooperate requires CooperateBattleDB",
    )

    # 2. Additive scene (`battle_additive_modules` built-in scene -> UIPageController dynamic_pages)
    #    + Cooperate battle UI plugin & battle state panels
    for logical, reason in (
        ("ui/configs/dynamic_pages", "Cooperate UIPageController dynamic pages (battle_additive_modules)"),
        ("ui/cooperate/battle/cooperate_battle_ui_plugin", "Cooperate battle UI plugin"),
        ("ui/cooperate/battle/panels/act_multi_v3_battle_state_alldead", "Cooperate all-dead battle state panel"),
        ("ui/cooperate/battle/panels/act_multi_v3_battle_state_loading", "Cooperate loading battle state panel"),
    ):
        planner.add(logical, reason, optional=False)

    # Player avatars & namecards (shared by settlement/UI)
    _collect_player_avatar_resources(
        planner,
        avatar_ids=[
            str(coop.get("player_avatar_id") or ""),
            str(coop.get("partner_avatar_id") or ""),
        ],
    )

    # Optional default battle emoticon theme
    planner.add(
        "ui/emoticon/theme/[uc]emoticon_basic/res_holder",
        "Cooperate default battle emoticon theme",
        optional=True,
    )

    # 3. Cooperate global buffs
    for gb_key in (
        "cooperate_common_global_buff",
        "cooperate_player_die",
    ):
        planner.route("globalbuff", gb_key, f"Cooperate globalBuff[{gb_key}]")

    # 4. Cooperate start/end tiles
    for tile_key in (
        "tile_end_cooperate",
        "tile_start_cooperate",
    ):
        planner.route("tile", tile_key, f"Cooperate tile[{tile_key}]")

    # 5. Cooperate preload effects (tile overlays, pin markers, teleports, direction hints, retreat FX)
    for eff_key in COOPERATE_PRELOAD_EFFECTS:
        planner.route("effect", eff_key, f"Cooperate preloadEffect[{eff_key}]")


def _collect_autochess_resources(planner: Any, cfg: Mapping[str, Any], stage: Mapping[str, Any]) -> None:
    """Plan minimal official AB closure for direct-boot AutoChess (`act3autochess`)."""
    ac = cfg.get("autochess") or {}
    activity_id = str(ac.get("activity_id") or "act3autochess").strip().lower()
    skin_id = str(ac.get("skin_id") or "ac_n_initial").strip().lower()
    level_id = str(stage.get("level_id") or "").strip().lower()
    map_stem = level_id.rsplit("/", 1)[-1] if level_id else "level_act3autochess_m01"

    planner.service_table("gamedata/excel/activity_table", "AutoChess requires ActivityDB")
    planner.service_table(
        "gamedata/battle/cooperate_battle_table",
        "AutoChess SocketNet.Update requires CooperateBattleDB.getMaxMsgCntInOneUpdate",
    )

    # 1. Core in-battle AutoChess UI + common + variant skin + scene effect profiles + globalbuffs
    for logical, reason in (
        ("ui/configs/dynamic_pages", "AutoChess UIPageController dynamic pages"),
        ("ui/autochess/[uc]autochessbattle/auto_chess_battle_ui_page", "AutoChess battle UI page"),
        (
            f"ui/autochess/[uc]autochessbattle/battle/{activity_id}_battle_ui_plugin",
            "AutoChess battle UI plugin",
        ),
        (
            f"ui/autochess/[uc]autochessbattle/battle/{activity_id}_battle_camera_plugin",
            "AutoChess battle camera plugin",
        ),
        ("ui/autochess/[uc]autochesscommon/auto_chess_reconnect_mask", "AutoChess common UI bundle"),
        ("ui/autochess/[uc]autochesscommon/arts/bandicon/band_icon_hub", "AutoChess band icons"),
        (f"ui/autochess/autochessvariantskin/[uc]{skin_id}/skin_config", "AutoChess variant skin"),
        ("arts/maps/sceneeffectprofile/ae_auto_chess", "AutoChess scene effect profile"),
        ("arts/maps/sceneeffectprofile/pp/pp_auto_chess", "AutoChess post-process profile"),
        ("battle/prefabs/[uc]globalbuffs/act1autochess_aceffect_band_2", "AutoChess globalbuffs bundle"),
        ("audio/sound_beta_2/persistse/autochess/autochess_a_bat_enrylmchfr", "AutoChess persist SE 0"),
        ("audio/sound_beta_2/persistse/autochess/autochess_b_ui_shop_buy_closure", "AutoChess persist SE 1"),
    ):
        planner.add(logical, reason, optional=False)

    # 1b. Player avatar prefab, SpriteHub, spritepack, namecard & basic emoticon theme
    _collect_player_avatar_resources(planner)
    planner.add(
        "ui/emoticon/theme/[uc]emoticon_autochess_basic/res_holder",
        "AutoChess default battle emoticon theme",
        optional=True,
    )

    # 2. Preload AutoChess battle effects from battle_misc_table.AUTOCHESS.effectConfig.preloadEffects
    for eff in AUTOCHESS_PRELOAD_EFFECTS:
        planner.route("effect", eff, f"AutoChess preloadEffect[{eff}]")

    # 3. Sub-map prefabs & sub-level tile/env definitions (_sub_01 SELF, _sub_02 HELP, _sub_03 BOSS)
    if level_id:
        for sub_idx in ("01", "02", "03"):
            sub_stem = f"{map_stem}_sub_{sub_idx}"
            sub_prefab = f"battle/prefabs/levelprefabs/{level_id}/{sub_stem}/{sub_stem}"
            planner.add(sub_prefab, f"AutoChess sub-map prefab {sub_stem}")
            sub_level = f"gamedata/levels/{level_id}/{sub_stem}"
            try:
                sub_asset = planner.index.asset(sub_level, allow_missing=True)
            except Exception:
                sub_asset = None
            if sub_asset is not None:
                planner.add(sub_level, f"AutoChess sub-level {sub_stem}")
                try:
                    sub_res = planner.asset_fact(
                        "level_v5",
                        sub_asset,
                        lambda a=sub_asset: planner.read_level(a),
                        complete=lambda value: not value["unparsed_selected_fields"],
                    )
                    sub_data = sub_res["resource_references"]
                    for row in sub_data.get("tiles") or []:
                        planner.route("tile", row["tileKey"], f"AutoChess {sub_stem} tile")
                    for gb in sub_data.get("globalBuffs") or []:
                        if isinstance(gb, dict) and gb.get("prefabKey"):
                            planner.route("globalbuff", gb["prefabKey"], f"AutoChess {sub_stem} globalBuff")
                except Exception:
                    pass

    # 4. Preload wave level references (enemies/tiles/buffs) for requested waves (default: round 1..3 + escaped)
    wave_ids = ac.get("preload_waves")
    if wave_ids is None:
        wave_ids = [
            f"activities/{activity_id}/level_{activity_id}_01",
            f"activities/{activity_id}/level_{activity_id}_02",
            f"activities/{activity_id}/level_{activity_id}_03",
            f"activities/{activity_id}/level_{activity_id}_escaped_single",
        ]
    for wid in wave_ids:
        wpath = f"gamedata/levels/{str(wid).strip().lower()}"
        try:
            wasset = planner.index.asset(wpath, allow_missing=True)
        except Exception:
            wasset = None
        if wasset is None:
            continue
        planner.add(wpath, f"AutoChess wave {wid}")
        try:
            wres = planner.asset_fact(
                "level_v5",
                wasset,
                lambda a=wasset: planner.read_level(a),
                complete=lambda value: not value["unparsed_selected_fields"],
            )
            wdata = wres["resource_references"]
            for row in wdata.get("enemy_db_references") or []:
                planner.enemy(
                    row["id"],
                    f"AutoChess wave {wid} enemy[{row['id']}]",
                    row.get("level") or 0,
                    row.get("overwritten_resource_fields"),
                    use_db=row.get("useDb", True),
                )
            for aid in wdata.get("audio_identities") or []:
                if aid:
                    planner.audio_identities.add(str(aid))
        except Exception:
            pass

    # 4b. Preload dynamic random/special enemy pool (enemyInfoDict + specialEnemyInfoDict)
    for eid in ac.get("preload_enemies") or ():
        eid_s = str(eid or "").strip()
        if eid_s:
            planner.enemy(eid_s, f"AutoChess dynamic enemy[{eid_s}]", 0, use_db=True)

    # 4c. AutoChess UI icons & battle/boss BGM
    for extra_logical in (
        "arts/misc/profession_icons_v2_hub",
        "arts/misc/profession_icons_hub",
        "audio/sound_beta_2/general/g_ui/g_ui_popup",
        "audio/sound_beta_2/music/act28side/m_bat_act28side_intro",
        "audio/sound_beta_2/music/act28side/m_bat_act28side_loop",
        "audio/sound_beta_2/music/act1autochess/m_bat_act1autochess_intro",
        "audio/sound_beta_2/music/act1autochess/m_bat_act1autochess_loop",
        "audio/sound_beta_2/music/act3autochess/m_boss1_act3autochess_intro",
        "audio/sound_beta_2/music/act3autochess/m_boss1_act3autochess_loop",
        "audio/sound_beta_2/music/act3autochess/m_boss2_act3autochess_intro",
        "audio/sound_beta_2/music/act3autochess/m_boss2_act3autochess_loop",
        "audio/sound_beta_2/music/act3autochess/m_sys_act3autochess_intro",
        "audio/sound_beta_2/music/act3autochess/m_sys_act3autochess_loop",
        "audio/sound_beta_2/music/sandbox_2/m_bat_sandbox_2_boss_intro",
        "audio/sound_beta_2/music/sandbox_2/m_bat_sandbox_2_boss_loop",
    ):
        planner.add(extra_logical, "AutoChess UI/BGM", optional=True)

    # 5. Preload AutoChess trap/equip tokens if requested
    for trap_key in ac.get("preload_traps") or ():
        tk = str(trap_key or "").strip()
        if tk:
            planner.token(tk, f"AutoChess trap[{tk}]", 0, skill_index=0, skill_level=1)
            planner.token_art(tk, 0, f"AutoChess trap[{tk}]")


def extract_custom_map_deps(custom_map_data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Extract explicit camera type, vision mode, director tile_keys, and director audio keys from a map_config."""
    if not isinstance(custom_map_data, Mapping):
        return {
            "has_camera_component": False,
            "camera_type": "none",
            "vision_mode": "none",
            "director_tiles": [],
            "director_bgms": [],
            "director_ses": [],
        }
    comps = custom_map_data.get("components")
    has_cam = False
    cam_type = "none"
    vis_mode = "none"
    if isinstance(comps, Mapping):
        cam = comps.get("camera")
        if isinstance(cam, Mapping) and "type" in cam:
            has_cam = True
            cam_type = str(cam.get("type") or "none").strip().lower()
        vis = comps.get("vision")
        if isinstance(vis, Mapping) and "mode" in vis:
            vis_mode = str(vis.get("mode") or "none").strip().lower()

    tiles: list[str] = []
    seen_tiles: set[str] = set()
    bgms: list[str] = []
    seen_bgms: set[str] = set()
    ses: list[str] = []
    seen_ses: set[str] = set()
    for rule in custom_map_data.get("director") or []:
        if not isinstance(rule, Mapping):
            continue
        for act in rule.get("do") or []:
            if not isinstance(act, Mapping):
                continue
            aname = str(act.get("action") or "").strip()
            if aname == "tile.set_tile_type":
                tk = str(act.get("tile_key") or "").strip()
                if tk and tk not in seen_tiles:
                    seen_tiles.add(tk)
                    tiles.append(tk)
            elif aname == "audio.play_bgm":
                bgm = str(act.get("bgm") or "").strip()
                if bgm and bgm not in seen_bgms:
                    seen_bgms.add(bgm)
                    bgms.append(bgm)
            elif aname == "audio.play_se":
                se = str(act.get("signal") or "").strip()
                if se and se not in seen_ses:
                    seen_ses.add(se)
                    ses.append(se)
    return {
        "has_camera_component": has_cam,
        "camera_type": cam_type,
        "vision_mode": vis_mode,
        "director_tiles": tiles,
        "director_bgms": bgms,
        "director_ses": ses,
    }


def level_enables_large_map_camera(level_json: Mapping[str, Any] | None) -> bool:
    """Return True when a level enables the draggable large-map camera via ``options.configBlackBoard``."""
    if not isinstance(level_json, Mapping):
        return False
    if str(level_json.get("cameraPlugin") or "").strip().lower() == "sandbox_battle_camera_plugin":
        return True
    opts = level_json.get("options")
    if not isinstance(opts, Mapping):
        return False
    cbb = opts.get("configBlackBoard")
    if not isinstance(cbb, list):
        return False
    for item in cbb:
        if not isinstance(item, Mapping):
            continue
        if str(item.get("key") or "").strip().lower() != "enable_camera":
            continue
        val = item.get("value")
        if val is not None:
            try:
                if float(val) > 0.0:
                    return True
            except (TypeError, ValueError):
                pass
        vstr = str(item.get("valueStr") or "").strip().lower()
        if vstr in ("1", "true", "yes"):
            return True
    return False


def resolve_explicit_camera_type(
    custom_map_data: Mapping[str, Any] | None,
    level_json: Mapping[str, Any] | None,
) -> str:
    """Resolve the explicitly mounted camera plugin type (``"none" | "draggable" | "scripted_move"``)."""
    cm = extract_custom_map_deps(custom_map_data)
    if cm["has_camera_component"]:
        return cm["camera_type"]
    if level_enables_large_map_camera(level_json):
        return "draggable"
    if isinstance(level_json, Mapping):
        cp = str(level_json.get("cameraPlugin") or "").strip().lower()
        if cp in ("common_camera_move_plugin", "act55side_camera_move_plugin"):
            return "scripted_move"
    return "none"


def resolve_stage_spec(
    stages: dict[str, dict],
    query: str,
    *,
    challenge: bool = False,
    six_star: bool = False,
) -> dict:
    """Resolve a stage by stageId, levelId, code (e.g. '1-7', '7-18'), or Chinese name."""
    q = query.strip()
    found = None
    if q in stages:
        found = stages[q]
    else:
        q_low = q.lower()
        for row in stages.values():
            if row["levelId"].lower() == q_low:
                found = row
                break
        if found is None:
            code_matches = [r for r in stages.values() if r["code"].lower() == q_low]
            if code_matches:
                code_matches.sort(key=lambda r: (r["difficulty"] != 1, r["stageType"], r["stageId"]))
                found = code_matches[0]
        if found is None:
            name_matches = [r for r in stages.values() if r["name"] == q]
            if name_matches:
                name_matches.sort(key=lambda r: (r["difficulty"] != 1, r["stageType"], r["stageId"]))
                found = name_matches[0]
        if found is None and "/" in q:
            return {
                "stageId": q.rsplit("/", 1)[-1],
                "levelId": q,
                "code": q.rsplit("/", 1)[-1],
                "name": q.rsplit("/", 1)[-1],
                "stageType": 0,
                "stageTypeName": "MAIN",
                "difficulty": 2 if challenge else (8 if six_star else 1),
                "difficultyName": "FOUR_STAR" if challenge else ("SIX_STAR" if six_star else "NORMAL"),
                "isPredefined": False,
                "isHardPredefined": False,
            }
    if found is None:
        raise ValueError(f"找不到关卡：{query}（可尝试 stageId / 关卡代号如 1-7 / 中文名 / levelId）")

    if challenge and found.get("hardStagedId") and found["hardStagedId"] in stages:
        found = stages[found["hardStagedId"]]
    elif six_star and found.get("sixStarStageId") and found["sixStarStageId"] in stages:
        found = stages[found["sixStarStageId"]]
    elif challenge:
        found = {**found, "difficulty": 2, "difficultyName": "FOUR_STAR"}
    elif six_star:
        found = {**found, "difficulty": 8, "difficultyName": "SIX_STAR"}
    return dict(found)


def resolve_operator_spec(item: str | dict, common_operators: dict) -> dict:
    """Resolve an operator by Chinese name, char_* ID, or rich dict into a complete OperatorInput."""
    spec = {"id": item} if isinstance(item, str) else dict(item)
    raw_id = str(spec["id"]).strip()
    entry = common_operators.get(raw_id)
    if entry is None:
        matches = [
            row
            for row in common_operators.values()
            if row.get("name") == raw_id and row.get("phases")
        ]
        if not matches:
            matches = [
                row
                for row in common_operators.values()
                if row.get("appellation", "").lower() == raw_id.lower() and row.get("phases")
            ]
        if not matches:
            raise ValueError(f"找不到干员：{raw_id}")
        matches.sort(key=lambda r: (bool(r.get("isNotObtainable")), r["id"]))
        entry = matches[0]

    char_id = entry["id"]
    base_id = entry.get("base_id") or char_id
    template_id = spec.get("template_id") or entry.get("template_id")
    if not template_id:
        if base_id != char_id:
            template_id = char_id
        elif len(entry.get("template_ids") or ()) > 1:
            template_id = entry.get("default_template_id") or char_id
    elif template_id == char_id and base_id == char_id and len(entry.get("template_ids") or ()) <= 1:
        template_id = None
    phases = entry.get("phases") or []
    max_phase = len(phases) - 1 if phases else 0
    phase = int(spec["phase"]) if "phase" in spec and spec["phase"] is not None else max_phase
    phase = max(0, min(phase, max_phase))
    max_levels = entry.get("max_levels") or {}
    default_lvl = int(max_levels.get(str(phase), phases[phase].get("maxLevel", 1) if phases else 1))
    level = int(spec["level"]) if "level" in spec and spec["level"] is not None else default_lvl

    skills = entry.get("skills") or []
    if "skill_index" in spec and spec["skill_index"] is not None:
        skill_index = int(spec["skill_index"])
    else:
        skill_index = len(skills) - 1 if skills else -1
    skill_id = spec.get("skill_id")
    if skill_id is None and 0 <= skill_index < len(skills):
        skill_id = skills[skill_index].get("skillId") or ""
    skill_level = int(spec.get("skill_level", 10 if (skill_index >= 0 and phase == 2) else 7))
    if skill_index < 0:
        skill_level = 1

    skin_id = spec.get("skin_id")
    skin_data = entry.get("skin_data") or {}
    if not skin_id:
        default_skins = entry.get("default_skins") or {}
        eligible_phases = [int(p) for p in default_skins if int(p) <= phase]
        if eligible_phases:
            skin_id = default_skins[str(max(eligible_phases))]
        else:
            skin_id = entry.get("default_skin_id") or next(iter(skin_data.keys()), "")
    skin_obj = skin_data.get(skin_id) or {}
    avatar_id = (
        spec.get("avatar_id")
        or skin_obj.get("m_avatarId")
        or entry.get("default_avatar")
        or char_id
    )
    sub_profession_id = spec.get("sub_profession_id") or entry.get("subProfessionId") or ""

    module = spec.get("module")
    if isinstance(module, str):
        module = {"id": module, "level": 3}
    elif isinstance(module, Mapping):
        mid = str(module.get("id") or "").strip()
        module = {"id": mid, "level": max(1, min(3, int(module.get("level", 3))))} if mid else None

    if "potential_rank" in spec and spec["potential_rank"] is not None:
        potential_rank = max(0, min(5, int(spec["potential_rank"])))
    elif "potential" in spec and spec["potential"] is not None:
        potential_rank = max(0, min(5, int(spec["potential"]) - 1))
    else:
        potential_rank = 0

    if "favor_battle_phase" in spec and spec["favor_battle_phase"] is not None:
        favor_battle_phase = max(0, min(100, int(spec["favor_battle_phase"])))
    elif "favor_percent" in spec and spec["favor_percent"] is not None:
        favor_pct = max(0, min(200, int(spec["favor_percent"])))
        favor_battle_phase = favor_pct // 2
    else:
        favor_battle_phase = 0

    raw_masters = spec.get("battle_masters")
    norm_masters: list[dict[str, Any]] = []
    if isinstance(raw_masters, Mapping):
        for mk, mlv in raw_masters.items():
            mid = str(mk or "").strip()
            lv_i = int(mlv or 0)
            if mid and lv_i > 0:
                norm_masters.append({"id": mid, "level": max(1, min(3, lv_i))})
    elif isinstance(raw_masters, list):
        for mrow in raw_masters:
            if not isinstance(mrow, Mapping):
                continue
            mid = str(mrow.get("id") or "").strip()
            lv_i = int(mrow.get("level", 0) or 0)
            if mid and lv_i > 0:
                norm_masters.append({"id": mid, "level": max(1, min(3, lv_i))})

    return {
        "id": char_id,
        "base_id": base_id,
        "template_id": template_id or None,
        "skin_id": skin_id,
        "avatar_id": avatar_id,
        "sub_profession_id": sub_profession_id,
        "skill_id": skill_id or None,
        "phase": phase,
        "level": level,
        "potential_rank": potential_rank,
        "favor_battle_phase": favor_battle_phase,
        "skill_index": skill_index,
        "skill_level": skill_level,
        "module": module,
        "battle_masters": norm_masters,
    }


def extract_custom_operator_defs(
    sandbox_cfg: Mapping[str, Any],
    *,
    manifest_local_path: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Collect custom operator definitions declared by a manifest (inline or file) if present."""
    doc: Mapping[str, Any] | None = None
    if isinstance(sandbox_cfg.get("custom_manifest"), Mapping):
        doc = sandbox_cfg["custom_manifest"]
    else:
        cand_path: Path | None = manifest_local_path
        if cand_path is None and sandbox_cfg.get("custom_manifest_path"):
            raw_p = str(sandbox_cfg["custom_manifest_path"])
            if len(raw_p) >= 3 and raw_p[0].upper() == "Z" and raw_p[1:3] in (":\\", ":/"):
                cand_path = Path(raw_p[2:].replace("\\", "/"))
            else:
                cand_path = Path(raw_p)
        if cand_path is not None and cand_path.is_file():
            try:
                loaded = json.loads(cand_path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    doc = loaded
            except (OSError, ValueError):
                doc = None
    if not isinstance(doc, Mapping):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for op in (*(doc.get("operators") or ()), *(doc.get("characters") or ())):
        if not isinstance(op, Mapping):
            continue
        cid = str(op.get("id") or "").strip()
        if not cid:
            continue
        op_d = dict(op)
        out[cid] = op_d
        cname = str(op.get("name") or "").strip()
        if cname and cname not in out:
            out[cname] = op_d
    return out


def resolve_operator_or_custom(
    item: str | dict,
    common_operators: dict,
    custom_op_defs: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict:
    """Resolve an official operator via ``resolve_operator_spec``, falling back to declared custom manifest ops."""
    try:
        return resolve_operator_spec(item, common_operators)
    except ValueError:
        if not custom_op_defs:
            raise
        spec = {"id": item} if isinstance(item, str) else dict(item)
        raw_id = str(spec.get("id") or "").strip()
        cdef = custom_op_defs.get(raw_id)
        if cdef is None:
            raise
        cid = str(cdef.get("id") or raw_id)
        skills = cdef.get("skills") or []
        skill_index = (
            int(spec["skill_index"])
            if "skill_index" in spec and spec["skill_index"] is not None
            else (len(skills) - 1 if skills else -1)
        )
        skill_id = spec.get("skill_id")
        if skill_id is None and 0 <= skill_index < len(skills) and isinstance(skills[skill_index], Mapping):
            skill_id = skills[skill_index].get("id") or skills[skill_index].get("skillId") or ""
        phase = int(spec["phase"]) if "phase" in spec and spec["phase"] is not None else 2
        level = int(spec["level"]) if "level" in spec and spec["level"] is not None else 90
        skill_level = int(spec.get("skill_level", 10 if (skill_index >= 0 and phase == 2) else 7))
        skin_id = str(spec.get("skin_id") or cdef.get("skin_id") or "")
        module = spec.get("module")
        if isinstance(module, str):
            module = {"id": module, "level": 3}
        elif isinstance(module, Mapping):
            mid = str(module.get("id") or "").strip()
            module = {"id": mid, "level": max(1, min(3, int(module.get("level", 3))))} if mid else None
        else:
            module = None
        return {
            "id": cid,
            "base_id": cid,
            "template_id": None,
            "skin_id": skin_id,
            "avatar_id": str(spec.get("avatar_id") or cid),
            "sub_profession_id": str(spec.get("sub_profession_id") or cdef.get("sub_profession_id") or ""),
            "skill_id": skill_id or None,
            "phase": phase,
            "level": level,
            "potential_rank": max(0, min(5, int(spec.get("potential_rank") or 0))),
            "favor_battle_phase": max(0, min(100, int(spec.get("favor_battle_phase") or 0))),
            "skill_index": skill_index,
            "skill_level": skill_level,
            "module": module,
            "battle_masters": list(spec.get("battle_masters") or []),
        }


def _build_planner_level_view(level_json: Mapping[str, Any]) -> dict[str, Any]:
    """Supply a non-mutating merged view of custom ``LevelData`` matching ``Planner.runes()`` expectations."""
    view: dict[str, Any] = dict(level_json)
    if "enemy_db_references" not in view:
        view["enemy_db_references"] = [
            dict(ref)
            for ref in (level_json.get("enemyDbRefs") or [])
            if isinstance(ref, Mapping) and ref.get("id")
        ]
    if "legacy_enemies" not in view and isinstance(level_json.get("enemies"), list):
        view["legacy_enemies"] = list(level_json["enemies"])
    if "config_blackboard" not in view:
        opts = level_json.get("options")
        if isinstance(opts, Mapping) and "configBlackBoard" in opts:
            view["config_blackboard"] = opts.get("configBlackBoard")
    raw_runes = level_json.get("runes")
    if isinstance(raw_runes, list):
        norm_runes: list[dict[str, Any]] = []
        for rune in raw_runes:
            if isinstance(rune, Mapping):
                rcopy = dict(rune)
                rcopy["difficultyMask"] = parse_difficulty_mask(rune.get("difficultyMask", 0))
                norm_runes.append(rcopy)
        view["runes"] = norm_runes
    return view


def _route_global_buff_secondary_assets(
    planner: Any,
    prefab_key: str,
    override_camera_effect: Any,
    blackboard: Any,
    reason: str,
) -> None:
    """Route secondary effect/buff assets referenced by a ``LevelData.globalBuffs`` or override entry."""
    if isinstance(override_camera_effect, str) and override_camera_effect.strip():
        planner.route("effect", override_camera_effect.strip(), f"{reason}.overrideCameraEffect")
    if not blackboard:
        return
    try:
        rows = normalize_blackboard_list(blackboard)
    except ValueError:
        rows = []
    bb_str = {
        row["key"].casefold(): row["valueStr"]
        for row in rows
        if isinstance(row.get("valueStr"), str) and row["valueStr"]
    }
    if effect_key := bb_str.get("effect"):
        planner.route("effect", effect_key, f"{reason}.blackboard.effect")
    if prefab_key == "create_buff_by_id":
        if buff_key := bb_str.get("buff_key"):
            planner.buff(buff_key, f"{reason}.blackboard.buff_key")


def _collect_custom_level_resources(
    planner,
    level_json: dict,
    scene_override: str | None,
    has_external_scene_bundle: bool = False,
    has_custom_map: bool = False,
    use_native_scene: bool = False,
) -> None:
    """Trace every asset referenced by a full custom LevelData JSON."""
    planner.level_data = _build_planner_level_view(level_json)
    planner.collect_audio_identities(level_json)
    if not has_external_scene_bundle:
        scene_key = str(scene_override or "").strip()
        if not scene_key:
            if has_custom_map and not use_native_scene:
                scene_key = "empty_scene"
            else:
                pairs = planner.level_scene_pairs()
                lid = (level_json.get("levelId") or level_json.get("mapId") or "").lower()
                if lid and not lid.startswith("custom/"):
                    try:
                        scene_key = scene_for_level(pairs, lid)
                    except (KeyError, ValueError):
                        scene_key = lid
        if not scene_key and has_custom_map:
            scene_key = "empty_scene"
        if not scene_key:
            raise ValueError("自定义 LevelData JSON 必须指定 stage.scene_name、external_scene_bundle 或可映射的 levelId")
        if scene_key.lower() == "empty_scene":
            # Zero-Shell empty_scene is built into Unity BuildSettings (no scene AB needed).
            planner.scene_name = "empty_scene"
        else:
            planner.scene_name = f"scenes/{scene_key}/{scene_key.rsplit('/', 1)[-1]}"
            planner.add(planner.scene_name, "sandbox custom LevelData scene")

    for ref in level_json.get("enemyDbRefs") or []:
        if not isinstance(ref, dict) or not ref.get("id"):
            continue
        planner.enemy(
            ref["id"],
            f"custom.enemyDbRefs[{ref['id']}]",
            int(ref.get("level") or 0),
            ref.get("overwrittenData"),
            use_db=bool(ref.get("useDb", True)),
        )
    for idx, row in enumerate(level_json.get("enemies") or []):
        if not isinstance(row, dict) or not row.get("key"):
            continue
        planner.enemy(
            row.get("alias") or row["key"],
            f"custom.enemies[{idx}]",
            resource_override={
                "prefabKey": row["key"],
                "levelType": row.get("levelType", 0),
                "skills": row.get("skills"),
                "talentBlackboard": row.get("talentBlackboard"),
            },
            use_db=False,
        )
    map_data = level_json.get("mapData") or {}
    for tile in map_data.get("tiles") or []:
        if isinstance(tile, dict) and tile.get("tileKey"):
            planner.route("tile", tile["tileKey"], "custom.mapData.tiles")
            for eff in tile.get("effects") or []:
                if isinstance(eff, dict) and eff.get("key"):
                    planner.route("effect", str(eff["key"]), "custom.mapData.tiles.effects")
    for eff in map_data.get("effects") or []:
        if isinstance(eff, dict) and eff.get("key"):
            planner.route("effect", str(eff["key"]), "custom.mapData.effects")
    for field in ("predefines", "hardPredefines"):
        section = level_json.get(field) or {}
        for kind in ("tokenInsts", "tokenCards"):
            for row in section.get(kind) or []:
                planner.predefined_token(row, f"custom.{field}.{kind}", card=(kind == "tokenCards"))
        for kind in ("characterInsts", "characterCards"):
            for row in section.get(kind) or []:
                planner.predefined_character(row, f"custom.{field}.{kind}")
    for idx, gb in enumerate(level_json.get("globalBuffs") or []):
        if isinstance(gb, dict) and gb.get("prefabKey"):
            reason = f"custom.globalBuffs[{idx}]"
            planner.route("globalbuff", gb["prefabKey"], reason)
            _route_global_buff_secondary_assets(
                planner,
                str(gb["prefabKey"]),
                gb.get("overrideCameraEffect"),
                gb.get("blackboard"),
                reason,
            )
    if level_json.get("operaConfig"):
        planner.opera(level_json["operaConfig"], "custom.operaConfig")


def _sync_runtime_slot(src_runtime: Path, dst_runtime: Path) -> None:
    """Mirror master runtime dir to an isolated per-worker slot via fast hardlinks."""
    src_runtime = src_runtime.resolve()
    dst_runtime = dst_runtime.resolve()
    if src_runtime == dst_runtime:
        return
    dst_runtime.mkdir(parents=True, exist_ok=True)
    for root, _dirs, files in os.walk(src_runtime):
        rel_root = Path(root).relative_to(src_runtime)
        dst_dir = dst_runtime / rel_root
        dst_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if rel_root == Path(".") and fname in ("arkstudio-startup.log",):
                continue
            src_file = Path(root) / fname
            dst_file = dst_dir / fname
            if rel_root == Path(".") and fname == "prepared-resources.json":
                tmp_dst = dst_dir / f".{fname}.{os.getpid()}.tmp"
                shutil.copy2(src_file, tmp_dst)
                os.replace(tmp_dst, dst_file)
                continue
            try:
                if dst_file.exists():
                    s_st = src_file.stat()
                    d_st = dst_file.stat()
                    if s_st.st_ino == d_st.st_ino and s_st.st_dev == d_st.st_dev:
                        continue
                    dst_file.unlink()
                os.link(src_file, dst_file)
            except OSError:
                shutil.copy2(src_file, dst_file)


def prepare_sandbox_battle(
    sandbox_config: dict,
    *,
    state: Path = STATE,
    extra_enemies: list[str] | None = None,
    extra_skills: list[str] | None = None,
    extra_buffs: list[str] | None = None,
    extra_tokens: list[str] | None = None,
    extra_projectiles: list[str] | None = None,
    extra_effects: list[str] | None = None,
    extra_skins: list[str] | None = None,
    extra_skill_icons: list[str] | None = None,
    extra_visual_operators: list[str | dict] | None = None,
    extra_tiles: list[str] | None = None,
    extra_bgm: list[str] | None = None,
    runtime_dir: Path | None = None,
    incremental: bool = False,
    deployed_files: dict[str, str] | None = None,
    progress=lambda *a, **k: None,
) -> tuple[Path, dict]:
    """Plan minimal AB bundle closure, transcode via native Rust lz4ak, deploy runtime, and write battle config JSON."""
    state = Path(state).resolve()
    state.mkdir(parents=True, exist_ok=True)
    lock_path = state / "prepare.lock"
    with lock_path.open("a+") as lock_fh:
        lock_file(lock_fh)
        try:
            return _prepare_sandbox_battle_locked(
                sandbox_config,
                state=state,
                extra_enemies=extra_enemies,
                extra_skills=extra_skills,
                extra_buffs=extra_buffs,
                extra_tokens=extra_tokens,
                extra_projectiles=extra_projectiles,
                extra_effects=extra_effects,
                extra_skins=extra_skins,
                extra_skill_icons=extra_skill_icons,
                extra_visual_operators=extra_visual_operators,
                extra_tiles=extra_tiles,
                extra_bgm=extra_bgm,
                runtime_dir=runtime_dir,
                incremental=incremental,
                deployed_files=deployed_files,
                progress=progress,
            )
        finally:
            unlock_file(lock_fh)


def _prepare_sandbox_battle_locked(
    sandbox_config: dict,
    *,
    state: Path = STATE,
    extra_enemies: list[str] | None = None,
    extra_skills: list[str] | None = None,
    extra_buffs: list[str] | None = None,
    extra_tokens: list[str] | None = None,
    extra_projectiles: list[str] | None = None,
    extra_effects: list[str] | None = None,
    extra_skins: list[str] | None = None,
    extra_skill_icons: list[str] | None = None,
    extra_visual_operators: list[str | dict] | None = None,
    extra_tiles: list[str] | None = None,
    extra_bgm: list[str] | None = None,
    runtime_dir: Path | None = None,
    incremental: bool = False,
    deployed_files: dict[str, str] | None = None,
    progress=lambda *a, **k: None,
) -> tuple[Path, dict]:
    from arkbattle.prepare import materialize_battle_config

    version = load_context(state, material_directory(state=state))
    unity = resolve_unity_runtime(
        state, explicit_source=DEPENDENCIES / "unity-runtime", allow_download=False
    )
    paths = resolve_runtime_paths(state=state, dependencies=DEPENDENCIES, unity_runtime=unity)
    mgr = AssetManager(state=state, runtime_paths=paths)
    try:
        common = mgr.catalog_common(version)
        common_ops_all = {
            **common.data["operators"],
            **(common.data.get("templates") or {}),
        }
        args = mgr._request(None, version=version, topic_id="rogue_6", progress=progress)

        custom_op_defs = extract_custom_operator_defs(sandbox_config)
        resolved_ops = [
            resolve_operator_or_custom(op, common_ops_all, custom_op_defs)
            for op in sandbox_config.get("operators", [])
        ]
        normalized_sandbox_config = dict(sandbox_config)
        raw_coop = normalized_sandbox_config.get("cooperate")
        coop_enabled = isinstance(raw_coop, Mapping) and bool(raw_coop.get("enabled", True))
        resolved_partner_ops: list[dict[str, Any]] = []
        if coop_enabled:
            resolved_partner_ops = [
                resolve_operator_or_custom(op, common_ops_all, custom_op_defs)
                for op in (raw_coop.get("partner_operators") or [])
            ]
            if str(normalized_sandbox_config.get("mode") or "DEFAULT").upper() == "DEFAULT":
                normalized_sandbox_config["mode"] = "COOPERATE"
            if not normalized_sandbox_config.get("game_tag"):
                normalized_sandbox_config["game_tag"] = "multiplay"
        if normalized_sandbox_config.get("rune_packages") is not None:
            normalized_sandbox_config["rune_packages"] = normalize_rune_packages(
                normalized_sandbox_config["rune_packages"]
            )
        stage = normalized_sandbox_config["stage"]
        config_path, config_hash, cfg, custom_level_data, custom_map_data = materialize_battle_config(
            normalized_sandbox_config,
            material_version=version.material_version,
            resolved_operators=resolved_ops,
            sandbox_dir=state / "sandbox-inputs",
            stage_id=str(stage.get("id") or "sandbox"),
            resolved_partner_operators=resolved_partner_ops if coop_enabled else None,
        )
        has_ext_scene = bool(cfg.get("external_scene_bundle"))

        mode = cfg.get("mode", "DEFAULT")
        game_tag = cfg.get("game_tag", "")
        stage_type = stage.get("stage_type")
        if isinstance(stage_type, str):
            stage_type = STAGE_TYPE_FROM_NAME[stage_type]

        ops_desc = (
            f"{len(resolved_ops)}+{len(resolved_partner_ops)}"
            if resolved_partner_ops
            else str(len(resolved_ops))
        )
        progress(
            f"Planning minimal AB closure for {stage.get('code') or stage.get('id')} "
            f"(mode={mode}, diff={stage.get('difficulty')}, ops={ops_desc})..."
        )
        t0 = time.monotonic()
        with FileVerifier(state) as verifier, ExitStack() as stack:
            references = stack.enter_context(
                open_reference_index(
                    mgr.layout.references,
                    shared_reference_identity(
                        (args.materials / "manifest.json").read_bytes(),
                        materials_dir=args.materials,
                    ),
                )
            )
            make_planner = stack.enter_context(
                planning_environment(
                    args.resources,
                    args.materials,
                    args.metadata,
                    PYTHON_TOOLS,
                    CODEC_SOURCE,
                    args.client,
                    {},
                    references,
                    verifier,
                )
            )
            planner_stage = dict(stage)
            if isinstance(planner_stage.get("difficulty"), str):
                planner_stage["difficulty"] = DIFFICULTY_FROM_NAME.get(planner_stage["difficulty"].upper(), 1)
            planner_snapshot = {
                "schema": "ark-sandbox-battle-v1",
                "material_version": version.material_version,
                "source_manifest_sha256": version.manifest_sha256,
                "catalog_sha256": common.sha256,
                "stage": planner_stage,
                "operators": [*resolved_ops, *resolved_partner_ops],
                "rune_packages": cfg.get("rune_packages") or [],
                "roguelike": cfg.get("roguelike") or {},
            }
            planner = make_planner(planner_snapshot, common.data)
            planner.game_tag = game_tag
            planner.require_tables()
            if stage_type == 6:  # CAMPAIGN
                planner.service_table(TABLE_STEMS["CampaignDB"], "Sandbox CAMPAIGN stage requires CampaignDB")
            if cfg.get("autochess"):
                _collect_autochess_resources(planner, cfg, stage)
            if coop_enabled or str(mode or "").strip().upper() == "COOPERATE":
                _collect_cooperate_resources(planner, cfg, stage)
            planner.add_common_roots("sandbox common battle/service resource")
            for key in COMMON_EFFECTS:
                planner.route("effect", key, "sandbox common effect preload")
            for stem in SERVICE_TABLE_STEMS:
                try:
                    planner.add(planner.index.table_name(stem), "sandbox required service/table")
                except ValueError as err:
                    planner.issue(stem, err)

            if custom_level_data is not None:
                _collect_custom_level_resources(
                    planner,
                    custom_level_data,
                    stage.get("scene_name"),
                    has_external_scene_bundle=has_ext_scene,
                    has_custom_map=bool(custom_map_data),
                    use_native_scene=bool((custom_map_data or {}).get("use_native_scene")),
                )
            else:
                planner.collect_level_resources(
                    stage["level_id"],
                    mode_id=(cfg.get("roguelike") or {}).get("topic_id"),
                )
                if stage.get("scene_name") and not has_ext_scene:
                    sc = str(stage["scene_name"]).strip()
                    if sc and sc.lower() != "empty_scene":
                        planner.add(f"scenes/{sc}/{sc.rsplit('/', 1)[-1]}", "sandbox scene_name override")

            cm_deps = extract_custom_map_deps(custom_map_data)
            eff_cam = resolve_explicit_camera_type(custom_map_data, planner.level_data)
            if eff_cam == "draggable":
                planner.add(LARGE_MAP_CAMERA_PLUGIN_ASSET, "explicit components.camera.type=draggable plugin")
            elif eff_cam == "scripted_move":
                for cam_asset in SCRIPTED_CAMERA_MOVE_ASSETS:
                    planner.add(cam_asset, "explicit components.camera.type=scripted_move plugin")

            for tk in (*cm_deps["director_tiles"], *(extra_tiles or ())):
                tk_s = str(tk or "").strip()
                if tk_s:
                    planner.route("tile", tk_s, f"custom_map.director.tile[{tk_s}]")
            for bgm in (*cm_deps["director_bgms"], *(extra_bgm or ())):
                bgm_s = str(bgm or "").strip()
                if bgm_s:
                    planner.audio_identities.add(bgm_s)
                    planner.audio_identities.add(f"battle.ON_GAME_READY.{bgm_s}")
                    planner.audio_identities.add(f"battle.ON_CUSTOM_TRIGGER.{bgm_s}")
            for se in cm_deps["director_ses"]:
                se_s = str(se or "").strip()
                if se_s:
                    planner.audio_identities.add(se_s)
                    planner.audio_identities.add(f"battle.ON_CUSTOM_TRIGGER.{se_s}")

            overrides = cfg.get("level_overrides") or {}
            for t in overrides.get("tiles") or []:
                if t.get("tile_key"):
                    planner.route("tile", t["tile_key"], "sandbox tile override")
            for idx, gb in enumerate(overrides.get("global_buffs") or []):
                if isinstance(gb, Mapping) and gb.get("prefab_key"):
                    reason = f"sandbox.level_overrides.global_buffs[{idx}]"
                    planner.route("globalbuff", gb["prefab_key"], reason)
                    _route_global_buff_secondary_assets(
                        planner,
                        str(gb["prefab_key"]),
                        gb.get("override_camera_effect", gb.get("overrideCameraEffect")),
                        gb.get("blackboard"),
                        reason,
                    )
            for eid in extra_enemies or []:
                planner.enemy(eid, f"sandbox extra_enemy[{eid}]", 0, use_db=True)
            for sk_key in extra_skills or []:
                planner.route("skill", sk_key, f"custom_op extra_skill[{sk_key}]")
            for bf_key in extra_buffs or []:
                planner.buff(bf_key, f"custom_op extra_buff[{bf_key}]")
            for tok_key in extra_tokens or []:
                tdata = (
                    planner.service_table_row("gamedata/excel/character_table", "Torappu.CharacterData", tok_key)
                    or planner.service_table_row("gamedata/excel/token_table", "Torappu.CharacterData", tok_key)
                )
                phases = (tdata or {}).get("phases") or []
                t_phase = min(2, max(0, len(phases) - 1))
                t_skills = (tdata or {}).get("skills") or []
                t_sk_idx = 0 if t_skills else -1
                planner.token(
                    tok_key,
                    f"custom_op extra_token[{tok_key}]",
                    t_phase,
                    skill_index=t_sk_idx,
                    skill_level=7,
                )
                planner.token_art(tok_key, t_phase, f"custom_op extra_token[{tok_key}]")
            for proj_key in extra_projectiles or []:
                planner.route("projectile", proj_key, f"custom_op extra_projectile[{proj_key}]")
            for ef_key in extra_effects or []:
                planner.route("effect", ef_key, f"custom_op extra_effect[{ef_key}]")
            for icon_id in extra_skill_icons or []:
                planner.hub("arts/skills/hub_skillicon", f"skill_icon_{icon_id}", f"custom_op extra_skill_icon[{icon_id}]")

            planned_visual_ops: set[tuple[str, str]] = {
                (op["id"], str(op.get("skin_id") or ""))
                for op in (*resolved_ops, *resolved_partner_ops)
            }
            for vop_raw in extra_visual_operators or []:
                try:
                    vop = resolve_operator_spec(vop_raw, common_ops_all)
                    vkey = (vop["id"], str(vop.get("skin_id") or ""))
                    if vkey not in planned_visual_ops:
                        planned_visual_ops.add(vkey)
                        planner.operator(vop, len(resolved_ops) + len(resolved_partner_ops) + len(planned_visual_ops))
                except (KeyError, ValueError) as err:
                    planner.issue(str(vop_raw), err)
            for sk_id in extra_skins or []:
                sk_s = str(sk_id or "").strip()
                if not sk_s or sk_s.startswith(("token_", "trap_")):
                    continue
                base_cid = sk_s.split("#", 1)[0].split("@", 1)[0]
                if base_cid in common_ops_all:
                    try:
                        vspec: str | dict = {"id": base_cid, "skin_id": sk_s} if ("#" in sk_s or "@" in sk_s) else base_cid
                        vop = resolve_operator_spec(vspec, common_ops_all)
                        vkey = (vop["id"], str(vop.get("skin_id") or ""))
                        if vkey not in planned_visual_ops:
                            planned_visual_ops.add(vkey)
                            planner.operator(vop, len(resolved_ops) + len(resolved_partner_ops) + len(planned_visual_ops))
                    except (KeyError, ValueError) as err:
                        planner.issue(sk_s, err)

            for idx, op in enumerate(resolved_ops):
                if op["id"] in common_ops_all or (op.get("template_id") in common_ops_all):
                    planner.operator(op, idx)
            for pidx, pop in enumerate(resolved_partner_ops):
                if pop["id"] in common_ops_all or (pop.get("template_id") in common_ops_all):
                    planner.operator(pop, len(resolved_ops) + pidx)
            if cfg.get("rune_packages") or (planner.level_data or {}).get("runes"):
                planner.runes()

            planner.scan()
            planner.audio()
            planner.scan()
            plan = planner.result(defer_official=True)
            planner.flush_facts()

        _OPTIONAL_VOICE_PREFIXES = (
            "audio/sound_beta_2/voice_en/",
            "audio/sound_beta_2/voice_kr/",
            "audio/sound_beta_2/voice_custom/",
        )
        skipped_optional_voices = [
            p["name"]
            for p in plan["packages"]
            if p["status"] not in ("verified_fixed_source", "available_not_fixed")
            and str(p.get("name") or "").lower().startswith(_OPTIONAL_VOICE_PREFIXES)
        ]
        if skipped_optional_voices:
            progress(
                f"[warn] Skipping {len(skipped_optional_voices)} uninstalled optional voice pack(s): "
                f"{skipped_optional_voices[:3]}"
            )
            skipped_set = set(skipped_optional_voices)
            plan["packages"] = [p for p in plan["packages"] if p["name"] not in skipped_set]
            plan["issues"] = [i for i in plan["issues"] if i.get("subject") not in skipped_set]

        bad_pkgs = [p for p in plan["packages"] if p["status"] not in ("verified_fixed_source", "available_not_fixed")]
        if bad_pkgs:
            raise RuntimeError(f"Sandbox plan has missing/corrupt packages: {[p['name'] for p in bad_pkgs[:5]]}")
        non_source_issues = [i for i in plan["issues"] if i.get("code") != "content.source_not_fixed"]
        if non_source_issues:
            progress(f"[warn] Planner reported {len(non_source_issues)} minor issues (continuing): {non_source_issues[:3]}")
            plan["issues"] = [i for i in plan["issues"] if i.get("code") == "content.source_not_fixed"]

        with FileVerifier(state) as verifier:
            args.verifier = verifier
            args.checkpoint = lambda: None
            _, selected_paths, _, converted_root = prepare_selection(
                plan,
                args,
                snapshot_sha256=config_hash,
                staging=mgr.layout.staging,
            )
            inv = inventory_record(converted_root, selected_paths, plan, [config_hash])
            prep_dir = state / "cache/sandbox-prepared" / config_hash[:16]
            prep_dir.mkdir(parents=True, exist_ok=True)
            inv_path = prep_dir / "prepared-resources.json"
            rec_path = prep_dir / "prepared.json"
            atomic_json(inv_path, inv)
            atomic_json(
                rec_path,
                {
                    "schema": "arkstudio-prepared-battle-v1",
                    "material_version": version.material_version,
                    "snapshot": str(config_path),
                    "snapshot_sha256": config_hash,
                    "store_id": inv["store_id"],
                    "prepared_resources": str(inv_path),
                    "selected_paths": sorted(selected_paths),
                    "ready": True,
                    "status": "ready",
                },
            )
            prev_deployed = dict(deployed_files or {}) if incremental else {}
            deploy_res = deploy_resources(
                rec_path,
                state=state,
                deployed_files=prev_deployed,
                incremental=incremental,
                install_runtime=lambda rt: (
                    install_player_program(rt, paths, verifier=verifier),
                    install_runtime_materials(rt, state=state, verifier=verifier, version=version),
                ),
                verifier=verifier,
                version=version,
            )
            if not incremental and runtime_dir is not None:
                _sync_runtime_slot(mgr.layout.runtime, Path(runtime_dir))
            merged_deployed = dict(deploy_res.get("files") or {})
            for r in inv.get("files") or []:
                merged_deployed[r["path"]] = r["sha256"]
            delta_path = deploy_res.get("delta")

        elapsed = time.monotonic() - t0
        progress(
            f"Sandbox battle ready in {elapsed:.1f}s! "
            f"packages={len(plan['packages'])}, selected_paths={len(selected_paths)}, "
            f"incremental={incremental}, new_files={deploy_res['metrics']['new_files']}, config={config_path}"
        )
        return config_path, {
            "config_path": str(config_path),
            "packages": len(plan["packages"]),
            "selected_paths": len(selected_paths),
            "elapsed": elapsed,
            "incremental": incremental,
            "delta_path": str(delta_path) if delta_path else None,
            "new_files": int(deploy_res["metrics"]["new_files"]),
            "deployed_files": merged_deployed,
        }
    finally:
        mgr.close()


__all__ = [
    "COOPERATE_PRELOAD_EFFECTS",
    "DIFFICULTY_FROM_NAME",
    "DIFFICULTY_NAMES",
    "LARGE_MAP_CAMERA_PLUGIN_ASSET",
    "SCRIPTED_CAMERA_MOVE_ASSETS",
    "STAGE_TYPE_FROM_NAME",
    "STAGE_TYPE_NAMES",
    "extract_custom_map_deps",
    "extract_custom_operator_defs",
    "level_enables_large_map_camera",
    "load_stage_index",
    "prepare_sandbox_battle",
    "resolve_explicit_camera_type",
    "resolve_operator_or_custom",
    "resolve_operator_spec",
    "resolve_stage_spec",
]
