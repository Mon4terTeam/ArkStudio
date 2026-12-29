<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch, type CSSProperties } from 'vue'
import { VueFlow, useVueFlow, type Edge, type Node } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import {
  KIND_STYLE_MAP,
  type BuffSubgraph,
  type BuffXrefItem,
  type NodeKind,
  type OperatorData,
} from '../types/blueprint'
import type { ComposedGraph } from '../utils/graphBuilder'
import type { BypassedGlueItem } from '../utils/curationRewriter'
import { withBuffBlackboard, type EvalContext } from '../utils/blackboard'
import { isMarkerBuff } from '../utils/buffXref'
import { layoutComposedGraph, type ElkPoint2D } from '../utils/elkLayout'
import type { CausalChainHighlight } from '../utils/graphTraversal'
import BlueprintNode from './BlueprintNode.vue'
import BuffGroupNode from './BuffGroupNode.vue'
import ElkEdge from './ElkEdge.vue'
import BuffXrefPanel from './BuffXrefPanel.vue'
import ResolvedText from './ResolvedText.vue'

const props = defineProps<{
  composedGraph: ComposedGraph
  operatorData: OperatorData
  evalContext: EvalContext
  causalHighlight: CausalChainHighlight | null
  hasExpandedInline: boolean
  layoutKey: string
  activeBuff: BuffSubgraph | null
  activeBuffXrefs: BuffXrefItem[]
  focusRequest: { nodeId: string; nodeIds?: string[]; seq: number } | null
  inlineAnchor?: { nodeId: string; seq: number } | null
  viewLayer: 'curated' | 'raw'
  hasCuration: boolean
  bypassedGlue: BypassedGlueItem[]
  highlightedRawCount: number
  inspectedMacroTitle: string | null
}>()

const emit = defineEmits<{
  (e: 'clear-selection'): void
  (e: 'collapse-all-inline'): void
  (e: 'navigate-xref', item: BuffXrefItem): void
  (e: 'navigate-ev-ref', evRef: string): void
  (e: 'return-to-curated'): void
}>()

const layoutNodes = shallowRef<Node[]>([])
const layoutEdges = shallowRef<Edge[]>([])
const isLayouting = ref(false)
const showLegend = ref(false)
const showGluePopover = ref(false)
const pendingFitView = ref(false)
let pendingFocusIds: string[] | null = null
let fitFallbackTimer: ReturnType<typeof setTimeout> | null = null
let layoutSeq = 0
let handledFocusSeq = 0
let handledInlineAnchorSeq = 0
let lastTopSig = ''

const { fitView, findNode, onNodesInitialized } = useVueFlow()

const isActiveBuffMarker = computed(() => isMarkerBuff(props.activeBuff))

const activeBuffCtx = computed(() => {
  if (!props.activeBuff) return props.evalContext
  return withBuffBlackboard(
    props.evalContext,
    props.activeBuff.blackboard,
    props.activeBuff.buffKey,
  )
})

function clearFitFallback() {
  if (fitFallbackTimer !== null) {
    clearTimeout(fitFallbackTimer)
    fitFallbackTimer = null
  }
}

function getNodeAbsPos(nodes: Node[], nodeId: string): ElkPoint2D | null {
  const byId = new Map<string, Node>()
  for (const n of nodes) byId.set(n.id, n)
  const target = byId.get(nodeId)
  if (!target) return null
  const stored = target.data?.elkAbsPos as ElkPoint2D | undefined
  if (stored && typeof stored.x === 'number' && typeof stored.y === 'number') {
    return { x: stored.x, y: stored.y }
  }
  let x = target.position.x
  let y = target.position.y
  let curParent = target.parentNode
  while (curParent) {
    const p = byId.get(curParent)
    if (!p) break
    x += p.position.x
    y += p.position.y
    curParent = p.parentNode
  }
  return { x, y }
}

