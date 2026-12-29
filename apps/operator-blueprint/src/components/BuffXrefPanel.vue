<script setup lang="ts">
import { computed } from 'vue'
import type { BuffSubgraph, BuffXrefItem, BuffXrefRole } from '../types/blueprint'
import type { EvalContext } from '../utils/blackboard'
import { groupBuffXrefs, isMarkerBuff } from '../utils/buffXref'
import ResolvedText from './ResolvedText.vue'

const props = defineProps<{
  buffKey: string
  buffSubgraph?: BuffSubgraph | null
  xrefs: BuffXrefItem[]
  evalContext?: EvalContext | null
  compact?: boolean
  hideHeader?: boolean
}>()

const emit = defineEmits<{
  (e: 'navigate-xref', item: BuffXrefItem): void
}>()

const marker = computed(() => isMarkerBuff(props.buffSubgraph))
const groups = computed(() => groupBuffXrefs(props.xrefs))
const nonEmptyGroups = computed(() => groups.value.filter((g) => g.items.length > 0))

function roleDot(role: BuffXrefRole): string {
  if (role === 'apply') return '🟢'
  if (role === 'check') return '🔵'
  return '🔴'
}
</script>

<template>
  <div class="xref-panel" :class="{ 'is-compact': compact }">
    <div v-if="!hideHeader" class="xref-header">
      <div class="xref-title-row">
        <span class="xref-title">Buff 双向反查</span>
        <span v-if="marker" class="xref-marker-pill">标记 Buff</span>
        <span class="xref-total-pill">{{ xrefs.length }} 处引用</span>
      </div>
      <div class="xref-key-row">
        <code class="xref-key">{{ buffKey }}</code>
      </div>
      <div v-if="xrefs.length > 0" class="xref-summary-pills">
        <span
          v-for="g in groups"
          :key="g.role"
          class="xref-stat-pill"
          :class="[`role-${g.role}`, { 'is-zero': g.items.length === 0 }]"
        >
          {{ roleDot(g.role) }} {{ g.shortLabel }} {{ g.items.length }}
        </span>
      </div>
    </div>

    <div v-if="xrefs.length === 0" class="xref-empty">
      未检测到本干员其他子图对该 Buff 的显式施加、判定或移除引用。
    </div>

    <div v-else class="xref-groups">
      <div
        v-for="group in nonEmptyGroups"
        :key="group.role"
        class="xref-group"
        :class="`role-${group.role}`"
      >
        <div class="xref-group-head">
          <span class="xref-group-label">
            <span class="xref-role-dot" :class="`dot-${group.role}`" />
            {{ group.label }}
          </span>
          <span class="xref-group-count">{{ group.items.length }}</span>
        </div>

        <div class="xref-list">
          <button
            v-for="(item, idx) in group.items"
            :key="`${item.locationType}:${item.locationId}:${item.nodeId}:${idx}`"
            type="button"
            class="xref-card"
            :class="`card-${group.role}`"
            title="点击跳转到对应子图并高亮聚焦该节点"
            @click="emit('navigate-xref', item)"
          >
            <div class="xc-top">
              <span
                class="xc-loc-badge"
                :class="item.locationType === 'buff' ? 'is-buff' : 'is-graph'"
              >
                {{ item.locationType === 'buff' ? 'BUFF 子图' : '蓝图子图' }}
              </span>
              <span class="xc-loc-label">{{ item.locationLabel }}</span>
              <span class="xc-jump-hint">定位 →</span>
            </div>

            <div class="xc-node-row">
              <span class="xc-node-title">{{ item.nodeTitle }}</span>
              <span v-if="item.nodeClassName" class="xc-node-class">
                {{ item.nodeClassName }}
              </span>
            </div>

            <div v-if="item.detail" class="xc-detail">
              <ResolvedText :text="item.detail" :ctx="evalContext ?? null" />
            </div>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.xref-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.xref-header {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.xref-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.xref-title {
  font-size: 12px;
  font-weight: 800;
  color: #e0f2fe;
  letter-spacing: 0.02em;
}

.xref-marker-pill {
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(6, 182, 212, 0.24);
  border: 1px solid rgba(34, 211, 238, 0.55);
  color: #67e8f9;
}

.xref-total-pill {
  margin-left: auto;
  font-size: 10.5px;
  font-weight: 700;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(56, 189, 248, 0.16);
  border: 1px solid rgba(56, 189, 248, 0.35);
  color: #7dd3fc;
}

.xref-key-row {
  display: flex;
  align-items: center;
}

.xref-key {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  color: #a5f3fc;
  background: rgba(8, 51, 68, 0.65);
  border: 1px solid rgba(34, 211, 238, 0.3);
  padding: 2px 7px;
  border-radius: 4px;
  word-break: break-all;
}

.xref-summary-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}

