import type { ComposedEdge, ComposedItem } from './graphBuilder'

export interface CausalChainHighlight {
  selectedId: string
  highlightedNodeIds: Set<string>
  highlightedEdgeIds: Set<string>
  upstreamNodeIds: Set<string>
  downstreamNodeIds: Set<string>
}

/**
 * Computes all upstream and downstream nodes & edges reachable from `selectedId`
 * via BFS in both directions. Also keeps ancestor group containers highlighted
 * so CSS opacity dimming on groups never dims highlighted child nodes.
 */
export function computeCausalChain(
  selectedId: string,
  items: ComposedItem[],
  edges: ComposedEdge[],
): CausalChainHighlight {
  const incoming = new Map<string, ComposedEdge[]>()
  const outgoing = new Map<string, ComposedEdge[]>()
  const parentById = new Map<string, string | undefined>()

  for (const item of items) {
    parentById.set(item.id, item.parentId)
  }

  for (const edge of edges) {
    if (!outgoing.has(edge.source)) outgoing.set(edge.source, [])
    outgoing.get(edge.source)!.push(edge)
    if (!incoming.has(edge.target)) incoming.set(edge.target, [])
    incoming.get(edge.target)!.push(edge)
  }

  const upstreamNodeIds = new Set<string>()
  const downstreamNodeIds = new Set<string>()
  const highlightedEdgeIds = new Set<string>()

  // Backward BFS (upstream)
  const upQueue: string[] = [selectedId]
  const upVisited = new Set<string>([selectedId])
  while (upQueue.length > 0) {
    const cur = upQueue.shift()!
    for (const edge of incoming.get(cur) ?? []) {
      highlightedEdgeIds.add(edge.id)
      if (!upVisited.has(edge.source)) {
        upVisited.add(edge.source)
        upstreamNodeIds.add(edge.source)
        upQueue.push(edge.source)
      }
    }
  }

  // Forward BFS (downstream)
  const downQueue: string[] = [selectedId]
  const downVisited = new Set<string>([selectedId])
  while (downQueue.length > 0) {
    const cur = downQueue.shift()!
    for (const edge of outgoing.get(cur) ?? []) {
      highlightedEdgeIds.add(edge.id)
      if (!downVisited.has(edge.target)) {
        downVisited.add(edge.target)
        downstreamNodeIds.add(edge.target)
        downQueue.push(edge.target)
      }
    }
  }

  const highlightedNodeIds = new Set<string>([
    selectedId,
    ...upstreamNodeIds,
    ...downstreamNodeIds,
  ])

  // Ensure parent groups of any highlighted node remain un-dimmed
  const extraParents: string[] = []
  for (const nid of highlightedNodeIds) {
    let p = parentById.get(nid)
    while (p) {
      extraParents.push(p)
      p = parentById.get(p)
    }
  }
  for (const p of extraParents) {
    highlightedNodeIds.add(p)
  }

  return {
    selectedId,
    highlightedNodeIds,
    highlightedEdgeIds,
    upstreamNodeIds,
    downstreamNodeIds,
  }
}
