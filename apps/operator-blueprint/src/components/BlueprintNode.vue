<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import { KIND_STYLE_MAP } from '../types/blueprint'
import { MACRO_ROLE_META, type MacroRole } from '../types/curation'
import type { ComposedNode } from '../utils/graphBuilder'
import { resolveNodeEvalContext } from '../utils/blackboard'
import { getBuffXrefCount, isMarkerBuff } from '../utils/buffXref'
import { useBlueprintContext } from '../composables/useBlueprintContext'
import ResolvedText from './ResolvedText.vue'
import MiniRangeGrid from './MiniRangeGrid.vue'

const props = defineProps<{
  id: string
  data: {
    composed: ComposedNode
    width?: number
    height?: number
  }
}>()

const rt = useBlueprintContext()

const composed = computed(() => props.data.composed)
const node = computed(() => composed.value.node)

const isMacro = computed(() => Boolean(node.value.isMacro || node.value.kind === 'macro'))
const macroMemberCount = computed(() => node.value.macroMemberNodes?.length ?? 0)
const macroRoleMeta = computed(() => {
  const r = (node.value.macroRole ?? node.value.keptRole) as MacroRole | undefined
  if (!r) return null
  return MACRO_ROLE_META[r] ?? null
})
const macroBbHighlights = computed(() => node.value.macroBbHighlights ?? [])

const kindStyle = computed(() => {
  if (isMacro.value) return KIND_STYLE_MAP.macro
  return KIND_STYLE_MAP[node.value.kind] ?? KIND_STYLE_MAP.action
})

const effectiveCtx = computed(() => {
  const baseCtx = rt.evalContext.value
  const opData = rt.operatorData.value
  if (!baseCtx || !opData) return baseCtx
  return resolveNodeEvalContext(baseCtx, node.value, opData, composed.value.ownerBuffKey)
})

const rangeCells = computed(() => {
  const rid = node.value.rangeId
  if (!rid || !rt.operatorData.value?.ranges) return null
  const cells = rt.operatorData.value.ranges[rid]
  return cells && cells.length > 0 ? cells : null
})

const buffSubgraph = computed(() => {
  const key = node.value.buffKey
  if (!key) return null
  return rt.operatorData.value?.buffSubgraphs?.[key] ?? null
})

const isBuffNode = computed(() => node.value.kind === 'buff' && Boolean(node.value.buffKey))
const isMarker = computed(() => isBuffNode.value && isMarkerBuff(buffSubgraph.value))
const xrefCount = computed(() =>
  node.value.buffKey ? getBuffXrefCount(rt.operatorData.value, node.value.buffKey) : 0,
)
const showXrefBtn = computed(() =>
  Boolean(node.value.buffKey && (isMarker.value || (isBuffNode.value && xrefCount.value > 0) || (buffSubgraph.value && xrefCount.value > 0))),
)

const isEquipOnly = computed(() => node.value.equipScope?.mode === 'equip_only')
const equipBadgeLabel = computed(() => {
  if (!isEquipOnly.value || !node.value.equipScope) return ''
  return node.value.equipScope.talentIndex >= 0 ? '模组替换' : '模组新增'
})

const hasFooter = computed(() =>
  Boolean(isMacro.value || buffSubgraph.value || showXrefBtn.value || node.value.targetGraphId),
)

const isSelected = computed(() => rt.selectedNodeId.value === props.id)
const isHighlightedMacroMember = computed(() => rt.highlightedRawNodeIds.value.has(props.id))

const isDimmed = computed(() => {
  if (isHighlightedMacroMember.value) return false
  const hl = rt.causalHighlight.value
  if (!hl) return false
  return !hl.highlightedNodeIds.has(props.id)
})

const isHighlightedChain = computed(() => {
  const hl = rt.causalHighlight.value
  if (!hl) return false
  return hl.highlightedNodeIds.has(props.id) && hl.selectedId !== props.id
})

function onCardClick() {
  rt.selectComposedNode(composed.value)
}

function onCardDblClick() {
  if (isMacro.value) {
    rt.inspectMacroInRaw(node.value)
  } else if (buffSubgraph.value && node.value.buffKey) {
    rt.enterBuffSubgraph(node.value.buffKey)
  } else if (node.value.targetGraphId) {
    rt.navigateToGraph(node.value.targetGraphId)
  }
}

