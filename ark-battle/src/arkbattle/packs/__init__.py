"""Unified, extensible Pack & Launch Assembly subsystem (`ark-pack-v1`)."""

from arkbattle.packs.assembler import AssembledLaunch, AssemblyRequest, LaunchAssembler
from arkbattle.packs.handlers import (
    AutoChessContributionHandler,
    AutoChessMaterialization,
    ContributionHandler,
    ContributionRegistry,
    LevelOverridesContributionHandler,
    ManifestContributionHandler,
    ManifestMaterialization,
    MaterializeContext,
    PreLuaContributionHandler,
    RunesContributionHandler,
    RunesMaterialization,
    parse_effect_rule_overrides,
)
from arkbattle.packs.loader import load_pack_dict, load_pack_file
from arkbattle.packs.registry import PackRegistry, default_pack_roots
from arkbattle.packs.resolver import resolve_mount_plan
from arkbattle.packs.schema import (
    MANIFEST_SCHEMA_VERSION,
    PACK_SCHEMA_VERSION,
    DependencyRef,
    MountPlan,
    PackError,
    PackRecord,
    PackResolutionError,
    ResolutionDiagnostic,
    normalize_mode_name,
    parse_dependency_ref,
)

__all__ = [
    "MANIFEST_SCHEMA_VERSION",
    "PACK_SCHEMA_VERSION",
    "AssembledLaunch",
    "AssemblyRequest",
    "AutoChessContributionHandler",
    "AutoChessMaterialization",
    "ContributionHandler",
    "ContributionRegistry",
    "DependencyRef",
    "LaunchAssembler",
    "LevelOverridesContributionHandler",
    "ManifestContributionHandler",
    "ManifestMaterialization",
    "MaterializeContext",
    "MountPlan",
    "PackError",
    "PackRecord",
    "PackRegistry",
    "PackResolutionError",
    "PreLuaContributionHandler",
    "ResolutionDiagnostic",
    "RunesContributionHandler",
    "RunesMaterialization",
    "default_pack_roots",
    "load_pack_dict",
    "load_pack_file",
    "normalize_mode_name",
    "parse_dependency_ref",
    "parse_effect_rule_overrides",
    "resolve_mount_plan",
]
