<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import type {
  BlueprintEdgeData,
  BlueprintGraph,
  BlueprintNodeData,
  BreadcrumbItem,
  BuffSubgraph,
  BuffXrefItem,
  IndexData,
  OperatorData,
  OperatorIndexEntry,
  TierState,
} from './types/blueprint'
import {
  parseEvRef,
  type CurationsIndex,
  type OperatorCuration,
} from './types/curation'
import { createEvalContext } from './utils/blackboard'
import {
  composeBlueprintGraph,
  isNodeVisibleForEquipScope,
  type ComposedNode,
} from './utils/graphBuilder'
import {
  applyCurationToGraph,
  type BypassedGlueItem,
  type CuratedGraphResult,
  type CurationRewriteStats,
} from './utils/curationRewriter'
import { getBuffXrefCount, getBuffXrefs } from './utils/buffXref'
import { computeCausalChain } from './utils/graphTraversal'
import { provideBlueprintContext } from './composables/useBlueprintContext'
import TopToolbar from './components/TopToolbar.vue'
import LeftSidebar from './components/LeftSidebar.vue'
import BreadcrumbBar from './components/BreadcrumbBar.vue'
import ModuleSummaryBar from './components/ModuleSummaryBar.vue'
import BlueprintCanvas from './components/BlueprintCanvas.vue'
import SequenceView from './components/SequenceView.vue'
import InspectorDrawer from './components/InspectorDrawer.vue'

const indexData = ref<IndexData | null>(null)
const indexLoading = ref(true)
const indexError = ref<string | null>(null)
const curationsIndex = ref<CurationsIndex | null>(null)

const selectedOperatorId = ref<string | null>(null)
const operatorData = ref<OperatorData | null>(null)
const operatorCuration = ref<OperatorCuration | null>(null)
const operatorLoading = ref(false)
const operatorError = ref<string | null>(null)

const tier = ref<TierState>({
  phase: 2,
  potential: 6,
  skillLevel: 10, // Default 专三
  equipId: null,
  equipStage: 3,
})

const hidePresentation = ref(true)
const viewMode = ref<'canvas' | 'sequence'>('canvas')
const viewLayer = ref<'curated' | 'raw'>('raw')
const breadcrumbs = ref<BreadcrumbItem[]>([])
const expandedHostNodeIds = ref<Set<string>>(new Set())
const selectedNodeId = ref<string | null>(null)
const selectedSequenceNode = ref<ComposedNode | null>(null)
const inspectedBuffKey = ref<string | null>(null)
const highlightedRawNodeIds = ref<Set<string>>(new Set())
const inspectedMacroTitle = ref<string | null>(null)
const xrefScrollToken = ref(0)
const focusRequest = ref<{ nodeId: string; nodeIds?: string[]; seq: number } | null>(null)
let focusSeq = 0
const inlineAnchor = ref<{ nodeId: string; seq: number } | null>(null)
let inlineAnchorSeq = 0

const operators = computed<OperatorIndexEntry[]>(() => indexData.value?.operators ?? [])

const currentCrumb = computed<BreadcrumbItem | null>(() =>
  breadcrumbs.value.length > 0 ? breadcrumbs.value[breadcrumbs.value.length - 1] : null,
)

const baseGraphCrumb = computed<BreadcrumbItem | null>(() => {
  for (let i = breadcrumbs.value.length - 1; i >= 0; i--) {
    if (breadcrumbs.value[i].type === 'graph') return breadcrumbs.value[i]
  }
  return null
})

const activeGraph = computed<BlueprintGraph | null>(() => {
  if (!operatorData.value || !baseGraphCrumb.value) return null
  return (
    operatorData.value.graphs.find((g) => g.id === baseGraphCrumb.value!.id) ??
    operatorData.value.graphs[0] ??
    null
  )
})

const activeBuff = computed<BuffSubgraph | null>(() => {
  if (!operatorData.value || currentCrumb.value?.type !== 'buff') return null
  return operatorData.value.buffSubgraphs?.[currentCrumb.value.id] ?? null
})

const activeRawNodes = computed<BlueprintNodeData[]>(() => {
  if (activeBuff.value) return activeBuff.value.nodes ?? []
  return activeGraph.value?.nodes ?? []
})

const activeRawEdges = computed<BlueprintEdgeData[]>(() => {
  if (activeBuff.value) return activeBuff.value.edges ?? []
  return activeGraph.value?.edges ?? []
})

