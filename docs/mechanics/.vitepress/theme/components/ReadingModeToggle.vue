<script setup lang="ts">
import { onMounted, ref } from 'vue'

const STORAGE_KEY = 'ark-wiki-reading-mode'
const isSourceMode = ref(false)

function applyMode(source: boolean) {
  isSourceMode.value = source
  if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('wiki-source-mode', source)
  }
  try {
    localStorage.setItem(STORAGE_KEY, source ? 'source' : 'mechanics')
  } catch {
    // ignore storage errors
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('ark-wiki-mode-change', { detail: source }))
  }
}

onMounted(() => {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    isSourceMode.value = saved === 'source'
    document.documentElement.classList.toggle('wiki-source-mode', isSourceMode.value)
  } catch {
    isSourceMode.value = false
  }
  window.addEventListener('ark-wiki-mode-change', (e: Event) => {
    const ce = e as CustomEvent<boolean>
    if (typeof ce.detail === 'boolean') {
      isSourceMode.value = ce.detail
    }
  })
})
</script>

<template>
  <div
    class="wiki-mode-switch"
    role="group"
    aria-label="阅读视图切换"
    title="机制视图：默认隐藏正文 RVA/偏移并折叠文末源码索引；源码视图：显示全部地址与索引"
  >
    <button
      type="button"
      class="wiki-mode-btn"
      :class="{ active: !isSourceMode }"
      @click="applyMode(false)"
    >
      机制视图
    </button>
    <button
      type="button"
      class="wiki-mode-btn"
      :class="{ active: isSourceMode }"
      @click="applyMode(true)"
    >
      源码视图
    </button>
  </div>
</template>

<style scoped>
.wiki-mode-switch {
  display: inline-flex;
  align-items: center;
  padding: 2px;
  margin-left: 12px;
  border-radius: 999px;
  border: 1px solid var(--vp-c-divider);
  background: var(--vp-c-bg-soft);
  vertical-align: middle;
}

.wiki-mode-btn {
  padding: 3px 10px;
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--vp-c-text-2);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.4;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.wiki-mode-btn:hover {
  color: var(--vp-c-text-1);
}

.wiki-mode-btn.active {
  background: var(--vp-c-brand-1);
  color: #ffffff;
}

:global(.dark) .wiki-mode-btn.active {
  color: #0f172a;
}
</style>