function shiftLayoutResult(nodes: Node[], edges: Edge[], dx: number, dy: number) {
  if (Math.abs(dx) < 0.01 && Math.abs(dy) < 0.01) return
  for (const n of nodes) {
    if (!n.parentNode) {
      n.position = {
        x: Math.round((n.position.x + dx) * 10) / 10,
        y: Math.round((n.position.y + dy) * 10) / 10,
      }
    }
    if (n.data?.elkAbsPos) {
      n.data.elkAbsPos = {
        x: Math.round((n.data.elkAbsPos.x + dx) * 10) / 10,
        y: Math.round((n.data.elkAbsPos.y + dy) * 10) / 10,
      }
    }
  }
  for (const e of edges) {
    if (!e.data) continue
    if (Array.isArray(e.data.elkPoints)) {
      e.data.elkPoints = (e.data.elkPoints as ElkPoint2D[]).map((p) => ({
        x: Math.round((p.x + dx) * 10) / 10,
        y: Math.round((p.y + dy) * 10) / 10,
      }))
    }
    if (e.data.elkSourcePos) {
      e.data.elkSourcePos = {
        x: Math.round((e.data.elkSourcePos.x + dx) * 10) / 10,
        y: Math.round((e.data.elkSourcePos.y + dy) * 10) / 10,
      }
    }
    if (e.data.elkTargetPos) {
      e.data.elkTargetPos = {
        x: Math.round((e.data.elkTargetPos.x + dx) * 10) / 10,
        y: Math.round((e.data.elkTargetPos.y + dy) * 10) / 10,
      }
    }
  }
}

function focusTargetNodes(nodeIds: string[]): boolean {
  const existing = nodeIds.filter((id) => layoutNodes.value.some((n) => n.id === id))
  if (existing.length === 0) return false
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      fitView({
        nodes: existing,
        padding: existing.length > 1 ? 0.28 : 0.65,
        duration: 380,
        maxZoom: 1.15,
        minZoom: 0.35,
      })
    })
  })
  return true
}

function consumePendingCamera() {
  if (isLayouting.value || layoutNodes.value.length === 0) return
  if (pendingFocusIds && pendingFocusIds.length > 0) {
    const ids = pendingFocusIds
    pendingFocusIds = null
    pendingFitView.value = false
    clearFitFallback()
    focusTargetNodes(ids)
    return
  }
  if (pendingFitView.value) {
    pendingFitView.value = false
    clearFitFallback()
    requestAnimationFrame(() => {
      fitView({ padding: 0.16, duration: 240, maxZoom: 1.05 })
    })
  }
}

onNodesInitialized(() => {
  consumePendingCamera()
})

onBeforeUnmount(() => {
  clearFitFallback()
})

async function runLayout(
  autoFit: boolean,
  inlineAnchorInfo: { nodeId: string; oldPos: ElkPoint2D } | null = null,
) {
  const seq = ++layoutSeq
  clearFitFallback()

  if (props.composedGraph.items.length === 0) {
    layoutNodes.value = []
    layoutEdges.value = []
    pendingFitView.value = false
    pendingFocusIds = null
    isLayouting.value = false
    return
  }

  isLayouting.value = true
  try {
    const res = await layoutComposedGraph(
      props.composedGraph,
      props.operatorData,
      props.evalContext,
    )
    if (seq !== layoutSeq) return

    // Preserve exact canvas/screen position of the Buff node toggled in-place
    if (inlineAnchorInfo) {
      const newPos =
        getNodeAbsPos(res.nodes, inlineAnchorInfo.nodeId) ??
        getNodeAbsPos(res.nodes, `grp__${inlineAnchorInfo.nodeId}`)
      if (newPos) {
        const dx = inlineAnchorInfo.oldPos.x - newPos.x
        const dy = inlineAnchorInfo.oldPos.y - newPos.y
        shiftLayoutResult(res.nodes, res.edges, dx, dy)
      }
    }

    const req = props.focusRequest
    const targetIds = req ? (req.nodeIds && req.nodeIds.length > 0 ? req.nodeIds : [req.nodeId]) : []
    if (req && req.seq !== handledFocusSeq && targetIds.some((id) => res.nodes.some((n) => n.id === id))) {
      handledFocusSeq = req.seq
      pendingFocusIds = targetIds
      pendingFitView.value = false
    } else if (autoFit) {
      pendingFocusIds = null
      pendingFitView.value = true
    } else {
      pendingFocusIds = null
      pendingFitView.value = false
    }

    layoutNodes.value = res.nodes
    layoutEdges.value = res.edges
  } finally {
    if (seq === layoutSeq) {
      isLayouting.value = false
      if (pendingFitView.value || (pendingFocusIds && pendingFocusIds.length > 0)) {
        await nextTick()
        fitFallbackTimer = setTimeout(() => {
          consumePendingCamera()
        }, 95)
      }
    }
  }
}