const isCuratedActive = computed(
  () =>
    viewLayer.value === 'curated' &&
    Boolean(operatorCuration.value) &&
    !activeBuff.value &&
    Boolean(activeGraph.value),
)

const curatedResult = computed<CuratedGraphResult | null>(() => {
  if (!isCuratedActive.value || !activeGraph.value || !operatorCuration.value) return null
  return applyCurationToGraph(activeGraph.value, operatorCuration.value, {
    equipId: tier.value.equipId,
    equipStage: tier.value.equipStage,
    showPresentation: !hidePresentation.value,
  })
})

const activeCurationStats = computed<CurationRewriteStats | null>(
  () => curatedResult.value?.stats ?? null,
)

const activeBypassedGlue = computed<BypassedGlueItem[]>(
  () => curatedResult.value?.bypassedGlue ?? [],
)

const activeDisplayNodes = computed<BlueprintNodeData[]>(() => {
  if (curatedResult.value) return curatedResult.value.graph.nodes
  return activeRawNodes.value
})

const activeDisplayEdges = computed<BlueprintEdgeData[]>(() => {
  if (curatedResult.value) return curatedResult.value.graph.edges
  return activeRawEdges.value
})

const evalContext = computed(() => {
  if (!operatorData.value) return null
  let skillIndex: number | null = activeGraph.value?.skillIndex ?? null
  // Infer skill index for skill-associated mode graphs like "形态 4：S3" or "形态 2：S2"
  if (skillIndex === null && activeGraph.value?.category === 'mode') {
    const m = /\bS([1-3])\b/i.exec(activeGraph.value.label)
    if (m) {
      skillIndex = Number(m[1]) - 1
    }
  }
  const buffBB = activeBuff.value?.blackboard
  return createEvalContext(
    operatorData.value.meta,
    tier.value,
    skillIndex,
    buffBB,
    activeBuff.value?.buffKey ?? null,
  )
})

const composedGraph = computed(() => {
  if (!operatorData.value) {
    return { items: [], edges: [], hiddenPresentationCount: 0, equipActiveNodeCount: 0 }
  }
  return composeBlueprintGraph({
    rawNodes: activeDisplayNodes.value,
    rawEdges: activeDisplayEdges.value,
    operatorData: operatorData.value,
    hidePresentation: hidePresentation.value,
    expandedHostNodeIds: expandedHostNodeIds.value,
    equipId: tier.value.equipId,
    equipStage: tier.value.equipStage,
    rootBuffKey: activeBuff.value?.buffKey ?? null,
  })
})

const totalHiddenPresentationCount = computed(() => {
  return (
    (curatedResult.value?.stats.hiddenPresentationCount ?? 0) +
    composedGraph.value.hiddenPresentationCount
  )
})

const activeGraphEquipNodes = computed<BlueprintNodeData[]>(() =>
  composedGraph.value.items
    .filter((it): it is ComposedNode => !it.isGroup && it.node.equipScope?.mode === 'equip_only')
    .map((it) => it.node),
)

const activeBuffXrefs = computed<BuffXrefItem[]>(() =>
  getBuffXrefs(operatorData.value, activeBuff.value?.buffKey ?? null),
)

const activeBuffXrefCount = computed<number>(() =>
  getBuffXrefCount(operatorData.value, activeBuff.value?.buffKey ?? null),
)

const layoutKey = computed(() => {
  const op = selectedOperatorId.value ?? ''
  const crumbKey = breadcrumbs.value.map((b) => `${b.type}:${b.id}`).join('/')
  const eq = tier.value.equipId ?? ''
  return `${op}|${viewLayer.value}|${crumbKey}|${eq}`
})

const selectedComposedNode = computed<ComposedNode | null>(() => {
  if (viewMode.value === 'sequence' && selectedSequenceNode.value) {
    return selectedSequenceNode.value
  }
  if (!selectedNodeId.value) return null
  const found = composedGraph.value.items.find(
    (it): it is ComposedNode => !it.isGroup && it.id === selectedNodeId.value,
  )
  return found ?? null
})

const causalHighlight = computed(() => {
  if (!selectedNodeId.value || viewMode.value !== 'canvas') return null
  const exists = composedGraph.value.items.some((it) => it.id === selectedNodeId.value)
  if (!exists) return null
  return computeCausalChain(
    selectedNodeId.value,
    composedGraph.value.items,
    composedGraph.value.edges,
  )
})

