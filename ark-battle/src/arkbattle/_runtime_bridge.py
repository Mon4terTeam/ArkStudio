"""Single narrow bridge isolating ALL `arkstudio.*` runtime/asset imports inside `arkbattle`."""

from __future__ import annotations

from arkstudio.assets.conversion.player_builder import BOOTSTRAP_TABLES
from arkstudio.assets.conversion.selection import prepare_selection, select_fixed_paths
from arkstudio.assets.conversion.store import atomic_json, inventory_record
from arkstudio.assets.deploy.connection import (
    deploy_resources,
    install_player_program,
    install_runtime_materials,
)
from arkstudio.assets.deploy.unity_runtime import resolve_unity_runtime
from arkstudio.assets.manager import AssetManager
from arkstudio.assets.planning import (
    COMMON_EFFECTS,
    ROUTES,
    SERVICE_TABLE_STEMS,
    TABLE_STEMS,
)
from arkstudio.assets.planning.planner import planning_environment
from arkstudio.assets.planning.references import open_reference_index, shared_reference_identity
from arkstudio.assets.planning.stages import scene_for_level
from arkstudio.core.layout import ResourceLayout
from arkstudio.core.runtime_paths import (
    CODEC_SOURCE,
    DEPENDENCIES,
    PROGRAM,
    PYTHON_TOOLS,
    STATE,
    default_client_ab_root,
    default_client_data_dir,
    resolve_client_ab_root,
    resolve_client_data_dir,
    resolve_client_data_file,
    resolve_client_dir,
    resolve_runtime_paths,
    state_root,
)
from arkstudio.materials.catalog.data import Catalog
from arkstudio.materials.catalog.store import CatalogReader, TableReader
from arkstudio.materials.context import client_source, load_context, material_directory
from arkstudio.materials.formats.index_reader import Materials, ObjectReader, ResourceIndex
from arkstudio.materials.formats.unity_reader import configure_reader
from arkstudio.materials.installation import MaterialInstallation
from arkstudio.materials.verification import FileVerifier
from arkstudio.materials.versions import GameVersions

__all__ = [
    "AssetManager",
    "BOOTSTRAP_TABLES",
    "CODEC_SOURCE",
    "COMMON_EFFECTS",
    "Catalog",
    "CatalogReader",
    "DEPENDENCIES",
    "FileVerifier",
    "GameVersions",
    "MaterialInstallation",
    "Materials",
    "ObjectReader",
    "PROGRAM",
    "PYTHON_TOOLS",
    "ROUTES",
    "ResourceIndex",
    "ResourceLayout",
    "SERVICE_TABLE_STEMS",
    "STATE",
    "TABLE_STEMS",
    "TableReader",
    "atomic_json",
    "client_source",
    "configure_reader",
    "default_client_ab_root",
    "default_client_data_dir",
    "deploy_resources",
    "install_player_program",
    "install_runtime_materials",
    "inventory_record",
    "load_context",
    "material_directory",
    "open_reference_index",
    "planning_environment",
    "prepare_selection",
    "resolve_client_ab_root",
    "resolve_client_data_dir",
    "resolve_client_data_file",
    "resolve_client_dir",
    "resolve_runtime_paths",
    "resolve_unity_runtime",
    "scene_for_level",
    "select_fixed_paths",
    "shared_reference_identity",
    "state_root",
]
