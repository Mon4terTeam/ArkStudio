<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import type { ComposedGroup } from '../utils/graphBuilder'
import { withBuffBlackboard } from '../utils/blackboard'
import { isMarkerBuff } from '../utils/buffXref'
import { useBlueprintContext } from '../composables/useBlueprintContext'
import ResolvedText from './ResolvedText.vue'

const props = defineProps<{
  id: string
  data: {
    group: ComposedGroup
    width: number
    height: number
  }
}>()

const rt = useBlueprintContext()

const group = computed(() => props.data.group)
const buff = computed(() => group.value.buff)

const effectiveCtx = computed(() => {
  const baseCtx = rt.evalContext.value
  if (!baseCtx) return null
  return withBuffBlackboard(baseCtx, buff.value.blackboard, group.value.buffKey)
})

const isDimmed = computed(() => {
  const hl = rt.causalHighlight.value
  if (!hl) return false
  return !hl.highlightedNodeIds.has(props.id)
})

const hasChildren = computed(() => (buff.value.nodes?.length ?? 0) > 0)
const isMarker = computed(() => isMarkerBuff(buff.value))

function onCollapse(e: MouseEvent) {
  e.stopPropagation()
  rt.toggleInlineBuff(group.value.hostNodeId)
}

function onEnterFull(e: MouseEvent) {
  e.stopPropagation()
  rt.enterBuffSubgraph(group.value.buffKey)
}
</script>

<template>
  <div class="buff-group" :class="{ 'is-dimmed': isDimmed }">
    <Handle type="target" :position="Position.Left" class="group-handle" />

    <div class="buff-group-header">
      <div class="buff-group-title-wrap">
        <span class="buff-group-badge">Buff 子图</span>
        <span v-if="isMarker" class="buff-group-marker">标记 Buff</span>
        <span class="buff-group-title" :title="buff.title">{{ buff.title }}</span>
        <span v-if="buff.overrideType" class="buff-group-meta">{{ buff.overrideType }}</span>
        <span v-if="buff.lifeTime !== undefined" class="buff-group-meta">
          {{ buff.lifeTime < 0 ? '持续 ∞' : `${buff.lifeTime}s` }}
        </span>
      </div>
      <div class="buff-group-actions">
        <button
          type="button"
          class="bg-btn bg-btn-enter"
          title="全屏进入此 Buff 子图"
          @click="onEnterFull"
        >
          进入子图 →
        </button>
        <button
          type="button"
          class="bg-btn bg-btn-close"
          title="收起原位展开"
          @click="onCollapse"
        >
          收起 ✕
        </button>
      </div>
    </div>

    <div v-if="!hasChildren" class="buff-group-empty">
      <div v-if="buff.attributes && buff.attributes.length > 0" class="buff-attrs">
        <div v-for="(attr, i) in buff.attributes" :key="i" class="buff-attr-line">
          • <ResolvedText :text="attr" :ctx="effectiveCtx" />
        </div>
      </div>
      <div v-else class="buff-no-nodes">纯属性 / 标记型 Buff（无内部触发事件）</div>
    </div>

    <Handle type="source" :position="Position.Right" class="group-handle" />
  </div>
</template>

<style scoped>
.buff-group {
  width: 100%;
  height: 100%;
  background: rgba(194, 65, 12, 0.08);
  border: 1.5px dashed rgba(251, 146, 60, 0.62);
  border-radius: 10px;
  box-shadow: inset 0 0 24px rgba(234, 88, 12, 0.06);
  display: flex;
  flex-direction: column;
  transition: opacity 0.18s ease;
  pointer-events: auto;
}

.buff-group.is-dimmed {
  opacity: 0.22;
}

.buff-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  background: rgba(154, 52, 18, 0.34);
  border-bottom: 1px dashed rgba(251, 146, 60, 0.4);
  border-radius: 8.5px 8.5px 0 0;
}

.buff-group-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.buff-group-badge {
  font-size: 10px;
  font-weight: 700;
  color: #fed7aa;
  background: rgba(194, 65, 12, 0.65);
  padding: 1.5px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.buff-group-marker {
  font-size: 10px;
  font-weight: 700;
  color: #67e8f9;
  background: rgba(8, 51, 68, 0.72);
  border: 1px solid rgba(34, 211, 238, 0.55);
  padding: 1px 6px;
  border-radius: 4px;
  flex-shrink: 0;
}

.buff-group-title {
  font-size: 12px;
  font-weight: 700;
  color: #ffedd5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.buff-group-meta {
  font-size: 10px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fdba74;
  background: rgba(0, 0, 0, 0.3);
  padding: 1px 5px;
  border-radius: 3px;
  flex-shrink: 0;
}

.buff-group-actions {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}

.bg-btn {
  font-size: 10.5px;
  font-weight: 600;
  padding: 2.5px 7px;
  border-radius: 4px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: all 0.14s ease;
}

.bg-btn-enter {
  background: rgba(56, 189, 248, 0.16);
  border-color: rgba(56, 189, 248, 0.4);
  color: #7dd3fc;
}

.bg-btn-enter:hover {
  background: rgba(56, 189, 248, 0.3);
  color: #ffffff;
}

.bg-btn-close {
  background: rgba(15, 23, 42, 0.55);
  border-color: rgba(251, 146, 60, 0.45);
  color: #fed7aa;
}

.bg-btn-close:hover {
  background: rgba(234, 88, 12, 0.45);
  color: #ffffff;
}

.buff-group-empty {
  padding: 10px 14px;
  color: #fed7aa;
  font-size: 12px;
}

.buff-attrs {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.buff-attr-line {
  line-height: 1.45;
}

.buff-no-nodes {
  color: #94a3b8;
  font-style: italic;
  font-size: 11.5px;
}

.group-handle {
  width: 8px !important;
  height: 8px !important;
  background: #fb923c !important;
  border: 1.5px solid #0f172a !important;
}
</style>
