"""Pluggable ContributionHandler framework for open, conflict-checked Pack materialization.

Built-in namespaces:
  - ``manifest``        : C++ ``ark-custom-manifest-v2`` (elements, buffs, units, scripts, assets)
  - ``runes``           : Crisis / Roguelike / Stage ``rune_packages`` (+ optional ``level_overrides``)
  - ``level_overrides`` : Stage-level ``global_buffs`` / ``tiles`` / ``options`` overrides
  - ``autochess``       : Unified AutoChess server rules + client ActivityDB overrides + ``pre_lua``
  - ``pre_lua``         : Standalone pre-battle XLua snippets

Any unknown namespace in ``pack.contributions`` is automatically preserved losslessly into
``AssembledLaunch.extra_contributions`` so future modes or plugins require zero core refactoring.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Protocol

from arkbattle.autochess.effects import EffectRuleOverride
from arkbattle.custom_ops.manifest_io import (
    collect_manifest_asset_paths,
    is_foreign_wine_path,
    is_windows_drive_path,
    rewrite_manifest_paths,
    wrap_script_iife,
)
from arkbattle.packs.schema import (
    MANIFEST_SCHEMA_VERSION,
    PackRecord,
    ResolutionDiagnostic,
)
from arkbattle.rune_packages import normalize_rune_packages


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _strip_outer_iife(src: str) -> str:
    s = str(src or "").strip()
    m = re.match(r"^\(\s*\(\s*\)\s*=>\s*\{(.*)\}\s*\)\s*\(\s*\)\s*;?$", s, flags=re.DOTALL)
    return m.group(1).strip() if m else s


def _rewrite_rel_between_dirs(raw_path: str, src_dir: Path | None, dst_dir: Path) -> str:
    s = str(raw_path or "").strip()
    if not s or is_foreign_wine_path(s) or is_windows_drive_path(s):
        return s
    p = Path(s)
    if p.is_absolute():
        abs_p = p.resolve()
    elif src_dir is not None:
        abs_p = (src_dir / p).resolve()
    else:
        abs_p = p.resolve()
    try:
        return Path(os.path.relpath(abs_p, dst_dir)).as_posix()
    except ValueError:
        return abs_p.as_posix()


def _normalize_manifest_item_for_compare(item: Mapping[str, Any], base_dir: Path | None) -> str:
    """Compare two manifest items ignoring relative vs absolute path formatting."""
    clone = copy.deepcopy(dict(item))
    for path_key in ("ui_icon_path", "avatar_file", "portrait_file", "icon_file"):
        val = clone.get(path_key)
        if isinstance(val, str) and val.strip() and base_dir is not None:
            p = Path(val.strip())
            if not p.is_absolute() and not is_windows_drive_path(val):
                clone[path_key] = (base_dir / p).resolve().as_posix()
    return _canonical_json(clone)


_EP_RULES_DEFAULTS: dict[str, Any] = {
    "independent_bars": False,
    "concurrent_breaks": True,
    "scope": "enemies",
    "retrigger_active_break_listeners": True,
    "ui_mode": "carousel",
    "carousel_interval_frames": 45,
}


def _normalize_ep_rules(raw_ep_rules: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize ``ep_rules`` against C++ defaults for semantic equality comparison."""
    norm: dict[str, Any] = dict(_EP_RULES_DEFAULTS)
    for k, v in raw_ep_rules.items():
        if v is None:
            continue
        if k in ("independent_bars", "concurrent_breaks", "retrigger_active_break_listeners"):
            norm[k] = bool(v)
        elif k in ("scope", "ui_mode"):
            norm[k] = str(v).strip().lower()
        elif k == "carousel_interval_frames":
            norm[k] = int(v)
        else:
            norm[k] = copy.deepcopy(v)
    return norm


def _deep_merge_dict(base: dict[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), dict):
            out[k] = _deep_merge_dict(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


@dataclass
class MaterializeContext:
    """Shared context passed to every ``ContributionHandler.materialize`` call."""

    mode: str
    out_dir: Path
    only_operator_ids: set[str] | None = None
    selected_operator_skills: Mapping[str, int] | None = None
    validate_assets: bool = True
    wrap_iife_when_single: bool = False


class ContributionHandler(Protocol):
    namespace: str

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]: ...

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[Any, list[ResolutionDiagnostic], list[ResolutionDiagnostic]]: ...


# ---------------------------------------------------------------------------
# 1. Manifest Contribution Handler (`ark-custom-manifest-v2`)
# ---------------------------------------------------------------------------


@dataclass
class ManifestMaterialization:
    manifest_path: Path | None = None
    manifest_doc: dict[str, Any] | None = None
    source_pack_ids: tuple[str, ...] = ()


