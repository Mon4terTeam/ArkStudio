"""Declarative `CustomLevelBuilder` for authoring & remixing arbitrary W x H playable Arknights levels.

First-class creator entry points:
  - ``CustomLevelBuilder(width, height)`` + structured ``fill_rect`` / ``set_tile`` /
    ``set_functional_tile`` / ``link_portal_pair`` / ``add_trap`` / ``auto_routes``
  - ``CustomLevelBuilder.from_stage(stage_id)`` to load and remix any real official Arknights stage
  - ``CustomLevelBuilder.from_matrix(tile_rows)`` to construct directly from a 2D list of tile keys
  - ``CustomLevelBuilder.from_ascii(...)`` (legacy/test convenience helper)

Arknights grid & indexing convention:
  - Grid coordinates are ``(row, col)`` with ``0 <= row < height``, ``0 <= col < width``.
  - ``row = 0`` is the BOTTOM (south) edge; ``row = height - 1`` is the TOP (north) edge.
  - ``mapData.tiles[row * width + col]`` holds the ``TileData`` for ``(row, col)``.
  - ``mapData.map[height - 1 - row][col] == row * width + col`` (visual top-to-bottom matrix).
"""
from __future__ import annotations

import copy
import json
import sys
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .tile_catalog import (  # noqa: F401 (re-exported for 100% import compatibility)
    ACTION_TYPE_MAP,
    BUILDABLE_ALL,
    BUILDABLE_MASK_MAP,
    BUILDABLE_MELEE,
    BUILDABLE_NONE,
    BUILDABLE_RANGED,
    CAMERA_VIEW_LEVEL_DEFAULT,
    CAMERA_VIEW_LEVEL_MAX,
    CAMERA_VIEW_LEVEL_MEDIUM,
    CAMERA_VIEW_LEVEL_ULTIMATE,
    CAMERA_VIEW_LEVEL_UP,
    DEFAULT_ASCII_LEGEND,
    DIFFICULTY_ALL,
    DIFFICULTY_EASY,
    DIFFICULTY_FOUR_STAR,
    DIFFICULTY_MASK_MAP,
    DIFFICULTY_NONE,
    DIFFICULTY_NORMAL,
    DIFFICULTY_SIX_STAR,
    DIRECTION_MAP,
    HEIGHT_HIGHLAND,
    HEIGHT_LOWLAND,
    MOTION_FLY,
    MOTION_WALK,
    PASSABLE_ALL,
    PASSABLE_FLY_ONLY,
    PASSABLE_MASK_MAP,
    PASSABLE_NONE,
    PASSABLE_WALK_ONLY,
    PROFESSION_ALL,
    PROFESSION_CASTER,
    PROFESSION_MASK_MAP,
    PROFESSION_MEDIC,
    PROFESSION_NONE,
    PROFESSION_PIONEER,
    PROFESSION_SNIPER,
    PROFESSION_SPECIAL,
    PROFESSION_SUPPORT,
    PROFESSION_TANK,
    PROFESSION_TOKEN,
    PROFESSION_TRAP,
    PROFESSION_WARRIOR,
    TILE_BLACKBOARD_DEFAULTS,
    TILE_DEFAULTS,
    _CANONICAL_MAP_TAG_LOWER,
    _NON_WALKABLE_BFS_KEYS,
    _TILE_TO_ASCII,
    make_checkpoint as _make_checkpoint,
    make_tile as _make_tile,
    normalize_blackboard as _normalize_blackboard,
    normalize_map_tag as _normalize_map_tag,
    parse_action_type as _parse_action_type,
    parse_buildable_mask as _parse_buildable_mask,
    parse_difficulty_mask as _parse_difficulty_mask,
    parse_direction as _parse_direction,
    parse_passable_mask as _parse_passable_mask,
    parse_profession_mask as _parse_profession_mask,
)

_TOOLS_DIR = Path(__file__).resolve().parent.parent
_ARK_BATTLE_DIR = _TOOLS_DIR.parent
_SRC_DIR = _ARK_BATTLE_DIR / "src"