.xref-stat-pill {
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid transparent;
}

.xref-stat-pill.role-apply {
  background: rgba(16, 185, 129, 0.14);
  border-color: rgba(52, 211, 153, 0.35);
  color: #6ee7b7;
}

.xref-stat-pill.role-check {
  background: rgba(14, 165, 233, 0.14);
  border-color: rgba(56, 189, 248, 0.35);
  color: #7dd3fc;
}

.xref-stat-pill.role-remove {
  background: rgba(244, 63, 94, 0.14);
  border-color: rgba(251, 113, 133, 0.35);
  color: #fda4af;
}

.xref-stat-pill.is-zero {
  opacity: 0.42;
}

.xref-empty {
  padding: 12px 10px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px dashed #334155;
  border-radius: 6px;
  color: #94a3b8;
  font-size: 11.5px;
  line-height: 1.5;
  text-align: center;
}

.xref-groups {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.xref-group {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.xref-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 2px 2px;
}

.xref-group-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
}

.role-apply .xref-group-label {
  color: #6ee7b7;
}
.role-check .xref-group-label {
  color: #7dd3fc;
}
.role-remove .xref-group-label {
  color: #fda4af;
}

.xref-role-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.dot-apply {
  background: #10b981;
  box-shadow: 0 0 6px rgba(16, 185, 129, 0.7);
}
.dot-check {
  background: #38bdf8;
  box-shadow: 0 0 6px rgba(56, 189, 248, 0.7);
}
.dot-remove {
  background: #f43f5e;
  box-shadow: 0 0 6px rgba(244, 63, 94, 0.7);
}

.xref-group-count {
  font-size: 10px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-weight: 700;
  padding: 0 6px;
  border-radius: 999px;
  background: rgba(15, 23, 42, 0.75);
  color: #cbd5e1;
  border: 1px solid #334155;
}

.xref-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.xref-card {
  width: 100%;
  text-align: left;
  background: rgba(15, 23, 42, 0.76);
  border: 1px solid #263042;
  border-left: 3px solid #475569;
  border-radius: 6px;
  padding: 7px 9px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: all 0.14s ease;
}

.card-apply {
  border-left-color: #10b981;
}
.card-check {
  border-left-color: #38bdf8;
}
.card-remove {
  border-left-color: #f43f5e;
}

.xref-card:hover {
  background: rgba(30, 41, 59, 0.95);
  border-color: #475569;
  transform: translateX(2px);
}

.card-apply:hover {
  border-left-color: #34d399;
  box-shadow: 0 2px 10px rgba(16, 185, 129, 0.18);
}
.card-check:hover {
  border-left-color: #7dd3fc;
  box-shadow: 0 2px 10px rgba(56, 189, 248, 0.18);
}
.card-remove:hover {
  border-left-color: #fb7185;
  box-shadow: 0 2px 10px rgba(244, 63, 94, 0.18);
}

.xc-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.xc-loc-badge {
  font-size: 9.5px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 3px;
  flex-shrink: 0;
}

.xc-loc-badge.is-graph {
  background: rgba(37, 99, 235, 0.25);
  border: 1px solid rgba(96, 165, 250, 0.4);
  color: #93c5fd;
}

.xc-loc-badge.is-buff {
  background: rgba(194, 65, 12, 0.28);
  border: 1px solid rgba(251, 146, 60, 0.45);
  color: #fdba74;
}

.xc-loc-label {
  font-size: 11.5px;
  font-weight: 700;
  color: #f1f5f9;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.xc-jump-hint {
  font-size: 10.5px;
  font-weight: 600;
  color: #64748b;
  flex-shrink: 0;
  transition: color 0.12s ease;
}

.xref-card:hover .xc-jump-hint {
  color: #7dd3fc;
}

.xc-node-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.xc-node-title {
  font-size: 12px;
  font-weight: 600;
  color: #e2e8f0;
}

.xc-node-class {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10px;
  color: #94a3b8;
  background: rgba(15, 23, 42, 0.85);
  padding: 0.5px 5px;
  border-radius: 3px;
}

.xc-detail {
  font-size: 11.5px;
  line-height: 1.45;
  color: #cbd5e1;
}
</style>
