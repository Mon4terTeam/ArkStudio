"""Thin compatibility facade for ``map_editor.project`` (preserves external ``examples/`` callers)."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from map_editor._paths import (
    EDITOR_PROJECTS_DIR,
    EXPORT_BUNDLES_DIR,
    STAGE_SCENE_CACHE_ROOT,
    TMP_QA_ROOT,
    ensure_sys_paths,
)
from map_editor.project import (
    DEFAULT_LIGHTING_STATE,
    CompiledProject,
    compile_project as _compile_project_model,
    compute_component_hints,
    extract_editor_lighting_from_theme as _extract_editor_lighting_from_theme,
    get_starter_templates,
    import_stage_project,
    new_project,
    normalize_custom_manifests,
    normalize_project,
    prepare_custom_manifest_path,
    validate_project,
)

ensure_sys_paths()

from custom_map_kit.builder import DEFAULT_THEME_PACKS_ROOT, CustomMapBuilder  # noqa: E402
from custom_map_kit.level_builder import CustomLevelBuilder  # noqa: E402


def compile_project(
    project: Mapping[str, Any],
    *,
    theme_packs_root: Path = DEFAULT_THEME_PACKS_ROOT,
) -> tuple[CustomMapBuilder, CustomLevelBuilder, dict[str, Any], dict[str, Any], list[str]]:
    """Legacy 5-tuple adapter over ``map_editor.project.compile_project`` for external scripts."""
    compiled = _compile_project_model(project, theme_packs_root=theme_packs_root)
    return (
        compiled.builder,
        compiled.level_builder,
        compiled.map_config,
        compiled.level_doc,
        compiled.warnings,
    )


__all__ = [
    "CompiledProject",
    "DEFAULT_LIGHTING_STATE",
    "EDITOR_PROJECTS_DIR",
    "EXPORT_BUNDLES_DIR",
    "STAGE_SCENE_CACHE_ROOT",
    "TMP_QA_ROOT",
    "_extract_editor_lighting_from_theme",
    "compile_project",
    "compute_component_hints",
    "get_starter_templates",
    "import_stage_project",
    "new_project",
    "normalize_custom_manifests",
    "normalize_project",
    "prepare_custom_manifest_path",
    "validate_project",
]
