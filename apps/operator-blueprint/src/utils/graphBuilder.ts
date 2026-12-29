import type {
  BlueprintEdgeData,
  BlueprintNodeData,
  BuffSubgraph,
  EdgeType,
  OperatorData,
} from '../types/blueprint'
import type { StateEdgeKind } from '../types/curation'

export interface ComposedNode {
  id: string
  isGroup: false
  parentId?: string
  node: BlueprintNodeData
  /** If this node belongs to a buff subgraph, keep its buffKey for context/highlighting */
  ownerBuffKey?: string
  /** Whether inline expansion is currently open for this node */
  isExpandedInline: boolean
  /** Whether expanding this node's buffKey inline would cause a cycle */
  inlineCycleBlocked: boolean
  /** Ancestor buffKeys chain for cycle detection */
  buffAncestry: string[]
}

export interface ComposedGroup {
  id: string
  isGroup: true
  parentId?: string
  hostNodeId: string
  buffKey: string
  buff: BuffSubgraph
}

export type ComposedItem = ComposedNode | ComposedGroup

export interface ComposedEdge {
  id: string
  source: string
  target: string
  edgeType: EdgeType
  label?: string | null
  isSyntheticBridge?: boolean
  isInlineConnector?: boolean
  stateEdgeKind?: StateEdgeKind
  stateEdgeBuffKey?: string
  stateEdgeRefs?: string[]
}

export interface ComposedGraph {
  items: ComposedItem[]
  edges: ComposedEdge[]
  hiddenPresentationCount: number
  equipActiveNodeCount: number
}

/**
 * Check whether a node should be visible under the currently selected module (equipId, equipStage).
 * - mode === 'base_only': hidden when (equipId, equipStage) matches any entry in replacedByEquipStages.
 * - mode === 'equip_only': visible ONLY when equipId matches and minStage <= equipStage <= maxStage.
 * - omitted/null: always visible.
 */
export function isNodeVisibleForEquipScope(
  node: BlueprintNodeData,
  equipId: string | null | undefined,
  equipStage: number,
): boolean {
  const scope = node.equipScope
  if (!scope) return true

  if (scope.mode === 'base_only') {
    if (!equipId) return true
    const replacers = scope.replacedByEquipStages ?? []
    const isReplaced = replacers.some(
      (r) => r.equipId === equipId && equipStage >= r.minStage && equipStage <= r.maxStage,
    )
    return !isReplaced
  }

  if (scope.mode === 'equip_only') {
    if (!equipId) return false
    const minStage = scope.minStage ?? 1
    const maxStage = scope.maxStage ?? 3
    return scope.equipId === equipId && equipStage >= minStage && equipStage <= maxStage
  }

  return true
}

/**
 * Filter nodes and incident edges according to each node's optional `equipScope`.
 */
export function filterByEquipScope(
  nodes: BlueprintNodeData[],
  edges: BlueprintEdgeData[],
  equipId: string | null | undefined,
  equipStage: number,
): {
  nodes: BlueprintNodeData[]
  edges: BlueprintEdgeData[]
  hiddenCount: number
  equipActiveCount: number
} {
  const keptNodes: BlueprintNodeData[] = []
  const keptIds = new Set<string>()
  let hiddenCount = 0
  let equipActiveCount = 0

  for (const n of nodes) {
    if (isNodeVisibleForEquipScope(n, equipId, equipStage)) {
      keptNodes.push(n)
      keptIds.add(n.id)
      if (n.equipScope?.mode === 'equip_only') {
        equipActiveCount++
      }
    } else {
      hiddenCount++
    }
  }

  const keptEdges = edges.filter((e) => keptIds.has(e.source) && keptIds.has(e.target))

  return {
    nodes: keptNodes,
    edges: keptEdges,
    hiddenCount,
    equipActiveCount,
  }
}

/**
 * Filter presentation nodes while preserving graph connectivity:
 * If a presentation node P sits between u -> P -> v, synthesize bridge edges u -> v.
 * Dangling edges to leaf/root presentation nodes are dropped cleanly.
 */
