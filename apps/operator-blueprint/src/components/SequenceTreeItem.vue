<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { KIND_STYLE_MAP, type BlueprintNodeData, type EdgeType, type OperatorData } from '../types/blueprint'
import {
  MACRO_ROLE_META,
  STATE_EDGE_KIND_META,
  type MacroRole,
  type StateEdgeKind,
} from '../types/curation'
import { resolveNodeEvalContext, type EvalContext } from '../utils/blackboard'
import { getBuffXrefCount, isMarkerBuff } from '../utils/buffXref'
import ResolvedText from './ResolvedText.vue'

export interface SequenceTreeNode {
  key: string
  node: BlueprintNodeData
  edgeLabel?: string | null
  edgeType?: EdgeType
  isCycleRef?: boolean
  ownerBuffKey?: string
  children: SequenceTreeNode[]
  buffChildren?: SequenceTreeNode[]
  buffCycleBlocked?: boolean
}

const props = defineProps<{
  item: SequenceTreeNode
  depth: number
  operatorData: OperatorData
  evalContext: EvalContext
  selectedNodeId: string | null
  expandSignal: { version: number; expand: boolean }
}>()

const emit = defineEmits<{
  (e: 'select-node', node: BlueprintNodeData, ownerBuffKey?: string): void
  (e: 'enter-buff', buffKey: string): void
  (e: 'open-buff-xref', node: BlueprintNodeData, buffKey: string, ownerBuffKey?: string): void
  (e: 'navigate-graph', graphId: string): void
  (e: 'inspect-macro-raw', node: BlueprintNodeData): void
}>()

const expanded = ref(true)
const buffExpanded = ref(false)

watch(
  () => props.expandSignal.version,
  () => {
    expanded.value = props.expandSignal.expand
    buffExpanded.value = props.expandSignal.expand
  },
)

const isMacro = computed(() => Boolean(props.item.node.isMacro || props.item.node.kind === 'macro'))
const macroMemberCount = computed(() => props.item.node.macroMemberNodes?.length ?? 0)
const macroRoleMeta = computed(() => {
  const r = (props.item.node.macroRole ?? props.item.node.keptRole) as MacroRole | undefined
  if (!r) return null
  return MACRO_ROLE_META[r] ?? null
})
const isStateEdge = computed(() => Boolean(props.item.edgeType?.startsWith('state:')))
const stateEdgeMeta = computed(() => {
  if (!isStateEdge.value || !props.item.edgeType) return null
  const k = props.item.edgeType.slice(6) as StateEdgeKind
  return STATE_EDGE_KIND_META[k] ?? STATE_EDGE_KIND_META.dataflow
})

const kindStyle = computed(() => {
  if (isMacro.value) return KIND_STYLE_MAP.macro
  return KIND_STYLE_MAP[props.item.node.kind] ?? KIND_STYLE_MAP.action
})

const effectiveCtx = computed(() =>
  resolveNodeEvalContext(
    props.evalContext,
    props.item.node,
    props.operatorData,
    props.item.ownerBuffKey,
  ),
)

const hasChildren = computed(() => props.item.children.length > 0)
const hasBuffSub = computed(() =>
  Boolean(props.item.node.buffKey && props.operatorData.buffSubgraphs?.[props.item.node.buffKey]),
)
const buffObj = computed(() =>
  props.item.node.buffKey ? props.operatorData.buffSubgraphs?.[props.item.node.buffKey] ?? null : null,
)
const isMarker = computed(
  () => props.item.node.kind === 'buff' && isMarkerBuff(buffObj.value),
)
const xrefCount = computed(() =>
  props.item.node.buffKey ? getBuffXrefCount(props.operatorData, props.item.node.buffKey) : 0,
)
const isEquipOnly = computed(() => props.item.node.equipScope?.mode === 'equip_only')
const equipBadgeLabel = computed(() =>
  (props.item.node.equipScope?.talentIndex ?? 0) >= 0 ? '模组替换' : '模组新增',
)
const isSelected = computed(() => props.selectedNodeId === props.item.node.id)
</script>

