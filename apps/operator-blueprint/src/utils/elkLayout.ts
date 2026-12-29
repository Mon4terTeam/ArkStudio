import ELK, { type ElkExtendedEdge, type ElkNode } from 'elkjs/lib/elk.bundled.js'
import type { Edge, Node } from '@vue-flow/core'
import { MarkerType, Position } from '@vue-flow/core'
import type { ComposedEdge, ComposedGraph, ComposedGroup, ComposedNode } from './graphBuilder'
import type { EvalContext } from './blackboard'
import { resolveNodeEvalContext, resolveText } from './blackboard'
import { getBuffXrefCount, isMarkerBuff } from './buffXref'
import type { OperatorData } from '../types/blueprint'
import { STATE_EDGE_KIND_META, type StateEdgeKind } from '../types/curation'

const elk = new ELK()

export interface ElkPoint2D {
  x: number
  y: number
}

export interface LayoutResult {
  nodes: Node[]
  edges: Edge[]
}

function estimateNodeSize(
  item: ComposedNode,
  operatorData: OperatorData,
  ctx: EvalContext,
): { width: number; height: number } {
  const node = item.node
  const nodeCtx = resolveNodeEvalContext(ctx, node, operatorData, item.ownerBuffKey)

  const hasRange = Boolean(node.rangeId && operatorData.ranges?.[node.rangeId])
  const buffSub = node.buffKey ? operatorData.buffSubgraphs?.[node.buffKey] : undefined
  const xrefCount = node.buffKey ? getBuffXrefCount(operatorData, node.buffKey) : 0
  const isMarker = isMarkerBuff(buffSub)
  const isEquipOnly = node.equipScope?.mode === 'equip_only'
  const isMacro = Boolean(node.isMacro)

  const width = isMacro
    ? 336
    : hasRange
      ? 324
      : isEquipOnly || (Boolean(buffSub) && xrefCount > 0)
        ? 316
        : 304

  // Header (~42px, or ~62px for two-row macro header) + body padding (~18px)
  let height = isMacro ? 80 : 60

  // Account for wrapped or long titles / badge rows
  const titleLen = node.title?.length ?? 0
  if (titleLen > 16) {
    height += Math.min(2, Math.ceil((titleLen - 16) / 16)) * 20
  }

  // Summary lines estimate (conservative CJK char width)
  const resolvedSummary = resolveText(node.summary, nodeCtx)
  if (resolvedSummary) {
    const approxCharsPerLine = isMacro ? 18 : 16
    const explicitLines = resolvedSummary.split('\n')
    let totalLines = 0
    for (const line of explicitLines) {
      totalLines += Math.max(1, Math.ceil(line.length / approxCharsPerLine))
    }
    height += totalLines * 19 + 12
  }

  // Macro blackboard highlight chips estimate
  const bbHighlights = node.macroBbHighlights ?? []
  if (isMacro && bbHighlights.length > 0) {
    let chipSlots = 0
    for (const expr of bbHighlights) {
      const resolved = resolveText(expr, nodeCtx)
      chipSlots += resolved.length > 14 ? 2 : 1
    }
    const rows = Math.max(1, Math.ceil(chipSlots / 2))
    height += rows * 26 + 12
  }

  // Pins estimate (accounting for wrapped long values)
  const pins = node.pins ?? []
  if (pins.length > 0) {
    for (const pin of pins) {
      const valText = resolveText(pin.value, nodeCtx)
      const valLines = valText.length > 20 ? Math.ceil(valText.length / 20) : 1
      height += valLines * 22 + 5
    }
    height += 12
  }

  // Mini range grid estimate
  if (node.rangeId && operatorData.ranges?.[node.rangeId]?.length) {
    const cells = operatorData.ranges[node.rangeId]
    const rows = new Set(cells.map((c) => c.row))
    rows.add(0)
    const rowCount = Math.max(1, Math.max(...rows) - Math.min(...rows) + 1)
    height += Math.min(118, Math.max(58, rowCount * 16 + 26)) + 14
  }

  // Footer action buttons
  const hasBuffSub = Boolean(buffSub)
  const hasBuffXrefBtn = Boolean(node.kind === 'buff' && node.buffKey && (isMarker || xrefCount > 0))
  const hasTargetGraph = Boolean(node.targetGraphId)
  let footerBtnCount = 0
  if (isMacro) footerBtnCount += 1
  if (hasBuffSub) footerBtnCount += isMarker ? 1 : 2
  if (hasBuffXrefBtn) footerBtnCount += 1
  if (hasTargetGraph) footerBtnCount += 1
  if (footerBtnCount > 0) {
    height += footerBtnCount >= 3 ? 68 : 44
  }

  // Vertical safety buffer so DOM nodes never overflow ELK's bounding box
  height += 24

  return { width, height: Math.max(96, Math.ceil(height)) }
}

