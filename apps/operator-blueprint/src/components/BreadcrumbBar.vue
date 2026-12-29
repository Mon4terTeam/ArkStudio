<script setup lang="ts">
import { computed } from 'vue'
import type { BreadcrumbItem, BuffSubgraph } from '../types/blueprint'
import type { EvalContext } from '../utils/blackboard'
import { withBuffBlackboard } from '../utils/blackboard'
import { isMarkerBuff } from '../utils/buffXref'
import ResolvedText from './ResolvedText.vue'

const props = defineProps<{
  operatorName: string
  breadcrumbs: BreadcrumbItem[]
  activeBuff: BuffSubgraph | null
  activeBuffXrefCount?: number
  evalContext: EvalContext | null
}>()

const emit = defineEmits<{
  (e: 'pop-to', index: number): void
  (e: 'go-back'): void
  (e: 'open-buff-xref', buffKey: string): void
}>()

const isActiveBuffMarker = computed(() => isMarkerBuff(props.activeBuff))
const xrefCount = computed(() => props.activeBuffXrefCount ?? props.activeBuff?.xrefCount ?? 0)

const buffCtx = computed(() => {
  if (!props.evalContext) return null
  if (props.activeBuff) {
    return withBuffBlackboard(
      props.evalContext,
      props.activeBuff.blackboard,
      props.activeBuff.buffKey,
    )
  }
  return props.evalContext
})
</script>

<template>
  <div class="breadcrumb-bar">
    <div class="bc-row">
      <button
        v-if="breadcrumbs.length > 1"
        type="button"
        class="bc-back-btn"
        @click="emit('go-back')"
      >
        ← 返回上一层
      </button>

      <nav class="bc-trail" aria-label="子图导航路径">
        <span class="bc-root">{{ operatorName }}</span>
        <template v-for="(item, idx) in breadcrumbs" :key="`${item.type}-${item.id}-${idx}`">
          <span class="bc-sep">›</span>
          <button
            type="button"
            class="bc-crumb"
            :class="{
              'is-current': idx === breadcrumbs.length - 1,
              'is-buff': item.type === 'buff',
            }"
            :disabled="idx === breadcrumbs.length - 1"
            @click="emit('pop-to', idx)"
          >
            <span v-if="item.type === 'buff'" class="bc-buff-pill">BUFF</span>
            {{ item.label }}
          </button>
        </template>
      </nav>
    </div>

    <!-- Compact Buff Metadata Banner when inside a Buff Subgraph -->
    <div v-if="activeBuff" class="buff-banner">
      <span class="bb-chip bb-key">{{ activeBuff.buffKey }}</span>
      <span v-if="isActiveBuffMarker" class="bb-chip bb-marker">标记 Buff</span>
      <button
        v-if="xrefCount > 0 || isActiveBuffMarker"
        type="button"
        class="bb-xref-btn"
        title="在右侧检查器打开此 Buff 的双向反查列表（施加 / 判定 / 移除）"
        @click="emit('open-buff-xref', activeBuff.buffKey)"
      >
        ⇄ 被 {{ xrefCount }} 处引用 · 查看反查
      </button>
      <span v-if="activeBuff.overrideType" class="bb-chip">
        覆盖策略: <strong>{{ activeBuff.overrideType }}</strong>
      </span>
      <span v-if="activeBuff.lifeTime !== undefined" class="bb-chip">
        时长:
        <strong>
          {{ activeBuff.lifeTime < 0 ? '无限 (-1)' : `${activeBuff.lifeTime}s` }}
        </strong>
        <template v-if="activeBuff.durationKey"> ({{ activeBuff.durationKey }})</template>
      </span>
      <span
        v-for="(attr, i) in activeBuff.attributes ?? []"
        :key="`attr-${i}`"
        class="bb-chip bb-attr"
      >
        <ResolvedText :text="attr" :ctx="buffCtx" />
      </span>
      <span
        v-for="flag in activeBuff.abnormalFlags ?? []"
        :key="`flag-${flag}`"
        class="bb-chip bb-flag"
      >
        异常: {{ flag }}
      </span>
      <span
        v-for="imm in activeBuff.abnormalImmunes ?? []"
        :key="`imm-${imm}`"
        class="bb-chip bb-immune"
      >
        免疫: {{ imm }}
      </span>
    </div>
  </div>
</template>

<style scoped>
.breadcrumb-bar {
  background: #161b24;
  border-bottom: 1px solid #262e3d;
  padding: 6px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.bc-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 26px;
}

.bc-back-btn {
  font-size: 11.5px;
  font-weight: 600;
  color: #93c5fd;
  background: rgba(37, 99, 235, 0.16);
  border: 1px solid rgba(59, 130, 246, 0.42);
  border-radius: 5px;
  padding: 3px 9px;
  cursor: pointer;
  flex-shrink: 0;
  transition: all 0.12s ease;
}

.bc-back-btn:hover {
  background: rgba(37, 99, 235, 0.3);
  color: #ffffff;
}

.bc-trail {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 12.5px;
}

.bc-root {
  color: #94a3b8;
  font-weight: 600;
}

.bc-sep {
  color: #475569;
  font-weight: 700;
}

.bc-crumb {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  background: transparent;
  color: #cbd5e1;
  font-size: 12.5px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 4px;
  cursor: pointer;
  transition: background 0.12s ease;
}

.bc-crumb:hover:not(:disabled) {
  background: rgba(148, 163, 184, 0.14);
  color: #ffffff;
}

.bc-crumb.is-current {
  color: #f8fafc;
  background: rgba(59, 130, 246, 0.16);
  cursor: default;
}

.bc-crumb.is-buff.is-current {
  color: #ffedd5;
  background: rgba(194, 65, 12, 0.3);
}

.bc-buff-pill {
  font-size: 9.5px;
  font-weight: 800;
  padding: 1px 4px;
  border-radius: 3px;
  background: #c2410c;
  color: #ffffff;
}

.buff-banner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 2px;
}

.bb-chip {
  font-size: 11px;
  color: #cbd5e1;
  background: rgba(30, 41, 59, 0.8);
  border: 1px solid #334155;
  padding: 2px 7px;
  border-radius: 4px;
}

.bb-key {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fdba74;
  border-color: rgba(234, 88, 12, 0.45);
  background: rgba(194, 65, 12, 0.18);
}

.bb-marker {
  color: #67e8f9;
  font-weight: 700;
  border-color: rgba(34, 211, 238, 0.52);
  background: rgba(6, 182, 212, 0.18);
}

.bb-xref-btn {
  font-size: 11px;
  font-weight: 700;
  color: #a5f3fc;
  background: linear-gradient(135deg, rgba(6, 182, 212, 0.24), rgba(14, 165, 233, 0.22));
  border: 1px solid rgba(34, 211, 238, 0.55);
  padding: 2px 9px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.14s ease;
}

.bb-xref-btn:hover {
  background: linear-gradient(135deg, rgba(6, 182, 212, 0.42), rgba(14, 165, 233, 0.36));
  border-color: #67e8f9;
  color: #ffffff;
}

.bb-attr {
  color: #fde68a;
  border-color: rgba(250, 204, 21, 0.38);
  background: rgba(202, 138, 4, 0.14);
}

.bb-flag {
  color: #fca5a5;
  border-color: rgba(239, 68, 68, 0.4);
  background: rgba(153, 27, 27, 0.22);
}

.bb-immune {
  color: #6ee7b7;
  border-color: rgba(16, 185, 129, 0.4);
  background: rgba(6, 95, 70, 0.24);
}
</style>