// Re-run ELK layout when graph structure or layoutKey changes (including equipScope node swaps!)
watch(
  () => [props.composedGraph, props.layoutKey] as const,
  ([newGraph, newKey], oldVal) => {
    const prevKey = oldVal?.[1]
    const topSig = newGraph.items
      .filter((i) => !i.isGroup && !i.parentId)
      .map((i) => i.id)
      .join(',')

    let anchorInfo: { nodeId: string; oldPos: ElkPoint2D } | null = null
    if (
      props.inlineAnchor &&
      props.inlineAnchor.seq !== handledInlineAnchorSeq &&
      prevKey === newKey
    ) {
      handledInlineAnchorSeq = props.inlineAnchor.seq
      const liveNode = findNode(props.inlineAnchor.nodeId)
      const oldPos = liveNode?.computedPosition
        ? { x: liveNode.computedPosition.x, y: liveNode.computedPosition.y }
        : getNodeAbsPos(layoutNodes.value, props.inlineAnchor.nodeId)
      if (oldPos) {
        anchorInfo = { nodeId: props.inlineAnchor.nodeId, oldPos }
      }
    }

    const isInlineToggle = Boolean(anchorInfo)
    const shouldAutoFit =
      !isInlineToggle && (prevKey !== newKey || (lastTopSig !== '' && topSig !== lastTopSig))
    lastTopSig = topSig
    runLayout(shouldAutoFit, anchorInfo)
  },
  { immediate: true },
)

// Focus a node (or set of macro member nodes) directly if already in the current canvas
watch(
  () => props.focusRequest?.seq,
  async () => {
    const req = props.focusRequest
    if (!req || req.seq === handledFocusSeq) return
    await nextTick()
    if (isLayouting.value || req.seq === handledFocusSeq) return
    const targetIds = req.nodeIds && req.nodeIds.length > 0 ? req.nodeIds : [req.nodeId]
    if (focusTargetNodes(targetIds)) {
      handledFocusSeq = req.seq
    }
  },
)

// Apply reactive causal-chain dimming to edges without re-running ELK layout
const displayEdges = computed<Edge[]>(() => {
  const hl = props.causalHighlight
  if (!hl) return layoutEdges.value
  return layoutEdges.value.map((edge): Edge => {
    const inChain = hl.highlightedEdgeIds.has(edge.id)
    const baseStyle = (typeof edge.style === 'object' && edge.style ? edge.style : {}) as CSSProperties
    const baseStrokeWidth = Number(baseStyle.strokeWidth ?? 2)
    const baseLabelStyle = (edge.labelStyle ?? {}) as CSSProperties
    const baseLabelBgStyle = (edge.labelBgStyle ?? {}) as CSSProperties
    return {
      ...edge,
      animated: inChain ? true : edge.animated,
      style: {
        ...baseStyle,
        opacity: inChain ? 1 : 0.14,
        strokeWidth: inChain ? baseStrokeWidth + 0.8 : baseStrokeWidth,
      },
      labelStyle: {
        ...baseLabelStyle,
        opacity: inChain ? 1 : 0.14,
      },
      labelBgStyle: {
        ...baseLabelBgStyle,
        opacity: inChain ? 0.96 : 0.12,
      },
    }
  })
})

function onPaneClick() {
  emit('clear-selection')
}

function doFitView() {
  fitView({ padding: 0.16, duration: 240, maxZoom: 1.05 })
}

function minimapNodeColor(n: Node): string {
  if (n.type === 'buffGroup') return 'rgba(234, 88, 12, 0.35)'
  const kind = n.data?.composed?.node?.kind as NodeKind | undefined
  if (kind && KIND_STYLE_MAP[kind]) {
    return KIND_STYLE_MAP[kind].headerColor
  }
  return '#475569'
}

const kindLegend = Object.values(KIND_STYLE_MAP)
</script>