<template>
  <div class="seq-item" :style="{ '--depth': depth }">
    <div
      class="seq-row"
      :class="{
        'is-selected': isSelected,
        'is-cycle': item.isCycleRef,
        'is-equip-only': isEquipOnly,
        'is-macro': isMacro,
      }"
      @click="emit('select-node', item.node, item.ownerBuffKey)"
    >
      <!-- Expand toggle -->
      <button
        v-if="hasChildren"
        type="button"
        class="seq-toggle"
        @click.stop="expanded = !expanded"
      >
        {{ expanded ? '▾' : '▸' }}
      </button>
      <span v-else class="seq-leaf-dot">•</span>

      <!-- Incoming Edge Label -->
      <span
        v-if="item.edgeLabel || item.edgeType"
        class="seq-edge-pill"
        :class="isStateEdge ? 'edge-state' : `edge-${item.edgeType ?? 'exec'}`"
        :style="
          stateEdgeMeta
            ? {
                color: stateEdgeMeta.labelColor,
                background: stateEdgeMeta.labelBg,
                borderColor: stateEdgeMeta.labelBorder,
              }
            : undefined
        "
      >
        <template v-if="stateEdgeMeta">
          ◈ {{ stateEdgeMeta.label }}<template v-if="item.edgeLabel"> · {{ item.edgeLabel }}</template>
        </template>
        <template v-else>{{ item.edgeLabel || item.edgeType }}</template>
      </span>

      <!-- Kind Pill -->
      <span
        class="seq-kind-pill"
        :style="{ background: isMacro ? kindStyle.headerGradient : kindStyle.headerColor }"
      >
        {{ isMacro ? `◈ AI 整理 · ${macroMemberCount}` : kindStyle.label }}
      </span>

      <span
        v-if="macroRoleMeta"
        class="seq-role-pill"
        :style="{
          color: macroRoleMeta.color,
          background: macroRoleMeta.bg,
          borderColor: macroRoleMeta.border,
        }"
      >
        {{ macroRoleMeta.label }}
      </span>

      <span v-if="isMarker" class="seq-marker-pill">标记 Buff</span>
      <span v-if="isEquipOnly" class="seq-equip-pill">✦ {{ equipBadgeLabel }}</span>

      <!-- Title & ClassName -->
      <span class="seq-title">{{ item.node.title }}</span>
      <span v-if="item.node.className" class="seq-class">{{ item.node.className }}</span>

      <span v-if="item.isCycleRef" class="seq-cycle-tag">↩ 已引用节点</span>

      <!-- Inline Summary & Pins -->
      <div class="seq-detail-inline">
        <span v-if="item.node.summary" class="seq-summary">
          <ResolvedText :text="item.node.summary" :ctx="effectiveCtx" />
        </span>

        <span
          v-for="(expr, idx) in item.node.macroBbHighlights ?? []"
          :key="`mbb-${idx}`"
          class="seq-pin-chip seq-mbb-chip"
        >
          <ResolvedText :text="expr" :ctx="effectiveCtx" />
        </span>

        <span
          v-for="(pin, idx) in item.node.pins ?? []"
          :key="idx"
          class="seq-pin-chip"
        >
          <span class="sp-k">{{ pin.label }}:</span>
          <ResolvedText :text="pin.value" :ctx="effectiveCtx" />
        </span>
      </div>

      <!-- Quick Buttons -->
      <div class="seq-row-actions">
        <button
          v-if="isMacro"
          type="button"
          class="seq-mini-btn seq-macro-peek-btn"
          title="切换到原始 AST 画布高亮本宏的全部成员节点"
          @click.stop="emit('inspect-macro-raw', item.node)"
        >
          ◈ 透视原始 ({{ macroMemberCount }})
        </button>
        <button
          v-if="hasBuffSub && item.node.buffKey && !isMarker"
          type="button"
          class="seq-mini-btn seq-buff-btn"
          :disabled="item.buffCycleBlocked"
          @click.stop="buffExpanded = !buffExpanded"
        >
          {{ item.buffCycleBlocked ? 'Buff循环' : buffExpanded ? '▾ 收起Buff' : '▸ 展开Buff' }}
        </button>
        <button
          v-if="item.node.buffKey && (isMarker || xrefCount > 0)"
          type="button"
          class="seq-mini-btn seq-xref-btn"
          @click.stop="emit('open-buff-xref', item.node, item.node.buffKey, item.ownerBuffKey)"
        >
          反查 ({{ xrefCount }})
        </button>
        <button
          v-if="hasBuffSub && item.node.buffKey"
          type="button"
          class="seq-mini-btn seq-enter-btn"
          @click.stop="emit('enter-buff', item.node.buffKey)"
        >
          进入子图 →
        </button>
        <button
          v-if="item.node.targetGraphId"
          type="button"
          class="seq-mini-btn seq-enter-btn"
          @click.stop="emit('navigate-graph', item.node.targetGraphId)"
        >
          进入子图 →
        </button>
      </div>
    </div>

    <!-- Collapsible Inline Buff Subtree -->
    <div v-if="buffExpanded && buffObj" class="seq-buff-box">
      <div class="seq-buff-head">
        <span class="sb-tag">BUFF 内部</span>
        <span class="sb-key">{{ buffObj.buffKey }}</span>
        <span v-if="buffObj.overrideType" class="sb-meta">{{ buffObj.overrideType }}</span>
        <span
          v-for="(attr, i) in buffObj.attributes ?? []"
          :key="i"
          class="sb-attr"
        >
          <ResolvedText :text="attr" :ctx="effectiveCtx" />
        </span>
      </div>

      <div v-if="item.buffChildren && item.buffChildren.length > 0" class="seq-children">
        <SequenceTreeItem
          v-for="bChild in item.buffChildren"
          :key="bChild.key"
          :item="bChild"
          :depth="depth + 1"
          :operator-data="operatorData"
          :eval-context="evalContext"
          :selected-node-id="selectedNodeId"
          :expand-signal="expandSignal"
          @select-node="(n, bk) => emit('select-node', n, bk)"
          @enter-buff="(bk) => emit('enter-buff', bk)"
          @open-buff-xref="(n, bk, obk) => emit('open-buff-xref', n, bk, obk)"
          @navigate-graph="(gid) => emit('navigate-graph', gid)"
          @inspect-macro-raw="(n) => emit('inspect-macro-raw', n)"
        />
      </div>
      <div v-else class="seq-buff-empty">（无内部触发事件）</div>
    </div>

    <!-- Downstream Children -->
    <div v-if="hasChildren && expanded" class="seq-children">
      <SequenceTreeItem
        v-for="child in item.children"
        :key="child.key"
        :item="child"
        :depth="depth + 1"
        :operator-data="operatorData"
        :eval-context="evalContext"
        :selected-node-id="selectedNodeId"
        :expand-signal="expandSignal"
        @select-node="(n, bk) => emit('select-node', n, bk)"
        @enter-buff="(bk) => emit('enter-buff', bk)"
        @open-buff-xref="(n, bk, obk) => emit('open-buff-xref', n, bk, obk)"
        @navigate-graph="(gid) => emit('navigate-graph', gid)"
        @inspect-macro-raw="(n) => emit('inspect-macro-raw', n)"
      />
    </div>
  </div>