function syncUrlParams() {
  if (typeof window === 'undefined') return
  const params = new URLSearchParams(window.location.search)
  if (selectedOperatorId.value) params.set('op', selectedOperatorId.value)
  if (baseGraphCrumb.value) params.set('graph', baseGraphCrumb.value.id)
  if (activeBuff.value) params.set('buff', activeBuff.value.buffKey)
  else params.delete('buff')
  if (operatorCuration.value) params.set('layer', viewLayer.value)
  else params.delete('layer')
  const nextUrl = `${window.location.pathname}?${params.toString()}`
  window.history.replaceState(null, '', nextUrl)
}

function clearSelection() {
  selectedNodeId.value = null
  selectedSequenceNode.value = null
  inspectedBuffKey.value = null
  highlightedRawNodeIds.value = new Set()
  inspectedMacroTitle.value = null
}

function setViewLayer(layer: 'curated' | 'raw') {
  if (layer === 'curated' && !operatorCuration.value) return
  if (viewLayer.value === layer) return
  viewLayer.value = layer
  expandedHostNodeIds.value = new Set()
  clearSelection()
  syncUrlParams()
}

function returnToCurated() {
  if (!operatorCuration.value) return
  viewLayer.value = 'curated'
  expandedHostNodeIds.value = new Set()
  clearSelection()
  syncUrlParams()
}

function selectGraph(graphId: string) {
  if (!operatorData.value) return
  const g = operatorData.value.graphs.find((item) => item.id === graphId)
  if (!g) return
  breadcrumbs.value = [
    {
      type: 'graph',
      id: g.id,
      label: g.label,
      sublabel: g.sublabel,
    },
  ]
  expandedHostNodeIds.value = new Set()
  clearSelection()
  syncUrlParams()
}

function enterBuffSubgraph(buffKey: string) {
  if (!operatorData.value) return
  const buff = operatorData.value.buffSubgraphs?.[buffKey]
  if (!buff) return

  // Avoid pushing the same buff consecutively
  if (currentCrumb.value?.type === 'buff' && currentCrumb.value.id === buffKey) {
    return
  }

  // Ensure there's at least one base graph in breadcrumb stack
  if (breadcrumbs.value.length === 0 && operatorData.value.graphs.length > 0) {
    const first = operatorData.value.graphs[0]
    breadcrumbs.value = [{ type: 'graph', id: first.id, label: first.label }]
  }

  breadcrumbs.value = [
    ...breadcrumbs.value,
    {
      type: 'buff',
      id: buffKey,
      label: buff.title || buffKey,
    },
  ]
  expandedHostNodeIds.value = new Set()
  clearSelection()
  syncUrlParams()
}

function selectBuffFromSidebar(buffKey: string) {
  if (!operatorData.value) return
  const buff = operatorData.value.buffSubgraphs?.[buffKey]
  if (!buff) return
  const base =
    baseGraphCrumb.value ??
    (operatorData.value.graphs[0]
      ? {
          type: 'graph' as const,
          id: operatorData.value.graphs[0].id,
          label: operatorData.value.graphs[0].label,
        }
      : null)
  breadcrumbs.value = [
    ...(base ? [base] : []),
    {
      type: 'buff',
      id: buffKey,
      label: buff.title || buffKey,
    },
  ]
  expandedHostNodeIds.value = new Set()
  selectedNodeId.value = null
  selectedSequenceNode.value = null
  highlightedRawNodeIds.value = new Set()
  inspectedMacroTitle.value = null
  inspectedBuffKey.value = buffKey
  syncUrlParams()
}

function popBreadcrumbTo(index: number) {
  if (index < 0 || index >= breadcrumbs.value.length) return
  breadcrumbs.value = breadcrumbs.value.slice(0, index + 1)
  expandedHostNodeIds.value = new Set()
  clearSelection()
  syncUrlParams()
}

function goBackBreadcrumb() {
  if (breadcrumbs.value.length > 1) {
    popBreadcrumbTo(breadcrumbs.value.length - 2)
  }
}

function toggleInlineBuff(composedNodeId: string) {
  inlineAnchor.value = { nodeId: composedNodeId, seq: ++inlineAnchorSeq }
  const next = new Set(expandedHostNodeIds.value)
  if (next.has(composedNodeId)) {
    next.delete(composedNodeId)
    const prefix = `${composedNodeId}__`
    for (const id of Array.from(next)) {
      if (id.startsWith(prefix)) next.delete(id)
    }
  } else {
    next.add(composedNodeId)
  }
  expandedHostNodeIds.value = next
}

function collapseAllInlineBuffs() {
  const firstId = expandedHostNodeIds.value.values().next().value
  if (firstId) {
    inlineAnchor.value = { nodeId: firstId, seq: ++inlineAnchorSeq }
  }
  expandedHostNodeIds.value = new Set()
}

