"""Deterministic DAG dependency resolver, topological sorter, and conflict validator."""

from __future__ import annotations

from collections.abc import Sequence
import hashlib
import heapq
import json
from pathlib import Path
from typing import TYPE_CHECKING

from arkbattle.packs.registry import PackRegistry
from arkbattle.packs.schema import (
    DependencyRef,
    MountPlan,
    PackError,
    PackRecord,
    ResolutionDiagnostic,
    normalize_mode_name,
)

if TYPE_CHECKING:
    from arkbattle.packs.handlers import ContributionRegistry


def _compute_plan_hash(mode: str, ordered_packs: Sequence[PackRecord]) -> str:
    payload = {
        "mode": mode,
        "packs": [(p.id, p.version, p.content_digest) for p in ordered_packs],
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def resolve_mount_plan(
    registry: PackRegistry,
    roots: Sequence[str | Path | PackRecord],
    *,
    mode: str = "standard",
    extra_packs: Sequence[PackRecord] = (),
    contribution_registry: ContributionRegistry | None = None,
    strict_modes: bool = True,
) -> MountPlan:
    """Resolve ``roots`` into a deterministic, conflict-checked ``MountPlan``.

    Guarantees:
    - Every required dependency (by pack ID or ``provide:<cap>``) is recursively expanded.
    - Circular dependencies are detected with the full cycle chain.
    - Mode compatibility and explicit ``conflicts`` are verified before launch.
    - Cross-pack semantic write conflicts are checked by ``contribution_registry``.
    - Output ``packs`` is topologically sorted (all dependencies strictly before dependents),
      with ties broken deterministically by ``(-priority, pack_id)``.
    """
    norm_mode = normalize_mode_name(mode)
    warnings: list[ResolutionDiagnostic] = []
    errors: list[ResolutionDiagnostic] = []

    inline_by_id: dict[str, PackRecord] = {p.id: p for p in extra_packs}
    resolved_by_id: dict[str, PackRecord] = {}
    root_ids: list[str] = []

    def _lookup_pack(ref: str | Path | PackRecord) -> PackRecord | None:
        if isinstance(ref, PackRecord):
            inline_by_id[ref.id] = ref
            return ref
        if isinstance(ref, str) and ref.strip() in inline_by_id:
            return inline_by_id[ref.strip()]
        try:
            return registry.get(ref)
        except PackError as exc:
            errors.append(
                ResolutionDiagnostic(
                    severity="error",
                    code="pack_load_failed",
                    message=str(exc),
                    pack_ids=(str(ref),),
                )
            )
            return None

    # 1. Resolve root references
    root_packs: list[PackRecord] = []
    for ref in roots:
        if isinstance(ref, str) and ref.strip().startswith("provide:"):
            cap = ref.strip()[len("provide:") :]
            cands = [p for p in registry.find_by_capability(cap) if p.supports_mode(norm_mode)]
            if not cands:
                errors.append(
                    ResolutionDiagnostic(
                        severity="error",
                        code="missing_capability",
                        message=f"未找到提供能力 '{cap}' 的扩展包（模式: {norm_mode}）",
                    )
                )
                continue
            pack = cands[0]
        else:
            pack = _lookup_pack(ref)
            if pack is None:
                if not any(d.pack_ids == (str(ref),) for d in errors):
                    errors.append(
                        ResolutionDiagnostic(
                            severity="error",
                            code="pack_not_found",
                            message=f"未找到扩展包或清单: {ref}",
                            pack_ids=(str(ref),),
                        )
                    )
                continue
        if pack.id not in resolved_by_id:
            resolved_by_id[pack.id] = pack
            root_packs.append(pack)
            root_ids.append(pack.id)

    # 2. Recursive DFS expansion of dependencies + cycle detection
    edges: dict[str, list[str]] = {}
    visiting: list[str] = []
    visiting_set: set[str] = set()
    visited: set[str] = set()

    def _resolve_dep(owner: PackRecord, dep: DependencyRef) -> PackRecord | None:
        if dep.is_capability:
            cap = dep.capability_name
            # Prefer a provider already in the active resolved/inline set
            for existing in (*resolved_by_id.values(), *inline_by_id.values()):
                if cap in existing.provides and existing.supports_mode(norm_mode):
                    return existing
            cands = [p for p in registry.find_by_capability(cap) if p.supports_mode(norm_mode)]
            if not cands:
                return None
            if len(cands) > 1 and cands[0].priority == cands[1].priority and cands[0].kind == cands[1].kind:
                warnings.append(
                    ResolutionDiagnostic(
                        severity="warning",
                        code="ambiguous_capability_provider",
                        message=(
                            f"扩展包 '{owner.id}' 依赖能力 '{cap}'，存在多个提供者 "
                            f"{[c.id for c in cands]}，默认选择 '{cands[0].id}'"
                        ),
                        pack_ids=(owner.id, cands[0].id),
                    )
                )
            return cands[0]
        return _lookup_pack(dep.target)

    def _visit(pack: PackRecord) -> None:
        if pack.id in visited:
            return
        if pack.id in visiting_set:
            cycle_start = visiting.index(pack.id)
            chain = " -> ".join([*visiting[cycle_start:], pack.id])
            errors.append(
                ResolutionDiagnostic(
                    severity="error",
                    code="dependency_cycle",
                    message=f"检测到扩展包循环依赖: {chain}",
                    pack_ids=tuple(visiting[cycle_start:]),
                )
            )
            return

        visiting.append(pack.id)
        visiting_set.add(pack.id)
        dep_ids: list[str] = []

        for dep in pack.requires:
            dep_pack = _resolve_dep(pack, dep)
            if dep_pack is None:
                if dep.optional:
                    warnings.append(
                        ResolutionDiagnostic(
                            severity="warning",
                            code="missing_optional_dependency",
                            message=f"扩展包 '{pack.id}' 的可选依赖 '{dep.target}' 不存在，已跳过",
                            pack_ids=(pack.id,),
                        )
                    )
                else:
                    errors.append(
                        ResolutionDiagnostic(
                            severity="error",
                            code="missing_dependency",
                            message=f"扩展包 '{pack.id}' 缺少必需依赖 '{dep.target}'",
                            pack_ids=(pack.id,),
                        )
                    )
                continue

            if dep_pack.id == pack.id:
                continue
            if dep_pack.id not in resolved_by_id:
                resolved_by_id[dep_pack.id] = dep_pack
            if dep_pack.id not in dep_ids:
                dep_ids.append(dep_pack.id)
            _visit(dep_pack)

        edges[pack.id] = dep_ids
        visiting.pop()
        visiting_set.remove(pack.id)
        visited.add(pack.id)

    for rp in root_packs:
        _visit(rp)

    # 3. Mode compatibility checks
    for p in resolved_by_id.values():
        if not p.supports_mode(norm_mode):
            diag = ResolutionDiagnostic(
                severity="error" if strict_modes else "warning",
                code="mode_incompatible",
                message=f"扩展包 '{p.name or p.id}' ({p.id}) 仅支持模式 {list(p.modes)}，与当前模式 '{norm_mode}' 不兼容",
                pack_ids=(p.id,),
            )
            if strict_modes:
                errors.append(diag)
            else:
                warnings.append(diag)

    # 4. Build capability index for mounted packs & check explicit `conflicts`
    cap_providers: dict[str, list[str]] = {}
    for p in resolved_by_id.values():
        for cap in p.provides:
            cap_providers.setdefault(cap, []).append(p.id)

    reported_conflicts: set[tuple[str, str]] = set()
    for p in resolved_by_id.values():
        for c_ref in p.conflicts:
            if c_ref.startswith("provide:"):
                cap = c_ref[len("provide:") :]
                for other_id in cap_providers.get(cap, ()):
                    if other_id == p.id:
                        continue
                    pair = (min(p.id, other_id), max(p.id, other_id))
                    if pair not in reported_conflicts:
                        reported_conflicts.add(pair)
                        errors.append(
                            ResolutionDiagnostic(
                                severity="error",
                                code="explicit_conflict",
                                message=f"扩展包 '{p.id}' 与提供 '{cap}' 的扩展包 '{other_id}' 互斥冲突",
                                pack_ids=(p.id, other_id),
                            )
                        )
            elif c_ref in resolved_by_id and c_ref != p.id:
                pair = (min(p.id, c_ref), max(p.id, c_ref))
                if pair not in reported_conflicts:
                    reported_conflicts.add(pair)
                    other = resolved_by_id[c_ref]
                    errors.append(
                        ResolutionDiagnostic(
                            severity="error",
                            code="explicit_conflict",
                            message=f"扩展包 '{p.name or p.id}' 与 '{other.name or other.id}' 声明互斥，不能同时挂载",
                            pack_ids=(p.id, c_ref),
                        )
                    )

    # 5. Deterministic topological sort (Kahn + priority heap: dependencies strictly before dependents,
    # preserving caller root declaration order among equal-priority siblings)
    root_order: dict[str, int] = {pid: idx for idx, pid in enumerate(root_ids)}
    default_order = len(root_ids)

    def _heap_key(pid: str) -> tuple[int, int, str]:
        return (-resolved_by_id[pid].priority, root_order.get(pid, default_order), pid)

    indegree: dict[str, int] = {pid: 0 for pid in resolved_by_id}
    dependents: dict[str, list[str]] = {pid: [] for pid in resolved_by_id}
    for pid, deps in edges.items():
        valid_deps = [d for d in deps if d in resolved_by_id]
        indegree[pid] = len(valid_deps)
        for d in valid_deps:
            dependents[d].append(pid)

    # Ensure overriding packs ALWAYS sort strictly AFTER the target pack they override,
    # regardless of default priority (skipping edges that would form a cycle).
    def _is_reachable(src: str, dst: str) -> bool:
        if src == dst:
            return True
        seen_nodes: set[str] = {src}
        stack: list[str] = [src]
        while stack:
            cur = stack.pop()
            for nxt in dependents.get(cur, ()):
                if nxt == dst:
                    return True
                if nxt not in seen_nodes:
                    seen_nodes.add(nxt)
                    stack.append(nxt)
        return False

    for pid in sorted(resolved_by_id.keys()):
        pack = resolved_by_id[pid]
        for target in pack.overrides:
            if target == "*" or target == pid or target not in resolved_by_id:
                continue
            if pid in dependents[target] or _is_reachable(pid, target):
                continue
            dependents[target].append(pid)
            indegree[pid] += 1

    heap: list[tuple[int, int, str]] = [
        _heap_key(pid) for pid, deg in indegree.items() if deg == 0
    ]
    heapq.heapify(heap)

    ordered: list[PackRecord] = []
    while heap:
        _, _, pid = heapq.heappop(heap)
        ordered.append(resolved_by_id[pid])
        for nxt in dependents.get(pid, ()):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(heap, _heap_key(nxt))

    # Fallback append if cycle left unvisited nodes (cycle error already recorded above)
    if len(ordered) < len(resolved_by_id):
        placed = {p.id for p in ordered}
        for pid in sorted(resolved_by_id.keys()):
            if pid not in placed:
                ordered.append(resolved_by_id[pid])

    # 6. Cross-pack semantic write-conflict detection via contribution handlers
    if contribution_registry is not None:
        c_warns, c_errs = contribution_registry.detect_conflicts(ordered, mode=norm_mode)
        warnings.extend(c_warns)
        errors.extend(c_errs)

    plan_hash = _compute_plan_hash(norm_mode, ordered)
    return MountPlan(
        mode=norm_mode,
        root_pack_ids=tuple(root_ids),
        packs=tuple(ordered),
        dependency_edges={k: tuple(v) for k, v in edges.items()},
        provided_capabilities={k: tuple(v) for k, v in cap_providers.items()},
        warnings=tuple(warnings),
        errors=tuple(errors),
        plan_hash=plan_hash,
    )
