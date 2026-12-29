"""Canonical SSOT for `ark-custom-manifest-v2` asset path visiting, rewriting, packaging, and merging.

Eliminates duplicated manifest walkers across `prepare.py`, `store.py`, `enemy_store.py`,
and map editor tooling.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

# Visitor receives: (label, raw_path, setter, section, asset_kind, unit_id)
# - section: "operators" | "characters" | "tokens" | "traps" | "enemies" | "external_assets" | "custom_elements"
# - asset_kind: "ui" | "spine" | "bundle" | "element_icon"
ManifestAssetVisitor = Callable[[str, str, Callable[[str], None], str, str, str], None]

_UNIT_SECTIONS = ("operators", "characters", "tokens", "traps", "enemies")
_UNIT_UI_FIELDS = ("avatar_file", "portrait_file", "icon_file")


def is_windows_drive_path(raw: str) -> bool:
    s = str(raw or "").strip()
    return len(s) >= 2 and s[1] == ":"


def is_foreign_wine_path(raw: str) -> bool:
    """Return True only for Wine-translated Windows drive paths on a non-Windows host."""
    return sys.platform != "win32" and is_windows_drive_path(raw)


def visit_manifest_asset_paths(
    manifest: dict[str, Any],
    visitor: ManifestAssetVisitor,
) -> None:
    """Walk every external asset path field in an ``ark-custom-manifest-v2`` dict in canonical order."""
    for sec in _UNIT_SECTIONS:
        units = manifest.get(sec)
        if not isinstance(units, list):
            continue
        for uidx, unit in enumerate(units):
            if not isinstance(unit, dict):
                continue
            unit_id = str(unit.get("id") or f"{sec}_{uidx}")
            for field in _UNIT_UI_FIELDS:
                val = str(unit.get(field) or "").strip()
                if val:
                    visitor(
                        f"{sec}[{unit_id}].{field}",
                        val,
                        lambda nv, _u=unit, _f=field: _u.__setitem__(_f, nv),
                        sec,
                        "ui",
                        unit_id,
                    )
            skills = unit.get("skills")
            if isinstance(skills, list):
                for sidx, sk in enumerate(skills):
                    if isinstance(sk, dict):
                        val = str(sk.get("icon_file") or "").strip()
                        if val:
                            visitor(
                                f"{sec}[{unit_id}].skills[{sidx}].icon_file",
                                val,
                                lambda nv, _sk=sk: _sk.__setitem__("icon_file", nv),
                                sec,
                                "ui",
                                unit_id,
                            )
            single_sk = unit.get("skill")
            if isinstance(single_sk, dict):
                val = str(single_sk.get("icon_file") or "").strip()
                if val:
                    visitor(
                        f"{sec}[{unit_id}].skill.icon_file",
                        val,
                        lambda nv, _sk=single_sk: _sk.__setitem__("icon_file", nv),
                        sec,
                        "ui",
                        unit_id,
                    )
            es = unit.get("external_spine")
            if isinstance(es, dict):
                for sf in ("skeleton_file", "atlas_file"):
                    val = str(es.get(sf) or "").strip()
                    if val:
                        visitor(
                            f"{sec}[{unit_id}].external_spine.{sf}",
                            val,
                            lambda nv, _es=es, _sf=sf: _es.__setitem__(_sf, nv),
                            sec,
                            "spine",
                            unit_id,
                        )
                texs = es.get("textures")
                if isinstance(texs, list):
                    for tidx, tval in enumerate(texs):
                        val = str(tval or "").strip()
                        if val:
                            visitor(
                                f"{sec}[{unit_id}].external_spine.textures[{tidx}]",
                                val,
                                lambda nv, _tx=texs, _i=tidx: _tx.__setitem__(_i, nv),
                                sec,
                                "spine",
                                unit_id,
                            )

    ext_assets = manifest.get("external_assets")
    if isinstance(ext_assets, dict):
        for lp, entry in list(ext_assets.items()):
            if isinstance(entry, dict):
                val = str(entry.get("bundle_path") or "").strip()
                if val:
                    visitor(
                        f"external_assets[{lp}].bundle_path",
                        val,
                        lambda nv, _e=entry: _e.__setitem__("bundle_path", nv),
                        "external_assets",
                        "bundle",
                        str(lp),
                    )
            elif isinstance(entry, str) and entry.strip():
                val = entry.strip()
                visitor(
                    f"external_assets[{lp}]",
                    val,
                    lambda nv, _ea=ext_assets, _k=lp: _ea.__setitem__(_k, nv),
                    "external_assets",
                    "bundle",
                    str(lp),
                )
    elif isinstance(ext_assets, list):
        for idx, entry in enumerate(ext_assets):
            if isinstance(entry, dict):
                val = str(entry.get("bundle_path") or "").strip()
                if val:
                    visitor(
                        f"external_assets[{idx}].bundle_path",
                        val,
                        lambda nv, _e=entry: _e.__setitem__("bundle_path", nv),
                        "external_assets",
                        "bundle",
                        str(entry.get("logical_path") or idx),
                    )

    custom_elements = manifest.get("custom_elements")
    if isinstance(custom_elements, list):
        for idx, ce in enumerate(custom_elements):
            if isinstance(ce, dict):
                val = str(ce.get("ui_icon_path") or "").strip()
                if val:
                    ckey = str(ce.get("key") or idx)
                    visitor(
                        f"custom_elements[{ckey}].ui_icon_path",
                        val,
                        lambda nv, _ce=ce: _ce.__setitem__("ui_icon_path", nv),
                        "custom_elements",
                        "element_icon",
                        ckey,
                    )


def collect_manifest_asset_paths(
    manifest: Mapping[str, Any],
    base_dir: Path | None = None,
) -> list[tuple[str, Path]]:
    """Collect ``(field_label, resolved_path)`` for every non-Windows asset path in ``manifest``."""
    out: list[tuple[str, Path]] = []
    # Work on a shallow view (visitor never mutates here)
    doc = dict(manifest)

    def _visit(label: str, raw: str, _setter: Callable[[str], None], _sec: str, _kind: str, _uid: str) -> None:
        if is_foreign_wine_path(raw):
            return
        p = Path(raw)
        resolved = p.resolve() if p.is_absolute() else ((base_dir / p).resolve() if base_dir is not None else p.resolve())
        out.append((label, resolved))

    visit_manifest_asset_paths(doc, _visit)
    return out


def rewrite_manifest_paths(
    manifest: Mapping[str, Any],
    transform: Callable[[str, str, str], str],
    *,
    in_place: bool = False,
) -> dict[str, Any]:
    """Rewrite every asset path in ``manifest`` using ``transform(raw_path, section, asset_kind)``."""
    target = manifest if (in_place and isinstance(manifest, dict)) else copy.deepcopy(dict(manifest))

    def _visit(_label: str, raw: str, setter: Callable[[str], None], sec: str, kind: str, _uid: str) -> None:
        setter(transform(raw, sec, kind))

    visit_manifest_asset_paths(target, _visit)
    return target


def package_manifest_assets(
    manifest: dict[str, Any],
    *,
    src_base_dirs: Sequence[Path],
    dest_dir: Path,
    primary_section: str = "operators",
) -> list[str]:
    """Copy all referenced external Spine/UI/Bundle/Icon files into ``dest_dir/assets/...`` and rewrite to portable relative POSIX paths."""
    dest_resolved = Path(dest_dir).resolve()
    bases = [Path(b).resolve() for b in src_base_dirs]
    packaged: list[str] = []

    def _copy_file(raw_path: str, subdir: Path) -> str:
        src = Path(raw_path)
        if not src.is_absolute():
            for base in bases:
                cand = base / src
                if cand.is_file():
                    src = cand
                    break
        if not src.is_file():
            raise FileNotFoundError(
                f"Cannot package missing external asset {raw_path!r} (resolved: {src})"
            )
        subdir.mkdir(parents=True, exist_ok=True)
        target = subdir / src.name
        if src.resolve() != target.resolve():
            shutil.copy2(src, target)
        rel_str = target.relative_to(dest_resolved).as_posix()
        packaged.append(rel_str)
        return rel_str

    def _visit(_label: str, raw: str, setter: Callable[[str], None], sec: str, kind: str, uid: str) -> None:
        if kind == "spine":
            sub_rel = "assets/spine" if sec == primary_section else f"assets/spine/{uid or 'unit'}"
            setter(_copy_file(raw, dest_resolved / sub_rel))
        elif kind == "ui":
            setter(_copy_file(raw, dest_resolved / "assets/ui"))
        elif kind == "bundle":
            setter(_copy_file(raw, dest_resolved / "assets/bundles"))
        elif kind == "element_icon":
            setter(_copy_file(raw, dest_resolved / "assets/elements"))
        else:
            setter(_copy_file(raw, dest_resolved / "assets"))

    visit_manifest_asset_paths(manifest, _visit)
    return sorted(set(packaged))


def wrap_script_iife(src: str) -> str:
    """Wrap QuickJS-NG script source in an IIFE so top-level ``const``/``let`` declarations never collide."""
    stripped = src.strip()
    if not stripped:
        return src
    if stripped.startswith("(() => {") or stripped.startswith("(function"):
        return src
    return f"(() => {{\n{src}\n}})();\n"


def _rewrite_rel_between_dirs(raw_path: str, src_dir: Path, dst_dir: Path) -> str:
    s = str(raw_path or "").strip()
    if not s or is_foreign_wine_path(s):
        return s
    p = Path(s)
    abs_p = p.resolve() if p.is_absolute() else (src_dir / p).resolve()
    try:
        return Path(os.path.relpath(abs_p, dst_dir)).as_posix()
    except ValueError:
        return abs_p.as_posix()


def merge_manifests(
    manifest_paths: Sequence[str | Path],
    out_dir: Path,
    *,
    selected_operator_skills: Mapping[str, int] | None = None,
    only_operator_ids: set[str] | None = None,
    wrap_iife_when_single: bool = False,
) -> Path | None:
    """Merge explicit ``ark-custom-manifest-v2`` files with canonical path rewriting and full section preservation.

    Preserves ``preload``, ``external_assets``, ``ranges``, ``custom_elements``,
    ``custom_effects``, ``buffs``, ``operators`` (and ``characters`` alias), ``tokens``,
    ``traps``, ``enemies``, ``stage_mechanics`` (``zones``, ``links``, ``meters``), and
    ``scripts`` (IIFE-wrapped when merging multiple scripts so top-level lexical scopes
    never collide in QuickJS-NG).

    - 0 paths -> returns ``None``.
    - 1 path with no operator filtering or skill slot selection -> returns that exact ``Path``.
    - >=2 paths or customization requested -> writes content-addressed ``merged_<sha[:12]>.manifest.json``.
    """
    resolved_paths: list[Path] = []
    seen_paths: set[Path] = set()
    for raw in manifest_paths:
        if raw is None or not str(raw).strip():
            continue
        rp = Path(raw).resolve()
        if not rp.is_file():
            raise FileNotFoundError(f"Custom manifest not found: {raw!r} -> {rp}")
        if rp not in seen_paths:
            seen_paths.add(rp)
            resolved_paths.append(rp)

    if not resolved_paths:
        return None

    needs_transform = selected_operator_skills is not None or only_operator_ids is not None
    if len(resolved_paths) == 1 and not needs_transform:
        return resolved_paths[0]

    dst_dir = Path(out_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)

    preload_sets: dict[str, list[str]] = {"effects": [], "projectiles": [], "enemies": [], "skins": []}
    preload_seen: dict[str, set[str]] = {k: set() for k in preload_sets}
    external_assets: dict[str, Any] = {}
    ranges: list[dict[str, Any]] = []
    ranges_seen: set[str] = set()
    custom_elements: list[dict[str, Any]] = []
    ce_seen: set[str] = set()
    custom_effects: list[dict[str, Any]] = []
    ceff_seen: set[str] = set()
    buffs: list[dict[str, Any]] = []
    buffs_seen: set[str] = set()
    operators: list[dict[str, Any]] = []
    ops_seen: set[str] = set()
    tokens: list[dict[str, Any]] = []
    tokens_seen: set[str] = set()
    traps: list[dict[str, Any]] = []
    traps_seen: set[str] = set()
    enemies: list[dict[str, Any]] = []
    enemies_seen: set[str] = set()
    scripts: list[dict[str, str]] = []
    scripts_seen: set[str] = set()

    sm_zones: list[dict[str, Any]] = []
    sm_zones_seen: set[str] = set()
    sm_links: list[dict[str, Any]] = []
    sm_links_seen: set[str] = set()
    sm_meters: list[dict[str, Any]] = []
    sm_meters_seen: set[str] = set()
    has_stage_mechanics = False

    def _append_unique(dst: list[dict[str, Any]], seen: set[str], items: Sequence[Any], key_field: str) -> None:
        for item in items:
            if not isinstance(item, Mapping):
                continue
            kv = str(item.get(key_field) or "").strip()
            if kv and kv in seen:
                continue
            if kv:
                seen.add(kv)
            dst.append(copy.deepcopy(dict(item)))

    for mf_path in resolved_paths:
        src_dir = mf_path.parent.resolve()
        raw_doc = json.loads(mf_path.read_text(encoding="utf-8"))
        if not isinstance(raw_doc, Mapping):
            raise ValueError(f"Custom manifest root must be a JSON object: {mf_path}")

        doc = rewrite_manifest_paths(
            raw_doc,
            lambda rp, _sec, _kind, _sd=src_dir: _rewrite_rel_between_dirs(rp, _sd, dst_dir),
        )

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
                if not lp_s or lp_s in external_assets:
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
                if lp_s and bp and lp_s not in external_assets:
                    external_assets[lp_s] = {
                        "bundle_path": bp,
                        "asset_name": str(entry.get("asset_name") or ""),
                    }

        _append_unique(ranges, ranges_seen, doc.get("ranges") or [], "id")
        _append_unique(custom_elements, ce_seen, doc.get("custom_elements") or [], "key")
        _append_unique(custom_effects, ceff_seen, doc.get("custom_effects") or [], "effect_key")
        _append_unique(buffs, buffs_seen, doc.get("buffs") or [], "buff_key")

        raw_ops: list[Any] = []
        if isinstance(doc.get("operators"), list):
            raw_ops.extend(doc["operators"])
        if isinstance(doc.get("characters"), list):
            raw_ops.extend(doc["characters"])
        _append_unique(operators, ops_seen, raw_ops, "id")
        _append_unique(tokens, tokens_seen, doc.get("tokens") or [], "id")
        _append_unique(traps, traps_seen, doc.get("traps") or [], "id")
        _append_unique(enemies, enemies_seen, doc.get("enemies") or [], "id")

        sm = doc.get("stage_mechanics")
        if isinstance(sm, Mapping):
            has_stage_mechanics = True
            _append_unique(sm_zones, sm_zones_seen, sm.get("zones") or [], "id")
            for lk in sm.get("links") or []:
                if isinstance(lk, Mapping):
                    lid = str(lk.get("id") or f"{lk.get('from_zone', '')}->{lk.get('to_zone', '')}").strip()
                    if lid and lid not in sm_links_seen:
                        sm_links_seen.add(lid)
                        sm_links.append(copy.deepcopy(dict(lk)))
            _append_unique(sm_meters, sm_meters_seen, sm.get("meters") or [], "id")

        for sc in doc.get("scripts") or []:
            if not isinstance(sc, Mapping):
                continue
            sid = str(sc.get("id") or "").strip() or f"script_{len(scripts)}"
            src_code = str(sc.get("source") or "")
            if src_code and sid not in scripts_seen:
                scripts_seen.add(sid)
                scripts.append({"id": sid, "source": src_code})

    if only_operator_ids is not None:
        removed_op_ids = {str(o["id"]) for o in operators if str(o["id"]) not in only_operator_ids}
        if removed_op_ids:
            operators = [o for o in operators if str(o["id"]) in only_operator_ids]
            tokens = [t for t in tokens if str(t.get("token_or_host_key") or "") not in removed_op_ids]
            traps = [t for t in traps if str(t.get("token_or_host_key") or "") not in removed_op_ids]

    if selected_operator_skills:
        for op in operators:
            oid = str(op.get("id") or "")
            if oid in selected_operator_skills:
                op["selected_skill_slot"] = max(1, min(3, int(selected_operator_skills[oid])))

    if len(scripts) >= 2 or (wrap_iife_when_single and len(scripts) == 1):
        scripts = [{"id": s["id"], "source": wrap_script_iife(s["source"])} for s in scripts]

    merged_doc: dict[str, Any] = {
        "schema": "ark-custom-manifest-v2",
        "preload": preload_sets,
        "external_assets": external_assets,
        "ranges": ranges,
        "custom_elements": custom_elements,
        "custom_effects": custom_effects,
        "buffs": buffs,
        "operators": operators,
        "tokens": tokens,
        "traps": traps,
        "enemies": enemies,
        "scripts": scripts,
    }
    if has_stage_mechanics:
        merged_doc["stage_mechanics"] = {
            "zones": sm_zones,
            "links": sm_links,
            "meters": sm_meters,
        }

    raw_bytes = (json.dumps(merged_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
    out_path = dst_dir / f"merged_{digest}.manifest.json"
    if not out_path.is_file() or out_path.read_bytes() != raw_bytes:
        out_path.write_bytes(raw_bytes)
    return out_path


__all__ = [
    "collect_manifest_asset_paths",
    "is_foreign_wine_path",
    "is_windows_drive_path",
    "merge_manifests",
    "package_manifest_assets",
    "rewrite_manifest_paths",
    "visit_manifest_asset_paths",
    "wrap_script_iife",
]