function selectComposedNode(item: ComposedNode) {
  selectedNodeId.value = item.id
  selectedSequenceNode.value = null
  inspectedBuffKey.value = item.node.buffKey ?? null
}

function openBuffXrefFromNode(item: ComposedNode, buffKey: string) {
  selectedNodeId.value = item.id
  selectedSequenceNode.value = null
  inspectedBuffKey.value = buffKey
  xrefScrollToken.value++
}

function openBuffXrefFromBanner(buffKey: string) {
  selectedNodeId.value = null
  selectedSequenceNode.value = null
  inspectedBuffKey.value = buffKey
  xrefScrollToken.value++
}

function selectFromSequence(node: BlueprintNodeData, ownerBuffKey?: string) {
  selectedNodeId.value = node.id
  inspectedBuffKey.value = node.buffKey ?? null
  selectedSequenceNode.value = {
    id: node.id,
    isGroup: false,
    node,
    ownerBuffKey,
    isExpandedInline: false,
    inlineCycleBlocked: false,
    buffAncestry: [],
  }
}

function openBuffXrefFromSequence(node: BlueprintNodeData, buffKey: string, ownerBuffKey?: string) {
  selectFromSequence(node, ownerBuffKey)
  inspectedBuffKey.value = buffKey
  xrefScrollToken.value++
}

function focusNodeInCurrentGraph(nodeId: string) {
  viewMode.value = 'canvas'
  const found = composedGraph.value.items.find(
    (it): it is ComposedNode => !it.isGroup && it.id === nodeId,
  )
  selectedNodeId.value = nodeId
  selectedSequenceNode.value = null
  inspectedBuffKey.value = found?.node.buffKey ?? null
  focusRequest.value = { nodeId, nodeIds: [nodeId], seq: ++focusSeq }
}

function ensureTargetNodeVisible(targetNode: BlueprintNodeData | undefined) {
  if (!targetNode) return
  if ((targetNode.isPresentation || targetNode.kind === 'presentation') && hidePresentation.value) {
    hidePresentation.value = false
  }
  if (!isNodeVisibleForEquipScope(targetNode, tier.value.equipId, tier.value.equipStage)) {
    const sc = targetNode.equipScope
    if (sc?.mode === 'equip_only' && sc.equipId) {
      const minSt = (sc.minStage ?? 1) as 1 | 2 | 3
      const maxSt = (sc.maxStage ?? 3) as 1 | 2 | 3
      const nextStage = Math.min(maxSt, Math.max(minSt, tier.value.equipStage)) as 1 | 2 | 3
      tier.value = {
        ...tier.value,
        equipId: sc.equipId,
        equipStage: nextStage,
      }
    } else if (sc?.mode === 'base_only') {
      tier.value = {
        ...tier.value,
        equipId: null,
      }
    }
  }
}

function navigateToXref(item: BuffXrefItem) {
  if (!operatorData.value) return
  viewMode.value = 'canvas'
  if (item.locationType === 'graph') {
    viewLayer.value = 'raw'
  }
  highlightedRawNodeIds.value = new Set()
  inspectedMacroTitle.value = null

  let targetNode: BlueprintNodeData | undefined

  if (item.locationType === 'graph') {
    const g = operatorData.value.graphs.find((x) => x.id === item.locationId)
    if (!g) return
    breadcrumbs.value = [
      {
        type: 'graph',
        id: g.id,
        label: g.label,
        sublabel: g.sublabel,
      },
    ]
    targetNode = g.nodes.find((n) => n.id === item.nodeId)
  } else {
    const b = operatorData.value.buffSubgraphs?.[item.locationId]
    if (!b) return
    const base =
      baseGraphCrumb.value ??
      (operatorData.value.graphs[0]
        ? {
            type: 'graph' as const,
            id: operatorData.value.graphs[0].id,
            label: operatorData.value.graphs[0].label,
            sublabel: operatorData.value.graphs[0].sublabel,
          }
        : null)
    breadcrumbs.value = [
      ...(base ? [base] : []),
      {
        type: 'buff',
        id: b.buffKey,
        label: b.title || b.buffKey,
      },
    ]
    targetNode = b.nodes?.find((n) => n.id === item.nodeId)
  }

  ensureTargetNodeVisible(targetNode)

  expandedHostNodeIds.value = new Set()
  selectedNodeId.value = item.nodeId
  selectedSequenceNode.value = null
  inspectedBuffKey.value = targetNode?.buffKey ?? null
  focusRequest.value = { nodeId: item.nodeId, nodeIds: [item.nodeId], seq: ++focusSeq }
  syncUrlParams()
}