<template>
  <div class="canvas-shell">
    <div v-if="composedGraph.items.length === 0" class="canvas-empty-wrap">
      <!-- Dedicated Marker / Empty Buff Reverse-Lookup Card -->
      <div
        v-if="activeBuff && (isActiveBuffMarker || activeBuffXrefs.length > 0)"
        class="marker-center-card"
      >
        <div class="mcc-header" :class="{ 'is-marker': isActiveBuffMarker }">
          <div class="mcc-badges">
            <span class="mcc-pill" :class="isActiveBuffMarker ? 'pill-cyan' : 'pill-orange'">
              {{ isActiveBuffMarker ? '标记 Buff' : '纯属性 Buff' }}
            </span>
            <code class="mcc-key">{{ activeBuff.buffKey }}</code>
            <span v-if="activeBuff.overrideType" class="mcc-meta">{{ activeBuff.overrideType }}</span>
            <span v-if="activeBuff.lifeTime !== undefined" class="mcc-meta">
              时长 {{ activeBuff.lifeTime < 0 ? '无限 (-1)' : `${activeBuff.lifeTime}s` }}
            </span>
          </div>
          <h3 class="mcc-title">{{ activeBuff.title }}</h3>
          <p class="mcc-desc">
            {{
              isActiveBuffMarker
                ? '该 Buff 不包含内部触发事件，仅用于作为状态标记或计数凭证。以下列出本干员全部施加、判定与移除入口，点击即可定位到对应蓝图节点：'
                : '该 Buff 不包含内部触发事件，以下展示其属性修饰及全干员引用入口，点击任一反查项即可定位到对应蓝图节点：'
            }}
          </p>
        </div>

        <div
          v-if="
            (activeBuff.attributes?.length ?? 0) > 0 ||
            (activeBuff.abnormalFlags?.length ?? 0) > 0 ||
            (activeBuff.abnormalImmunes?.length ?? 0) > 0
          "
          class="mcc-attrs-bar"
        >
          <span
            v-for="(attr, i) in activeBuff.attributes ?? []"
            :key="`ma-${i}`"
            class="mcc-attr-chip"
          >
            <ResolvedText :text="attr" :ctx="activeBuffCtx" />
          </span>
          <span
            v-for="fl in activeBuff.abnormalFlags ?? []"
            :key="`mf-${fl}`"
            class="mcc-flag-chip"
          >
            异常: {{ fl }}
          </span>
          <span
            v-for="im in activeBuff.abnormalImmunes ?? []"
            :key="`mi-${im}`"
            class="mcc-imm-chip"
          >
            免疫: {{ im }}
          </span>
        </div>

        <div class="mcc-body">
          <BuffXrefPanel
            :buff-key="activeBuff.buffKey"
            :buff-subgraph="activeBuff"
            :xrefs="activeBuffXrefs"
            :eval-context="activeBuffCtx"
            @navigate-xref="(item) => emit('navigate-xref', item)"
          />
        </div>
      </div>

      <div v-else class="canvas-empty">
        <div class="ce-title">当前子图暂无可展示节点</div>
        <div class="ce-sub">
          若开启了「隐藏特效/音效」，可尝试关闭去噪开关查看纯表现节点；或该 Buff 为纯属性修饰型 Buff。
        </div>
      </div>
    </div>

    <VueFlow
      v-show="composedGraph.items.length > 0"
      :nodes="layoutNodes"
      :edges="displayEdges"
      :min-zoom="0.18"
      :max-zoom="2.2"
      :nodes-connectable="false"
      :elements-selectable="false"
      class="ue-flow"
      @pane-click="onPaneClick"
    >
      <template #node-blueprint="nodeProps">
        <BlueprintNode :id="nodeProps.id" :data="nodeProps.data" />
      </template>
      <template #node-buffGroup="nodeProps">
        <BuffGroupNode :id="nodeProps.id" :data="nodeProps.data" />
      </template>
      <template #edge-elk="edgeProps">
        <ElkEdge v-bind="edgeProps" />
      </template>
      <Background pattern-color="#232834" :gap="22" :size="1.6" />
      <Controls position="bottom-left" :show-interactive="false" />
      <MiniMap
        position="bottom-right"
        :node-color="minimapNodeColor"
        :mask-color="'rgba(10, 13, 18, 0.72)'"
        pannable
        zoomable
      />
    </VueFlow>

    <!-- Floating Canvas Utility Controls -->
    <div v-if="composedGraph.items.length > 0" class="canvas-hud-top">
      <button type="button" class="hud-btn" title="自适应画布视角" @click="doFitView">
        ⊞ 适应画布
      </button>
      <button type="button" class="hud-btn" title="重新执行 ELK 分层排版" @click="runLayout(true)">
        ↻ 重排
      </button>
      <button
        v-if="viewLayer === 'raw' && highlightedRawCount > 0"
        type="button"
        class="hud-btn hud-btn-macro-back"
        :title="`正在原始 AST 中透视整理节点《${inspectedMacroTitle ?? ''}》的全部 ${highlightedRawCount} 个原始成员节点`"
        @click="emit('return-to-curated')"
      >
        ◈ 透视成员 ({{ highlightedRawCount }} 节点) · ← 返回 AI 整理
      </button>
      <button
        v-else-if="viewLayer === 'curated' && bypassedGlue.length > 0"
        type="button"
        class="hud-btn hud-btn-glue"
        :class="{ 'is-active': showGluePopover }"
        title="查看当前子图已透明绕过的胶水外壳节点"
        @click="showGluePopover = !showGluePopover"
      >
        ⊘ 已透传 {{ bypassedGlue.length }} 个胶水节点
      </button>
      <button
        v-if="hasExpandedInline"
        type="button"
        class="hud-btn hud-btn-warn"
        title="收起全部原位展开的 Buff 子图"
        @click="emit('collapse-all-inline')"
      >
        ⊟ 全部收起 Buff
      </button>
      <button
        v-if="causalHighlight"
        type="button"
        class="hud-btn hud-btn-clear"
        @click="emit('clear-selection')"
      >
        ✕ 清除因果链高亮 ({{ causalHighlight.upstreamNodeIds.size }}上游 / {{ causalHighlight.downstreamNodeIds.size }}下游)
      </button>
      <button
        type="button"
        class="hud-btn"
        :class="{ 'is-active': showLegend }"
        @click="showLegend = !showLegend"
      >
        ? 图例
      </button>
    </div>

    <!-- Bypassed Glue Popover -->
    <div v-if="showGluePopover && viewLayer === 'curated' && bypassedGlue.length > 0" class="glue-popover">
      <div class="glue-pop-head">
        <span>已透传胶水节点 ({{ bypassedGlue.length }})</span>
        <button type="button" class="glue-pop-close" @click="showGluePopover = false">✕</button>
      </div>
      <div class="glue-pop-list">
        <button
          v-for="item in bypassedGlue"
          :key="item.nodeId"
          type="button"
          class="glue-pop-item"
          :title="`点击在原始 AST 中定位 ${item.ref}`"
          @click="
            showGluePopover = false;
            emit('navigate-ev-ref', item.ref)
          "
        >
          <div class="gpi-top">
            <span class="gpi-title">{{ item.node.title }}</span>
            <span class="gpi-cls">{{ item.node.className }}</span>
          </div>
          <div class="gpi-reason">{{ item.reason }}</div>
        </button>
      </div>
    </div>

    <!-- Legend Popover -->
    <div v-if="showLegend" class="legend-card">
      <div class="legend-section">
        <div class="legend-title">节点类型 (UE 蓝图色标)</div>
        <div class="legend-grid">
          <div v-for="k in kindLegend" :key="k.kind" class="legend-item">
            <span class="legend-swatch" :style="{ background: k.headerColor }" />
            <span>{{ k.label }}</span>
          </div>
        </div>
      </div>

      <div class="legend-section">
        <div class="legend-title">连线类型</div>
        <div class="legend-edges">
          <div class="le-row">
            <span class="le-line le-exec" />
            <span><code>exec</code> 执行控制流</span>
          </div>
          <div class="le-row">
            <span class="le-line le-data" />
            <span><code>data</code> 数据/黑板流</span>
          </div>
          <div class="le-row">
            <span class="le-line le-scope" />
            <span><code>scope</code> Buff / 作用域</span>
          </div>
          <div class="le-row">
            <span class="le-line le-modifier" />
            <span><code>modifier</code> 数值/模组修饰</span>
          </div>
          <div class="le-row">
            <span class="le-line le-state" />
            <span><code>state:*</code> AI 整理状态因果边（打标/消耗/触发/强化/切形态/数据流）</span>
          </div>
        </div>
      </div>

      <div class="legend-tip">
        单击节点高亮完整上下游因果链 · 双击整理节点透视原始节点 · 双击 Buff 节点进入子图 · 空白处点击清除高亮
      </div>
    </div>

    <div v-if="isLayouting" class="layout-badge">ELK 排版中...</div>
  </div>