function onInspectMacroRaw(e: MouseEvent) {
  e.stopPropagation()
  rt.inspectMacroInRaw(node.value)
}

function onToggleInline(e: MouseEvent) {
  e.stopPropagation()
  if (composed.value.inlineCycleBlocked) return
  rt.toggleInlineBuff(props.id)
}

function onEnterBuff(e: MouseEvent) {
  e.stopPropagation()
  if (node.value.buffKey) {
    rt.enterBuffSubgraph(node.value.buffKey)
  }
}

function onOpenXref(e: MouseEvent) {
  e.stopPropagation()
  if (node.value.buffKey) {
    rt.openBuffXref(composed.value, node.value.buffKey)
  }
}

function onJumpGraph(e: MouseEvent) {
  e.stopPropagation()
  if (node.value.targetGraphId) {
    rt.navigateToGraph(node.value.targetGraphId)
  }
}

function pinDotColor(scope?: string | null): string {
  switch (scope) {
    case 'skill':
      return '#60a5fa'
    case 'talent':
    case 'talent0':
    case 'talent1':
      return '#c084fc'
    case 'trait':
      return '#34d399'
    case 'buff':
      return '#fb923c'
    case 'equip':
      return '#facc15'
    default:
      return '#94a3b8'
  }
}
</script>

