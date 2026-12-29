"""Core compiled project representation and deterministic topology/visual hashing."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any

from map_editor._paths import ensure_sys_paths

ensure_sys_paths()

from arkbattle.rune_packages import MAP_AFFECTING_RUNE_KEYS, canonicalize_rune_key  # noqa: E402
from custom_map_kit.builder import CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402


def _canonicalize_json_value(value: Any) -> Any:
    """Normalize JSON values across Python/JS round-trips (e.g., ``1.0`` / ``-0.0`` -> ``1`` / ``0``)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return value
    if isinstance(value, Mapping):
        return {str(k): _canonicalize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonicalize_json_value(v) for v in value]
    return value


def _sha256_json(payload: Any) -> str:
    canonical = _canonicalize_json_value(payload)
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def normalize_scene_name(raw: Any) -> str:
    """Normalize a Unity stage scene identifier (e.g. ``Obt/Main/level_main_07-16`` -> ``obt/main/level_main_07-16``)."""
    s = str(raw or "").strip().replace("\\", "/").lstrip("/").lower()
    if s.startswith("scenes/"):
        s = s[len("scenes/"):]
    if not s or s.startswith("custom/"):
        return ""
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 2 and parts[-1] == parts[-2]:
        parts = parts[:-1]
    return "/".join(parts)


VALID_SCENE_MODES: frozenset[str] = frozenset({"native", "custom"})


def normalize_scene_mode(
    raw: Any,
    *,
    scene_name: str = "",
    explicit_theme_override: bool = False,
    force_custom_map: bool = False,
) -> str:
    """Resolve explicit project scene rendering mode (``'native'`` vs ``'custom'``).

    SSOT rule (no hidden hash guessing):
      - Pure custom maps (no official ``scene_name``, or ``empty_scene``) and theme-replaced
        stages always use ``'custom'``.
      - Imported official stages with a valid ``scene_name`` honor explicit ``scene_mode``
        (``'native'`` or ``'custom'``), defaulting to ``'native'`` when unset.
    """
    norm_scene = normalize_scene_name(scene_name)
    if (
        explicit_theme_override
        or force_custom_map
        or not norm_scene
        or norm_scene == "empty_scene"
    ):
        return "custom"
    mode = str(raw or "").strip().lower()
    if mode in VALID_SCENE_MODES:
        return mode
    return "native"


def extract_map_affecting_runes(rune_packages: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Extract only active runes whose keys belong to ``MAP_AFFECTING_RUNE_KEYS``."""
    out: list[dict[str, Any]] = []
    for pkg in rune_packages or ():
        if not isinstance(pkg, Mapping):
            continue
        for rune in pkg.get("runes") or ():
            if not isinstance(rune, Mapping):
                continue
            if canonicalize_rune_key(str(rune.get("key") or "")) in MAP_AFFECTING_RUNE_KEYS:
                out.append(dict(rune))
    return out


def compute_topology_hash(
    level_doc: Mapping[str, Any],
    extra_deps: Mapping[str, Any],
    manifest_paths: Sequence[str],
    rune_packages: Sequence[Mapping[str, Any]],
    *,
    scene_name: str = "",
    use_native_scene: bool = False,
) -> str:
    """Hash 3D-visible map topology, traps, mechanics, manifests, and map-affecting runes.

    Pure-logic edits (waves, enemy stats, routes, level_options, pure combat-stat affixes)
    do NOT change this hash so 3D Unity previews skip redundant full reloads.
    """
    topology_view = {
        "mapData": level_doc.get("mapData"),
        "predefines": level_doc.get("predefines"),
        "globalBuffs": level_doc.get("globalBuffs"),
        "runes": level_doc.get("runes"),
        "cameraPlugin": level_doc.get("cameraPlugin"),
        "extra_deps": extra_deps,
        "manifest_paths": list(manifest_paths),
        "map_affecting_runes": extract_map_affecting_runes(rune_packages),
        "scene_name": normalize_scene_name(scene_name),
        "use_native_scene": bool(use_native_scene),
    }
    return _sha256_json(topology_view)


def compute_visual_hash(map_config: Mapping[str, Any]) -> str:
    """Hash full ``map_config`` visuals (lighting, surfaces, brushes, props, waters, layers)."""
    return _sha256_json(map_config)


def compute_full_level_hash(
    level_doc: Mapping[str, Any],
    extra_deps: Mapping[str, Any],
    manifest_paths: Sequence[str],
    rune_packages: Sequence[Mapping[str, Any]],
    *,
    scene_name: str = "",
    use_native_scene: bool = False,
) -> str:
    """Hash complete battle level logic (including waves, routes, enemies, options) + deps."""
    return _sha256_json(
        {
            "level_doc": level_doc,
            "extra_deps": extra_deps,
            "manifest_paths": list(manifest_paths),
            "rune_packages": list(rune_packages),
            "scene_name": normalize_scene_name(scene_name),
            "use_native_scene": bool(use_native_scene),
        }
    )


@dataclass
class CompiledProject:
    """SSOT compilation artifact shared by 3D preview, playtest launcher, validation, and export."""

    builder: CustomMapBuilder
    level_builder: CustomLevelBuilder
    level_doc: dict[str, Any]
    map_config: dict[str, Any]
    manifest_paths: list[str]
    rune_packages: list[dict[str, Any]]
    extra_deps: dict[str, Any]
    topology_hash: str
    visual_hash: str
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    active_affix_count: int = 0
    total_score: float = 0.0
    scene_name: str = ""
    use_native_scene: bool = False