/**
 * Parse canonical `ev:` reference, switch to Raw AST view so exact node is guaranteed visible,
 * navigate to target graph or Buff subgraph, auto-enable presentation/equip scope if needed,
 * select the node, highlight its causal chain, and smooth-focus it.
 */
function navigateToEvRef(evRef: string) {
  if (!operatorData.value) return
  const parsed = parseEvRef(evRef)
  if (!parsed || parsed.charId !== operatorData.value.meta.id) return

  viewMode.value = 'canvas'
  viewLayer.value = 'raw'
  highlightedRawNodeIds.value = new Set()
  inspectedMacroTitle.value = null
  expandedHostNodeIds.value = new Set()

  if (parsed.kind === 'graph_node') {
    const g = operatorData.value.graphs.find((x) => x.id === parsed.graphId)
    if (!g) return
    breadcrumbs.value = [
      {
        type: 'graph',
        id: g.id,
        label: g.label,
        sublabel: g.sublabel,
      },
    ]
    const targetNode = g.nodes.find((n) => n.id === parsed.nodeId)
    ensureTargetNodeVisible(targetNode)

    selectedNodeId.value = parsed.nodeId
    selectedSequenceNode.value = null
    inspectedBuffKey.value = targetNode?.buffKey ?? null
    focusRequest.value = { nodeId: parsed.nodeId, nodeIds: [parsed.nodeId], seq: ++focusSeq }
    syncUrlParams()
    return
  }

  if (parsed.kind === 'buff') {
    selectBuffFromSidebar(parsed.buffKey)
    return
  }

  if (parsed.kind === 'buff_node') {
    const b = operatorData.value.buffSubgraphs?.[parsed.buffKey]
    if (!b) return
    const base =
      baseGraphCrumb.value ??
      (operatorData.value.graphs[0]
        ? {
            type: 'graph' as const,
            id: operatorData.value.graphs[0].id,
            label: operatorData.value.graphs[0].label,
            sublabel: operatorData.value.graphs[0].sublabel,
          }
        : null)
    breadcrumbs.value = [
      ...(base ? [base] : []),
      {
        type: 'buff',
        id: b.buffKey,
        label: b.title || b.buffKey,
      },
    ]
    const targetNode = b.nodes?.find((n) => n.id === parsed.nodeId)
    ensureTargetNodeVisible(targetNode)

    selectedNodeId.value = parsed.nodeId
    selectedSequenceNode.value = null
    inspectedBuffKey.value = targetNode?.buffKey ?? b.buffKey
    focusRequest.value = { nodeId: parsed.nodeId, nodeIds: [parsed.nodeId], seq: ++focusSeq }
    syncUrlParams()
  }
}

/**
 * Jump from a Curated Macro-Node into the Raw AST on the same graph, highlighting
 * ALL member raw nodes and framing them cleanly in view.
 */
function inspectMacroInRaw(macroNode: BlueprintNodeData) {
  if (!operatorData.value || !activeGraph.value) return
  const graphId = activeGraph.value.id

  const memberIds: string[] = []
  const seen = new Set<string>()

  if (macroNode.macroMemberNodes && macroNode.macroMemberNodes.length > 0) {
    for (const n of macroNode.macroMemberNodes) {
      if (!seen.has(n.id)) {
        seen.add(n.id)
        memberIds.push(n.id)
      }
    }
  } else {
    for (const ref of macroNode.macroSourceRefs ?? []) {
      const p = parseEvRef(ref)
      if (p && p.kind === 'graph_node' && p.graphId === graphId && !seen.has(p.nodeId)) {
        seen.add(p.nodeId)
        memberIds.push(p.nodeId)
      }
    }
  }

  // Ensure none of the target member nodes are hidden by presentation toggle
  for (const nid of memberIds) {
    const rawN = activeGraph.value.nodes.find((n) => n.id === nid)
    if (rawN && (rawN.isPresentation || rawN.kind === 'presentation') && hidePresentation.value) {
      hidePresentation.value = false
    }
  }

  viewMode.value = 'canvas'
  viewLayer.value = 'raw'
  expandedHostNodeIds.value = new Set()
  highlightedRawNodeIds.value = new Set(memberIds)
  inspectedMacroTitle.value = macroNode.title

  const firstId = memberIds[0] ?? null
  selectedNodeId.value = firstId
  selectedSequenceNode.value = null
  const firstNode = firstId
    ? activeGraph.value.nodes.find((n) => n.id === firstId)
    : undefined
  inspectedBuffKey.value = firstNode?.buffKey ?? null

  if (firstId) {
    focusRequest.value = { nodeId: firstId, nodeIds: memberIds, seq: ++focusSeq }
  }
  syncUrlParams()
}