interface EdgeStyleSpec {
  stroke: string
  strokeWidth: number
  strokeDasharray?: string
  animated: boolean
  markerColor: string
  labelBg: string
  labelBorder: string
  labelColor: string
}

const EDGE_STYLE_CONFIG: Record<'exec' | 'data' | 'scope' | 'modifier', EdgeStyleSpec> = {
  exec: {
    stroke: '#e2e8f0',
    strokeWidth: 2.2,
    strokeDasharray: undefined,
    animated: false,
    markerColor: '#e2e8f0',
    labelBg: '#1e293b',
    labelBorder: '#475569',
    labelColor: '#f1f5f9',
  },
  data: {
    stroke: '#22d3ee',
    strokeWidth: 1.8,
    strokeDasharray: '6 4',
    animated: false,
    markerColor: '#22d3ee',
    labelBg: '#083344',
    labelBorder: '#0e7490',
    labelColor: '#a5f3fc',
  },
  scope: {
    stroke: '#fb923c',
    strokeWidth: 1.8,
    strokeDasharray: '6 4',
    animated: false,
    markerColor: '#fb923c',
    labelBg: '#431407',
    labelBorder: '#c2410c',
    labelColor: '#fed7aa',
  },
  modifier: {
    stroke: '#facc15',
    strokeWidth: 1.8,
    strokeDasharray: '4 4',
    animated: false,
    markerColor: '#facc15',
    labelBg: '#422006',
    labelBorder: '#a16207',
    labelColor: '#fef08a',
  },
}

function resolveEdgeStyle(edge: ComposedEdge): { cfg: EdgeStyleSpec; displayLabel?: string } {
  const isStateEdge = Boolean(edge.stateEdgeKind) || edge.edgeType.startsWith('state:')
  if (isStateEdge) {
    const kind = (edge.stateEdgeKind ?? edge.edgeType.slice(6)) as StateEdgeKind
    const meta = STATE_EDGE_KIND_META[kind] ?? STATE_EDGE_KIND_META.dataflow
    const rawLbl = edge.label?.trim()
    const displayLabel = rawLbl
      ? rawLbl.startsWith(meta.label)
        ? `◈ ${rawLbl}`
        : `◈ ${meta.label} · ${rawLbl}`
      : `◈ ${meta.label}`
    return {
      cfg: {
        stroke: meta.stroke,
        strokeWidth: 2.3,
        strokeDasharray: meta.dashArray,
        animated: true,
        markerColor: meta.stroke,
        labelBg: meta.labelBg,
        labelBorder: meta.labelBorder,
        labelColor: meta.labelColor,
      },
      displayLabel,
    }
  }
  const baseKey = edge.edgeType as keyof typeof EDGE_STYLE_CONFIG
  const cfg = EDGE_STYLE_CONFIG[baseKey] ?? EDGE_STYLE_CONFIG.exec
  return { cfg, displayLabel: edge.label || undefined }
}

type ElkEdgeWithContainer = ElkExtendedEdge & { container?: string }