class ManifestContributionHandler:
    """Conflict-checked merger & materializer for ``contributions['manifest']``."""

    namespace = "manifest"

    _CONFLICT_CHECKED_SECTIONS: tuple[tuple[str, str, str], ...] = (
        ("custom_elements", "key", "自定义元素损伤"),
        ("buffs", "buff_key", "自定义 Buff"),
        ("ranges", "id", "自定义攻击范围"),
        ("custom_effects", "effect_key", "自定义特效"),
    )

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del mode
        warnings: list[ResolutionDiagnostic] = []
        errors: list[ResolutionDiagnostic] = []

        # Track (section, key) -> (pack_id, canonical_payload)
        seen_items: dict[tuple[str, str], tuple[str, str]] = {}
        seen_scripts: dict[str, tuple[str, str]] = {}
        seen_ep_rules: tuple[str, dict[str, Any], str] | None = None

        for pack in ordered_packs:
            mf = pack.contributions.get(self.namespace)
            if not isinstance(mf, Mapping):
                continue

            raw_ep_rules = mf.get("ep_rules")
            if isinstance(raw_ep_rules, Mapping) and raw_ep_rules:
                if seen_ep_rules is None:
                    norm_dict = _normalize_ep_rules(raw_ep_rules)
                    seen_ep_rules = (pack.id, norm_dict, _canonical_json(norm_dict))
                else:
                    prev_owner, prev_dict, prev_canon = seen_ep_rules
                    if pack.allows_override_of(prev_owner):
                        merged_dict = _normalize_ep_rules(_deep_merge_dict(prev_dict, raw_ep_rules))
                        merged_canon = _canonical_json(merged_dict)
                        if merged_canon != prev_canon:
                            seen_ep_rules = (pack.id, merged_dict, merged_canon)
                            warnings.append(
                                ResolutionDiagnostic(
                                    severity="warning",
                                    code="manifest_ep_rules_overridden",
                                    message=f"扩展包 '{pack.id}' 显式覆盖了 '{prev_owner}' 的元素规则 ep_rules",
                                    pack_ids=(prev_owner, pack.id),
                                )
                            )
                    else:
                        norm_dict = _normalize_ep_rules(raw_ep_rules)
                        norm_canon = _canonical_json(norm_dict)
                        if norm_canon != prev_canon:
                            errors.append(
                                ResolutionDiagnostic(
                                    severity="error",
                                    code="manifest_ep_rules_conflict",
                                    message=(
                                        f"扩展包 '{prev_owner}' 与 '{pack.id}' 同时声明了不同的元素规则 ep_rules"
                                    ),
                                    pack_ids=(prev_owner, pack.id),
                                )
                            )

            for sec, key_field, label in self._CONFLICT_CHECKED_SECTIONS:
                for item in mf.get(sec) or []:
                    if not isinstance(item, Mapping):
                        continue
                    kv = str(item.get(key_field) or "").strip()
                    if not kv:
                        continue
                    norm = _normalize_manifest_item_for_compare(item, pack.base_dir)
                    prev = seen_items.get((sec, kv))
                    if prev is None:
                        seen_items[(sec, kv)] = (pack.id, norm)
                    elif prev[1] != norm:
                        if pack.allows_override_of(prev[0]):
                            seen_items[(sec, kv)] = (pack.id, norm)
                            warnings.append(
                                ResolutionDiagnostic(
                                    severity="warning",
                                    code="manifest_item_overridden",
                                    message=f"扩展包 '{pack.id}' 显式覆盖了 '{prev[0]}' 的{label} '{kv}'",
                                    pack_ids=(prev[0], pack.id),
                                )
                            )
                        else:
                            errors.append(
                                ResolutionDiagnostic(
                                    severity="error",
                                    code="manifest_item_conflict",
                                    message=(
                                        f"扩展包 '{prev[0]}' 与 '{pack.id}' 定义了同名的{label} '{kv}' 且内容不一致"
                                    ),
                                    pack_ids=(prev[0], pack.id),
                                )
                            )

            for sc in mf.get("scripts") or []:
                if not isinstance(sc, Mapping):
                    continue
                sid = str(sc.get("id") or "").strip()
                src = _strip_outer_iife(str(sc.get("source") or ""))
                if not sid or not src:
                    continue
                prev_sc = seen_scripts.get(sid)
                if prev_sc is None:
                    seen_scripts[sid] = (pack.id, src)
                elif prev_sc[1] != src:
                    if pack.allows_override_of(prev_sc[0]):
                        seen_scripts[sid] = (pack.id, src)
                    else:
                        errors.append(
                            ResolutionDiagnostic(
                                severity="error",
                                code="manifest_script_conflict",
                                message=f"扩展包 '{prev_sc[0]}' 与 '{pack.id}' 定义了同名脚本 '{sid}' 且内容不一致",
                                pack_ids=(prev_sc[0], pack.id),
                            )
                        )

        return warnings, errors

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[ManifestMaterialization, list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        warnings: list[ResolutionDiagnostic] = []
        errors: list[ResolutionDiagnostic] = []

        manifest_packs = [p for p in ordered_packs if isinstance(p.contributions.get(self.namespace), Mapping)]
        if not manifest_packs:
            return ManifestMaterialization(), warnings, errors

        needs_transform = (
            ctx.selected_operator_skills is not None
            or ctx.only_operator_ids is not None
            or ctx.wrap_iife_when_single
        )

        # Zero-copy passthrough when exactly 1 pure `.manifest.json` pack needs no transformation
        if (
            len(manifest_packs) == 1
            and not needs_transform
            and manifest_packs[0].source_format == "manifest"
            and manifest_packs[0].source_path is not None
            and manifest_packs[0].source_path.is_file()
        ):
            p0 = manifest_packs[0]
            assert p0.source_path is not None
            doc0 = json.loads(p0.source_path.read_text(encoding="utf-8"))
            if ctx.validate_assets:
                for label, abs_ref in collect_manifest_asset_paths(doc0, p0.source_path.parent):
                    if not abs_ref.exists():
                        errors.append(
                            ResolutionDiagnostic(
                                severity="error",
                                code="missing_manifest_asset",
                                message=f"清单引用资源缺失: {label} -> {abs_ref}",
                                pack_ids=(p0.id,),
                            )
                        )
            return (
                ManifestMaterialization(
                    manifest_path=p0.source_path.resolve(),
                    manifest_doc=doc0,
                    source_pack_ids=(p0.id,),
                ),
                warnings,
                errors,
            )

        dst_dir = ctx.out_dir.resolve()
        dst_dir.mkdir(parents=True, exist_ok=True)

        preload_sets: dict[str, list[str]] = {
            "effects": [],
            "projectiles": [],
            "enemies": [],
            "skins": [],
            "buffs": [],
        }
        preload_seen: dict[str, set[str]] = {k: set() for k in preload_sets}
        external_assets: dict[str, Any] = {}

        ranges_by_id: dict[str, dict[str, Any]] = {}
        custom_elements_by_key: dict[str, dict[str, Any]] = {}
        ep_rules_doc: dict[str, Any] | None = None
        custom_effects_by_key: dict[str, dict[str, Any]] = {}
        buffs_by_key: dict[str, dict[str, Any]] = {}
        operators_by_id: dict[str, dict[str, Any]] = {}
        tokens_by_id: dict[str, dict[str, Any]] = {}
        traps_by_id: dict[str, dict[str, Any]] = {}
        enemies_by_id: dict[str, dict[str, Any]] = {}
        scripts_by_id: dict[str, dict[str, str]] = {}

        sm_zones_by_id: dict[str, dict[str, Any]] = {}
        sm_links_by_id: dict[str, dict[str, Any]] = {}
        sm_meters_by_id: dict[str, dict[str, Any]] = {}
        has_stage_mechanics = False

        def _upsert_list(
            dst: dict[str, dict[str, Any]],
            items: Sequence[Any],
            key_field: str,
            *,
            allow_replace: bool,
        ) -> None:
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                kv = str(item.get(key_field) or "").strip()
                if not kv:
                    kv = f"__anon_{len(dst)}"
                if kv in dst and not allow_replace:
                    continue
                dst[kv] = copy.deepcopy(dict(item))

        for pack in manifest_packs:
            raw_mf = pack.contributions[self.namespace]
            src_dir = pack.base_dir
            doc = rewrite_manifest_paths(
                raw_mf,
                lambda rp, _sec, _kind, _sd=src_dir: _rewrite_rel_between_dirs(rp, _sd, dst_dir),
            )
            allow_replace = bool(pack.overrides)

            pl = doc.get("preload")
            if isinstance(pl, Mapping):
                for k in preload_sets:
                    for val in pl.get(k) or []:
                        s = str(val or "").strip()
                        if s and s not in preload_seen[k]:
                            preload_seen[k].add(s)
                            preload_sets[k].append(s)

            ea = doc.get("external_assets")
            if isinstance(ea, Mapping):
                for lp, entry in ea.items():
                    lp_s = str(lp or "").strip()
                    if not lp_s or (lp_s in external_assets and not allow_replace):
                        continue
                    if isinstance(entry, Mapping):
                        external_assets[lp_s] = copy.deepcopy(dict(entry))
                    elif isinstance(entry, str) and entry.strip():
                        external_assets[lp_s] = {"bundle_path": entry.strip(), "asset_name": ""}
            elif isinstance(ea, list):
                for entry in ea:
                    if not isinstance(entry, Mapping):
                        continue
                    lp_s = str(entry.get("logical_path") or "").strip()
                    bp = str(entry.get("bundle_path") or "").strip()
                    if lp_s and bp and (lp_s not in external_assets or allow_replace):
                        external_assets[lp_s] = {
                            "bundle_path": bp,
                            "asset_name": str(entry.get("asset_name") or ""),
                        }

            _upsert_list(ranges_by_id, doc.get("ranges") or [], "id", allow_replace=allow_replace)
            _upsert_list(custom_elements_by_key, doc.get("custom_elements") or [], "key", allow_replace=allow_replace)
            raw_ep_rules = doc.get("ep_rules")
            if isinstance(raw_ep_rules, Mapping) and raw_ep_rules:
                if ep_rules_doc is None:
                    ep_rules_doc = copy.deepcopy(dict(raw_ep_rules))
                elif allow_replace:
                    ep_rules_doc = _deep_merge_dict(ep_rules_doc, raw_ep_rules)
            _upsert_list(custom_effects_by_key, doc.get("custom_effects") or [], "effect_key", allow_replace=allow_replace)
            _upsert_list(buffs_by_key, doc.get("buffs") or [], "buff_key", allow_replace=allow_replace)

            raw_ops: list[Any] = []
            if isinstance(doc.get("operators"), list):
                raw_ops.extend(doc["operators"])
            if isinstance(doc.get("characters"), list):
                raw_ops.extend(doc["characters"])
            _upsert_list(operators_by_id, raw_ops, "id", allow_replace=allow_replace)
            _upsert_list(tokens_by_id, doc.get("tokens") or [], "id", allow_replace=allow_replace)
            _upsert_list(traps_by_id, doc.get("traps") or [], "id", allow_replace=allow_replace)
            _upsert_list(enemies_by_id, doc.get("enemies") or [], "id", allow_replace=allow_replace)

            sm = doc.get("stage_mechanics")
            if isinstance(sm, Mapping):
                has_stage_mechanics = True
                _upsert_list(sm_zones_by_id, sm.get("zones") or [], "id", allow_replace=allow_replace)
                for lk in sm.get("links") or []:
                    if isinstance(lk, Mapping):
                        lid = str(lk.get("id") or f"{lk.get('from_zone', '')}->{lk.get('to_zone', '')}").strip()
                        if lid and (lid not in sm_links_by_id or allow_replace):
                            sm_links_by_id[lid] = copy.deepcopy(dict(lk))
                _upsert_list(sm_meters_by_id, sm.get("meters") or [], "id", allow_replace=allow_replace)

            for sc in doc.get("scripts") or []:
                if not isinstance(sc, Mapping):
                    continue
                sid = str(sc.get("id") or "").strip() or f"{pack.id}_script_{len(scripts_by_id)}"
                src_code = str(sc.get("source") or "")
                if src_code and (sid not in scripts_by_id or allow_replace):
                    scripts_by_id[sid] = {"id": sid, "source": src_code}

        operators = list(operators_by_id.values())
        tokens = list(tokens_by_id.values())
        traps = list(traps_by_id.values())
        scripts = list(scripts_by_id.values())

        if ctx.only_operator_ids is not None:
            removed_op_ids = {str(o["id"]) for o in operators if str(o["id"]) not in ctx.only_operator_ids}
            if removed_op_ids:
                operators = [o for o in operators if str(o["id"]) in ctx.only_operator_ids]
                tokens = [t for t in tokens if str(t.get("token_or_host_key") or "") not in removed_op_ids]
                traps = [t for t in traps if str(t.get("token_or_host_key") or "") not in removed_op_ids]

        if ctx.selected_operator_skills:
            for op in operators:
                oid = str(op.get("id") or "")
                if oid in ctx.selected_operator_skills:
                    op["selected_skill_slot"] = max(1, min(3, int(ctx.selected_operator_skills[oid])))

        if len(scripts) >= 2 or (ctx.wrap_iife_when_single and len(scripts) == 1):
            scripts = [{"id": s["id"], "source": wrap_script_iife(s["source"])} for s in scripts]

        merged_doc: dict[str, Any] = {
            "schema": MANIFEST_SCHEMA_VERSION,
            "preload": preload_sets,
            "external_assets": external_assets,
            "ranges": list(ranges_by_id.values()),
            "custom_elements": list(custom_elements_by_key.values()),
            "custom_effects": list(custom_effects_by_key.values()),
            "buffs": list(buffs_by_key.values()),
            "operators": operators,
            "tokens": tokens,
            "traps": traps,
            "enemies": list(enemies_by_id.values()),
            "scripts": scripts,
        }
        if ep_rules_doc is not None:
            merged_doc["ep_rules"] = ep_rules_doc
        if has_stage_mechanics:
            merged_doc["stage_mechanics"] = {
                "zones": list(sm_zones_by_id.values()),
                "links": list(sm_links_by_id.values()),
                "meters": list(sm_meters_by_id.values()),
            }

        if ctx.validate_assets:
            for label, abs_ref in collect_manifest_asset_paths(merged_doc, dst_dir):
                if not abs_ref.exists():
                    errors.append(
                        ResolutionDiagnostic(
                            severity="error",
                            code="missing_manifest_asset",
                            message=f"清单引用资源缺失: {label} -> {abs_ref}",
                            pack_ids=tuple(p.id for p in manifest_packs),
                        )
                    )

        raw_bytes = (json.dumps(merged_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
        out_path = dst_dir / f"merged_{digest}.manifest.json"
        if not out_path.is_file() or out_path.read_bytes() != raw_bytes:
            out_path.write_bytes(raw_bytes)

        return (
            ManifestMaterialization(
                manifest_path=out_path,
                manifest_doc=merged_doc,
                source_pack_ids=tuple(p.id for p in manifest_packs),
            ),
            warnings,
            errors,
        )


# ---------------------------------------------------------------------------
# 2. Runes & Level Overrides Contribution Handlers
# ---------------------------------------------------------------------------


@dataclass
class RunesMaterialization:
    rune_packages: list[dict[str, Any]] = field(default_factory=list)
    level_overrides: dict[str, Any] = field(default_factory=dict)


def _merge_level_overrides(dst: dict[str, Any], patch: Mapping[str, Any]) -> None:
    if not isinstance(patch, Mapping):
        return
    for list_key in ("global_buffs", "tiles"):
        if isinstance(patch.get(list_key), list):
            dst.setdefault(list_key, []).extend(copy.deepcopy(patch[list_key]))
    if isinstance(patch.get("options"), Mapping):
        dst.setdefault("options", {}).update(copy.deepcopy(dict(patch["options"])))
    for k, v in patch.items():
        if k not in ("global_buffs", "tiles", "options"):
            dst[k] = copy.deepcopy(v)


class RunesContributionHandler:
    """Collects ``rune_packages`` and optional ``level_overrides`` across packs."""

    namespace = "runes"

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ordered_packs, mode
        return [], []

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[RunesMaterialization, list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ctx
        raw_pkgs: list[dict[str, Any]] = []
        lvl_ov: dict[str, Any] = {}
        for pack in ordered_packs:
            payload = pack.contributions.get(self.namespace)
            if payload is None:
                continue
            if isinstance(payload, list):
                raw_pkgs.extend(copy.deepcopy(x) for x in payload if isinstance(x, Mapping))
            elif isinstance(payload, Mapping):
                if isinstance(payload.get("rune_packages"), list):
                    raw_pkgs.extend(copy.deepcopy(x) for x in payload["rune_packages"] if isinstance(x, Mapping))
                if isinstance(payload.get("level_overrides"), Mapping):
                    _merge_level_overrides(lvl_ov, payload["level_overrides"])
        norm_pkgs = normalize_rune_packages(raw_pkgs) if raw_pkgs else []
        return RunesMaterialization(rune_packages=norm_pkgs, level_overrides=lvl_ov), [], []


class LevelOverridesContributionHandler:
    """Collects top-level ``contributions['level_overrides']``."""

    namespace = "level_overrides"

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ordered_packs, mode
        return [], []

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[dict[str, Any], list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ctx
        out: dict[str, Any] = {}
        for pack in ordered_packs:
            payload = pack.contributions.get(self.namespace)
            if isinstance(payload, Mapping):
                _merge_level_overrides(out, payload)
        return out, [], []


# ---------------------------------------------------------------------------
# 3. AutoChess Contribution Handler (Unified Server + Client + Pre-Lua)
# ---------------------------------------------------------------------------


@dataclass
class AutoChessMaterialization:
    rule_overrides: list[EffectRuleOverride] = field(default_factory=list)
    balance_overrides: dict[str, Any] = field(default_factory=dict)
    catalog_overrides: dict[str, Any] = field(default_factory=dict)
    client_overrides: dict[str, Any] = field(default_factory=dict)
    pre_lua: str = ""


def parse_effect_rule_overrides(raw_list: Any, *, default_prefix: str = "custom_rule") -> list[EffectRuleOverride]:
    """Parse JSON-serialized ``EffectRuleOverride`` dicts into typed runtime objects."""
    out: list[EffectRuleOverride] = []
    if not isinstance(raw_list, list):
        return out
    for idx, item in enumerate(raw_list):
        if isinstance(item, EffectRuleOverride):
            out.append(item)
            continue
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("name") or f"{default_prefix}_{idx}").strip()
        b_deltas = {
            str(k): int(v)
            for k, v in (item.get("bond_threshold_deltas") or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        b_mults = {
            str(k): float(v)
            for k, v in (item.get("bond_layer_multipliers") or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        g_mults = {
            str(k): float(v)
            for k, v in (item.get("garrison_value_multipliers") or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        band_params: dict[str, dict[str, float]] = {}
        raw_bp = item.get("band_param_overrides") or {}
        if isinstance(raw_bp, Mapping):
            for eff_id, kv in raw_bp.items():
                if isinstance(kv, Mapping):
                    band_params[str(eff_id)] = {
                        str(k): float(v)
                        for k, v in kv.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool)
                    }
        glob_buffs = [str(x) for x in (item.get("injected_global_buffs") or []) if str(x).strip()]
        out.append(
            EffectRuleOverride(
                name=name,
                bond_threshold_deltas=b_deltas,
                bond_layer_multipliers=b_mults,
                garrison_value_multipliers=g_mults,
                band_param_overrides=band_params,
                injected_global_buffs=glob_buffs,
            )
        )
    return out


class AutoChessContributionHandler:
    """Unified server + client conflict checker & merger for ``contributions['autochess']``."""

    namespace = "autochess"

    _CLIENT_SECTIONS: tuple[tuple[str, str], ...] = (
        ("effect_buffs", "效果黑板"),
        ("garrison_blackboards", "特质黑板"),
        ("garrison_defs", "自定义特质"),
        ("char_chess_garrisons", "棋子特质绑定"),
        ("char_chess_bonds", "棋子盟约绑定"),
        ("char_chess_descs", "棋子文案覆写"),
        ("diy_char_garrisons", "自选干员特质"),
        ("diy_char_bonds", "自选干员盟约"),
        ("bond_overrides", "盟约配置"),
        ("band_overrides", "策略配置"),
        ("effect_info_overrides", "效果文案"),
        ("effect_desc_param_overrides", "效果阶段参数"),
    )

    _CATALOG_SECTIONS: tuple[tuple[str, str], ...] = (
        ("garrison_defs", "自定义特质"),
        ("diy_char_overrides", "自选干员覆写"),
        ("char_chess_overrides", "预设棋子覆写"),
    )

    @staticmethod
    def _extract_server_client(
        payload: Mapping[str, Any],
    ) -> tuple[Mapping[str, Any], Mapping[str, Any], dict[str, dict[str, Any]]]:
        server = payload.get("server") if isinstance(payload.get("server"), Mapping) else {}
        client = payload.get("client") if isinstance(payload.get("client"), Mapping) else {}
        # Also accept flat keys permissively (`rule_overrides`, `balance_overrides`, `client_overrides`)
        if not server and any(k in payload for k in ("rule_overrides", "balance_overrides", "sandbox_overrides")):
            server = payload
        if not client and isinstance(payload.get("client_overrides"), Mapping):
            client = payload["client_overrides"]
        elif not client and any(
            k in payload
            for k in (
                "effect_buffs",
                "garrison_blackboards",
                "bond_overrides",
                "band_overrides",
                "effect_info_overrides",
                "effect_desc_param_overrides",
            )
        ):
            client = payload

        # Shared catalog overrides (accepted at top-level or inside server)
        catalog_ov: dict[str, dict[str, Any]] = {}
        for sec in ("garrison_defs", "diy_char_overrides", "char_chess_overrides"):
            merged_sec: dict[str, Any] = {}
            for container in (payload, server):
                raw_sec = container.get(sec)
                if isinstance(raw_sec, Mapping):
                    for k, v in raw_sec.items():
                        if isinstance(v, Mapping):
                            merged_sec[str(k)] = copy.deepcopy(dict(v))
            if merged_sec:
                catalog_ov[sec] = merged_sec
        return server, client, catalog_ov

    @staticmethod
    def _project_catalog_to_client(catalog_ov: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Project SSOT ``garrison_defs`` / ``diy_char_overrides`` / ``char_chess_overrides`` to client Lua format."""
        projected: dict[str, Any] = {}
        gdefs = catalog_ov.get("garrison_defs")
        if isinstance(gdefs, Mapping) and gdefs:
            cli_g: dict[str, Any] = {}
            for gid, raw in gdefs.items():
                if not isinstance(raw, Mapping):
                    continue
                entry: dict[str, Any] = {}
                if "garrisonDesc" in raw or "garrison_desc" in raw or "description" in raw:
                    desc = str(
                        raw.get("garrisonDesc")
                        if "garrisonDesc" in raw
                        else (raw.get("garrison_desc") if "garrison_desc" in raw else raw.get("description", ""))
                    )
                    entry["garrisonDesc"] = desc
                    entry["description"] = str(raw.get("description") if "description" in raw else desc)
                if "eventType" in raw or "event_type" in raw:
                    entry["eventType"] = str(raw.get("eventType") or raw.get("event_type") or "")
                if "eventTypeDesc" in raw or "event_type_desc" in raw:
                    entry["eventTypeDesc"] = str(raw.get("eventTypeDesc") or raw.get("event_type_desc") or "")
                if "eventTypeIcon" in raw or "event_type_icon" in raw:
                    entry["eventTypeIcon"] = str(raw.get("eventTypeIcon") or raw.get("event_type_icon") or "")
                if "eventTypeSmallIcon" in raw or "event_type_small_icon" in raw:
                    entry["eventTypeSmallIcon"] = str(
                        raw.get("eventTypeSmallIcon") or raw.get("event_type_small_icon") or ""
                    )
                if "effectType" in raw or "effect_type" in raw:
                    entry["effectType"] = str(raw.get("effectType") or raw.get("effect_type") or "")
                if "charLevel" in raw or "char_level" in raw:
                    entry["charLevel"] = int(raw.get("charLevel", raw.get("char_level", 0)) or 0)
                if raw.get("battleRuneKey") or raw.get("battle_rune_key"):
                    entry["battleRuneKey"] = str(raw.get("battleRuneKey") or raw.get("battle_rune_key"))
                bb_merged: dict[str, Any] = {}
                if isinstance(raw.get("blackboard"), Mapping):
                    bb_merged.update(copy.deepcopy(dict(raw["blackboard"])))
                if isinstance(raw.get("blackboard_str"), Mapping):
                    for bk, bv in raw["blackboard_str"].items():
                        bb_merged[str(bk)] = str(bv)
                if bb_merged:
                    entry["blackboard"] = bb_merged
                if entry:
                    cli_g[str(gid)] = entry
            if cli_g:
                projected["garrison_defs"] = cli_g

        diy_ov = catalog_ov.get("diy_char_overrides")
        if isinstance(diy_ov, Mapping) and diy_ov:
            cli_diy_g: dict[str, Any] = {}
            cli_diy_b: dict[str, list[str]] = {}
            for char_id, raw in diy_ov.items():
                if not isinstance(raw, Mapping):
                    continue
                g_norm = [str(x) for x in (raw.get("garrison_ids") or ()) if str(x).strip()]
                g_gold = [str(x) for x in (raw.get("golden_garrison_ids") or ()) if str(x).strip()]
                if g_norm or g_gold:
                    cli_diy_g[str(char_id)] = {
                        "garrison_ids": g_norm,
                        "golden_garrison_ids": g_gold or g_norm,
                    }
                if "bond_ids" in raw and isinstance(raw.get("bond_ids"), (list, tuple)):
                    bids = [str(x) for x in raw["bond_ids"] if str(x).strip()]
                    if bids:
                        cli_diy_b[str(char_id)] = bids
            if cli_diy_g:
                projected["diy_char_garrisons"] = cli_diy_g
            if cli_diy_b:
                projected["diy_char_bonds"] = cli_diy_b

        ch_ov = catalog_ov.get("char_chess_overrides")
        if isinstance(ch_ov, Mapping) and ch_ov:
            cli_ch_g: dict[str, list[str]] = {}
            cli_ch_b: dict[str, list[str]] = {}
            cli_ch_d: dict[str, str] = {}
            for chess_id, raw in ch_ov.items():
                if not isinstance(raw, Mapping):
                    continue
                if "garrison_ids" in raw and isinstance(raw.get("garrison_ids"), list):
                    cli_ch_g[str(chess_id)] = [str(x) for x in raw["garrison_ids"] if str(x).strip()]
                if "bond_ids" in raw and isinstance(raw.get("bond_ids"), list):
                    cli_ch_b[str(chess_id)] = [str(x) for x in raw["bond_ids"] if str(x).strip()]
                if "desc" in raw and isinstance(raw.get("desc"), str):
                    cli_ch_d[str(chess_id)] = raw["desc"]
            if cli_ch_g:
                projected["char_chess_garrisons"] = cli_ch_g
            if cli_ch_b:
                projected["char_chess_bonds"] = cli_ch_b
            if cli_ch_d:
                projected["char_chess_descs"] = cli_ch_d

        return projected

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del mode
        warnings: list[ResolutionDiagnostic] = []
        errors: list[ResolutionDiagnostic] = []

        # Track client leaf writes: (section, target_id, key) -> (pack_id, value)
        client_writes: dict[tuple[str, str, str], tuple[str, Any]] = {}
        # Track server bond_threshold_deltas / band_param_overrides writes
        server_writes: dict[tuple[str, str, str], tuple[str, Any]] = {}
        # Track shared catalog overrides: (section, target_id, key) -> (pack_id, value)
        catalog_writes: dict[tuple[str, str, str], tuple[str, Any]] = {}

        for pack in ordered_packs:
            payload = pack.contributions.get(self.namespace)
            if not isinstance(payload, Mapping):
                continue
            server, client, catalog_ov = self._extract_server_client(payload)

            for sec, label in self._CATALOG_SECTIONS:
                sec_map = catalog_ov.get(sec)
                if not isinstance(sec_map, Mapping):
                    continue
                for target_id, kv in sec_map.items():
                    if not isinstance(kv, Mapping):
                        continue
                    for field_key, val in kv.items():
                        slot = (sec, str(target_id), str(field_key))
                        prev = catalog_writes.get(slot)
                        if prev is None:
                            catalog_writes[slot] = (pack.id, val)
                        elif prev[1] != val:
                            if pack.allows_override_of(prev[0]):
                                catalog_writes[slot] = (pack.id, val)
                                warnings.append(
                                    ResolutionDiagnostic(
                                        severity="warning",
                                        code="autochess_catalog_overridden",
                                        message=(
                                            f"扩展包 '{pack.id}' 覆盖了 '{prev[0]}' 对卫戍{label} "
                                            f"{target_id}.{field_key} 的修改"
                                        ),
                                        pack_ids=(prev[0], pack.id),
                                    )
                                )
                            else:
                                errors.append(
                                    ResolutionDiagnostic(
                                        severity="error",
                                        code="autochess_catalog_conflict",
                                        message=(
                                            f"扩展包 '{prev[0]}' 与 '{pack.id}' 同时修改了卫戍{label} "
                                            f"{target_id}.{field_key}（{prev[1]!r} vs {val!r}）"
                                        ),
                                        pack_ids=(prev[0], pack.id),
                                    )
                                )

            for sec, label in self._CLIENT_SECTIONS:
                sec_map = client.get(sec)
                if not isinstance(sec_map, Mapping):
                    continue
                for target_id, kv in sec_map.items():
                    if not isinstance(kv, Mapping):
                        continue
                    for field_key, val in kv.items():
                        slot = (sec, str(target_id), str(field_key))
                        prev = client_writes.get(slot)
                        if prev is None:
                            client_writes[slot] = (pack.id, val)
                        elif prev[1] != val:
                            if pack.allows_override_of(prev[0]):
                                client_writes[slot] = (pack.id, val)
                                warnings.append(
                                    ResolutionDiagnostic(
                                        severity="warning",
                                        code="autochess_client_overridden",
                                        message=(
                                            f"扩展包 '{pack.id}' 覆盖了 '{prev[0]}' 对卫戍{label} "
                                            f"{target_id}.{field_key} 的修改"
                                        ),
                                        pack_ids=(prev[0], pack.id),
                                    )
                                )
                            else:
                                errors.append(
                                    ResolutionDiagnostic(
                                        severity="error",
                                        code="autochess_client_conflict",
                                        message=(
                                            f"扩展包 '{prev[0]}' 与 '{pack.id}' 同时修改了卫戍{label} "
                                            f"{target_id}.{field_key}（{prev[1]!r} vs {val!r}）"
                                        ),
                                        pack_ids=(prev[0], pack.id),
                                    )
                                )

            # Check server band_param_overrides collisions (additive deltas/multipliers compose cleanly)
            for rule in server.get("rule_overrides") or []:
                if not isinstance(rule, Mapping):
                    continue
                bp = rule.get("band_param_overrides")
                if not isinstance(bp, Mapping):
                    continue
                for eff_id, kv in bp.items():
                    if not isinstance(kv, Mapping):
                        continue
                    for field_key, val in kv.items():
                        slot = ("band_param", str(eff_id), str(field_key))
                        prev = server_writes.get(slot)
                        if prev is None:
                            server_writes[slot] = (pack.id, val)
                        elif prev[1] != val and not pack.allows_override_of(prev[0]):
                            errors.append(
                                ResolutionDiagnostic(
                                    severity="error",
                                    code="autochess_server_conflict",
                                    message=(
                                        f"扩展包 '{prev[0]}' 与 '{pack.id}' 同时覆写了卫戍策略参数 "
                                        f"{eff_id}.{field_key}（{prev[1]!r} vs {val!r}）"
                                    ),
                                    pack_ids=(prev[0], pack.id),
                                )
                            )

        return warnings, errors

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[AutoChessMaterialization, list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ctx
        rules: list[EffectRuleOverride] = []
        balance: dict[str, Any] = {}
        catalog_merged: dict[str, Any] = {}
        client_merged: dict[str, Any] = {}
        lua_parts: list[str] = []

        for pack in ordered_packs:
            payload = pack.contributions.get(self.namespace)
            if not isinstance(payload, Mapping):
                continue
            server, client, catalog_ov = self._extract_server_client(payload)

            if isinstance(server.get("rule_overrides"), list):
                rules.extend(parse_effect_rule_overrides(server["rule_overrides"], default_prefix=pack.id))
            if isinstance(server.get("balance_overrides"), Mapping):
                balance = _deep_merge_dict(balance, server["balance_overrides"])
            if isinstance(server.get("sandbox_overrides"), Mapping):
                balance = _deep_merge_dict(balance, {"sandbox_overrides": dict(server["sandbox_overrides"])})

            if catalog_ov:
                catalog_merged = _deep_merge_dict(catalog_merged, catalog_ov)
                projected_cli = self._project_catalog_to_client(catalog_ov)
                if projected_cli:
                    client_merged = _deep_merge_dict(client_merged, projected_cli)

            if client:
                client_slice = {
                    sec: copy.deepcopy(dict(client[sec]))
                    for sec, _ in self._CLIENT_SECTIONS
                    if isinstance(client.get(sec), Mapping) and client[sec]
                }
                if client_slice:
                    client_merged = _deep_merge_dict(client_merged, client_slice)

            raw_lua = payload.get("pre_lua")
            if isinstance(raw_lua, str) and raw_lua.strip():
                lua_parts.append(raw_lua.strip())

        return (
            AutoChessMaterialization(
                rule_overrides=rules,
                balance_overrides=balance,
                catalog_overrides=catalog_merged,
                client_overrides=client_merged,
                pre_lua="\n".join(lua_parts),
            ),
            [],
            [],
        )


# ---------------------------------------------------------------------------
# 4. Pre-Lua Contribution Handler
# ---------------------------------------------------------------------------


class PreLuaContributionHandler:
    """Collects standalone ``contributions['pre_lua']`` strings in mount order."""

    namespace = "pre_lua"

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ordered_packs, mode
        return [], []

    def materialize(
        self,
        ordered_packs: Sequence[PackRecord],
        ctx: MaterializeContext,
    ) -> tuple[str, list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        del ctx
        parts: list[str] = []
        for pack in ordered_packs:
            val = pack.contributions.get(self.namespace)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        parts.append(item.strip())
        return "\n".join(parts), [], []


# ---------------------------------------------------------------------------
# Pluggable ContributionRegistry
# ---------------------------------------------------------------------------


class ContributionRegistry:
    """Open registry mapping contribution namespace keys to ``ContributionHandler`` instances."""

    def __init__(self) -> None:
        self._handlers: dict[str, ContributionHandler] = {}

    @classmethod
    def default(cls) -> ContributionRegistry:
        reg = cls()
        reg.register(ManifestContributionHandler())
        reg.register(RunesContributionHandler())
        reg.register(LevelOverridesContributionHandler())
        reg.register(AutoChessContributionHandler())
        reg.register(PreLuaContributionHandler())
        return reg

    def register(self, handler: ContributionHandler) -> None:
        self._handlers[handler.namespace] = handler

    def get(self, namespace: str) -> ContributionHandler | None:
        return self._handlers.get(namespace)

    def registered_namespaces(self) -> tuple[str, ...]:
        return tuple(self._handlers.keys())

    def detect_conflicts(
        self,
        ordered_packs: Sequence[PackRecord],
        *,
        mode: str,
    ) -> tuple[list[ResolutionDiagnostic], list[ResolutionDiagnostic]]:
        warnings: list[ResolutionDiagnostic] = []
        errors: list[ResolutionDiagnostic] = []
        for handler in self._handlers.values():
            w, e = handler.detect_conflicts(ordered_packs, mode=mode)
            warnings.extend(w)
            errors.extend(e)
        return warnings, errors