provideBlueprintContext({
  operatorData,
  curation: operatorCuration,
  viewLayer,
  evalContext,
  selectedNodeId,
  highlightedRawNodeIds,
  causalHighlight,
  toggleInlineBuff,
  enterBuffSubgraph,
  openBuffXref: openBuffXrefFromNode,
  navigateToGraph: selectGraph,
  selectComposedNode,
  inspectMacroInRaw,
  navigateToEvRef,
})

const DATA_BASE = `${import.meta.env.BASE_URL}data`

async function fetchCurationSafe(opId: string): Promise<OperatorCuration | null> {
  try {
    const resp = await fetch(`${DATA_BASE}/curations/${encodeURIComponent(opId)}.json`)
    if (!resp.ok) return null
    const data = (await resp.json()) as OperatorCuration
    if (!data || data.charId !== opId) return null
    return data
  } catch {
    return null
  }
}

async function fetchCurationsIndexSafe(): Promise<CurationsIndex | null> {
  try {
    const resp = await fetch(`${DATA_BASE}/curations/index.json`)
    if (!resp.ok) return null
    const data = (await resp.json()) as CurationsIndex
    if (!data || typeof data.curations !== 'object') return null
    return data
  } catch {
    return null
  }
}

async function loadOperator(
  opId: string,
  preferredGraphId?: string | null,
  preferredBuffKey?: string | null,
  preferredLayer?: string | null,
) {
  selectedOperatorId.value = opId
  operatorLoading.value = true
  operatorError.value = null
  clearSelection()
  expandedHostNodeIds.value = new Set()

  try {
    const [opResp, curation] = await Promise.all([
      fetch(`${DATA_BASE}/operators/${encodeURIComponent(opId)}.json`),
      fetchCurationSafe(opId),
    ])

    if (!opResp.ok) {
      throw new Error(`HTTP ${opResp.status}：未找到单位蓝图数据 (${opId}.json)`)
    }
    const data = (await opResp.json()) as OperatorData
    operatorData.value = data
    operatorCuration.value = curation

    if (curation) {
      viewLayer.value = preferredLayer === 'raw' ? 'raw' : 'curated'
    } else {
      viewLayer.value = 'raw'
    }

    // Reset tier cleanly based on entity type (Boss vs Operator)
    if (data.meta.entityType === 'boss') {
      tier.value = {
        phase: 0,
        potential: 1,
        skillLevel: 1, // Lv.0
        equipId: null,
        equipStage: 3,
      }
    } else {
      tier.value = {
        phase: 2,
        potential: 6,
        skillLevel: 10, // Default 专三
        equipId: null,
        equipStage: 3,
      }
    }

    const graphs = data.graphs ?? []
    const initialGraph =
      (preferredGraphId && graphs.find((g) => g.id === preferredGraphId)) ||
      graphs.find((g) => g.category === 'overview') ||
      graphs[0] ||
      null

    if (initialGraph) {
      breadcrumbs.value = [
        {
          type: 'graph',
          id: initialGraph.id,
          label: initialGraph.label,
          sublabel: initialGraph.sublabel,
        },
      ]
    } else {
      breadcrumbs.value = []
    }

    if (preferredBuffKey && data.buffSubgraphs?.[preferredBuffKey]) {
      const b = data.buffSubgraphs[preferredBuffKey]
      breadcrumbs.value = [
        ...breadcrumbs.value,
        { type: 'buff', id: preferredBuffKey, label: b.title || preferredBuffKey },
      ]
    }

    syncUrlParams()
  } catch (err) {
    operatorData.value = null
    operatorCuration.value = null
    viewLayer.value = 'raw'
    operatorError.value = err instanceof Error ? err.message : String(err)
  } finally {
    operatorLoading.value = false
  }
}