</template>

<style scoped>
.canvas-shell {
  position: relative;
  flex: 1;
  width: 100%;
  height: 100%;
  background: #13161b;
  overflow: hidden;
}

.ue-flow {
  width: 100%;
  height: 100%;
  background: #13161b;
}

.canvas-empty-wrap {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px 24px;
  overflow-y: auto;
  background: radial-gradient(circle at 50% 25%, rgba(8, 51, 68, 0.25), #13161b 65%);
}

.marker-center-card {
  width: 100%;
  max-width: 680px;
  max-height: 100%;
  display: flex;
  flex-direction: column;
  background: rgba(20, 25, 34, 0.96);
  border: 1px solid rgba(34, 211, 238, 0.45);
  border-radius: 12px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.55), 0 0 0 1px rgba(34, 211, 238, 0.14);
  overflow: hidden;
}

.mcc-header {
  padding: 16px 18px 14px;
  background: linear-gradient(135deg, rgba(194, 65, 12, 0.28) 0%, rgba(15, 23, 42, 0.72) 100%);
  border-bottom: 1px solid #263042;
}

.mcc-header.is-marker {
  background: linear-gradient(135deg, rgba(8, 145, 178, 0.3) 0%, rgba(15, 23, 42, 0.78) 100%);
  border-bottom-color: rgba(34, 211, 238, 0.32);
}