export function filterPresentationNodes(
  nodes: BlueprintNodeData[],
  edges: BlueprintEdgeData[],
  hidePresentation: boolean,
): { nodes: BlueprintNodeData[]; edges: ComposedEdge[]; hiddenCount: number } {
  if (!hidePresentation) {
    return {
      nodes,
      edges: edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        edgeType: e.edgeType,
        label: e.label,
        stateEdgeKind: e.stateEdgeKind,
        stateEdgeBuffKey: e.stateEdgeBuffKey,
        stateEdgeRefs: e.stateEdgeRefs,
      })),
      hiddenCount: 0,
    }
  }

  const hiddenIds = new Set<string>()
  const keptNodes: BlueprintNodeData[] = []

  for (const n of nodes) {
    if (n.isPresentation || n.kind === 'presentation') {
      hiddenIds.add(n.id)
    } else {
      keptNodes.push(n)
    }
  }

  if (hiddenIds.size === 0) {
    return {
      nodes: keptNodes,
      edges: edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        edgeType: e.edgeType,
        label: e.label,
        stateEdgeKind: e.stateEdgeKind,
        stateEdgeBuffKey: e.stateEdgeBuffKey,
        stateEdgeRefs: e.stateEdgeRefs,
      })),
      hiddenCount: 0,
    }
  }

  const incoming = new Map<string, BlueprintEdgeData[]>()
  const outgoing = new Map<string, BlueprintEdgeData[]>()
  for (const e of edges) {
    if (!incoming.has(e.target)) incoming.set(e.target, [])
    incoming.get(e.target)!.push(e)
    if (!outgoing.has(e.source)) outgoing.set(e.source, [])
    outgoing.get(e.source)!.push(e)
  }

  const resultEdges: ComposedEdge[] = []
  const seenEdgeKey = new Set<string>()

  const pushEdge = (edge: ComposedEdge) => {
    if (edge.source === edge.target) return
    const key = `${edge.source}=>${edge.target}|${edge.edgeType}|${edge.label ?? ''}`
    if (seenEdgeKey.has(key)) return
    seenEdgeKey.add(key)
    resultEdges.push(edge)
  }

  // Keep direct edges between visible nodes
  for (const e of edges) {
    if (!hiddenIds.has(e.source) && !hiddenIds.has(e.target)) {
      pushEdge({
        id: e.id,
        source: e.source,
        target: e.target,
        edgeType: e.edgeType,
        label: e.label,
        stateEdgeKind: e.stateEdgeKind,
        stateEdgeBuffKey: e.stateEdgeBuffKey,
        stateEdgeRefs: e.stateEdgeRefs,
      })
    }
  }

  // Bridge chains of hidden presentation nodes: visible u -> hidden... -> visible v
  for (const e of edges) {
    if (!hiddenIds.has(e.source) && hiddenIds.has(e.target)) {
      const visitedHidden = new Set<string>([e.target])
      const queue: Array<{ hid: string; label?: string | null; edgeType: EdgeType }> = [
        { hid: e.target, label: e.label, edgeType: e.edgeType },
      ]

      while (queue.length > 0) {
        const cur = queue.shift()!
        const outs = outgoing.get(cur.hid) ?? []
        for (const outEdge of outs) {
          if (hiddenIds.has(outEdge.target)) {
            if (!visitedHidden.has(outEdge.target)) {
              visitedHidden.add(outEdge.target)
              queue.push({
                hid: outEdge.target,
                label: cur.label || outEdge.label,
                edgeType: cur.edgeType,
              })
            }
          } else {
            pushEdge({
              id: `bridge_${e.source}_${outEdge.target}_${cur.hid}`,
              source: e.source,
              target: outEdge.target,
              edgeType: cur.edgeType,
              label: cur.label || outEdge.label,
              isSyntheticBridge: true,
            })
          }
        }
      }
    }
  }

  return {
    nodes: keptNodes,
    edges: resultEdges,
    hiddenCount: hiddenIds.size,
  }
}

export interface ComposeGraphOptions {
  rawNodes: BlueprintNodeData[]
  rawEdges: BlueprintEdgeData[]
  operatorData: OperatorData
  hidePresentation: boolean
  expandedHostNodeIds: Set<string>
  /** Currently selected module ID (null = no module) */
  equipId?: string | null
  /** Currently selected module stage (1..3) */
  equipStage?: number
  /** If currently viewing a buff subgraph directly, include its buffKey in initial ancestry */
  rootBuffKey?: string | null
}

/**
 * Composes the active graph together with any inline-expanded Buff subgraphs,
 * including equipScope structural filtering, cycle protection, and presentation node filtering.
 */