export async function layoutComposedGraph(
  composed: ComposedGraph,
  operatorData: OperatorData,
  ctx: EvalContext,
): Promise<LayoutResult> {
  if (composed.items.length === 0) {
    return { nodes: [], edges: [] }
  }

  const elkNodeMap = new Map<string, ElkNode>()
  const itemById = new Map<string, ComposedNode | ComposedGroup>()
  const sizeById = new Map<string, { width: number; height: number }>()

  for (const item of composed.items) {
    itemById.set(item.id, item)
    if (item.isGroup) {
      elkNodeMap.set(item.id, {
        id: item.id,
        children: [],
        layoutOptions: {
          'elk.padding': '[top=60,left=32,bottom=32,right=32]',
          'elk.algorithm': 'layered',
          'elk.direction': 'RIGHT',
          'elk.edgeRouting': 'ORTHOGONAL',
          'elk.spacing.nodeNode': '42',
          'elk.layered.spacing.nodeNodeBetweenLayers': '110',
          'elk.spacing.edgeNode': '32',
          'elk.layered.spacing.edgeNodeBetweenLayers': '32',
          'elk.spacing.edgeEdge': '20',
        },
      })
    } else {
      const size = estimateNodeSize(item, operatorData, ctx)
      sizeById.set(item.id, size)
      elkNodeMap.set(item.id, {
        id: item.id,
        width: size.width,
        height: size.height,
      })
    }
  }

  const rootChildren: ElkNode[] = []
  for (const item of composed.items) {
    const elkNode = elkNodeMap.get(item.id)!
    if (item.parentId && elkNodeMap.has(item.parentId)) {
      const parent = elkNodeMap.get(item.parentId)!
      parent.children = parent.children ?? []
      parent.children.push(elkNode)
    } else {
      rootChildren.push(elkNode)
    }
  }

  // Empty groups (e.g., attribute-only Buff with 0 internal ActionNodes) need explicit minimum dimensions
  for (const item of composed.items) {
    if (item.isGroup) {
      const elkGroup = elkNodeMap.get(item.id)!
      if (!elkGroup.children || elkGroup.children.length === 0) {
        const attrLines = item.buff.attributes?.length ?? 0
        elkGroup.width = 296
        elkGroup.height = Math.max(104, 68 + attrLines * 22)
      }
    }
  }

  const validIds = new Set(elkNodeMap.keys())
  const filteredEdges = composed.edges.filter(
    (e) => validIds.has(e.source) && validIds.has(e.target) && e.source !== e.target,
  )

  const elkEdges: ElkExtendedEdge[] = filteredEdges.map((e) => ({
    id: e.id,
    sources: [e.source],
    targets: [e.target],
  }))

  const rootGraph: ElkNode = {
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.layered.spacing.nodeNodeBetweenLayers': '152',
      'elk.spacing.nodeNode': '58',
      'elk.spacing.edgeNode': '46',
      'elk.layered.spacing.edgeNodeBetweenLayers': '46',
      'elk.spacing.edgeEdge': '28',
      'elk.layered.spacing.edgeEdgeBetweenLayers': '28',
      'elk.spacing.componentComponent': '72',
      'elk.separateConnectedComponents': 'true',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.thoroughness': '12',
      'elk.padding': '[top=28,left=28,bottom=28,right=28]',
    },
    children: rootChildren,
    edges: elkEdges,
  }

  const layouted = await elk.layout(rootGraph)

  // Flatten ELK tree into Vue Flow nodes (groups MUST appear before their children in Vue Flow!)
  // Simultaneously record each node's absolute canvas (x, y) for container-relative edge translation.
  const vfNodes: Node[] = []
  const absPosById = new Map<string, ElkPoint2D>([['root', { x: 0, y: 0 }]])

  function collectNodes(
    elkParent: ElkNode,
    parentId: string | undefined,
    parentAbsX: number,
    parentAbsY: number,
  ) {
    const children = elkParent.children ?? []
    for (const child of children) {
      const item = itemById.get(child.id)
      if (!item) continue

      const x = Math.round(child.x ?? 0)
      const y = Math.round(child.y ?? 0)
      const absX = parentAbsX + x
      const absY = parentAbsY + y
      absPosById.set(child.id, { x: absX, y: absY })

      const w = Math.round(child.width ?? sizeById.get(child.id)?.width ?? 304)
      const h = Math.round(child.height ?? sizeById.get(child.id)?.height ?? 120)

      if (item.isGroup) {
        vfNodes.push({
          id: item.id,
          type: 'buffGroup',
          position: { x, y },
          parentNode: parentId,
          style: {
            width: `${w}px`,
            height: `${h}px`,
          },
          zIndex: 1,
          data: {
            group: item,
            width: w,
            height: h,
            elkAbsPos: { x: absX, y: absY },
          },
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
        })
        // Recurse so children are pushed right after their parent group
        collectNodes(child, item.id, absX, absY)
      } else {
        vfNodes.push({
          id: item.id,
          type: 'blueprint',
          position: { x, y },
          parentNode: parentId,
          style: {
            width: `${w}px`,
          },
          zIndex: parentId ? 10 : 5,
          data: {
            composed: item,
            width: w,
            height: h,
            elkAbsPos: { x: absX, y: absY },
          },
          sourcePosition: Position.Right,
          targetPosition: Position.Left,
        })
      }
    }
  }

  collectNodes(layouted, undefined, 0, 0)

  // Collect ELK orthogonal edge sections from root AND recursively from any child containers,
  // translating container-local section coordinates into global Vue Flow canvas coordinates.
  const elkPointsByEdgeId = new Map<string, ElkPoint2D[]>()

  function collectEdges(elkContainer: ElkNode) {
    const edges = (elkContainer.edges ?? []) as ElkEdgeWithContainer[]
    for (const ee of edges) {
      const sec = ee.sections?.[0]
      if (!sec) continue
      const containerId = ee.container ?? elkContainer.id
      const offset = absPosById.get(containerId) ?? { x: 0, y: 0 }
      const rawPts = [sec.startPoint, ...(sec.bendPoints ?? []), sec.endPoint]
      const globalPts: ElkPoint2D[] = rawPts.map((p) => ({
        x: Math.round((p.x + offset.x) * 10) / 10,
        y: Math.round((p.y + offset.y) * 10) / 10,
      }))
      elkPointsByEdgeId.set(ee.id, globalPts)
    }

    for (const child of elkContainer.children ?? []) {
      collectEdges(child)
    }
  }

  collectEdges(layouted)

  // Count parallel edges sharing the exact same (source, target) pair so labels stagger cleanly
  const pairTotals = new Map<string, number>()
  const pairSeen = new Map<string, number>()
  for (const e of filteredEdges) {
    const pairKey = `${e.source}=>${e.target}`
    pairTotals.set(pairKey, (pairTotals.get(pairKey) ?? 0) + 1)
  }

  // Build Vue Flow edges using custom ElkEdge renderer
  const vfEdges: Edge[] = filteredEdges.map((e) => {
    const { cfg, displayLabel } = resolveEdgeStyle(e)
    const isStateEdge = Boolean(e.stateEdgeKind) || e.edgeType.startsWith('state:')
    const pairKey = `${e.source}=>${e.target}`
    const parallelIndex = pairSeen.get(pairKey) ?? 0
    pairSeen.set(pairKey, parallelIndex + 1)
    const parallelCount = pairTotals.get(pairKey) ?? 1

    const elkPoints = elkPointsByEdgeId.get(e.id)
    const srcPos = absPosById.get(e.source)
    const tgtPos = absPosById.get(e.target)

    return {
      id: e.id,
      source: e.source,
      target: e.target,
      type: 'elk',
      animated: e.isInlineConnector ? true : cfg.animated,
      label: displayLabel,
      zIndex: isStateEdge ? 18 : 15,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: cfg.markerColor,
        width: 16,
        height: 16,
      },
      style: {
        stroke: cfg.stroke,
        strokeWidth: cfg.strokeWidth,
        strokeDasharray: cfg.strokeDasharray,
      },
      labelStyle: {
        fill: cfg.labelColor,
        fontSize: '10.5px',
        fontWeight: isStateEdge ? 700 : 600,
        fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
      },
      labelBgStyle: {
        fill: cfg.labelBg,
        fillOpacity: 0.94,
        stroke: cfg.labelBorder,
        strokeWidth: isStateEdge ? 1.2 : 1,
      },
      data: {
        edgeType: e.edgeType,
        isSyntheticBridge: e.isSyntheticBridge ?? false,
        isInlineConnector: e.isInlineConnector ?? false,
        isStateEdge,
        stateEdgeKind: e.stateEdgeKind,
        stateEdgeBuffKey: e.stateEdgeBuffKey,
        stateEdgeRefs: e.stateEdgeRefs,
        elkPoints,
        elkSourcePos: srcPos ? { ...srcPos } : undefined,
        elkTargetPos: tgtPos ? { ...tgtPos } : undefined,
        labelBg: cfg.labelBg,
        labelBorder: cfg.labelBorder,
        labelColor: cfg.labelColor,
        parallelIndex,
        parallelCount,
      },
    }
  })

  return { nodes: vfNodes, edges: vfEdges }
}