.mcc-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}

.mcc-pill {
  font-size: 10.5px;
  font-weight: 800;
  padding: 2px 8px;
  border-radius: 4px;
}

.pill-cyan {
  background: rgba(6, 182, 212, 0.28);
  border: 1px solid rgba(34, 211, 238, 0.7);
  color: #a5f3fc;
}

.pill-orange {
  background: rgba(234, 88, 12, 0.3);
  border: 1px solid rgba(251, 146, 60, 0.65);
  color: #fed7aa;
}

.mcc-key {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #e0f2fe;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid #334155;
  padding: 1.5px 7px;
  border-radius: 4px;
}

.mcc-meta {
  font-size: 10.5px;
  color: #94a3b8;
  background: rgba(15, 23, 42, 0.65);
  padding: 1.5px 6px;
  border-radius: 4px;
}

.mcc-title {
  margin: 0;
  font-size: 16px;
  font-weight: 800;
  color: #f8fafc;
}

.mcc-desc {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.55;
  color: #cbd5e1;
}

.mcc-attrs-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 18px;
  background: rgba(15, 23, 42, 0.6);
  border-bottom: 1px solid #232c3d;
}

.mcc-attr-chip {
  font-size: 11.5px;
  color: #fde68a;
  background: rgba(202, 138, 4, 0.16);
  border: 1px solid rgba(250, 204, 21, 0.35);
  padding: 2px 8px;
  border-radius: 4px;
}

.mcc-flag-chip {
  font-size: 11px;
  color: #fca5a5;
  background: rgba(153, 27, 27, 0.25);
  border: 1px solid rgba(239, 68, 68, 0.4);
  padding: 2px 8px;
  border-radius: 4px;
}

.mcc-imm-chip {
  font-size: 11px;
  color: #6ee7b7;
  background: rgba(6, 95, 70, 0.25);
  border: 1px solid rgba(16, 185, 129, 0.4);
  padding: 2px 8px;
  border-radius: 4px;
}

.mcc-body {
  padding: 14px 18px 18px;
  overflow-y: auto;
}

.canvas-empty {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: #94a3b8;
  padding: 24px;
  text-align: center;
}

.ce-title {
  font-size: 15px;
  font-weight: 700;
  color: #cbd5e1;
}

.ce-sub {
  font-size: 12.5px;
  color: #64748b;
  max-width: 440px;
}

.canvas-hud-top {
  position: absolute;
  top: 12px;
  left: 12px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  z-index: 15;
}