async function loadIndex() {
  indexLoading.value = true
  indexError.value = null
  try {
    const [resp, curIdx] = await Promise.all([
      fetch(`${DATA_BASE}/index.json`),
      fetchCurationsIndexSafe(),
    ])
    curationsIndex.value = curIdx

    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}：暂未检测到 /data/index.json（编译器可能仍在生成数据）`)
    }
    const data = (await resp.json()) as IndexData
    indexData.value = data

    const params = new URLSearchParams(window.location.search)
    const urlOp = params.get('op')
    const urlGraph = params.get('graph')
    const urlBuff = params.get('buff')
    const urlLayer = params.get('layer')

    const ops = data.operators ?? []
    if (ops.length > 0) {
      const targetOp =
        (urlOp && ops.find((o) => o.id === urlOp)?.id) ||
        ops.find((o) => o.id === 'char_1013_chen2')?.id ||
        ops[0].id
      await loadOperator(targetOp, urlGraph, urlBuff, urlLayer)
    }
  } catch (err) {
    indexData.value = null
    indexError.value = err instanceof Error ? err.message : String(err)
  } finally {
    indexLoading.value = false
  }
}

watch(viewMode, () => {
  clearSelection()
})

watch(
  () => [tier.value.equipId, tier.value.equipStage] as const,
  () => {
    if (selectedNodeId.value) {
      const stillExists = composedGraph.value.items.some(
        (it) => !it.isGroup && it.id === selectedNodeId.value,
      )
      if (!stillExists) {
        selectedNodeId.value = null
        selectedSequenceNode.value = null
      }
    }
  },
)

onMounted(() => {
  loadIndex()
})
</script>

<template>
  <div class="app-root">
    <!-- Top Toolbar -->
    <TopToolbar
      :operators="operators"
      :selected-operator-id="selectedOperatorId"
      :operator-data="operatorData"
      :curations-index="curationsIndex"
      :has-curation="Boolean(operatorCuration)"
      :view-layer="viewLayer"
      :curation-stats="activeCurationStats"
      :is-viewing-buff="Boolean(activeBuff)"
      :tier="tier"
      :hide-presentation="hidePresentation"
      :hidden-presentation-count="totalHiddenPresentationCount"
      :view-mode="viewMode"
      :index-version="indexData?.version"
      @select-operator="(id) => loadOperator(id)"
      @update:tier="(val) => (tier = val)"
      @update:hide-presentation="(val) => (hidePresentation = val)"
      @update:view-mode="(val) => (viewMode = val)"
      @update:view-layer="setViewLayer"
    />

    <!-- Main Workspace -->
    <div class="workspace-body">
      <!-- Left Subgraph & Buff Directory -->
      <LeftSidebar
        :operator-data="operatorData"
        :curation="operatorCuration"
        :view-layer="viewLayer"
        :hide-presentation="hidePresentation"
        :active-graph-id="activeGraph?.id ?? null"
        :active-buff-key="activeBuff?.buffKey ?? null"
        :equip-id="tier.equipId"
        :equip-stage="tier.equipStage"
        :skill-level="tier.skillLevel"
        @select-graph="selectGraph"
        @select-buff="selectBuffFromSidebar"
      />

      <!-- Center Content Column -->
      <main class="center-stage">
        <!-- Breadcrumb Navigation -->
        <BreadcrumbBar
          v-if="operatorData && breadcrumbs.length > 0"
          :operator-name="operatorData.meta.name"
          :breadcrumbs="breadcrumbs"
          :active-buff="activeBuff"
          :active-buff-xref-count="activeBuffXrefCount"
          :eval-context="evalContext"
          @pop-to="popBreadcrumbTo"
          @go-back="goBackBreadcrumb"
          @open-buff-xref="openBuffXrefFromBanner"
        />

        <!-- Active Module Effect Summary Banner -->
        <ModuleSummaryBar
          v-if="operatorData && tier.equipId"
          :operator-data="operatorData"
          :tier="tier"
          :active-graph-id="activeGraph?.id ?? null"
          :active-buff-key="activeBuff?.buffKey ?? null"
          :active-graph-equip-nodes="activeGraphEquipNodes"
          @focus-node="focusNodeInCurrentGraph"
          @navigate-graph="selectGraph"
        />

        <!-- Loading / Error / Empty States -->
        <div v-if="indexLoading || operatorLoading" class="stage-state">
          <div class="spinner" />
          <div class="state-title">
            {{ indexLoading ? '正在加载单位蓝图索引...' : '正在加载单位蓝图数据...' }}
          </div>
        </div>

        <div v-else-if="indexError" class="stage-state">
          <div class="state-icon">⚠</div>
          <div class="state-title">尚未读取到编译后的蓝图索引</div>
          <div class="state-desc">{{ indexError }}</div>
          <button type="button" class="retry-btn" @click="loadIndex">
            ↻ 重新加载 /data/index.json
          </button>
        </div>

        <div v-else-if="operatorError" class="stage-state">
          <div class="state-icon">⚠</div>
          <div class="state-title">加载单位蓝图失败</div>
          <div class="state-desc">{{ operatorError }}</div>
          <button
            v-if="selectedOperatorId"
            type="button"
            class="retry-btn"
            @click="loadOperator(selectedOperatorId)"
          >
            ↻ 重试加载
          </button>
        </div>

        <div v-else-if="!operatorData || !evalContext" class="stage-state">
          <div class="state-title">请在顶部选择一位干员开始浏览蓝图</div>
        </div>

        <!-- Active Blueprint Canvas or Sequence Outline -->
        <template v-else>
          <BlueprintCanvas
            v-if="viewMode === 'canvas'"
            :composed-graph="composedGraph"
            :operator-data="operatorData"
            :eval-context="evalContext"
            :causal-highlight="causalHighlight"
            :has-expanded-inline="expandedHostNodeIds.size > 0"
            :layout-key="layoutKey"
            :active-buff="activeBuff"
            :active-buff-xrefs="activeBuffXrefs"
            :focus-request="focusRequest"
            :inline-anchor="inlineAnchor"
            :view-layer="viewLayer"
            :has-curation="Boolean(operatorCuration)"
            :bypassed-glue="activeBypassedGlue"
            :highlighted-raw-count="highlightedRawNodeIds.size"
            :inspected-macro-title="inspectedMacroTitle"
            @clear-selection="clearSelection"
            @collapse-all-inline="collapseAllInlineBuffs"
            @navigate-xref="navigateToXref"
            @navigate-ev-ref="navigateToEvRef"
            @return-to-curated="returnToCurated"
          />

          <SequenceView
            v-else
            :title="currentCrumb?.label ?? '蓝图序列'"
            :raw-nodes="activeDisplayNodes"
            :raw-edges="activeDisplayEdges"
            :operator-data="operatorData"
            :eval-context="evalContext"
            :hide-presentation="hidePresentation"
            :equip-id="tier.equipId"
            :equip-stage="tier.equipStage"
            :selected-node-id="selectedNodeId"
            :root-buff-key="activeBuff?.buffKey ?? null"
            :is-curated="isCuratedActive"
            :curation-stats="activeCurationStats"
            @select-node="selectFromSequence"
            @enter-buff="enterBuffSubgraph"
            @open-buff-xref="openBuffXrefFromSequence"
            @navigate-graph="selectGraph"
            @inspect-macro-raw="inspectMacroInRaw"
          />
        </template>
      </main>

      <!-- Right Inspector Drawer -->
      <InspectorDrawer
        :selected-node="selectedComposedNode"
        :inspected-buff-key="inspectedBuffKey"
        :active-buff="activeBuff"
        :operator-data="operatorData"
        :curation="operatorCuration"
        :view-layer="viewLayer"
        :bypassed-glue="activeBypassedGlue"
        :eval-context="evalContext"
        :xref-scroll-token="xrefScrollToken"
        @close="clearSelection"
        @enter-buff="enterBuffSubgraph"
        @navigate-graph="selectGraph"
        @navigate-xref="navigateToXref"
        @navigate-ev-ref="navigateToEvRef"
        @inspect-macro-raw="inspectMacroInRaw"
      />
    </div>
  </div>
</template>

<style scoped>
.app-root {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #13161b;
  overflow: hidden;
}

.workspace-body {
  flex: 1;
  min-height: 0;
  display: flex;
  overflow: hidden;
  position: relative;
}

.center-stage {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: #13161b;
}

.stage-state {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 28px;
  text-align: center;
  color: #94a3b8;
}

.state-icon {
  font-size: 28px;
  color: #f59e0b;
}

.state-title {
  font-size: 15px;
  font-weight: 700;
  color: #e2e8f0;
}

.state-desc {
  font-size: 12.5px;
  color: #64748b;
  max-width: 520px;
  line-height: 1.5;
}

.retry-btn {
  margin-top: 6px;
  background: #2563eb;
  border: 1px solid #3b82f6;
  border-radius: 6px;
  color: #ffffff;
  font-size: 12.5px;
  font-weight: 600;
  padding: 7px 14px;
  cursor: pointer;
}

.retry-btn:hover {
  background: #1d4ed8;
}

.spinner {
  width: 28px;
  height: 28px;
  border: 3px solid #262e3d;
  border-top-color: #3b82f6;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