<template>
  <div
    class="bp-node"
    :class="{
      'is-selected': isSelected,
      'is-dimmed': isDimmed,
      'is-chain-hl': isHighlightedChain,
      'is-presentation': node.isPresentation || node.kind === 'presentation',
      'is-equip-only': isEquipOnly,
      'is-marker-buff': isMarker,
      'is-macro': isMacro,
      'is-macro-member-hl': isHighlightedMacroMember,
    }"
    :style="{ '--kind-border': kindStyle.borderColor }"
    @click="onCardClick"
    @dblclick="onCardDblClick"
  >
    <!-- UE Left Input Pin Handle -->
    <Handle
      type="target"
      :position="Position.Left"
      class="bp-handle bp-handle-in"
    />

    <!-- UE Gradient Title Header -->
    <div
      class="bp-header"
      :class="{ 'is-macro-header': isMacro }"
      :style="{ background: kindStyle.headerGradient }"
    >
      <template v-if="isMacro">
        <div class="bp-macro-meta-row">
          <span class="bp-macro-pill">◈ AI 整理 · 含 {{ macroMemberCount }} 节点</span>
          <span
            v-if="macroRoleMeta"
            class="bp-role-pill"
            :style="{
              color: macroRoleMeta.color,
              background: macroRoleMeta.bg,
              borderColor: macroRoleMeta.border,
            }"
          >
            {{ macroRoleMeta.label }}
          </span>
          <span
            v-if="isEquipOnly"
            class="bp-equip-badge"
            :class="{ 'is-added': (node.equipScope?.talentIndex ?? 0) < 0 }"
            :title="
              node.equipScope
                ? `模组专属机制宏（Lv${node.equipScope.minStage ?? 1}~Lv${node.equipScope.maxStage ?? 3}）`
                : '模组专属机制宏'
            "
          >
            ✦ {{ equipBadgeLabel }}
          </span>
        </div>
        <div class="bp-macro-title-row">
          <span class="bp-title bp-macro-title" :title="node.title">{{ node.title }}</span>
        </div>
      </template>

      <template v-else>
        <div class="bp-header-left">
          <span class="bp-kind-tag">{{ kindStyle.label }}</span>
          <span
            v-if="node.keptRole && macroRoleMeta"
            class="bp-kept-role-tag"
            :style="{
              color: macroRoleMeta.color,
              background: macroRoleMeta.bg,
              borderColor: macroRoleMeta.border,
            }"
          >
            {{ macroRoleMeta.label }}
          </span>
          <span v-if="isMarker" class="bp-marker-tag" title="纯标记 / 状态 Buff（无内部触发事件）">
            标记 Buff
          </span>
          <span class="bp-title" :title="node.title">{{ node.title }}</span>
        </div>
        <div class="bp-header-right">
          <span
            v-if="isEquipOnly"
            class="bp-equip-badge"
            :class="{ 'is-added': (node.equipScope?.talentIndex ?? 0) < 0 }"
            :title="
              node.equipScope
                ? `模组专属机制节点（Lv${node.equipScope.minStage ?? 1}~Lv${node.equipScope.maxStage ?? 3}）`
                : '模组专属机制节点'
            "
          >
            ✦ {{ equipBadgeLabel }}
          </span>
          <span
            v-if="node.className"
            class="bp-classname"
            :title="node.className"
          >
            {{ node.className }}
          </span>
        </div>
      </template>
    </div>

    <!-- Node Body -->
    <div class="bp-body">
      <div v-if="node.summary" class="bp-summary">
        <ResolvedText :text="node.summary" :ctx="effectiveCtx" />
      </div>

      <!-- Macro Blackboard Highlights -->
      <div v-if="isMacro && macroBbHighlights.length > 0" class="bp-macro-bb-row">
        <span
          v-for="(expr, idx) in macroBbHighlights"
          :key="`mbb-${idx}`"
          class="bp-macro-bb-chip"
        >
          <ResolvedText :text="expr" :ctx="effectiveCtx" />
        </span>
      </div>

      <!-- Pins List -->
      <div v-if="node.pins && node.pins.length > 0" class="bp-pins">
        <div
          v-for="(pin, idx) in node.pins"
          :key="idx"
          class="bp-pin-row"
        >
          <span class="bp-pin-left">
            <span
              class="bp-pin-dot"
              :style="{ backgroundColor: pinDotColor(pin.scope) }"
            />
            <span class="bp-pin-label">{{ pin.label }}</span>
          </span>
          <span class="bp-pin-value">
            <ResolvedText :text="pin.value" :ctx="effectiveCtx" />
          </span>
        </div>
      </div>

      <!-- Inline Mini Attack Range Grid -->
      <div v-if="rangeCells" class="bp-range">
        <MiniRangeGrid :cells="rangeCells" :range-id="node.rangeId" size="sm" />
      </div>

      <!-- Footer Actions: Macro Peek / Buff Expansion / Subgraph / Reverse Lookup / Target Graph Jump -->
      <div v-if="hasFooter" class="bp-footer">
        <button
          v-if="isMacro"
          type="button"
          class="bp-action-btn bp-btn-macro-peek"
          title="切换到原始 AST 视图并高亮本整理节点折叠的全部原始节点（也可双击）"
          @click="onInspectMacroRaw"
        >
          ◈ 透视原始节点 ({{ macroMemberCount }})
        </button>

        <template v-if="buffSubgraph && node.buffKey">
          <button
            v-if="!isMarker"
            type="button"
            class="bp-action-btn bp-btn-inline"
            :class="{
              'is-active': composed.isExpandedInline,
              'is-disabled': composed.inlineCycleBlocked,
            }"
            :disabled="composed.inlineCycleBlocked"
            :title="
              composed.inlineCycleBlocked
                ? '检测到 Buff 循环引用，已阻止原位展开（可点击右侧进入子图）'
                : composed.isExpandedInline
                  ? '收起原位展开的 Buff 子图'
                  : '在当前画布原位展开此 Buff 的内部触发事件'
            "
            @click="onToggleInline"
          >
            {{ composed.inlineCycleBlocked ? '循环已保护' : composed.isExpandedInline ? '▾ 收起' : '▸ 原位展开' }}
          </button>
          <button
            type="button"
            class="bp-action-btn bp-btn-enter"
            title="推入面包屑并查看此 Buff 子图（也可双击进入）"
            @click="onEnterBuff"
          >
            进入子图 →
          </button>
        </template>

        <button
          v-if="showXrefBtn"
          type="button"
          class="bp-action-btn bp-btn-xref"
          :title="`打开右侧检查器查看 ${node.buffKey} 的全部施加/判定/移除位置`"
          @click="onOpenXref"
        >
          反查 ({{ xrefCount }})
        </button>

        <button
          v-if="node.targetGraphId"
          type="button"
          class="bp-action-btn bp-btn-jump"
          title="跳转到对应的蓝图子图"
          @click="onJumpGraph"
        >
          进入子图 →
        </button>
      </div>
    </div>

    <!-- UE Right Output Pin Handle -->
    <Handle
      type="source"
      :position="Position.Right"
      class="bp-handle bp-handle-out"
    />
  </div>
</template>

