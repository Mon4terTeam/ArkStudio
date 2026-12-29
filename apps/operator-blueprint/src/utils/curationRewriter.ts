import type {
  BlueprintEdgeData,
  BlueprintGraph,
  BlueprintNodeData,
  EdgeType,
  EquipScope,
} from '../types/blueprint'
import {
  MACRO_ROLE_META,
  parseEvRef,
  type CurationGlue,
  type CurationKept,
  type CurationMacro,
  type OperatorCuration,
} from '../types/curation'
import { filterByEquipScope, filterPresentationNodes } from './graphBuilder'

export interface CurationRewriteOptions {
  equipId?: string | null
  equipStage?: number
  showPresentation?: boolean
}

export interface BypassedGlueItem {
  nodeId: string
  ref: string
  reason: string
  node: BlueprintNodeData
}

export interface CurationRewriteStats {
  rawNodeCount: number
  curatedNodeCount: number
  macroCount: number
  glueBypassedCount: number
  stateEdgeCount: number
  hiddenPresentationCount: number
}

export interface CuratedGraphResult {
  graph: BlueprintGraph
  stats: CurationRewriteStats
  bypassedGlue: BypassedGlueItem[]
}

interface BridgedEdge {
  source: string
  target: string
  edgeType: EdgeType
  label: string
}

/**
 * Deterministic 5-step DAG rewriter matching CURATION_SCHEMA.md §3.7 and
 * compiler/arkbp.py `rewrite_graph_preview`:
 *   1. Filter rawGraph by equipScope + showPresentation;
 *   2. Transitively bypass `glue` nodes (`in-neighbors -> out-neighbors`), deduplicating
 *      edges and preventing self-loops;
 *   3. Collapse each active `macro` (with >=1 surviving member node in this graph)
 *      into 1 synthetic Macro-Node inheriting equipScope, buffKey(s), rangeId, targetGraphId,
 *      and external edges;
 *   4. Apply `kept` title/summary/role overrides;
 *   5. Inject `stateEdges` whose `source` and `target` both survived in the active view.
 */