export function composeBlueprintGraph(options: ComposeGraphOptions): ComposedGraph {
  const {
    rawNodes,
    rawEdges,
    operatorData,
    hidePresentation,
    expandedHostNodeIds,
    equipId = null,
    equipStage = 3,
    rootBuffKey,
  } = options

  const items: ComposedItem[] = []
  const edges: ComposedEdge[] = []
  let hiddenPresentationCount = 0
  let equipActiveNodeCount = 0

  const buffMap = operatorData.buffSubgraphs ?? {}

  function processLayer(
    layerNodes: BlueprintNodeData[],
    layerEdges: BlueprintEdgeData[],
    idPrefix: string,
    parentGroupId: string | undefined,
    ancestry: string[],
    ownerBuffKey?: string,
  ): string[] {
    const equipFiltered = filterByEquipScope(layerNodes, layerEdges, equipId, equipStage)
    equipActiveNodeCount += equipFiltered.equipActiveCount

    const filtered = filterPresentationNodes(
      equipFiltered.nodes,
      equipFiltered.edges,
      hidePresentation,
    )
    hiddenPresentationCount += filtered.hiddenCount

    const validNodeIds = new Set<string>(filtered.nodes.map((n) => n.id))
    const inDegree = new Map<string, number>()
    for (const n of filtered.nodes) inDegree.set(n.id, 0)
    for (const e of filtered.edges) {
      if (validNodeIds.has(e.source) && validNodeIds.has(e.target)) {
        inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1)
      }
    }

    const ns = (rawId: string) => (idPrefix ? `${idPrefix}__${rawId}` : rawId)

    for (const node of filtered.nodes) {
      const composedId = ns(node.id)
      const buffKey = node.buffKey ?? null
      const hasSubgraph = Boolean(buffKey && buffMap[buffKey])
      const inlineCycleBlocked = Boolean(hasSubgraph && buffKey && ancestry.includes(buffKey))
      const isExpandedInline = Boolean(
        hasSubgraph && !inlineCycleBlocked && expandedHostNodeIds.has(composedId),
      )

      items.push({
        id: composedId,
        isGroup: false,
        parentId: parentGroupId,
        node,
        ownerBuffKey: ownerBuffKey ?? (buffKey && buffMap[buffKey] ? buffKey : undefined),
        isExpandedInline,
        inlineCycleBlocked,
        buffAncestry: ancestry,
      })

      // If expanded inline, create a UE Comment/Subgraph group & populate its children recursively
      if (isExpandedInline && buffKey && buffMap[buffKey]) {
        const buffSub = buffMap[buffKey]
        const groupId = `grp__${composedId}`

        items.push({
          id: groupId,
          isGroup: true,
          parentId: parentGroupId,
          hostNodeId: composedId,
          buffKey,
          buff: buffSub,
        })

        const entryIds = processLayer(
          buffSub.nodes ?? [],
          buffSub.edges ?? [],
          `${composedId}__b`,
          groupId,
          [...ancestry, buffKey],
          buffKey,
        )

        // Connect host Buff node -> expanded group (or first entry node if any, connecting to group keeps layout super clean)
        if (entryIds.length > 0) {
          edges.push({
            id: `inline_conn_${composedId}_${groupId}`,
            source: composedId,
            target: groupId,
            edgeType: 'scope',
            label: 'Buff 内部流',
            isInlineConnector: true,
          })
        } else {
          edges.push({
            id: `inline_conn_${composedId}_${groupId}`,
            source: composedId,
            target: groupId,
            edgeType: 'scope',
            label: 'Buff 属性',
            isInlineConnector: true,
          })
        }
      }
    }

    for (const e of filtered.edges) {
      if (!validNodeIds.has(e.source) || !validNodeIds.has(e.target)) continue
      edges.push({
        id: idPrefix ? `${idPrefix}__${e.id}` : e.id,
        source: ns(e.source),
        target: ns(e.target),
        edgeType: e.edgeType,
        label: e.label,
        isSyntheticBridge: e.isSyntheticBridge,
        stateEdgeKind: e.stateEdgeKind,
        stateEdgeBuffKey: e.stateEdgeBuffKey,
        stateEdgeRefs: e.stateEdgeRefs,
      })
    }

    // Return namespaced entry nodes (in-degree 0)
    const entries = filtered.nodes
      .filter((n) => (inDegree.get(n.id) ?? 0) === 0)
      .map((n) => ns(n.id))
    return entries.length > 0 ? entries : filtered.nodes.slice(0, 1).map((n) => ns(n.id))
  }

  const initialAncestry = rootBuffKey ? [rootBuffKey] : []
  processLayer(rawNodes, rawEdges, '', undefined, initialAncestry, rootBuffKey ?? undefined)

  return {
    items,
    edges,
    hiddenPresentationCount,
    equipActiveNodeCount,
  }
}
