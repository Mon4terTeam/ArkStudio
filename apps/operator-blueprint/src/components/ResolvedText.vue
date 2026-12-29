<script setup lang="ts">
import { computed } from 'vue'
import { resolveSegments, type EvalContext } from '../utils/blackboard'

const props = defineProps<{
  text?: string | null
  ctx: EvalContext | null
}>()

const segments = computed(() => {
  if (!props.text) return []
  if (!props.ctx) {
    return [{ text: props.text, isToken: false, changedByEquip: false }]
  }
  return resolveSegments(props.text, props.ctx)
})
</script>

<template>
  <span class="resolved-text">
    <template v-for="(seg, idx) in segments" :key="idx">
      <span
        v-if="seg.changedByEquip"
        class="rt-token rt-equip-changed"
        :title="`模组数值变化：原值 ${seg.baseText ?? '—'} → 现值 ${seg.text}${seg.rawToken ? ' (' + seg.rawToken + ')' : ''}`"
      >
        <span class="rt-spark">✦</span>{{ seg.text }}
      </span>
      <span
        v-else-if="seg.isToken"
        class="rt-token"
        :title="seg.rawToken"
      >{{ seg.text }}</span>
      <template v-else>{{ seg.text }}</template>
    </template>
  </span>
</template>

<style scoped>
.resolved-text {
  word-break: break-word;
}

.rt-token {
  color: #7dd3fc;
  font-weight: 600;
  font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, monospace;
  font-size: 0.94em;
  padding: 0 2px;
  border-radius: 3px;
  background: rgba(56, 189, 248, 0.1);
}

.rt-equip-changed {
  color: #fde047;
  background: linear-gradient(135deg, rgba(234, 179, 8, 0.25), rgba(16, 185, 129, 0.22));
  border: 1px solid rgba(250, 204, 21, 0.55);
  box-shadow: 0 0 8px rgba(250, 204, 21, 0.25);
  padding: 0 4px;
  margin: 0 1px;
}

.rt-spark {
  color: #4ade80;
  font-size: 0.85em;
  margin-right: 2px;
}
</style>