<style scoped>
.bp-node {
  width: 100%;
  background: rgba(22, 27, 36, 0.96);
  border: 1.5px solid rgba(100, 116, 139, 0.45);
  border-radius: 8px;
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(255, 255, 255, 0.06);
  color: #e2e8f0;
  font-size: 12px;
  transition: opacity 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease, transform 0.12s ease;
  cursor: pointer;
  overflow: visible;
  position: relative;
}

.bp-node:hover {
  border-color: var(--kind-border);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.6), 0 0 0 1px color-mix(in srgb, var(--kind-border) 50%, transparent);
}

.bp-node.is-selected {
  border-color: #f8fafc;
  box-shadow: 0 0 0 2px rgba(248, 250, 252, 0.7), 0 0 22px rgba(56, 189, 248, 0.4);
}

.bp-node.is-chain-hl {
  border-color: var(--kind-border);
  box-shadow: 0 0 0 1.5px color-mix(in srgb, var(--kind-border) 65%, transparent), 0 6px 18px rgba(0, 0, 0, 0.55);
}

.bp-node.is-dimmed {
  opacity: 0.22;
}

.bp-node.is-presentation {
  border-style: dashed;
}

.bp-node.is-equip-only {
  border-color: rgba(250, 204, 21, 0.72);
  box-shadow:
    0 0 0 1px rgba(250, 204, 21, 0.34),
    0 6px 22px rgba(234, 179, 8, 0.22),
    inset 0 1px 0 rgba(254, 240, 138, 0.14);
}

.bp-node.is-equip-only:hover {
  border-color: #fde047;
  box-shadow:
    0 0 0 1.5px rgba(253, 224, 71, 0.55),
    0 8px 26px rgba(234, 179, 8, 0.32);
}

.bp-node.is-marker-buff {
  border-color: rgba(34, 211, 238, 0.52);
}

.bp-node.is-macro {
  border-color: rgba(45, 212, 191, 0.62);
  background: linear-gradient(180deg, rgba(17, 24, 39, 0.98) 0%, rgba(19, 25, 38, 0.96) 100%);
  box-shadow:
    0 0 0 1px rgba(45, 212, 191, 0.25),
    0 8px 24px rgba(13, 148, 136, 0.18),
    inset 0 1px 0 rgba(94, 234, 212, 0.14);
}

.bp-node.is-macro:hover {
  border-color: #5eead4;
  box-shadow:
    0 0 0 1.5px rgba(94, 234, 212, 0.5),
    0 10px 28px rgba(13, 148, 136, 0.28);
}

.bp-node.is-macro.is-equip-only {
  border-color: rgba(250, 204, 21, 0.78);
  box-shadow:
    0 0 0 1px rgba(250, 204, 21, 0.36),
    0 8px 24px rgba(234, 179, 8, 0.22);
}

.bp-node.is-macro-member-hl {
  border-color: #2dd4bf;
  box-shadow:
    0 0 0 2px rgba(45, 212, 191, 0.72),
    0 0 22px rgba(13, 148, 136, 0.45);
}

.bp-header.is-macro-header {
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  padding: 7px 10px 8px;
}

.bp-macro-meta-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.bp-macro-pill {
  font-size: 9.5px;
  font-weight: 800;
  color: #ccfbf1;
  background: rgba(0, 0, 0, 0.34);
  border: 1px solid rgba(94, 234, 212, 0.48);
  padding: 1px 6px;
  border-radius: 4px;
  letter-spacing: 0.02em;
}

.bp-role-pill,
.bp-kept-role-tag {
  font-size: 9.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 4px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.bp-macro-title-row {
  display: flex;
  align-items: center;
  min-width: 0;
}

.bp-macro-title {
  font-size: 13px;
}

.bp-macro-bb-row {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  padding-top: 2px;
}

.bp-macro-bb-chip {
  font-size: 11px;
  font-weight: 600;
  color: #e0f2fe;
  background: rgba(15, 23, 42, 0.85);
  border: 1px solid rgba(45, 212, 191, 0.35);
  border-radius: 4px;
  padding: 1.5px 7px;
}

.bp-btn-macro-peek {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.28), rgba(55, 48, 163, 0.3));
  border-color: rgba(45, 212, 191, 0.55);
  color: #99f6e4;
}

.bp-btn-macro-peek:hover {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.48), rgba(55, 48, 163, 0.48));
  border-color: #5eead4;
  color: #ffffff;
}

.bp-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 6.5px 6.5px 0 0;
  border-bottom: 1px solid rgba(0, 0, 0, 0.35);
}