export function applyCurationToGraph(
  rawGraph: BlueprintGraph,
  curation: OperatorCuration | null,
  options: CurationRewriteOptions = {},
): CuratedGraphResult {
  if (!curation) {
    const count = rawGraph.nodes?.length ?? 0
    return {
      graph: rawGraph,
      stats: {
        rawNodeCount: count,
        curatedNodeCount: count,
        macroCount: 0,
        glueBypassedCount: 0,
        stateEdgeCount: 0,
        hiddenPresentationCount: 0,
      },
      bypassedGlue: [],
    }
  }

  const equipId = options.equipId ?? null
  const equipStage = options.equipStage ?? 3
  const showPresentation = options.showPresentation ?? false
  const graphId = rawGraph.id

  // Step 1: Filter by equipScope and presentation toggle
  const equipFiltered = filterByEquipScope(
    rawGraph.nodes ?? [],
    rawGraph.edges ?? [],
    equipId,
    equipStage,
  )
  const presFiltered = filterPresentationNodes(
    equipFiltered.nodes,
    equipFiltered.edges,
    !showPresentation,
  )

  const filteredNodes = presFiltered.nodes
  const rawNodeMap = new Map<string, BlueprintNodeData>()
  for (const n of filteredNodes) {
    rawNodeMap.set(n.id, n)
  }

  const step1Edges: BridgedEdge[] = presFiltered.edges
    .filter((e) => rawNodeMap.has(e.source) && rawNodeMap.has(e.target))
    .map((e) => ({
      source: e.source,
      target: e.target,
      edgeType: e.edgeType || 'exec',
      label: e.label ?? '',
    }))

  // Step 2: Bypass glue nodes transitively
  const glueIds = new Set<string>()
  const glueItemByNodeId = new Map<string, CurationGlue>()
  for (const item of curation.glue ?? []) {
    const parsed = parseEvRef(item.ref)
    if (
      parsed &&
      parsed.kind === 'graph_node' &&
      parsed.graphId === graphId &&
      rawNodeMap.has(parsed.nodeId)
    ) {
      glueIds.add(parsed.nodeId)
      glueItemByNodeId.set(parsed.nodeId, item)
    }
  }

  const bypassedGlue: BypassedGlueItem[] = []
  for (const n of filteredNodes) {
    const gItem = glueItemByNodeId.get(n.id)
    if (gItem) {
      bypassedGlue.push({
        nodeId: n.id,
        ref: gItem.ref,
        reason: gItem.reason,
        node: n,
      })
    }
  }

  const activeIds = new Set<string>()
  for (const nid of rawNodeMap.keys()) {
    if (!glueIds.has(nid)) {
      activeIds.add(nid)
    }
  }

  const adj = new Map<string, BridgedEdge[]>()
  for (const e of step1Edges) {
    let list = adj.get(e.source)
    if (!list) {
      list = []
      adj.set(e.source, list)
    }
    list.push(e)
  }

  const bridgedEdges: BridgedEdge[] = []
  const seenBridged = new Set<string>()

  for (const src of activeIds) {
    const queue: Array<{ target: string; edgeType: EdgeType; label: string }> = (
      adj.get(src) ?? []
    ).map((e) => ({
      target: e.target,
      edgeType: e.edgeType,
      label: e.label,
    }))
    const visitedGlue = new Set<string>()

    while (queue.length > 0) {
      const cur = queue.shift()!
      if (activeIds.has(cur.target)) {
        if (cur.target !== src) {
          const dedupKey = `${src}\0${cur.target}\0${cur.label}`
          if (!seenBridged.has(dedupKey)) {
            seenBridged.add(dedupKey)
            bridgedEdges.push({
              source: src,
              target: cur.target,
              edgeType: cur.edgeType,
              label: cur.label,
            })
          }
        }
      } else if (glueIds.has(cur.target) && !visitedGlue.has(cur.target)) {
        visitedGlue.add(cur.target)
        for (const ne of adj.get(cur.target) ?? []) {
          const nextLbl = ne.label || cur.label
          const nextType = ne.edgeType || cur.edgeType
          queue.push({ target: ne.target, edgeType: nextType, label: nextLbl })
        }
      }
    }
  }

  // Step 3: Collapse active macros
  const nodeToMacro = new Map<string, string>()
  const activeMacroNodes = new Map<string, BlueprintNodeData>()
  const activeMacroList: Array<{ macro: CurationMacro; node: BlueprintNodeData }> = []

  for (const m of curation.macros ?? []) {
    if (m.graphId !== graphId) continue

    const members: BlueprintNodeData[] = []
    const seenMemberIds = new Set<string>()
    const buffKeys: string[] = []
    const seenBuffKeys = new Set<string>()

    for (const ref of m.sourceRefs ?? []) {
      const parsed = parseEvRef(ref)
      if (!parsed) continue
      if (
        parsed.kind === 'graph_node' &&
        parsed.graphId === graphId &&
        activeIds.has(parsed.nodeId) &&
        !seenMemberIds.has(parsed.nodeId)
      ) {
        const rawNode = rawNodeMap.get(parsed.nodeId)
        if (rawNode) {
          seenMemberIds.add(parsed.nodeId)
          members.push(rawNode)
        }
      } else if (
        (parsed.kind === 'buff' || parsed.kind === 'buff_node') &&
        !seenBuffKeys.has(parsed.buffKey)
      ) {
        seenBuffKeys.add(parsed.buffKey)
        buffKeys.push(parsed.buffKey)
      }
    }

    if (members.length === 0) continue

    // Also collect buffKeys referenced on surviving member nodes
    for (const mem of members) {
      if (mem.buffKey && !seenBuffKeys.has(mem.buffKey)) {
        seenBuffKeys.add(mem.buffKey)
        buffKeys.push(mem.buffKey)
      }
    }

    // Inherit equipScope from surviving members (all members share homogeneous scope)
    let inheritedEquipScope: EquipScope | null = null
    for (const mem of members) {
      if (mem.equipScope) {
        inheritedEquipScope = mem.equipScope
        break
      }
    }

    // Inherit unique rangeId & targetGraphId
    const rangeIds = new Set<string>()
    const targetGraphIds = new Set<string>()
    for (const mem of members) {
      if (mem.rangeId) rangeIds.add(mem.rangeId)
      if (mem.targetGraphId) targetGraphIds.add(mem.targetGraphId)
    }
    const inheritedRangeId = rangeIds.size === 1 ? Array.from(rangeIds)[0] : null
    const inheritedTargetGraphId =
      targetGraphIds.size === 1 ? Array.from(targetGraphIds)[0] : null

    const roleLabel = MACRO_ROLE_META[m.role]?.label ?? m.role

    const syntheticMacro: BlueprintNodeData = {
      id: m.id,
      kind: 'macro',
      title: m.title,
      className: `Macro · ${roleLabel}`,
      summary: m.summary,
      equipScope: inheritedEquipScope,
      buffKey: buffKeys.length > 0 ? buffKeys[0] : null,
      rangeId: inheritedRangeId,
      targetGraphId: inheritedTargetGraphId,
      isMacro: true,
      macroRole: m.role,
      macroDetail: m.detail,
      macroSourceRefs: m.sourceRefs ?? [],
      macroMemberNodes: members,
      macroBbHighlights: m.bbHighlights ?? [],
      macroBuffKeys: buffKeys,
      raw: {
        macroId: m.id,
        graphId: m.graphId,
        role: m.role,
        summary: m.summary,
        detail: m.detail,
        bbHighlights: m.bbHighlights ?? [],
        sourceRefs: m.sourceRefs ?? [],
        memberNodeIds: members.map((mem) => mem.id),
      },
    }

    activeMacroNodes.set(m.id, syntheticMacro)
    activeMacroList.push({ macro: m, node: syntheticMacro })
    for (const mem of members) {
      nodeToMacro.set(mem.id, m.id)
    }
  }

  // Step 4: Apply `kept` overrides & assemble surviving nodes
  const keptMap = new Map<string, CurationKept>()
  for (const k of curation.kept ?? []) {
    const parsed = parseEvRef(k.ref)
    if (parsed && parsed.kind === 'graph_node' && parsed.graphId === graphId) {
      keptMap.set(parsed.nodeId, k)
    }
  }

  const outNodes: BlueprintNodeData[] = []
  const survivingIds = new Set<string>()

  // Emit macros and kept nodes in deterministic order of first appearance in filteredNodes
  for (const n of filteredNodes) {
    if (!activeIds.has(n.id)) continue
    const mid = nodeToMacro.get(n.id)
    if (mid) {
      if (!survivingIds.has(mid)) {
        const mNode = activeMacroNodes.get(mid)
        if (mNode) {
          survivingIds.add(mid)
          outNodes.push(mNode)
        }
      }
    } else {
      survivingIds.add(n.id)
      const ov = keptMap.get(n.id)
      if (ov) {
        outNodes.push({
          ...n,
          title: ov.title || n.title,
          summary: ov.summary || n.summary,
          keptRole: ov.role,
        })
      } else {
        outNodes.push(n)
      }
    }
  }

  // Remap external incoming & outgoing edges across collapsed macros (dedup, no self-loops)
  const outEdges: BlueprintEdgeData[] = []
  const seenOut = new Set<string>()
  let edgeSeq = 0

  for (const e of bridgedEdges) {
    const s = nodeToMacro.get(e.source) ?? e.source
    const t = nodeToMacro.get(e.target) ?? e.target
    if (s === t || !survivingIds.has(s) || !survivingIds.has(t)) continue
    const dedupKey = `${s}\0${t}\0${e.label}`
    if (seenOut.has(dedupKey)) continue
    seenOut.add(dedupKey)
    outEdges.push({
      id: `cur_e_${++edgeSeq}_${s}_${t}`,
      source: s,
      target: t,
      edgeType: e.edgeType,
      label: e.label || undefined,
    })
  }

  // Step 5: Inject `stateEdges` whose source & target both survived
  let stateEdgeCount = 0
  for (const se of curation.stateEdges ?? []) {
    if (se.graphId !== graphId) continue
    if (se.source === se.target) continue
    if (survivingIds.has(se.source) && survivingIds.has(se.target)) {
      stateEdgeCount++
      outEdges.push({
        id: `se_${se.id}`,
        source: se.source,
        target: se.target,
        edgeType: `state:${se.kind}`,
        label: se.label,
        stateEdgeKind: se.kind,
        stateEdgeBuffKey: se.buffKey ?? undefined,
        stateEdgeRefs: se.refs ?? [],
      })
    }
  }

  return {
    graph: {
      ...rawGraph,
      nodes: outNodes,
      edges: outEdges,
    },
    stats: {
      rawNodeCount: filteredNodes.length,
      curatedNodeCount: outNodes.length,
      macroCount: activeMacroList.length,
      glueBypassedCount: glueIds.size,
      stateEdgeCount,
      hiddenPresentationCount: presFiltered.hiddenCount,
    },
    bypassedGlue,
  }
}