</template>

<style scoped>
.seq-item {
  position: relative;
}

.seq-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 10px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: rgba(22, 27, 36, 0.72);
  margin-bottom: 4px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.seq-row:hover {
  background: rgba(30, 41, 59, 0.9);
  border-color: rgba(100, 116, 139, 0.45);
}

.seq-row.is-selected {
  background: rgba(37, 99, 235, 0.2);
  border-color: #60a5fa;
}

.seq-row.is-cycle {
  opacity: 0.72;
  border-style: dashed;
}

.seq-row.is-equip-only {
  border-color: rgba(250, 204, 21, 0.55);
  background: rgba(113, 63, 18, 0.14);
}

.seq-row.is-macro {
  border-color: rgba(45, 212, 191, 0.45);
  background: linear-gradient(90deg, rgba(13, 148, 136, 0.12) 0%, rgba(22, 27, 36, 0.85) 60%);
}

.seq-edge-pill.edge-state {
  border: 1px dashed currentColor;
}

.seq-role-pill {
  font-size: 9.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.seq-mbb-chip {
  border-color: rgba(45, 212, 191, 0.38);
  color: #ccfbf1;
}

.seq-macro-peek-btn {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.28), rgba(55, 48, 163, 0.34));
  border-color: rgba(45, 212, 191, 0.55);
  color: #99f6e4;
}

.seq-macro-peek-btn:hover {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.48), rgba(55, 48, 163, 0.52));
  color: #ffffff;
}