.bp-header-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1;
}

.bp-kind-tag {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(0, 0, 0, 0.32);
  color: rgba(255, 255, 255, 0.92);
  letter-spacing: 0.02em;
}

.bp-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #ffffff;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.4);
}

.bp-header-right {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}

.bp-marker-tag {
  flex-shrink: 0;
  font-size: 9.5px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 3px;
  background: rgba(8, 51, 68, 0.85);
  border: 1px solid rgba(34, 211, 238, 0.75);
  color: #67e8f9;
  letter-spacing: 0.01em;
}

.bp-equip-badge {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 800;
  padding: 1.5px 6px;
  border-radius: 4px;
  background: linear-gradient(135deg, #eab308 0%, #ca8a04 100%);
  color: #1c1917;
  box-shadow: 0 1px 6px rgba(234, 179, 8, 0.45);
  letter-spacing: 0.01em;
}

.bp-equip-badge.is-added {
  background: linear-gradient(135deg, #facc15 0%, #f97316 100%);
  color: #1c1917;
}

.bp-classname {
  flex-shrink: 0;
  max-width: 96px;
  font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, monospace;
  font-size: 10px;
  color: rgba(241, 245, 249, 0.85);
  background: rgba(0, 0, 0, 0.3);
  padding: 1.5px 5px;
  border-radius: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bp-body {
  padding: 8px 10px 9px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.bp-summary {
  font-size: 12px;
  line-height: 1.48;
  color: #cbd5e1;
  white-space: pre-wrap;
}

.bp-pins {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
  padding-top: 6px;
}

.bp-pin-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  line-height: 1.35;
}

.bp-pin-left {
  display: flex;
  align-items: center;
  gap: 5px;
  color: #94a3b8;
  min-width: 0;
}

.bp-pin-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  box-shadow: 0 0 4px currentColor;
}

.bp-pin-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bp-pin-value {
  text-align: right;
  color: #f1f5f9;
  font-weight: 500;
  flex-shrink: 0;
  max-width: 60%;
}

.bp-range {
  display: flex;
  justify-content: center;
  padding-top: 2px;
}

.bp-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding-top: 6px;
  border-top: 1px solid rgba(148, 163, 184, 0.14);
}

.bp-action-btn {
  flex: 1 1 auto;
  font-size: 10.5px;
  font-weight: 600;
  padding: 4px 7px;
  border-radius: 5px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: all 0.14s ease;
  white-space: nowrap;
}

.bp-btn-inline {
  background: rgba(234, 88, 12, 0.16);
  border-color: rgba(251, 146, 60, 0.42);
  color: #fdba74;
}

.bp-btn-inline:hover:not(:disabled) {
  background: rgba(234, 88, 12, 0.3);
  border-color: #fb923c;
  color: #fff7ed;
}

.bp-btn-inline.is-active {
  background: rgba(234, 88, 12, 0.38);
  border-color: #fb923c;
  color: #ffffff;
}

.bp-btn-inline.is-disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.bp-btn-enter {
  background: rgba(56, 189, 248, 0.14);
  border-color: rgba(56, 189, 248, 0.4);
  color: #7dd3fc;
}

.bp-btn-enter:hover {
  background: rgba(56, 189, 248, 0.28);
  border-color: #38bdf8;
  color: #f0f9ff;
}

.bp-btn-xref {
  background: rgba(6, 182, 212, 0.18);
  border-color: rgba(34, 211, 238, 0.5);
  color: #67e8f9;
}

.bp-btn-xref:hover {
  background: rgba(6, 182, 212, 0.34);
  border-color: #22d3ee;
  color: #ecfeff;
}

.bp-btn-jump {
  background: rgba(59, 130, 246, 0.18);
  border-color: rgba(96, 165, 250, 0.45);
  color: #93c5fd;
}

.bp-btn-jump:hover {
  background: rgba(59, 130, 246, 0.34);
  border-color: #60a5fa;
  color: #ffffff;
}

/* UE Blueprint Execution Handles */
.bp-handle {
  width: 10px !important;
  height: 10px !important;
  background: #e2e8f0 !important;
  border: 2px solid #0f172a !important;
  border-radius: 2px !important;
}

.bp-handle-in {
  left: -5px !important;
}

.bp-handle-out {
  right: -5px !important;
}
</style>