.hud-btn {
  background: rgba(20, 25, 34, 0.9);
  border: 1px solid #334155;
  border-radius: 6px;
  color: #cbd5e1;
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 10px;
  cursor: pointer;
  backdrop-filter: blur(6px);
  transition: all 0.14s ease;
}

.hud-btn:hover {
  background: #1e293b;
  border-color: #60a5fa;
  color: #ffffff;
}

.hud-btn.is-active {
  background: rgba(37, 99, 235, 0.25);
  border-color: #3b82f6;
  color: #93c5fd;
}

.hud-btn-warn {
  border-color: rgba(251, 146, 60, 0.5);
  color: #fdba74;
}

.hud-btn-clear {
  border-color: rgba(56, 189, 248, 0.55);
  color: #7dd3fc;
  background: rgba(8, 47, 73, 0.85);
}

.hud-btn-macro-back {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.34), rgba(55, 48, 163, 0.38));
  border-color: rgba(45, 212, 191, 0.65);
  color: #ccfbf1;
}

.hud-btn-macro-back:hover {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.54), rgba(55, 48, 163, 0.55));
  border-color: #5eead4;
  color: #ffffff;
}

.hud-btn-glue {
  border-color: rgba(148, 163, 184, 0.42);
  color: #cbd5e1;
}

.glue-popover {
  position: absolute;
  top: 48px;
  left: 12px;
  width: 340px;
  max-height: 360px;
  background: rgba(18, 22, 30, 0.97);
  border: 1px solid #334155;
  border-radius: 8px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.62);
  z-index: 22;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.glue-pop-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 11px;
  border-bottom: 1px solid #262e3d;
  font-size: 11.5px;
  font-weight: 700;
  color: #cbd5e1;
  background: #141922;
}

.glue-pop-close {
  border: none;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  font-size: 12px;
}

.glue-pop-close:hover {
  color: #ffffff;
}

.glue-pop-list {
  overflow-y: auto;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.glue-pop-item {
  width: 100%;
  text-align: left;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid #262e3d;
  border-radius: 5px;
  padding: 6px 8px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.glue-pop-item:hover {
  border-color: #60a5fa;
  background: rgba(30, 58, 138, 0.25);
}

.gpi-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.gpi-title {
  font-size: 11.5px;
  font-weight: 700;
  color: #e2e8f0;
}

.gpi-cls {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 9.5px;
  color: #94a3b8;
  background: rgba(51, 65, 85, 0.45);
  padding: 0.5px 4px;
  border-radius: 3px;
}

.gpi-reason {
  margin-top: 3px;
  font-size: 11px;
  color: #94a3b8;
  line-height: 1.4;
}

.le-state {
  border-top: 2.5px dashed #22d3ee;
}

.legend-card {
  position: absolute;
  top: 48px;
  left: 12px;
  width: 280px;
  background: rgba(18, 22, 30, 0.96);
  border: 1px solid #334155;
  border-radius: 8px;
  padding: 12px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.6);
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 11.5px;
  color: #cbd5e1;
}

.legend-title {
  font-size: 10.5px;
  font-weight: 700;
  color: #94a3b8;
  margin-bottom: 6px;
}

.legend-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 5px 8px;
}

.legend-item {
  display: flex;
  align-items: center;
  gap: 6px;
}

.legend-swatch {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  flex-shrink: 0;
}

.legend-edges {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.le-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.le-line {
  width: 26px;
  height: 0;
  flex-shrink: 0;
}

.le-exec {
  border-top: 2.5px solid #e2e8f0;
}

.le-data {
  border-top: 2px dashed #22d3ee;
}

.le-scope {
  border-top: 2px dashed #fb923c;
}

.le-modifier {
  border-top: 2px dashed #facc15;
}

.legend-tip {
  padding-top: 6px;
  border-top: 1px solid #262e3d;
  font-size: 10.5px;
  color: #64748b;
  line-height: 1.45;
}

.layout-badge {
  position: absolute;
  top: 12px;
  right: 14px;
  background: rgba(15, 23, 42, 0.88);
  border: 1px solid #334155;
  color: #93c5fd;
  font-size: 11px;
  padding: 4px 9px;
  border-radius: 5px;
  z-index: 20;
}
</style>