def _load_official_stage_doc(
    stage_id: str,
    state_dir: Path | None = None,
    *,
    allow_standalone_fallback: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Decode any official Arknights stage's ``LevelData`` via ``arkbattle.client_tables.load_level_data``.

    Falls back cleanly to historical ``scene_packs/<tag>/custom_level.json`` or
    ``examples/level_<id>_official.json`` only when the local client table does not contain
    the requested stage (e.g. non-permanent collab events).
    """
    raw_id = str(stage_id).strip()
    if not raw_id:
        raise ValueError("stage_id cannot be empty")

    resolved_stage_query = raw_id
    legacy_tag_hint: str | None = None
    if str(_TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(_TOOLS_DIR))
    try:
        from theme_adapters.official_theme_registry import OFFICIAL_THEMES, resolve_canonical_id

        try:
            cid = resolve_canonical_id(raw_id)
            meta = OFFICIAL_THEMES.get(cid)
            if isinstance(meta, Mapping):
                if meta.get("stage_id"):
                    resolved_stage_query = str(meta["stage_id"])
                if meta.get("legacy_tag"):
                    legacy_tag_hint = str(meta["legacy_tag"])
        except KeyError:
            pass
    except ModuleNotFoundError:
        pass

    if str(_SRC_DIR) not in sys.path:
        sys.path.insert(0, str(_SRC_DIR))
    from arkbattle.client_tables import STATE, load_level_data

    eff_state = Path(state_dir) if state_dir is not None else STATE
    try:
        return load_level_data(raw_id, state=eff_state, fallback_query=resolved_stage_query)
    except (FileNotFoundError, LookupError):
        pass

    candidates: list[Path] = []
    if legacy_tag_hint:
        candidates.append(_ARK_BATTLE_DIR / "state" / "scene_packs" / legacy_tag_hint / "custom_level.json")
    candidates.append(_ARK_BATTLE_DIR / "state" / "scene_packs" / raw_id / "custom_level.json")
    candidates.append(_ARK_BATTLE_DIR / "examples" / f"level_{raw_id}_official.json")
    candidates.append(_ARK_BATTLE_DIR / "examples" / f"level_{resolved_stage_query}_official.json")
    for p in candidates:
        if p.is_file():
            doc = json.loads(p.read_text(encoding="utf-8"))
            if not allow_standalone_fallback and str(doc.get("levelId") or "").startswith("Standalone/"):
                continue
            return resolved_stage_query, doc

    raise FileNotFoundError(
        f"当前客户端不包含关卡 {stage_id!r} 的关卡数据（可能为绝版联动或尚未常驻的活动）"
    )


class CustomLevelBuilder:
    """Fluent generator for arbitrary W x H playable Arknights ``custom_level.json`` files."""

    def __init__(
        self,
        width: int,
        height: int,
        *,
        default_tile: str = "tile_forbidden",
        level_id: str = "Custom/custom_map",
        bgm_event: str = "calamity",
        initial_cost: int = 20,
        max_cost: int = 99,
        cost_increase_time: float = 1.0,
        life_points: int = 10,
        character_limit: int = 8,
        move_multiplier: float = 0.5,
        random_seed: int = 123456,
    ) -> None:
        w, h = int(width), int(height)
        if w <= 0 or h <= 0:
            raise ValueError(f"Grid dimensions must be positive, got width={w}, height={h}")
        self._width = w
        self._height = h
        self._level_id = str(level_id)
        self._bgm_event = str(bgm_event)
        self._random_seed = int(random_seed)
        self._options: dict[str, Any] = {
            "characterLimit": int(character_limit),
            "maxLifePoint": int(life_points),
            "initialCost": int(initial_cost),
            "maxCost": int(max_cost),
            "costIncreaseTime": float(cost_increase_time),
            "moveMultiplier": float(move_multiplier),
            "steeringEnabled": True,
            "reachableCheckIgnoreStartTile": False,
            "isTrainingLevel": False,
            "isHardTrainingLevel": False,
            "isPredefinedCardsSelectable": False,
            "displayRestTime": False,
            "maxPlayTime": -1.0,
            "functionDisableMask": 0,
            "configBlackBoard": None,
        }
        self._tiles: list[dict[str, Any]] = [_make_tile(default_tile) for _ in range(w * h)]
        self._routes: list[dict[str, Any] | None] = []
        self._extra_routes: list[dict[str, Any] | None] = []
        self._enemies: list[dict[str, Any]] = []
        self._enemy_db_refs: dict[str, dict[str, Any]] = {}
        self._waves: list[dict[str, Any]] = []
        self._branches: dict[str, dict[str, Any]] = {}
        self._predefines: dict[str, Any] = {
            "characterInsts": [],
            "tokenInsts": [],
            "characterCards": [],
            "tokenCards": [],
        }
        self._hard_predefines: dict[str, Any] | None = None
        self._runes: list[dict[str, Any]] = []
        self._optional_runes: dict[str, list[dict[str, Any]]] = {}
        self._global_buffs: list[dict[str, Any]] = []
        self._map_tags: list[str] = []
        self._block_edges: list[dict[str, Any]] = []
        self._map_effects: list[dict[str, Any]] | None = None
        self._layer_rects: list[dict[str, Any]] | None = None
        self._tiles_disallow_to_locate: list[dict[str, int]] = []
        self._exclude_char_id_list: list[str] | None = None
        self._opera_config: str | None = None
        self._camera_plugin: str | None = None
        self._environment_se: str | None = None
        self._map_id: str | None = None
        self._portal_pairs: dict[tuple[int, int], tuple[tuple[int, int], float]] = {}

    # -----------------------------------------------------------------------
    # Properties & Public Setters
    # -----------------------------------------------------------------------
    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    @property
    def size(self) -> tuple[int, int]:
        """Grid dimensions ``(width, height)`` matching ``CustomMapBuilder.set_map_size``."""
        return (self._width, self._height)

    @property
    def routes(self) -> list[dict[str, Any] | None]:
        return copy.deepcopy(self._routes)

    @property
    def extra_routes(self) -> list[dict[str, Any] | None]:
        return copy.deepcopy(self._extra_routes)

    @property
    def waves(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._waves)

    @property
    def branches(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._branches)

    def set_level_id(self, level_id: str) -> CustomLevelBuilder:
        self._level_id = str(level_id)
        return self

    def set_bgm_event(self, bgm_event: str) -> CustomLevelBuilder:
        self._bgm_event = str(bgm_event)
        return self

    def set_tile_effects(
        self,
        row: int,
        col: int,
        effects: list[dict[str, Any]] | None,
    ) -> CustomLevelBuilder:
        r, c = self._check_bounds(row, col)
        self._tiles[r * self._width + c]["effects"] = copy.deepcopy(effects) if effects is not None else None
        return self

    def clear_enemy_refs(self) -> CustomLevelBuilder:
        self._enemy_db_refs.clear()
        return self

    def set_routes(self, routes: Sequence[Mapping[str, Any] | None]) -> CustomLevelBuilder:
        self._routes = [copy.deepcopy(dict(rt)) if isinstance(rt, Mapping) else None for rt in routes]
        return self

    def set_extra_routes(self, extra_routes: Sequence[Mapping[str, Any] | None]) -> CustomLevelBuilder:
        self._extra_routes = [copy.deepcopy(dict(rt)) if isinstance(rt, Mapping) else None for rt in extra_routes]
        return self

    def set_waves(self, waves: Sequence[Mapping[str, Any]]) -> CustomLevelBuilder:
        self._waves = [copy.deepcopy(dict(w)) for w in waves if isinstance(w, Mapping)]
        return self

    def set_branches(self, branches: Mapping[str, Mapping[str, Any]]) -> CustomLevelBuilder:
        self._branches = {str(k): copy.deepcopy(dict(v)) for k, v in branches.items() if isinstance(v, Mapping)}
        return self

    def set_enemies_local(self, enemies: Sequence[Mapping[str, Any]]) -> CustomLevelBuilder:
        self._enemies = [copy.deepcopy(dict(e)) for e in enemies if isinstance(e, Mapping)]
        return self

    def set_token_cards(self, token_cards: Sequence[Mapping[str, Any]]) -> CustomLevelBuilder:
        self._predefines["tokenCards"] = [copy.deepcopy(dict(tc)) for tc in token_cards if isinstance(tc, Mapping)]
        return self

    def set_character_insts(self, character_insts: Sequence[Mapping[str, Any]]) -> CustomLevelBuilder:
        self._predefines["characterInsts"] = [
            copy.deepcopy(dict(ci)) for ci in character_insts if isinstance(ci, Mapping)
        ]
        return self

    def set_character_cards(self, character_cards: Sequence[Mapping[str, Any]]) -> CustomLevelBuilder:
        self._predefines["characterCards"] = [
            copy.deepcopy(dict(cc)) for cc in character_cards if isinstance(cc, Mapping)
        ]
        return self

    def set_hard_predefines(self, hard_predefines: Mapping[str, Any] | None) -> CustomLevelBuilder:
        if hard_predefines is None:
            self._hard_predefines = None
            return self
        hp = copy.deepcopy(dict(hard_predefines))
        for k in ("characterInsts", "tokenInsts", "characterCards", "tokenCards"):
            hp.setdefault(k, [])
        self._hard_predefines = hp
        return self

    def apply_imported_extras(
        self,
        extras: Mapping[str, Any],
        *,
        disable_runes: bool = False,
        disable_camera_plugin: bool = False,
    ) -> CustomLevelBuilder:
        """Restore imported official stage metadata, runes, routes, waves, branches, predefines, and map extras."""
        if extras.get("level_id"):
            self.set_level_id(str(extras["level_id"]))
        if extras.get("map_id") is not None:
            self._map_id = extras["map_id"]
        if extras.get("bgm_event"):
            self.set_bgm_event(str(extras["bgm_event"]))
        if extras.get("environment_se") is not None:
            self._environment_se = extras["environment_se"]
        if extras.get("random_seed") is not None:
            self._random_seed = int(extras["random_seed"])
        if isinstance(extras.get("options"), Mapping):
            self._options.update(copy.deepcopy(dict(extras["options"])))
        if isinstance(extras.get("tiles_disallow_to_locate"), list):
            self._tiles_disallow_to_locate = copy.deepcopy(extras["tiles_disallow_to_locate"])
        if isinstance(extras.get("exclude_char_id_list"), list):
            self._exclude_char_id_list = list(extras["exclude_char_id_list"])
        if not disable_runes and isinstance(extras.get("runes"), list):
            self._runes = copy.deepcopy(extras["runes"])
        if not disable_runes and isinstance(extras.get("optional_runes"), Mapping):
            self._optional_runes = copy.deepcopy(dict(extras["optional_runes"]))
        if isinstance(extras.get("global_buffs"), list):
            self._global_buffs = copy.deepcopy(extras["global_buffs"])
        if isinstance(extras.get("map_tags"), list):
            for tg in extras["map_tags"]:
                if str(tg or "").strip():
                    self.add_map_tag(str(tg))
        if isinstance(extras.get("block_edges"), list):
            self._block_edges = copy.deepcopy(extras["block_edges"])
        if isinstance(extras.get("map_effects"), list):
            self._map_effects = copy.deepcopy(extras["map_effects"])
        if isinstance(extras.get("layer_rects"), list):
            self._layer_rects = copy.deepcopy(extras["layer_rects"])
        if isinstance(extras.get("routes"), list):
            self.set_routes(extras["routes"])
        if isinstance(extras.get("extra_routes"), list):
            self.set_extra_routes(extras["extra_routes"])
        if isinstance(extras.get("waves"), list):
            self.set_waves(extras["waves"])
        if isinstance(extras.get("branches"), Mapping):
            self.set_branches(extras["branches"])
        if isinstance(extras.get("enemies_local"), list):
            self.set_enemies_local(extras["enemies_local"])
        for ref in extras.get("enemy_db_refs") or []:
            if isinstance(ref, Mapping) and ref.get("id"):
                self._enemy_db_refs[str(ref["id"])] = copy.deepcopy(dict(ref))
        if isinstance(extras.get("token_cards"), list):
            self.set_token_cards(extras["token_cards"])
        if isinstance(extras.get("character_insts"), list):
            self.set_character_insts(extras["character_insts"])
        if isinstance(extras.get("character_cards"), list):
            self.set_character_cards(extras["character_cards"])
        if isinstance(extras.get("hard_predefines"), Mapping):
            self.set_hard_predefines(extras["hard_predefines"])
        if not disable_camera_plugin and extras.get("opera_config"):
            self.set_opera_config(str(extras["opera_config"]))
        if not disable_camera_plugin and extras.get("camera_plugin"):
            self.set_camera_plugin(str(extras["camera_plugin"]))
        return self

    # -----------------------------------------------------------------------
    # Constructors
    # -----------------------------------------------------------------------
    @classmethod
    def from_stage(
        cls,
        stage_id: str,
        *,
        keep_waves: bool = True,
        keep_predefines: bool = True,
        strip_tutorials: bool = True,
        allow_standalone_fallback: bool = True,
        state_dir: str | Path | None = None,
    ) -> CustomLevelBuilder:
        """Load any real official Arknights stage (e.g. ``main_01-07``, ``GA-2``, ``ro4_b_7``)
        into a mutable ``CustomLevelBuilder`` for 1-line remixing."""
        resolved_id, doc = _load_official_stage_doc(
            stage_id,
            state_dir=Path(state_dir) if state_dir is not None else None,
            allow_standalone_fallback=allow_standalone_fallback,
        )
        map_data = doc.get("mapData") or {}
        mat = map_data.get("map") or []
        raw_tiles = map_data.get("tiles") or []
        if not mat or not mat[0]:
            raise ValueError(f"Stage {resolved_id!r} has empty mapData.map")

        height = len(mat)
        width = len(mat[0])
        opts = doc.get("options") or {}

        builder = cls(
            width,
            height,
            level_id=str(doc.get("levelId") or f"Custom/remix_{resolved_id}"),
            bgm_event=str(doc.get("bgmEvent") or "calamity"),
            initial_cost=int(opts.get("initialCost", 20)),
            max_cost=int(opts.get("maxCost", 99)),
            cost_increase_time=float(opts.get("costIncreaseTime", 1.0)),
            life_points=int(opts.get("maxLifePoint", 10)),
            character_limit=int(opts.get("characterLimit", 8)),
            move_multiplier=float(opts.get("moveMultiplier", 0.5)),
            random_seed=int(doc.get("randomSeed") or 123456),
        )
        builder._options.update(copy.deepcopy(opts))

        for vis_r in range(height):
            game_r = height - 1 - vis_r
            for c in range(width):
                tidx = int(mat[vis_r][c])
                if 0 <= tidx < len(raw_tiles):
                    t = copy.deepcopy(raw_tiles[tidx])
                    t.setdefault("playerSideMask", 0)
                    t.setdefault("blackboard", None)
                    t.setdefault("effects", None)
                    builder._tiles[game_r * width + c] = t

        builder._map_id = doc.get("mapId")
        builder._environment_se = doc.get("environmentSe")
        builder._opera_config = doc.get("operaConfig")
        builder._camera_plugin = doc.get("cameraPlugin")
        if isinstance(doc.get("tilesDisallowToLocate"), list):
            builder._tiles_disallow_to_locate = copy.deepcopy(doc["tilesDisallowToLocate"])
        if isinstance(doc.get("excludeCharIdList"), list):
            builder._exclude_char_id_list = list(doc["excludeCharIdList"])
        if isinstance(map_data.get("tags"), list):
            builder._map_tags = [str(t) for t in map_data["tags"] if str(t or "").strip()]
        if isinstance(map_data.get("blockEdges"), list):
            builder._block_edges = copy.deepcopy(map_data["blockEdges"])
        if isinstance(map_data.get("effects"), list):
            builder._map_effects = copy.deepcopy(map_data["effects"])
        if isinstance(map_data.get("layerRects"), list):
            builder._layer_rects = copy.deepcopy(map_data["layerRects"])
        if isinstance(doc.get("runes"), list):
            builder._runes = copy.deepcopy(doc["runes"])
        if isinstance(doc.get("optionalRunes"), Mapping):
            builder._optional_runes = copy.deepcopy(dict(doc["optionalRunes"]))
        if isinstance(doc.get("globalBuffs"), list):
            builder._global_buffs = copy.deepcopy(doc["globalBuffs"])
        if isinstance(doc.get("branches"), Mapping):
            builder._branches = copy.deepcopy(dict(doc["branches"]))
        if isinstance(doc.get("enemies"), list):
            builder._enemies = copy.deepcopy(doc["enemies"])

        def _clean_fb_route(r: Any) -> dict[str, Any] | None:
            if not isinstance(r, Mapping):
                return None
            raw_mm = r.get("motionMode", 0)
            if isinstance(raw_mm, str):
                up = raw_mm.strip().upper()
                if up in ("E_NUM", "NONE", "INVALID"):
                    return None
                mm_int = 1 if up == "FLY" else 0
            else:
                mm_int = int(raw_mm or 0)
                if mm_int < 0 or mm_int >= 2:
                    return None
            out_r = copy.deepcopy(dict(r))
            out_r["motionMode"] = mm_int
            if out_r.get("checkpoints") is None:
                out_r["checkpoints"] = []
            return out_r

        def _resolve_fb_action_type(val: Any) -> int:
            if isinstance(val, int):
                return val
            if isinstance(val, str):
                s = val.strip().lower()
                if s in ACTION_TYPE_MAP:
                    return ACTION_TYPE_MAP[s]
                try:
                    return int(s)
                except ValueError:
                    return 0
            return int(val or 0)

        builder._routes = [_clean_fb_route(r) for r in (doc.get("routes") or [])]
        builder._extra_routes = [_clean_fb_route(r) for r in (doc.get("extraRoutes") or [])]

        for ref in doc.get("enemyDbRefs") or []:
            if isinstance(ref, Mapping) and ref.get("id"):
                builder._enemy_db_refs[str(ref["id"])] = copy.deepcopy(dict(ref))

        if keep_waves:
            waves_in = copy.deepcopy(list(doc.get("waves") or []))
            if strip_tutorials:
                cleaned_waves: list[dict[str, Any]] = []
                for w in waves_in:
                    if not isinstance(w, dict):
                        continue
                    new_frags = []
                    for f in w.get("fragments") or []:
                        if not isinstance(f, dict):
                            continue
                        acts = [
                            a for a in (f.get("actions") or [])
                            if isinstance(a, dict) and _resolve_fb_action_type(a.get("actionType", 0)) != 2
                        ]
                        if acts:
                            nf = dict(f)
                            nf["actions"] = acts
                            new_frags.append(nf)
                    if new_frags:
                        nw = dict(w)
                        nw["fragments"] = new_frags
                        cleaned_waves.append(nw)
                builder._waves = cleaned_waves
            else:
                builder._waves = waves_in

        if keep_predefines and isinstance(doc.get("predefines"), Mapping):
            pre = copy.deepcopy(dict(doc["predefines"]))
            for k in ("characterInsts", "tokenInsts", "characterCards", "tokenCards"):
                pre.setdefault(k, [])
            builder._predefines = pre
        if keep_predefines and isinstance(doc.get("hardPredefines"), Mapping):
            builder._hard_predefines = copy.deepcopy(dict(doc["hardPredefines"]))

        return builder

    @classmethod
    def from_matrix(
        cls,
        tile_rows: Sequence[Sequence[str | Mapping[str, Any]]],
        *,
        top_down: bool = True,
        **kwargs: Any,
    ) -> CustomLevelBuilder:
        """Build a level directly from a 2D list of tile keys (or tile spec dicts)."""
        rows = [list(r) for r in tile_rows]
        if not rows or not rows[0]:
            raise ValueError("tile_rows cannot be empty")
        height = len(rows)
        width = len(rows[0])
        for idx, r in enumerate(rows):
            if len(r) != width:
                raise ValueError(
                    f"Inconsistent matrix row width at row {idx}: expected {width}, got {len(r)}"
                )

        builder = cls(width, height, **kwargs)
        for r_idx, row_vals in enumerate(rows):
            game_r = (height - 1 - r_idx) if top_down else r_idx
            for c, spec in enumerate(row_vals):
                if isinstance(spec, str):
                    builder.set_functional_tile(game_r, c, spec)
                elif isinstance(spec, Mapping):
                    tk = str(spec.get("tileKey") or spec.get("tile_key") or "tile_road")
                    builder.set_functional_tile(
                        game_r,
                        c,
                        tk,
                        height_type=spec.get("heightType", spec.get("height_type")),
                        buildable_type=spec.get("buildableType", spec.get("buildable_type")),
                        passable_mask=spec.get("passableMask", spec.get("passable_mask")),
                        blackboard=spec.get("blackboard"),
                    )
                else:
                    raise TypeError(
                        f"tile_rows[{r_idx}][{c}] must be a tile_key str or dict, got {type(spec).__name__}"
                    )
        return builder

    @classmethod
    def from_ascii(
        cls,
        grid: str | Sequence[str],
        *,
        legend: Mapping[str, str | Mapping[str, Any]] | None = None,
        **kwargs: Any,
    ) -> CustomLevelBuilder:
        """Legacy / unit-test convenience loader from a visual top-to-bottom ASCII grid."""
        if isinstance(grid, str):
            raw_lines = [ln.strip() for ln in grid.splitlines() if ln.strip()]
        else:
            raw_lines = [str(ln).strip() for ln in grid if str(ln).strip()]
        if not raw_lines:
            raise ValueError("ASCII grid cannot be empty")

        if all(" " in ln or "\t" in ln for ln in raw_lines):
            rows_tokens = [ln.split() for ln in raw_lines]
        else:
            rows_tokens = [list(ln) for ln in raw_lines]

        width = len(rows_tokens[0])
        height = len(rows_tokens)
        if width <= 0:
            raise ValueError("ASCII grid rows cannot be empty")
        for idx, toks in enumerate(rows_tokens):
            if len(toks) != width:
                raise ValueError(
                    f"Inconsistent ASCII row width at line {idx}: expected {width}, got {len(toks)}"
                )

        merged_legend: dict[str, str | Mapping[str, Any]] = dict(DEFAULT_ASCII_LEGEND)
        if legend:
            merged_legend.update(legend)

        builder = cls(width, height, **kwargs)
        for vis_r, toks in enumerate(rows_tokens):
            game_r = height - 1 - vis_r
            for c, sym in enumerate(toks):
                if sym not in merged_legend:
                    raise KeyError(
                        f"Unknown ASCII tile symbol {sym!r} at visual row {vis_r}, col {c}. "
                        f"Pass custom mapping via legend={{...}}."
                    )
                spec = merged_legend[sym]
                if isinstance(spec, str):
                    builder.set_tile(game_r, c, spec)
                elif isinstance(spec, Mapping):
                    tk = str(spec.get("tileKey") or spec.get("tile_key") or "tile_road")
                    builder.set_tile(
                        game_r,
                        c,
                        tk,
                        height_type=spec.get("heightType", spec.get("height_type")),
                        buildable_type=spec.get("buildableType", spec.get("buildable_type")),
                        passable_mask=spec.get("passableMask", spec.get("passable_mask")),
                        player_side_mask=int(spec.get("playerSideMask", 0)),
                        blackboard=spec.get("blackboard"),
                        effects=spec.get("effects"),
                    )
                else:
                    raise TypeError(f"Legend entry for {sym!r} must be str or dict")
        return builder

    # -----------------------------------------------------------------------
    # Grid, Functional Tile, Portal & Trap Authoring
    # -----------------------------------------------------------------------
    def _check_bounds(self, row: int, col: int) -> tuple[int, int]:
        r, c = int(row), int(col)
        if not (0 <= r < self._height and 0 <= c < self._width):
            raise IndexError(
                f"Tile ({r}, {c}) out of bounds for {self._width}x{self._height} grid "
                f"(valid row: 0..{self._height - 1}, col: 0..{self._width - 1})"
            )
        return r, c

    def set_tile(
        self,
        row: int,
        col: int,
        tile_key: str,
        *,
        height_type: int | None = None,
        buildable_type: int | None = None,
        passable_mask: int | None = None,
        player_side_mask: int = 0,
        advanced_buildable_mask: int = 0,
        blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        effects: list[dict[str, Any]] | None = None,
    ) -> CustomLevelBuilder:
        r, c = self._check_bounds(row, col)
        self._tiles[r * self._width + c] = _make_tile(
            tile_key,
            height_type=height_type,
            buildable_type=buildable_type,
            passable_mask=passable_mask,
            player_side_mask=player_side_mask,
            advanced_buildable_mask=advanced_buildable_mask,
            blackboard=blackboard,
            effects=effects,
        )
        return self

    def set_functional_tile(
        self,
        row: int,
        col: int,
        tile_key: str,
        *,
        height_type: int | None = None,
        buildable_type: int | None = None,
        passable_mask: int | None = None,
        player_side_mask: int = 0,
        advanced_buildable_mask: int = 0,
        blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    ) -> CustomLevelBuilder:
        r, c = self._check_bounds(row, col)
        self._tiles[r * self._width + c] = _make_tile(
            tile_key,
            height_type=height_type,
            buildable_type=buildable_type,
            passable_mask=passable_mask,
            player_side_mask=player_side_mask,
            advanced_buildable_mask=advanced_buildable_mask,
            blackboard=blackboard,
            use_default_blackboard=True,
        )
        return self

    def link_portal_pair(
        self,
        in_pos: tuple[int, int],
        out_pos: tuple[int, int],
        *,
        wait_time: float = 0.5,
    ) -> CustomLevelBuilder:
        ir, ic = self._check_bounds(in_pos[0], in_pos[1])
        or_, oc = self._check_bounds(out_pos[0], out_pos[1])
        self.set_functional_tile(ir, ic, "tile_telin")
        self.set_functional_tile(or_, oc, "tile_telout")
        self._portal_pairs[(ir, ic)] = ((or_, oc), max(0.0, float(wait_time)))
        return self

    @staticmethod
    def _build_predefined_token_entry(
        trap_id: str,
        *,
        hidden: bool = False,
        level: int = 1,
        phase: int = 0,
        favor_point: int = 0,
        favor_battle_phase: int | None = None,
        potential_rank: int = 0,
        skill_index: int = 0,
        main_skill_lvl: int = 1,
        alias: str | None = None,
        skin_id: str | None = None,
        tmpl_id: str | None = None,
        uni_equip_ids: Any = None,
        show_sp_illust: bool = False,
        master_infos: Any = None,
        extra_bb: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        override_talents: Any = None,
    ) -> dict[str, Any]:
        tid = str(trap_id).strip()
        if not tid:
            raise ValueError("trap_id cannot be empty")
        inst_obj: dict[str, Any] = {
            "characterKey": tid,
            "level": int(level),
            "phase": int(phase),
            "potentialRank": int(potential_rank),
        }
        if favor_battle_phase is not None:
            inst_obj["favorBattlePhase"] = int(favor_battle_phase)
        else:
            inst_obj["favorPoint"] = int(favor_point)
        return {
            "hidden": bool(hidden),
            "alias": alias,
            "uniEquipIds": copy.deepcopy(uni_equip_ids) if uni_equip_ids is not None else None,
            "showSpIllust": bool(show_sp_illust),
            "masterInfos": copy.deepcopy(master_infos) if master_infos is not None else None,
            "inst": inst_obj,
            "skillIndex": int(skill_index),
            "mainSkillLvl": int(main_skill_lvl),
            "skinId": skin_id,
            "tmplId": tmpl_id,
            "overrideSkillBlackboard": _normalize_blackboard(extra_bb),
            "overrideTalents": copy.deepcopy(override_talents) if override_talents is not None else None,
        }

    def add_trap(
        self,
        trap_id: str,
        row: int,
        col: int,
        *,
        direction: str | int = "RIGHT",
        hidden: bool = False,
        level: int = 1,
        phase: int = 0,
        favor_point: int = 0,
        favor_battle_phase: int | None = None,
        potential_rank: int = 0,
        skill_index: int = 0,
        main_skill_lvl: int = 1,
        alias: str | None = None,
        skin_id: str | None = None,
        tmpl_id: str | None = None,
        uni_equip_ids: Any = None,
        show_sp_illust: bool = False,
        master_infos: Any = None,
        extra_bb: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        override_talents: Any = None,
    ) -> CustomLevelBuilder:
        base = self._build_predefined_token_entry(
            trap_id,
            hidden=hidden,
            level=level,
            phase=phase,
            favor_point=favor_point,
            favor_battle_phase=favor_battle_phase,
            potential_rank=potential_rank,
            skill_index=skill_index,
            main_skill_lvl=main_skill_lvl,
            alias=alias,
            skin_id=skin_id,
            tmpl_id=tmpl_id,
            uni_equip_ids=uni_equip_ids,
            show_sp_illust=show_sp_illust,
            master_infos=master_infos,
            extra_bb=extra_bb,
            override_talents=override_talents,
        )
        r, c = self._check_bounds(row, col)
        entry: dict[str, Any] = {
            "position": {"row": r, "col": c},
            "direction": _parse_direction(direction),
            **base,
        }
        self._predefines.setdefault("tokenInsts", []).append(entry)
        return self

    def add_token_card(
        self,
        trap_id: str,
        *,
        initial_cnt: int = 1,
        hidden: bool = False,
        level: int = 1,
        phase: int = 0,
        favor_point: int = 0,
        potential_rank: int = 0,
        skill_index: int = 0,
        main_skill_lvl: int = 1,
        alias: str | None = None,
        skin_id: str | None = None,
        tmpl_id: str | None = None,
        uni_equip_ids: Any = None,
        show_sp_illust: bool = False,
        master_infos: Any = None,
        extra_bb: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        override_talents: Any = None,
    ) -> CustomLevelBuilder:
        base = self._build_predefined_token_entry(
            trap_id,
            hidden=hidden,
            level=level,
            phase=phase,
            favor_point=favor_point,
            potential_rank=potential_rank,
            skill_index=skill_index,
            main_skill_lvl=main_skill_lvl,
            alias=alias,
            skin_id=skin_id,
            tmpl_id=tmpl_id,
            uni_equip_ids=uni_equip_ids,
            show_sp_illust=show_sp_illust,
            master_infos=master_infos,
            extra_bb=extra_bb,
            override_talents=override_talents,
        )
        entry: dict[str, Any] = {"initialCnt": int(initial_cnt), **base}
        self._predefines.setdefault("tokenCards", []).append(entry)
        return self

    # -----------------------------------------------------------------------
    # Level-Wide Mechanics, EnvSystems, GlobalBuffs, Runes, Tags & Edges
    # -----------------------------------------------------------------------
    def add_rune(
        self,
        key: str,
        *,
        blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        difficulty_mask: str | int = "ALL",
        profession_mask: str | int = "ALL",
        buildable_mask: str | int = "ALL",
        optional: bool = False,
        optional_group: str = "default",
    ) -> CustomLevelBuilder:
        rkey = str(key).strip()
        if not rkey:
            raise ValueError("rune key cannot be empty")
        bb_list = _normalize_blackboard(blackboard) or []
        entry: dict[str, Any] = {
            "difficultyMask": _parse_difficulty_mask(difficulty_mask),
            "key": rkey,
            "professionMask": _parse_profession_mask(profession_mask),
            "buildableMask": _parse_buildable_mask(buildable_mask),
            "blackboard": bb_list,
        }
        if optional:
            grp = str(optional_group).strip() or "default"
            self._optional_runes.setdefault(grp, []).append(entry)
        else:
            self._runes.append(entry)
        return self

    def add_env_system(
        self,
        prefab_key: str,
        *,
        blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        profession_mask: str | int = "ALL",
        buildable_mask: str | int = "ALL",
        difficulty_mask: str | int = "ALL",
        optional: bool = False,
        optional_group: str = "default",
    ) -> CustomLevelBuilder:
        pkey = str(prefab_key).strip()
        if not pkey:
            raise ValueError("env_system prefab_key cannot be empty")
        extra_bb = _normalize_blackboard(blackboard) or []
        merged_bb: list[dict[str, Any]] = [{"key": "key", "value": 0.0, "valueStr": pkey}]
        for item in extra_bb:
            if item.get("key") != "key":
                merged_bb.append(item)

        entry: dict[str, Any] = {
            "difficultyMask": _parse_difficulty_mask(difficulty_mask),
            "key": "env_system_new",
            "professionMask": _parse_profession_mask(profession_mask),
            "buildableMask": _parse_buildable_mask(buildable_mask),
            "blackboard": merged_bb,
        }
        target_list = (
            self._optional_runes.setdefault(str(optional_group).strip() or "default", [])
            if optional
            else self._runes
        )
        for existing in target_list:
            if not isinstance(existing, dict) or existing.get("key") != "env_system_new":
                continue
            ex_bb = existing.get("blackboard") or []
            ex_pkey = next(
                (item.get("valueStr") for item in ex_bb if isinstance(item, Mapping) and item.get("key") == "key"),
                None,
            )
            if ex_pkey == pkey:
                for new_item in merged_bb[1:]:
                    replaced = False
                    for idx_b, old_item in enumerate(ex_bb):
                        if isinstance(old_item, Mapping) and old_item.get("key") == new_item["key"]:
                            ex_bb[idx_b] = new_item
                            replaced = True
                            break
                    if not replaced:
                        ex_bb.append(new_item)
                return self
        target_list.append(entry)
        return self

    def add_global_buff(
        self,
        prefab_key: str,
        *,
        blackboard: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        via_rune: bool = False,
        rune_key: str = "env_gbuff_new",
        override_camera_effect: str | None = None,
        pass_profession_mask_flag: bool = False,
        profession_mask: str | int = 0,
        player_side_mask: int = 0,
        difficulty_mask: str | int = "ALL",
        buildable_mask: str | int = "ALL",
    ) -> CustomLevelBuilder:
        pkey = str(prefab_key).strip()
        if not pkey:
            raise ValueError("global_buff prefab_key cannot be empty")
        if via_rune:
            extra_bb = _normalize_blackboard(blackboard) or []
            merged_bb: list[dict[str, Any]] = [{"key": "key", "value": 0.0, "valueStr": pkey}]
            for item in extra_bb:
                if item.get("key") != "key":
                    merged_bb.append(item)
            eff_prof = "ALL" if profession_mask == 0 else profession_mask
            entry = {
                "difficultyMask": _parse_difficulty_mask(difficulty_mask),
                "key": str(rune_key).strip() or "env_gbuff_new",
                "professionMask": _parse_profession_mask(eff_prof),
                "buildableMask": _parse_buildable_mask(buildable_mask),
                "blackboard": merged_bb,
            }
            if entry not in self._runes:
                self._runes.append(entry)
            return self

        gb_entry: dict[str, Any] = {
            "prefabKey": pkey,
            "blackboard": _normalize_blackboard(blackboard),
            "overrideCameraEffect": override_camera_effect,
            "passProfessionMaskFlag": bool(pass_profession_mask_flag),
            "professionMask": _parse_profession_mask(profession_mask),
            "playerSideMask": int(player_side_mask),
        }
        if gb_entry not in self._global_buffs:
            self._global_buffs.append(gb_entry)
        return self

    def set_map_tags(self, tags: Sequence[str] | None) -> CustomLevelBuilder:
        if tags is None:
            self._map_tags = []
            return self
        out: list[str] = []
        for t in tags:
            nt = _normalize_map_tag(t)
            if nt not in out:
                out.append(nt)
        self._map_tags = out
        return self

    def add_map_tag(self, tag: str) -> CustomLevelBuilder:
        nt = _normalize_map_tag(tag)
        if nt not in self._map_tags:
            self._map_tags.append(nt)
        return self

    def add_block_edge(
        self,
        row: int,
        col: int,
        direction: str | int,
        *,
        block_mask: str | int = PASSABLE_WALK_ONLY,
    ) -> CustomLevelBuilder:
        r, c = self._check_bounds(row, col)
        entry = {
            "pos": {"row": r, "col": c},
            "direction": _parse_direction(direction),
            "blockMask": _parse_passable_mask(block_mask),
        }
        if entry not in self._block_edges:
            self._block_edges.append(entry)
        return self

    def set_config_blackboard(
        self,
        key: str,
        value: float | int | str | None,
        *,
        value_str: str | None = None,
    ) -> CustomLevelBuilder:
        k = str(key).strip()
        if not k:
            raise ValueError("configBlackBoard key cannot be empty")
        if isinstance(value, str):
            item = {"key": k, "value": 0.0, "valueStr": value}
        elif value is None:
            item = {"key": k, "value": 0.0, "valueStr": value_str}
        else:
            item = {"key": k, "value": float(value), "valueStr": value_str}

        cur = self._options.get("configBlackBoard")
        if not isinstance(cur, list):
            cur = []
            self._options["configBlackBoard"] = cur
        for idx, existing in enumerate(cur):
            if isinstance(existing, Mapping) and existing.get("key") == k:
                cur[idx] = item
                return self
        cur.append(item)
        return self

    def add_branch(
        self,
        branch_id: str,
        phases: Sequence[Mapping[str, Any]],
    ) -> CustomLevelBuilder:
        bid = str(branch_id).strip()
        if not bid:
            raise ValueError("branch_id cannot be empty")
        norm_phases: list[dict[str, Any]] = []
        for ph in phases:
            if not isinstance(ph, Mapping):
                raise TypeError(f"Each branch phase must be a mapping, got {type(ph).__name__}")
            ph_actions: list[dict[str, Any]] = []
            for act in ph.get("actions") or []:
                a_dict = copy.deepcopy(dict(act))
                atype = _parse_action_type(a_dict.get("actionType", 0))
                a_dict["actionType"] = atype
                a_dict.setdefault("managedByScheduler", True)
                a_dict.setdefault("key", "")
                raw_cnt = a_dict.get("count", 1)
                cnt_int = int(1 if raw_cnt is None else raw_cnt)
                a_dict["count"] = max(1, cnt_int) if atype == 0 else max(0, cnt_int)
                a_dict.setdefault("preDelay", 0.0)
                a_dict.setdefault("interval", 1.0)
                a_dict.setdefault("routeIndex", 0)
                a_dict.setdefault("blockFragment", False)
                a_dict.setdefault("autoPreviewRoute", False)
                a_dict.setdefault("autoDisplayEnemyInfo", False)
                a_dict.setdefault("isUnharmfulAndAlwaysCountAsKilled", False)
                raw_hg = a_dict.get("hiddenGroup")
                if isinstance(raw_hg, str):
                    hg_s = raw_hg.strip()
                    a_dict["hiddenGroup"] = hg_s if hg_s else None
                elif raw_hg is None:
                    a_dict["hiddenGroup"] = None
                else:
                    hg_s = str(raw_hg).strip()
                    a_dict["hiddenGroup"] = hg_s if hg_s else None
                a_dict.setdefault("randomSpawnGroupKey", None)
                a_dict.setdefault("randomSpawnGroupPackKey", None)
                a_dict.setdefault("randomType", 0)
                a_dict.setdefault("refreshType", 0)
                a_dict.setdefault("weight", 0)
                a_dict.setdefault("dontBlockWave", False)
                a_dict.setdefault("forceBlockWaveInBranch", False)
                a_dict["notCountInTotal"] = bool(a_dict.get("notCountInTotal", False))
                if atype in (0, 1):
                    a_dict["useExtraRoute"] = True
                if atype == 0 and a_dict["key"]:
                    self.add_enemy_ref(str(a_dict["key"]))
                ph_actions.append(a_dict)
            norm_phases.append({"preDelay": float(ph.get("preDelay", 0.0)), "actions": ph_actions})
        self._branches[bid] = {"phases": norm_phases}
        return self

    def set_opera_config(self, cfg: str | None) -> CustomLevelBuilder:
        self._opera_config = None if cfg is None else str(cfg)
        return self

    def set_camera_plugin(self, plugin: str | None) -> CustomLevelBuilder:
        self._camera_plugin = None if plugin is None else str(plugin)
        return self

    def mount_camera(
        self,
        type: str = "none",
        *,
        view_level: int = CAMERA_VIEW_LEVEL_MEDIUM,
        start_grid: tuple[int | float, int | float] | None = None,
        origin_offset: Sequence[float] = (0.0, 0.0, 0.0),
        move_time: float = 2.5,
    ) -> CustomLevelBuilder:
        norm = str(type or "none").strip().lower()
        if norm not in ("none", "draggable", "scripted_move"):
            raise ValueError(
                f"Invalid camera type {type!r}; expected 'none', 'draggable', or 'scripted_move'"
            )
        if norm != "draggable":
            cur = self._options.get("configBlackBoard")
            if isinstance(cur, list):
                kept = [
                    item
                    for item in cur
                    if not (
                        isinstance(item, Mapping)
                        and str(item.get("key") or "").strip().lower()
                        in ("enable_camera", "camera_view_level", "camera_start_grid")
                    )
                ]
                self._options["configBlackBoard"] = kept or None
            return self

        vl = int(view_level)
        if not (CAMERA_VIEW_LEVEL_DEFAULT <= vl <= CAMERA_VIEW_LEVEL_UP):
            raise ValueError(f"view_level must be in 0..4 (DEFAULT..UP), got {view_level!r}")
        if start_grid is None:
            sr: int | float = self._height // 2
            sc: int | float = self._width // 2
        else:
            if len(start_grid) != 2:
                raise ValueError(f"start_grid must be a (row, col) 2-tuple, got {start_grid!r}")
            sr, sc = start_grid[0], start_grid[1]
            if not (0 <= float(sr) < self._height and 0 <= float(sc) < self._width):
                raise IndexError(
                    f"start_grid ({sr}, {sc}) out of bounds for {self._width}x{self._height} grid "
                    f"(valid row: 0..{self._height - 1}, col: 0..{self._width - 1})"
                )

        def _fmt_coord(v: int | float) -> str:
            fv = float(v)
            return str(int(round(fv))) if abs(fv - round(fv)) < 1e-6 else f"{fv:g}"

        self.set_config_blackboard("enable_camera", 1.0)
        self.set_config_blackboard("camera_view_level", float(vl))
        self.set_config_blackboard("camera_start_grid", f"({_fmt_coord(sr)},{_fmt_coord(sc)})")
        return self

    def enable_large_map_camera(
        self,
        start_grid: tuple[int | float, int | float] | None = None,
        view_level: int = CAMERA_VIEW_LEVEL_MEDIUM,
    ) -> CustomLevelBuilder:
        return self.mount_camera("draggable", view_level=view_level, start_grid=start_grid)

    def fill_rect(
        self,
        r0: int,
        c0: int,
        r1: int,
        c1: int,
        tile_key: str,
        **kwargs: Any,
    ) -> CustomLevelBuilder:
        min_r, max_r = min(int(r0), int(r1)), max(int(r0), int(r1))
        min_c, max_c = min(int(c0), int(c1)), max(int(c0), int(c1))
        for r in range(min_r, max_r + 1):
            for c in range(min_c, max_c + 1):
                self.set_tile(r, c, tile_key, **kwargs)
        return self

    def get_tile(self, row: int, col: int) -> dict[str, Any]:
        r, c = self._check_bounds(row, col)
        return copy.deepcopy(self._tiles[r * self._width + c])

    def find_tiles(self, tile_key: str) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for r in range(self._height):
            for c in range(self._width):
                if self._tiles[r * self._width + c]["tileKey"] == tile_key:
                    out.append((r, c))
        return out

    def set_options(
        self,
        *,
        initial_cost: int | None = None,
        max_cost: int | None = None,
        life_points: int | None = None,
        character_limit: int | None = None,
        cost_increase_time: float | None = None,
        move_multiplier: float | None = None,
    ) -> CustomLevelBuilder:
        if initial_cost is not None:
            self._options["initialCost"] = int(initial_cost)
        if max_cost is not None:
            self._options["maxCost"] = int(max_cost)
        if life_points is not None:
            self._options["maxLifePoint"] = int(life_points)
        if character_limit is not None:
            self._options["characterLimit"] = int(character_limit)
        if cost_increase_time is not None:
            self._options["costIncreaseTime"] = float(cost_increase_time)
        if move_multiplier is not None:
            self._options["moveMultiplier"] = float(move_multiplier)
        return self

    # -----------------------------------------------------------------------
    # BFS Pathfinding (with Portal Support), Routes, Enemies & Waves
    # -----------------------------------------------------------------------
    def _is_walkable(self, row: int, col: int) -> bool:
        t = self._tiles[row * self._width + col]
        if t.get("tileKey") in _NON_WALKABLE_BFS_KEYS:
            return False
        return (int(t.get("passableMask", 0)) & PASSABLE_WALK_ONLY) != 0

    def compute_bfs_path(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        *,
        motion_mode: int = MOTION_WALK,
    ) -> list[tuple[int, int]]:
        sr, sc = self._check_bounds(start[0], start[1])
        er, ec = self._check_bounds(end[0], end[1])
        if (sr, sc) == (er, ec):
            return [(sr, sc)]
        if int(motion_mode) == MOTION_FLY:
            return [(sr, sc), (er, ec)]

        q: deque[tuple[int, int]] = deque([(sr, sc)])
        prev: dict[tuple[int, int], tuple[int, int] | None] = {(sr, sc): None}

        while q:
            r, c = q.popleft()
            if (r, c) == (er, ec):
                path: list[tuple[int, int]] = []
                cur: tuple[int, int] | None = (er, ec)
                while cur is not None:
                    path.append(cur)
                    cur = prev[cur]
                path.reverse()
                return path

            neighbors: list[tuple[int, int]] = []
            for dr, dc in ((0, -1), (0, 1), (1, 0), (-1, 0)):
                nr, nc = r + dr, c + dc
                if 0 <= nr < self._height and 0 <= nc < self._width:
                    if (nr, nc) == (er, ec) or self._is_walkable(nr, nc):
                        neighbors.append((nr, nc))
            if (r, c) in self._portal_pairs:
                dest, _wait = self._portal_pairs[(r, c)]
                neighbors.append(dest)

            for nxt in neighbors:
                if nxt not in prev:
                    prev[nxt] = (r, c)
                    q.append(nxt)

        raise ValueError(
            f"No walkable ground path from start={(sr, sc)} to end={(er, ec)} "
            f"(check tile_road / tile_floor / portal connectivity)"
        )

    @staticmethod
    def _compress_corners(path: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
        if len(path) <= 2:
            return []
        corners: list[tuple[int, int]] = []
        for i in range(1, len(path) - 1):
            r0, c0 = path[i - 1]
            r1, c1 = path[i]
            r2, c2 = path[i + 1]
            if (r1 - r0, c1 - c0) != (r2 - r1, c2 - c1):
                corners.append((r1, c1))
        return corners

    def _path_to_checkpoints(self, path: Sequence[tuple[int, int]]) -> list[dict[str, Any]]:
        if len(path) <= 2:
            return []
        segments: list[list[tuple[int, int]]] = []
        portal_jumps: list[tuple[tuple[int, int], tuple[int, int], float]] = []
        cur_seg: list[tuple[int, int]] = [path[0]]
        for i in range(1, len(path)):
            prev_pt = path[i - 1]
            curr_pt = path[i]
            portal = self._portal_pairs.get(prev_pt)
            if portal is not None and portal[0] == curr_pt:
                segments.append(cur_seg)
                portal_jumps.append((prev_pt, curr_pt, portal[1]))
                cur_seg = [curr_pt]
            else:
                cur_seg.append(curr_pt)
        segments.append(cur_seg)

        if not portal_jumps:
            return [_make_checkpoint(r, c) for r, c in self._compress_corners(path)]

        checkpoints: list[dict[str, Any]] = []
        for s_idx, seg in enumerate(segments):
            for r, c in self._compress_corners(seg):
                checkpoints.append(_make_checkpoint(r, c, cp_type=0))
            if s_idx < len(portal_jumps):
                in_pt, out_pt, wait_t = portal_jumps[s_idx]
                checkpoints.append(_make_checkpoint(in_pt[0], in_pt[1], cp_type=0))
                checkpoints.append(_make_checkpoint(0, 0, cp_type=5))  # DISAPPEAR
                if wait_t > 0.0:
                    checkpoints.append(_make_checkpoint(0, 0, cp_type=1, wait_time=wait_t))  # WAIT
                checkpoints.append(_make_checkpoint(out_pt[0], out_pt[1], cp_type=6))  # APPEAR_AT_POS
        return checkpoints

    def add_route(
        self,
        start: tuple[int, int],
        end: tuple[int, int],
        *,
        checkpoints: Sequence[tuple[int, int] | Mapping[str, Any]] | None = None,
        motion_mode: int = MOTION_WALK,
        allow_diagonal_move: bool = True,
        auto_bfs: bool = True,
    ) -> int:
        sr, sc = self._check_bounds(start[0], start[1])
        er, ec = self._check_bounds(end[0], end[1])

        cp_objs: list[dict[str, Any]]
        if checkpoints is not None:
            cp_objs = []
            for cp in checkpoints:
                if isinstance(cp, Mapping):
                    cp_objs.append(copy.deepcopy(dict(cp)))
                else:
                    cr, cc = self._check_bounds(cp[0], cp[1])
                    cp_objs.append(_make_checkpoint(cr, cc))
        elif auto_bfs and int(motion_mode) == MOTION_WALK:
            path = self.compute_bfs_path((sr, sc), (er, ec), motion_mode=motion_mode)
            cp_objs = self._path_to_checkpoints(path)
        else:
            cp_objs = []

        route_obj: dict[str, Any] = {
            "motionMode": int(motion_mode),
            "startPosition": {"row": sr, "col": sc},
            "endPosition": {"row": er, "col": ec},
            "spawnRandomRange": {"x": 0.0, "y": 0.0},
            "spawnOffset": {"x": 0.0, "y": 0.0},
            "checkpoints": cp_objs,
            "allowDiagonalMove": bool(allow_diagonal_move),
            "visitEveryTileCenter": False,
            "visitEveryNodeCenter": False,
            "visitEveryCheckPoint": False,
        }
        self._routes.append(route_obj)
        return len(self._routes) - 1

    def auto_routes(self, *, motion_mode: int = MOTION_WALK) -> CustomLevelBuilder:
        starts = self.find_tiles("tile_start")
        ends = self.find_tiles("tile_end")
        if not starts or not ends:
            raise ValueError(
                f"auto_routes requires at least one tile_start and tile_end "
                f"(found starts={len(starts)}, ends={len(ends)})"
            )
        for st in starts:
            best_path: list[tuple[int, int]] | None = None
            best_end: tuple[int, int] | None = None
            for en in ends:
                try:
                    p = self.compute_bfs_path(st, en, motion_mode=motion_mode)
                except ValueError:
                    continue
                if best_path is None or len(p) < len(best_path):
                    best_path = p
                    best_end = en
            if best_path is None or best_end is None:
                raise ValueError(f"No reachable tile_end from tile_start={st} (ends={ends})")
            self.add_route(
                st,
                best_end,
                checkpoints=self._path_to_checkpoints(best_path),
                motion_mode=motion_mode,
                auto_bfs=False,
            )
        return self

    def clear_routes_and_waves(self) -> CustomLevelBuilder:
        self._routes = []
        self._waves = []
        return self

    def add_enemy_ref(
        self,
        enemy_id: str,
        *,
        level: int = 0,
        overwritten_data: dict[str, Any] | None = None,
        use_db: bool = True,
        overwritten_key: str | None = None,
    ) -> CustomLevelBuilder:
        eid = str(enemy_id).strip()
        if not eid:
            raise ValueError("enemy_id cannot be empty")
        ref: dict[str, Any] = {
            "useDb": bool(use_db),
            "id": eid,
            "level": int(level),
            "overwrittenData": copy.deepcopy(overwritten_data) if overwritten_data is not None else None,
        }
        if overwritten_key is not None and str(overwritten_key).strip():
            ref["overwrittenKey"] = str(overwritten_key).strip()
        self._enemy_db_refs[eid] = ref
        return self

    def add_wave_action(
        self,
        action_type: str | int,
        *,
        key: str = "",
        route_index: int = 0,
        pre_delay: float = 0.0,
        count: int = 1,
        interval: float = 1.0,
        hidden_group: str | None = None,
        fragment_index: int = 0,
        wave_index: int = 0,
        use_extra_route: bool = False,
        block_fragment: bool = False,
        auto_preview_route: bool = False,
        auto_display_enemy_info: bool = False,
        is_unharmful_and_always_count_as_killed: bool = False,
        dont_block_wave: bool = False,
        force_block_wave_in_branch: bool = False,
        not_count_in_total: bool = False,
        managed_by_scheduler: bool = True,
        action_id: str | None = None,
    ) -> CustomLevelBuilder:
        atype = _parse_action_type(action_type)
        key_str = str(key or "")
        if atype == 0 and key_str:
            self.add_enemy_ref(key_str)
        wi = int(wave_index)
        fi = int(fragment_index)
        while len(self._waves) <= wi:
            self._waves.append(
                {
                    "preDelay": 0.0,
                    "postDelay": 0.0,
                    "maxTimeWaitingForNextWave": -1.0,
                    "fragments": [{"preDelay": 0.0, "actions": []}],
                    "advancedWaveTag": None,
                }
            )
        frags = self._waves[wi].setdefault("fragments", [])
        while len(frags) <= fi:
            frags.append({"preDelay": 0.0, "actions": []})

        hg_norm: str | None
        if isinstance(hidden_group, str):
            hg_s = hidden_group.strip()
            hg_norm = hg_s if hg_s else None
        elif hidden_group is None:
            hg_norm = None
        else:
            hg_s = str(hidden_group).strip()
            hg_norm = hg_s if hg_s else None

        action: dict[str, Any] = {
            "actionType": atype,
            "managedByScheduler": bool(managed_by_scheduler),
            "key": key_str,
            "count": max(1, int(count)) if atype == 0 else max(0, int(count)),
            "preDelay": float(pre_delay),
            "interval": max(0.0, float(interval)),
            "routeIndex": int(route_index),
            "blockFragment": bool(block_fragment),
            "autoPreviewRoute": bool(auto_preview_route),
            "autoDisplayEnemyInfo": bool(auto_display_enemy_info),
            "isUnharmfulAndAlwaysCountAsKilled": bool(is_unharmful_and_always_count_as_killed),
            "hiddenGroup": hg_norm,
            "randomSpawnGroupKey": None,
            "randomSpawnGroupPackKey": None,
            "randomType": 0,
            "refreshType": 0,
            "weight": 0,
            "dontBlockWave": bool(dont_block_wave),
            "forceBlockWaveInBranch": bool(force_block_wave_in_branch),
            "notCountInTotal": bool(not_count_in_total),
        }
        if use_extra_route:
            action["useExtraRoute"] = True
        if action_id is not None:
            action["actionId"] = str(action_id)
        frags[fi]["actions"].append(action)
        return self

    def add_spawn(
        self,
        enemy_id: str = "enemy_1007_slime",
        *,
        count: int = 3,
        pre_delay: float = 1.0,
        interval: float = 2.5,
        route_index: int = 0,
        auto_preview_route: bool = True,
        wave_index: int = 0,
        fragment_index: int = 0,
        hidden_group: str | None = None,
    ) -> CustomLevelBuilder:
        return self.add_wave_action(
            0,
            key=str(enemy_id),
            count=max(1, int(count)),
            pre_delay=float(pre_delay),
            interval=max(0.1, float(interval)),
            route_index=int(route_index),
            auto_preview_route=bool(auto_preview_route),
            wave_index=int(wave_index),
            fragment_index=int(fragment_index),
            hidden_group=hidden_group,
        )

    def add_default_wave(
        self,
        *,
        enemy_id: str = "enemy_1007_slime",
        count_per_route: int = 4,
        pre_delay: float = 1.0,
        interval: float = 2.5,
    ) -> CustomLevelBuilder:
        if not any(r is not None for r in self._routes):
            self.auto_routes()
        spawn_ord = 0
        for ridx, route in enumerate(self._routes):
            if route is None:
                continue
            self.add_spawn(
                enemy_id=enemy_id,
                count=count_per_route,
                pre_delay=pre_delay + 0.5 * spawn_ord,
                interval=interval,
                route_index=ridx,
            )
            spawn_ord += 1
        return self

    # -----------------------------------------------------------------------
    # Validation, Inspection & Serialization
    # -----------------------------------------------------------------------
    def _collect_auto_enemy_db_refs(self) -> list[dict[str, Any]]:
        refs: dict[str, dict[str, Any]] = copy.deepcopy(self._enemy_db_refs)

        def _scan_actions(actions: Sequence[Mapping[str, Any]] | None) -> None:
            for act in actions or []:
                if not isinstance(act, Mapping):
                    continue
                if act.get("actionType", 0) not in (0, "SPAWN", "spawn"):
                    continue
                eid = str(act.get("key") or "").strip()
                if eid and eid not in refs:
                    refs[eid] = {"useDb": True, "id": eid, "level": 0, "overwrittenData": None}

        for wave in self._waves:
            if isinstance(wave, Mapping):
                for frag in wave.get("fragments") or []:
                    if isinstance(frag, Mapping):
                        _scan_actions(frag.get("actions"))
        for br in self._branches.values():
            if isinstance(br, Mapping):
                for ph in br.get("phases") or []:
                    if isinstance(ph, Mapping):
                        _scan_actions(ph.get("actions"))
        return list(refs.values())

    def validate(self) -> list[str]:
        warnings: list[str] = []
        starts = self.find_tiles("tile_start") + self.find_tiles("tile_flystart")
        ends = self.find_tiles("tile_end")
        if not starts:
            warnings.append("mapData: no tile_start or tile_flystart placed")
        if not ends:
            warnings.append("mapData: no tile_end placed")

        for idx, route in enumerate(self._routes):
            if route is None:
                continue
            sp = route.get("startPosition") or {}
            ep = route.get("endPosition") or {}
            sr, sc = int(sp.get("row", -1)), int(sp.get("col", -1))
            er, ec = int(ep.get("row", -1)), int(ep.get("col", -1))
            if not (0 <= sr < self._height and 0 <= sc < self._width):
                warnings.append(f"routes[{idx}]: startPosition ({sr},{sc}) out of bounds")
                continue
            if not (0 <= er < self._height and 0 <= ec < self._width):
                warnings.append(f"routes[{idx}]: endPosition ({er},{ec}) out of bounds")
                continue
            has_portal_cp = any(
                int(cp.get("type", 0)) in (5, 6)
                for cp in (route.get("checkpoints") or [])
                if isinstance(cp, Mapping)
            )
            if int(route.get("motionMode", MOTION_WALK)) == MOTION_WALK and not has_portal_cp:
                try:
                    self.compute_bfs_path((sr, sc), (er, ec), motion_mode=MOTION_WALK)
                except ValueError as exc:
                    warnings.append(f"routes[{idx}]: {exc}")

        for ei, edge in enumerate(self._block_edges):
            if not isinstance(edge, Mapping):
                continue
            epos = edge.get("pos") or {}
            er, ec = int(epos.get("row", -1)), int(epos.get("col", -1))
            if not (0 <= er < self._height and 0 <= ec < self._width):
                warnings.append(f"mapData.blockEdges[{ei}]: pos ({er},{ec}) out of bounds")

        for wi, wave in enumerate(self._waves):
            for fi, frag in enumerate(wave.get("fragments") or []):
                for ai, act in enumerate(frag.get("actions") or []):
                    if act.get("actionType", 0) not in (0, "SPAWN", "spawn"):
                        continue
                    ridx = int(act.get("routeIndex", -1))
                    route_pool = self._extra_routes if act.get("useExtraRoute") else self._routes
                    if not (0 <= ridx < len(route_pool)) or route_pool[ridx] is None:
                        warnings.append(
                            f"waves[{wi}].fragments[{fi}].actions[{ai}]: "
                            f"invalid routeIndex {ridx} (routes={len(route_pool)})"
                        )

        for ti, tok in enumerate(self._predefines.get("tokenInsts") or []):
            if not isinstance(tok, Mapping):
                continue
            pos = tok.get("position") or {}
            tr, tc = int(pos.get("row", -1)), int(pos.get("col", -1))
            if not (0 <= tr < self._height and 0 <= tc < self._width):
                warnings.append(f"predefines.tokenInsts[{ti}]: position ({tr},{tc}) out of bounds")
        return warnings

    def to_level_dict(self, *, ensure_playable: bool = True) -> dict[str, Any]:
        work = self
        if ensure_playable and (not any(r is not None for r in self._routes) or not self._waves):
            starts = self.find_tiles("tile_start")
            ends = self.find_tiles("tile_end")
            if starts and ends:
                work = copy.deepcopy(self)
                if not any(r is not None for r in work._routes):
                    work.auto_routes()
                if not work._waves:
                    work.add_default_wave()

        map_matrix: list[list[int]] = []
        for vis_r in range(work._height):
            game_r = work._height - 1 - vis_r
            row_start = game_r * work._width
            map_matrix.append([row_start + c for c in range(work._width)])

        return {
            "options": copy.deepcopy(work._options),
            "levelId": work._level_id,
            "mapId": work._map_id,
            "bgmEvent": work._bgm_event,
            "environmentSe": work._environment_se,
            "mapData": {
                "map": map_matrix,
                "tiles": copy.deepcopy(work._tiles),
                "blockEdges": copy.deepcopy(work._block_edges) if work._block_edges else None,
                "tags": list(work._map_tags) if work._map_tags else None,
                "effects": copy.deepcopy(work._map_effects),
                "layerRects": copy.deepcopy(work._layer_rects),
            },
            "tilesDisallowToLocate": copy.deepcopy(work._tiles_disallow_to_locate),
            "runes": copy.deepcopy(work._runes) if work._runes else None,
            "optionalRunes": copy.deepcopy(work._optional_runes) if work._optional_runes else None,
            "globalBuffs": copy.deepcopy(work._global_buffs) if work._global_buffs else None,
            "routes": copy.deepcopy(work._routes),
            "extraRoutes": copy.deepcopy(work._extra_routes),
            "enemies": copy.deepcopy(work._enemies),
            "enemyDbRefs": work._collect_auto_enemy_db_refs(),
            "waves": copy.deepcopy(work._waves),
            "branches": copy.deepcopy(work._branches) if work._branches else None,
            "predefines": copy.deepcopy(work._predefines),
            "hardPredefines": copy.deepcopy(work._hard_predefines),
            "excludeCharIdList": copy.deepcopy(work._exclude_char_id_list),
            "randomSeed": work._random_seed,
            "operaConfig": work._opera_config,
            "cameraPlugin": work._camera_plugin,
        }

    def save(
        self,
        path: str | Path,
        *,
        indent: int = 2,
        ensure_playable: bool = True,
    ) -> Path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            self.to_level_dict(ensure_playable=ensure_playable),
            indent=indent,
            ensure_ascii=False,
            allow_nan=False,
        )
        out_path.write_text(payload + "\n", encoding="utf-8")
        return out_path

    def to_ascii(self) -> str:
        lines: list[str] = []
        for vis_r in range(self._height):
            game_r = self._height - 1 - vis_r
            chars = [
                _TILE_TO_ASCII.get(self._tiles[game_r * self._width + c]["tileKey"], "?")
                for c in range(self._width)
            ]
            lines.append("".join(chars))
        return "\n".join(lines)


__all__ = [
    "ACTION_TYPE_MAP",
    "BUILDABLE_ALL",
    "BUILDABLE_MASK_MAP",
    "BUILDABLE_MELEE",
    "BUILDABLE_NONE",
    "BUILDABLE_RANGED",
    "CAMERA_VIEW_LEVEL_DEFAULT",
    "CAMERA_VIEW_LEVEL_MAX",
    "CAMERA_VIEW_LEVEL_MEDIUM",
    "CAMERA_VIEW_LEVEL_ULTIMATE",
    "CAMERA_VIEW_LEVEL_UP",
    "CustomLevelBuilder",
    "DEFAULT_ASCII_LEGEND",
    "DIFFICULTY_ALL",
    "DIFFICULTY_EASY",
    "DIFFICULTY_FOUR_STAR",
    "DIFFICULTY_MASK_MAP",
    "DIFFICULTY_NONE",
    "DIFFICULTY_NORMAL",
    "DIFFICULTY_SIX_STAR",
    "DIRECTION_MAP",
    "HEIGHT_HIGHLAND",
    "HEIGHT_LOWLAND",
    "MOTION_FLY",
    "MOTION_WALK",
    "PASSABLE_ALL",
    "PASSABLE_FLY_ONLY",
    "PASSABLE_MASK_MAP",
    "PASSABLE_NONE",
    "PASSABLE_WALK_ONLY",
    "PROFESSION_ALL",
    "PROFESSION_CASTER",
    "PROFESSION_MASK_MAP",
    "PROFESSION_MEDIC",
    "PROFESSION_NONE",
    "PROFESSION_PIONEER",
    "PROFESSION_SNIPER",
    "PROFESSION_SPECIAL",
    "PROFESSION_SUPPORT",
    "PROFESSION_TANK",
    "PROFESSION_TOKEN",
    "PROFESSION_TRAP",
    "PROFESSION_WARRIOR",
    "TILE_BLACKBOARD_DEFAULTS",
    "TILE_DEFAULTS",
]