.seq-toggle {
  width: 20px;
  height: 20px;
  border: none;
  background: rgba(51, 65, 85, 0.55);
  color: #cbd5e1;
  border-radius: 4px;
  cursor: pointer;
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.seq-toggle:hover {
  background: #475569;
  color: #ffffff;
}

.seq-leaf-dot {
  width: 20px;
  text-align: center;
  color: #475569;
  flex-shrink: 0;
}

.seq-edge-pill {
  font-size: 10.5px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.seq-edge-pill.edge-exec {
  background: rgba(226, 232, 240, 0.14);
  color: #f1f5f9;
  border: 1px solid rgba(148, 163, 184, 0.35);
}

.seq-edge-pill.edge-data {
  background: rgba(34, 211, 238, 0.14);
  color: #67e8f9;
  border: 1px solid rgba(34, 211, 238, 0.35);
}

.seq-edge-pill.edge-scope {
  background: rgba(251, 146, 60, 0.16);
  color: #fdba74;
  border: 1px solid rgba(251, 146, 60, 0.4);
}

.seq-edge-pill.edge-modifier {
  background: rgba(250, 204, 21, 0.15);
  color: #fde047;
  border: 1px solid rgba(250, 204, 21, 0.4);
}

.seq-kind-pill {
  font-size: 10px;
  font-weight: 700;
  color: #ffffff;
  padding: 1.5px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.seq-marker-pill {
  font-size: 9.5px;
  font-weight: 800;
  color: #67e8f9;
  background: rgba(8, 51, 68, 0.85);
  border: 1px solid rgba(34, 211, 238, 0.6);
  padding: 1px 5px;
  border-radius: 4px;
  flex-shrink: 0;
}

.seq-equip-pill {
  font-size: 9.5px;
  font-weight: 800;
  color: #1c1917;
  background: linear-gradient(135deg, #eab308, #ca8a04);
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.seq-title {
  font-size: 13px;
  font-weight: 700;
  color: #f8fafc;
}

.seq-class {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10.5px;
  color: #94a3b8;
  background: rgba(15, 23, 42, 0.7);
  padding: 1px 5px;
  border-radius: 4px;
}

.seq-cycle-tag {
  font-size: 10px;
  color: #fbbf24;
  background: rgba(217, 119, 6, 0.2);
  padding: 1px 5px;
  border-radius: 4px;
}

.seq-detail-inline {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  flex: 1 1 260px;
  font-size: 12px;
  color: #cbd5e1;
}

.seq-summary {
  color: #cbd5e1;
}

.seq-pin-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  background: rgba(15, 23, 42, 0.85);
  border: 1px solid #262e3d;
  border-radius: 4px;
  padding: 1px 6px;
}

.sp-k {
  color: #94a3b8;
}

.seq-row-actions {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-left: auto;
}

.seq-mini-btn {
  font-size: 10.5px;
  font-weight: 600;
  padding: 2.5px 7px;
  border-radius: 4px;
  border: 1px solid transparent;
  cursor: pointer;
}

.seq-buff-btn {
  background: rgba(194, 65, 12, 0.2);
  border-color: rgba(251, 146, 60, 0.45);
  color: #fdba74;
}

.seq-buff-btn:hover:not(:disabled) {
  background: rgba(194, 65, 12, 0.38);
  color: #ffffff;
}

.seq-buff-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.seq-enter-btn {
  background: rgba(37, 99, 235, 0.2);
  border-color: rgba(96, 165, 250, 0.45);
  color: #93c5fd;
}

.seq-enter-btn:hover {
  background: rgba(37, 99, 235, 0.36);
  color: #ffffff;
}

.seq-xref-btn {
  background: rgba(6, 182, 212, 0.18);
  border-color: rgba(34, 211, 238, 0.5);
  color: #67e8f9;
}

.seq-xref-btn:hover {
  background: rgba(6, 182, 212, 0.35);
  color: #ffffff;
}

.seq-children {
  margin-left: 20px;
  padding-left: 12px;
  border-left: 1.5px solid #2a3344;
}

.seq-buff-box {
  margin: 2px 0 6px 26px;
  padding: 8px 10px;
  background: rgba(194, 65, 12, 0.08);
  border: 1px dashed rgba(251, 146, 60, 0.55);
  border-radius: 7px;
}

.seq-buff-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
  font-size: 11.5px;
}

.sb-tag {
  font-size: 9.5px;
  font-weight: 800;
  background: #c2410c;
  color: #ffffff;
  padding: 1px 5px;
  border-radius: 3px;
}

.sb-key {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fdba74;
  font-weight: 600;
}

.sb-meta {
  font-size: 10.5px;
  color: #94a3b8;
  background: rgba(15, 23, 42, 0.65);
  padding: 1px 5px;
  border-radius: 3px;
}

.sb-attr {
  color: #fde68a;
  background: rgba(202, 138, 4, 0.16);
  border: 1px solid rgba(250, 204, 21, 0.32);
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
}

.seq-buff-empty {
  font-size: 11.5px;
  color: #64748b;
  font-style: italic;
}
</style>
