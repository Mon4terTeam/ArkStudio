"""Unified LaunchAssembler — the single state machine deciding what mounts onto an Arknights instance.

Every game mode (Map Editor custom stages, Official stages, Crisis Contracts, AutoChess,
and future Roguelike / custom modes) funnels through ``LaunchAssembler.assemble(...)`` so:
  1. Dependencies (e.g. ``mech.disorder_ep``) are resolved once per launch and skipped cleanly
     when nothing depends on them.
  2. Conflicts are detected before spawning ``ArkStudioPlayer``.
  3. C++ manifests, runes, level overrides, AutoChess server/client rules, and unknown future
     extension namespaces are materialized from one immutable ``MountPlan``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any

from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.packs.handlers import (
    AutoChessMaterialization,
    ContributionRegistry,
    ManifestMaterialization,
    MaterializeContext,
    RunesMaterialization,
    _merge_level_overrides,
)
from arkbattle.packs.registry import PackRegistry
from arkbattle.packs.resolver import resolve_mount_plan
from arkbattle.packs.schema import (
    MountPlan,
    PackRecord,
    ResolutionDiagnostic,
    normalize_mode_name,
)
from arkbattle.prepare import BattleSpec
from arkbattle.rune_packages import normalize_rune_packages

_DEFAULT_OUT_DIR = Path(__file__).resolve().parents[3] / "state" / "tmp_qa" / "assembled_manifests"


@dataclass
class AssemblyRequest:
    """Declarative request describing all roots and inline overrides for a battle instance."""

    mode: str = "standard"
    pack_refs: Sequence[str | Path | PackRecord] = ()
    only_operator_ids: set[str] | None = None
    selected_operator_skills: Mapping[str, int] | None = None
    inline_ep_rules: Mapping[str, Any] | None = None
    inline_rune_packages: Sequence[Mapping[str, Any]] = ()
    inline_level_overrides: Mapping[str, Any] | None = None
    inline_autochess_rules: Sequence[Mapping[str, Any]] = ()
    inline_autochess_balance_overrides: Mapping[str, Any] | None = None
    inline_autochess_client_overrides: Mapping[str, Any] | None = None
    inline_pre_lua: str = ""
    out_dir: Path = _DEFAULT_OUT_DIR
    validate_assets: bool = True
    strict_modes: bool = True
    wrap_iife_when_single: bool = False


@dataclass
class AssembledLaunch:
    """Concrete, ready-to-launch artifacts derived from a resolved ``MountPlan``."""

    mount_plan: MountPlan
    merged_manifest_path: Path | None = None
    merged_manifest_doc: dict[str, Any] | None = None
    rune_packages: list[dict[str, Any]] = field(default_factory=list)
    level_overrides: dict[str, Any] = field(default_factory=dict)
    autochess_rule_overrides: list[EffectRuleOverride] = field(default_factory=list)
    autochess_balance_overrides: dict[str, Any] = field(default_factory=dict)
    autochess_catalog_overrides: dict[str, Any] = field(default_factory=dict)
    autochess_client_overrides: dict[str, Any] = field(default_factory=dict)
    extra_pre_lua: str = ""
    extra_contributions: dict[str, list[tuple[str, Any]]] = field(default_factory=dict)
    warnings: list[ResolutionDiagnostic] = field(default_factory=list)
    errors: list[ResolutionDiagnostic] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0 and self.mount_plan.ok

    @property
    def warning_messages(self) -> list[str]:
        return [d.message for d in self.warnings]

    @property
    def error_messages(self) -> list[str]:
        return [d.message for d in self.errors]

    def apply_to_battle_spec(self, spec: BattleSpec) -> BattleSpec:
        """Apply resolved manifest, runes, level overrides, and pre_lua onto ``spec`` cleanly."""
        out = copy.copy(spec)
        if self.merged_manifest_path is not None:
            out.custom_manifest_path = self.merged_manifest_path
            out.custom_manifest = None
        if self.rune_packages:
            existing_runes = list(out.rune_packages or [])
            out.rune_packages = normalize_rune_packages([*existing_runes, *self.rune_packages])
        if self.level_overrides:
            merged_lvl = copy.deepcopy(dict(out.level_overrides or {}))
            _merge_level_overrides(merged_lvl, self.level_overrides)
            out.level_overrides = merged_lvl
        if self.extra_pre_lua:
            out.pre_lua = "\n".join(part for part in (out.pre_lua, self.extra_pre_lua) if part)
        return out

    def summary(self, *, repo_root: Path | None = None) -> dict[str, Any]:
        plan_dict = self.mount_plan.to_dict(repo_root=repo_root)
        # Filter ephemeral inline pack from display lists while keeping diagnostics intact
        visible_packs = [p for p in plan_dict["packs"] if not str(p["id"]).startswith("__inline_")]
        return {
            **plan_dict,
            "ok": self.ok,
            "packs": visible_packs,
            "pack_ids": [p["id"] for p in visible_packs],
            "root_pack_ids": [pid for pid in plan_dict["root_pack_ids"] if not pid.startswith("__inline_")],
            "auto_dependency_ids": [pid for pid in plan_dict["auto_dependency_ids"] if not pid.startswith("__inline_")],
            "merged_manifest_path": str(self.merged_manifest_path) if self.merged_manifest_path else None,
            "rune_package_count": len(self.rune_packages),
            "autochess_rule_count": len(self.autochess_rule_overrides),
            "has_autochess_client_overrides": bool(self.autochess_client_overrides),
            "extra_contribution_namespaces": sorted(self.extra_contributions.keys()),
            "warnings": [d.to_dict() for d in self.warnings],
            "errors": [d.to_dict() for d in self.errors],
        }


class LaunchAssembler:
    """Single deterministic assembly pipeline shared by Map Editor, AutoChess, and future modes."""

    def __init__(
        self,
        registry: PackRegistry | None = None,
        contributions: ContributionRegistry | None = None,
    ) -> None:
        self.registry = registry if registry is not None else PackRegistry.default()
        self.contributions = contributions if contributions is not None else ContributionRegistry.default()

    def resolve(
        self,
        pack_refs: Sequence[str | Path | PackRecord],
        *,
        mode: str = "standard",
        strict_modes: bool = True,
    ) -> MountPlan:
        """Dry-run dependency & conflict resolution without materializing files on disk."""
        return resolve_mount_plan(
            self.registry,
            pack_refs,
            mode=mode,
            contribution_registry=self.contributions,
            strict_modes=strict_modes,
        )

    def _build_inline_override_pack(self, req: AssemblyRequest) -> PackRecord | None:
        contribs: dict[str, Any] = {}
        if req.inline_ep_rules:
            cleaned_ep = {
                str(k): copy.deepcopy(v)
                for k, v in req.inline_ep_rules.items()
                if v is not None
            }
            if cleaned_ep:
                contribs["manifest"] = {"ep_rules": cleaned_ep}
        if req.inline_rune_packages:
            contribs["runes"] = {"rune_packages": [dict(r) for r in req.inline_rune_packages]}
        if req.inline_level_overrides:
            contribs["level_overrides"] = dict(req.inline_level_overrides)

        ac_server: dict[str, Any] = {}
        if req.inline_autochess_rules:
            ac_server["rule_overrides"] = [dict(r) for r in req.inline_autochess_rules]
        if req.inline_autochess_balance_overrides:
            ac_server["balance_overrides"] = dict(req.inline_autochess_balance_overrides)
        ac_client = dict(req.inline_autochess_client_overrides) if req.inline_autochess_client_overrides else {}
        if ac_server or ac_client:
            contribs["autochess"] = {"server": ac_server, "client": ac_client}

        if req.inline_pre_lua and req.inline_pre_lua.strip():
            contribs["pre_lua"] = req.inline_pre_lua.strip()

        if not contribs:
            return None

        digest = hashlib.sha256(
            json.dumps(contribs, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:16]
        return PackRecord(
            id="__inline_overrides__",
            name="Inline Launch Overrides",
            kind="inline",
            modes=(normalize_mode_name(req.mode),),
            overrides=("*",),
            priority=-1000,
            source_format="inline",
            content_digest=digest,
            contributions=contribs,
        )

    def assemble(self, req: AssemblyRequest) -> AssembledLaunch:
        """Resolve all dependencies, detect conflicts, and materialize launch artifacts."""
        norm_mode = normalize_mode_name(req.mode)
        roots: list[str | Path | PackRecord] = list(req.pack_refs)
        extra_packs: list[PackRecord] = []

        inline_pack = self._build_inline_override_pack(req)
        if inline_pack is not None:
            roots.append(inline_pack)
            extra_packs.append(inline_pack)

        plan = resolve_mount_plan(
            self.registry,
            roots,
            mode=norm_mode,
            extra_packs=extra_packs,
            contribution_registry=self.contributions,
            strict_modes=req.strict_modes,
        )

        warnings = list(plan.warnings)
        errors = list(plan.errors)

        if not plan.ok:
            return AssembledLaunch(mount_plan=plan, warnings=warnings, errors=errors)

        ctx = MaterializeContext(
            mode=norm_mode,
            out_dir=Path(req.out_dir).resolve(),
            only_operator_ids=req.only_operator_ids,
            selected_operator_skills=req.selected_operator_skills,
            validate_assets=req.validate_assets,
            wrap_iife_when_single=req.wrap_iife_when_single,
        )

        # Run registered handlers
        mf_handler = self.contributions.get("manifest")
        mf_res = ManifestMaterialization()
        if mf_handler is not None:
            mf_res, w, e = mf_handler.materialize(plan.packs, ctx)
            warnings.extend(w)
            errors.extend(e)

        runes_handler = self.contributions.get("runes")
        runes_res = RunesMaterialization()
        if runes_handler is not None:
            runes_res, w, e = runes_handler.materialize(plan.packs, ctx)
            warnings.extend(w)
            errors.extend(e)

        lvl_ov: dict[str, Any] = copy.deepcopy(runes_res.level_overrides)
        lvl_handler = self.contributions.get("level_overrides")
        if lvl_handler is not None:
            extra_lvl, w, e = lvl_handler.materialize(plan.packs, ctx)
            warnings.extend(w)
            errors.extend(e)
            if isinstance(extra_lvl, Mapping):
                _merge_level_overrides(lvl_ov, extra_lvl)

        ac_handler = self.contributions.get("autochess")
        ac_res = AutoChessMaterialization()
        if ac_handler is not None:
            ac_res, w, e = ac_handler.materialize(plan.packs, ctx)
            warnings.extend(w)
            errors.extend(e)

        lua_parts: list[str] = []
        pre_lua_handler = self.contributions.get("pre_lua")
        if pre_lua_handler is not None:
            pl_str, w, e = pre_lua_handler.materialize(plan.packs, ctx)
            warnings.extend(w)
            errors.extend(e)
            if isinstance(pl_str, str) and pl_str.strip():
                lua_parts.append(pl_str.strip())
        if ac_res.pre_lua:
            lua_parts.append(ac_res.pre_lua)

        # Preserve any unknown future contribution namespaces losslessly!
        known_ns = set(self.contributions.registered_namespaces())
        extra_contribs: dict[str, list[tuple[str, Any]]] = {}
        for pack in plan.packs:
            for ns, payload in pack.contributions.items():
                if ns not in known_ns:
                    extra_contribs.setdefault(ns, []).append((pack.id, copy.deepcopy(payload)))

        return AssembledLaunch(
            mount_plan=plan,
            merged_manifest_path=mf_res.manifest_path,
            merged_manifest_doc=mf_res.manifest_doc,
            rune_packages=runes_res.rune_packages,
            level_overrides=lvl_ov,
            autochess_rule_overrides=ac_res.rule_overrides,
            autochess_balance_overrides=ac_res.balance_overrides,
            autochess_catalog_overrides=ac_res.catalog_overrides,
            autochess_client_overrides=ac_res.client_overrides,
            extra_pre_lua="\n".join(lua_parts),
            extra_contributions=extra_contribs,
            warnings=warnings,
            errors=errors,
        )
