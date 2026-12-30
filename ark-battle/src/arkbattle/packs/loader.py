"""Permissive Pack & Manifest loader (`ark-pack-v1` and `ark-custom-manifest-v2`).

Supports:
  1. Native pack files (``*.pack.json`` or ``<dir>/pack.json``) with open ``contributions``
     and ``extensions`` namespaces, plus relative ``source_file`` resolution for scripts and
     external manifest file references.
  2. Legacy / unit ``ark-custom-manifest-v2`` files (``*.manifest.json``), optionally carrying
     a top-level ``"pack": {...}`` metadata header (completely ignored by C++
     ``ParseCustomManifest``).
  3. In-memory dict definitions for programmatic / inline overrides.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from arkbattle.packs.schema import (
    MANIFEST_SCHEMA_VERSION,
    PACK_SCHEMA_VERSION,
    DependencyRef,
    PackError,
    PackRecord,
    parse_dependency_ref,
)

# Top-level keys recognized as pack metadata in `ark-pack-v1`
_PACK_META_KEYS: frozenset[str] = frozenset(
    {
        "schema",
        "id",
        "version",
        "name",
        "description",
        "kind",
        "tags",
        "modes",
        "requires",
        "optional_requires",
        "conflicts",
        "overrides",
        "provides",
        "priority",
        "contributions",
        "extensions",
        # Optional top-level shorthand namespaces automatically lifted into `contributions`
        "manifest",
        "runes",
        "autochess",
        "roguelike",
        "level_overrides",
        "pre_lua",
    }
)

_SHORTHAND_CONTRIB_KEYS: tuple[str, ...] = (
    "manifest",
    "runes",
    "autochess",
    "roguelike",
    "level_overrides",
    "pre_lua",
)

_DEFAULT_KIND_PRIORITY: dict[str, int] = {
    "mechanic": 100,
    "framework": 120,
    "unit": 20,
    "mode_mod": 10,
    "stage": 0,
    "inline": -100,
}


def _to_str_tuple(raw: Any, *, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    if raw is None:
        return default
    if isinstance(raw, str):
        s = raw.strip()
        return (s,) if s else default
    if isinstance(raw, Sequence) and not isinstance(raw, (bytes, bytearray)):
        out: list[str] = []
        seen: set[str] = set()
        for item in raw:
            s = str(item or "").strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
        return tuple(out) if out else default
    return default


def _parse_dependencies(raw_req: Any, raw_opt: Any = None) -> tuple[DependencyRef, ...]:
    out: list[DependencyRef] = []
    seen: set[str] = set()

    def _consume(items: Any, default_opt: bool) -> None:
        if items is None:
            return
        seq = [items] if isinstance(items, (str, Mapping, DependencyRef)) else items
        if not isinstance(seq, Sequence) or isinstance(seq, (bytes, bytearray)):
            return
        for item in seq:
            dep = parse_dependency_ref(item, default_optional=default_opt)
            if dep is not None and dep.target not in seen:
                seen.add(dep.target)
                out.append(dep)

    _consume(raw_req, False)
    _consume(raw_opt, True)
    return tuple(out)


def _resolve_contained_file(raw_rel: str, base_dir: Path, *, repo_root: Path | None = None) -> Path:
    s = str(raw_rel or "").strip()
    if not s or "\x00" in s:
        raise PackError(f"Invalid relative file reference: {raw_rel!r}")
    p = Path(s)
    cand = p.resolve() if p.is_absolute() else (base_dir / p).resolve()
    allowed_roots = [base_dir.resolve()]
    if repo_root is not None:
        allowed_roots.append(repo_root.resolve())
    if not any(cand.is_relative_to(root) for root in allowed_roots):
        raise PackError(f"Pack file reference escapes allowed directory: {raw_rel!r} -> {cand}")
    if not cand.is_file():
        raise PackError(f"Pack referenced file not found: {raw_rel!r} -> {cand}")
    return cand


def _hydrate_manifest_contribution(
    manifest_payload: Any,
    *,
    base_dir: Path | None,
    repo_root: Path | None,
) -> tuple[dict[str, Any], Path | None]:
    """Hydrate a `contributions['manifest']` block (resolving optional `file` and script `source_file`)."""
    if not isinstance(manifest_payload, Mapping):
        raise PackError("contributions.manifest must be a JSON object")

    effective_dir = base_dir
    merged: dict[str, Any]
    file_ref = str(manifest_payload.get("file") or "").strip()
    if file_ref:
        if base_dir is None:
            raise PackError(f"contributions.manifest.file={file_ref!r} requires a pack base_dir")
        mf_path = _resolve_contained_file(file_ref, base_dir, repo_root=repo_root)
        loaded = json.loads(mf_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, Mapping):
            raise PackError(f"Referenced manifest must be a JSON object: {mf_path}")
        merged = copy.deepcopy(dict(loaded))
        effective_dir = mf_path.parent
        # Allow inline fields alongside `file` to augment/override cleanly
        for k, v in manifest_payload.items():
            if k == "file":
                continue
            merged[k] = copy.deepcopy(v)
    else:
        merged = copy.deepcopy(dict(manifest_payload))

    merged.setdefault("schema", MANIFEST_SCHEMA_VERSION)
    merged.pop("pack", None)

    # Resolve script `source_file` entries relative to effective_dir
    scripts = merged.get("scripts")
    if isinstance(scripts, list):
        hydrated_scripts: list[dict[str, Any]] = []
        for idx, sc in enumerate(scripts):
            if not isinstance(sc, Mapping):
                continue
            sc_copy = copy.deepcopy(dict(sc))
            src_file = str(sc_copy.pop("source_file", "") or "").strip()
            if src_file:
                if effective_dir is None:
                    raise PackError(f"script[{idx}].source_file={src_file!r} requires base_dir")
                sf_path = _resolve_contained_file(src_file, effective_dir, repo_root=repo_root)
                sc_copy["source"] = sf_path.read_text(encoding="utf-8")
                if not sc_copy.get("id"):
                    sc_copy["id"] = sf_path.stem
            hydrated_scripts.append(sc_copy)
        merged["scripts"] = hydrated_scripts

    return merged, effective_dir


def _infer_capabilities(contributions: Mapping[str, Any]) -> list[str]:
    """Automatically infer capability tags (`element:*`, `operator:*`, `enemy:*`, etc.)."""
    caps: list[str] = []
    seen: set[str] = set()

    def _add(cap: str) -> None:
        if cap and cap not in seen:
            seen.add(cap)
            caps.append(cap)

    mf = contributions.get("manifest")
    if isinstance(mf, Mapping):
        er = mf.get("ep_rules")
        if isinstance(er, Mapping) and bool(er.get("independent_bars", False)):
            _add("rule:concurrent_ep")
        for ce in mf.get("custom_elements") or []:
            if isinstance(ce, Mapping) and str(ce.get("key") or "").strip():
                _add(f"element:{str(ce['key']).strip().lower()}")
        for bf in mf.get("buffs") or []:
            if isinstance(bf, Mapping) and str(bf.get("buff_key") or "").strip():
                _add(f"buff:{str(bf['buff_key']).strip()}")
        for op in list(mf.get("operators") or []) + list(mf.get("characters") or []):
            if isinstance(op, Mapping) and str(op.get("id") or "").strip():
                _add(f"operator:{str(op['id']).strip()}")
        for en in mf.get("enemies") or []:
            if isinstance(en, Mapping) and str(en.get("id") or "").strip():
                _add(f"enemy:{str(en['id']).strip()}")
        for tk in mf.get("tokens") or []:
            if isinstance(tk, Mapping) and str(tk.get("id") or "").strip():
                _add(f"token:{str(tk['id']).strip()}")
        for tr in mf.get("traps") or []:
            if isinstance(tr, Mapping) and str(tr.get("id") or "").strip():
                _add(f"trap:{str(tr['id']).strip()}")

    ac = contributions.get("autochess")
    if isinstance(ac, Mapping):
        client = ac.get("client")
        if isinstance(client, Mapping):
            for bid in (client.get("bond_overrides") or {}).keys():
                _add(f"autochess:bond:{bid}")
            for band_id in (client.get("band_overrides") or {}).keys():
                _add(f"autochess:band:{band_id}")
            for eff_id in (client.get("effect_buffs") or {}).keys():
                _add(f"autochess:effect:{eff_id}")
    return caps


def _canonical_digest(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _default_id_for_path(path: Path, *, repo_root: Path | None = None) -> str:
    stem = path.name
    for suffix in (".pack.json", ".manifest.json", ".json"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if stem == "pack" and path.parent.name:
        stem = path.parent.name
    if repo_root is not None:
        try:
            rel = path.resolve().relative_to(repo_root.resolve()).as_posix()
            if stem:
                return f"manifest:{rel}" if path.name.endswith(".manifest.json") else stem
        except ValueError:
            pass
    return stem or "unnamed_pack"


def load_pack_dict(
    raw: Mapping[str, Any],
    *,
    source_path: Path | None = None,
    base_dir: Path | None = None,
    repo_root: Path | None = None,
    default_id: str | None = None,
) -> PackRecord:
    """Parse either an ``ark-pack-v1`` dict or an ``ark-custom-manifest-v2`` dict into a ``PackRecord``."""
    if not isinstance(raw, Mapping):
        raise PackError("Pack document root must be a JSON object")

    eff_base = base_dir or (source_path.parent.resolve() if source_path is not None else None)
    schema = str(raw.get("schema") or "").strip()

    # Format B: Existing `ark-custom-manifest-v2` (with or without `"pack"` metadata header)
    if schema == MANIFEST_SCHEMA_VERSION or (
        schema == ""
        and any(
            k in raw
            for k in (
                "operators",
                "enemies",
                "custom_elements",
                "buffs",
                "scripts",
                "ep_rules",
                "preload",
                "tokens",
                "traps",
            )
        )
        and "contributions" not in raw
    ):
        pack_meta = raw.get("pack") if isinstance(raw.get("pack"), Mapping) else {}
        inferred_kind = (
            "unit"
            if (
                raw.get("operators")
                or raw.get("characters")
                or raw.get("enemies")
                or raw.get("tokens")
                or raw.get("traps")
            )
            else (
                "mechanic"
                if (raw.get("custom_elements") or raw.get("buffs") or raw.get("scripts") or raw.get("ep_rules"))
                else "manifest"
            )
        )
        kind = str(pack_meta.get("kind") or inferred_kind).strip() or inferred_kind

        fallback_id = default_id or (
            _default_id_for_path(source_path, repo_root=repo_root) if source_path is not None else "inline_manifest"
        )
        pack_id = str(pack_meta.get("id") or fallback_id).strip()
        name = str(pack_meta.get("name") or "").strip()
        if not name:
            ops = list(raw.get("operators") or []) + list(raw.get("characters") or [])
            ens = list(raw.get("enemies") or [])
            if len(ops) == 1 and isinstance(ops[0], Mapping) and ops[0].get("name"):
                name = str(ops[0]["name"])
            elif len(ens) == 1 and isinstance(ens[0], Mapping) and ens[0].get("name"):
                name = str(ens[0]["name"])
            else:
                name = pack_id

        manifest_doc, mf_dir = _hydrate_manifest_contribution(raw, base_dir=eff_base, repo_root=repo_root)
        contributions: dict[str, Any] = {"manifest": manifest_doc}
        if isinstance(pack_meta.get("contributions"), Mapping):
            for ck, cv in pack_meta["contributions"].items():
                if ck != "manifest":
                    contributions[str(ck)] = copy.deepcopy(cv)

        explicit_provides = list(_to_str_tuple(pack_meta.get("provides")))
        inferred_provides = _infer_capabilities(contributions)
        all_provides = tuple(dict.fromkeys([*explicit_provides, *inferred_provides]))

        default_prio = _DEFAULT_KIND_PRIORITY.get(kind, 0)
        raw_prio = pack_meta.get("priority")
        priority = int(raw_prio) if isinstance(raw_prio, (int, float)) and not isinstance(raw_prio, bool) else default_prio

        extensions = dict(pack_meta.get("extensions")) if isinstance(pack_meta.get("extensions"), Mapping) else {}
        return PackRecord(
            id=pack_id,
            schema=MANIFEST_SCHEMA_VERSION,
            version=str(pack_meta.get("version") or "1.0.0").strip(),
            name=name,
            description=str(pack_meta.get("description") or "").strip(),
            kind=kind,
            tags=_to_str_tuple(pack_meta.get("tags")),
            modes=_to_str_tuple(pack_meta.get("modes"), default=("*",)),
            requires=_parse_dependencies(pack_meta.get("requires"), pack_meta.get("optional_requires")),
            conflicts=_to_str_tuple(pack_meta.get("conflicts")),
            overrides=_to_str_tuple(pack_meta.get("overrides")),
            provides=all_provides,
            priority=priority,
            source_path=source_path.resolve() if source_path is not None else None,
            base_dir=mf_dir or eff_base,
            source_format="manifest" if source_path is not None else "inline",
            content_digest=_canonical_digest({"id": pack_id, "contributions": contributions}),
            contributions=contributions,
            extensions=extensions,
        )

    # Format A: Native `ark-pack-v1` (also tolerates empty schema if `id` / `contributions` present)
    if schema and schema != PACK_SCHEMA_VERSION:
        raise PackError(f"Unsupported pack schema: {schema!r} (expected {PACK_SCHEMA_VERSION!r})")

    fallback_id = default_id or (
        _default_id_for_path(source_path, repo_root=repo_root) if source_path is not None else ""
    )
    pack_id = str(raw.get("id") or fallback_id).strip()
    if not pack_id:
        raise PackError("Pack missing required 'id' field")

    kind = str(raw.get("kind") or "generic").strip() or "generic"
    contributions: dict[str, Any] = {}
    raw_contribs = raw.get("contributions")
    if isinstance(raw_contribs, Mapping):
        for ck, cv in raw_contribs.items():
            contributions[str(ck)] = copy.deepcopy(cv)

    # Permissively accept top-level shorthand contribution sections
    for sk in _SHORTHAND_CONTRIB_KEYS:
        if sk in raw and raw[sk] is not None and sk not in contributions:
            contributions[sk] = copy.deepcopy(raw[sk])

    mf_base_dir = eff_base
    if "manifest" in contributions and contributions["manifest"] is not None:
        hydrated_mf, mf_base_dir = _hydrate_manifest_contribution(
            contributions["manifest"],
            base_dir=eff_base,
            repo_root=repo_root,
        )
        contributions["manifest"] = hydrated_mf

    # Hydrate optional `pre_lua` file references
    if "pre_lua" in contributions and isinstance(contributions["pre_lua"], Mapping):
        pl_obj = contributions["pre_lua"]
        if pl_obj.get("source_file"):
            if eff_base is None:
                raise PackError("contributions.pre_lua.source_file requires base_dir")
            sf = _resolve_contained_file(str(pl_obj["source_file"]), eff_base, repo_root=repo_root)
            contributions["pre_lua"] = sf.read_text(encoding="utf-8")

    # Preserve ALL unknown top-level keys inside `extensions` so future schemas never break
    extensions: dict[str, Any] = {}
    if isinstance(raw.get("extensions"), Mapping):
        extensions.update(copy.deepcopy(dict(raw["extensions"])))
    for k, v in raw.items():
        if str(k) not in _PACK_META_KEYS:
            extensions[str(k)] = copy.deepcopy(v)

    explicit_provides = list(_to_str_tuple(raw.get("provides")))
    inferred_provides = _infer_capabilities(contributions)
    all_provides = tuple(dict.fromkeys([*explicit_provides, *inferred_provides]))

    default_prio = _DEFAULT_KIND_PRIORITY.get(kind, 0)
    raw_prio = raw.get("priority")
    priority = int(raw_prio) if isinstance(raw_prio, (int, float)) and not isinstance(raw_prio, bool) else default_prio

    return PackRecord(
        id=pack_id,
        schema=PACK_SCHEMA_VERSION,
        version=str(raw.get("version") or "1.0.0").strip(),
        name=str(raw.get("name") or pack_id).strip(),
        description=str(raw.get("description") or "").strip(),
        kind=kind,
        tags=_to_str_tuple(raw.get("tags")),
        modes=_to_str_tuple(raw.get("modes"), default=("*",)),
        requires=_parse_dependencies(raw.get("requires"), raw.get("optional_requires")),
        conflicts=_to_str_tuple(raw.get("conflicts")),
        overrides=_to_str_tuple(raw.get("overrides")),
        provides=all_provides,
        priority=priority,
        source_path=source_path.resolve() if source_path is not None else None,
        base_dir=mf_base_dir or eff_base,
        source_format="pack" if source_path is not None else "inline",
        content_digest=_canonical_digest({"id": pack_id, "version": raw.get("version"), "contributions": contributions}),
        contributions=contributions,
        extensions=extensions,
    )


def load_pack_file(path: str | Path, *, repo_root: Path | None = None) -> PackRecord:
    """Load a ``*.pack.json``, ``pack.json``, or ``*.manifest.json`` file from disk."""
    p = Path(path).resolve()
    if not p.is_file():
        raise PackError(f"Pack file not found: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PackError(f"Failed to parse pack JSON {p}: {exc}") from exc
    return load_pack_dict(raw, source_path=p, base_dir=p.parent, repo_root=repo_root)
