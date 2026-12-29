<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { useData } from 'vitepress'
import DefaultTheme from 'vitepress/theme'
import ReadingModeToggle from './components/ReadingModeToggle.vue'
import SearchHighlighter from './components/SearchHighlighter.vue'

interface WikiRef {
  url: string
  title: string
}

const { Layout } = DefaultTheme
const { page } = useData()

const wikiLinks = computed<WikiRef[]>(() => (page.value as any).wikiLinks ?? [])
const backlinks = computed<WikiRef[]>(() => (page.value as any).backlinks ?? [])
const hasRefs = computed(
  () => page.value.relativePath !== 'index.md' && (wikiLinks.value.length > 0 || backlinks.value.length > 0)
)

const STORAGE_KEY = 'ark-wiki-reading-mode'

function handleDelegatedClick(e: MouseEvent) {
  const target = e.target as HTMLElement | null
  const btn = target?.closest<HTMLButtonElement>('button[data-wiki-toggle]')
  if (!btn) return
  const action = btn.dataset.wikiToggle
  if (action === 'section') {
    const sec = btn.closest('.wiki-tech-section')
    if (sec) {
      const opened = sec.classList.toggle('is-open')
      btn.textContent = opened ? '收起本节' : '展开本节'
    }
  } else if (action === 'source') {
    document.documentElement.classList.add('wiki-source-mode')
    try {
      localStorage.setItem(STORAGE_KEY, 'source')
    } catch {
      // ignore storage errors
    }
    window.dispatchEvent(new CustomEvent('ark-wiki-mode-change', { detail: true }))
  }
}

onMounted(() => {
  document.addEventListener('click', handleDelegatedClick)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', handleDelegatedClick)
})
</script>

<template>
  <Layout>
    <template #nav-bar-content-after>
      <ReadingModeToggle />
      <SearchHighlighter />
    </template>
    <template #nav-screen-content-after>
      <div class="wiki-mobile-mode-wrap">
        <ReadingModeToggle />
      </div>
    </template>
    <template #doc-after>
      <div v-if="hasRefs" class="links-backlinks">
        <div v-if="wikiLinks.length" class="lb-section">
          <div class="lb-title">本页引用的 wiki 页面</div>
          <ul>
            <li v-for="item in wikiLinks" :key="item.url">
              <a :href="item.url">{{ item.title }}</a>
            </li>
          </ul>
        </div>
        <div v-if="backlinks.length" class="lb-section">
          <div class="lb-title">本页被这些 wiki 页面引用</div>
          <ul>
            <li v-for="item in backlinks" :key="item.url">
              <a :href="item.url">{{ item.title }}</a>
            </li>
          </ul>
        </div>
      </div>
    </template>
  </Layout>
</template>

<style scoped>
.wiki-mobile-mode-wrap {
  margin-top: 14px;
  display: flex;
  justify-content: center;
}

.links-backlinks {
  margin-top: 44px;
  padding: 16px 20px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 8px;
  background-color: var(--vp-c-bg-soft);
}

.lb-section {
  margin-bottom: 14px;
}

.lb-section:last-child {
  margin-bottom: 0;
}

.lb-title {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--vp-c-text-2);
  margin-bottom: 6px;
}

.links-backlinks ul {
  margin: 0;
  padding-left: 1.25em;
  list-style: disc;
  columns: 2;
  column-gap: 24px;
}

@media (max-width: 640px) {
  .links-backlinks ul {
    columns: 1;
  }
}

.links-backlinks li {
  margin: 2px 0;
  font-size: 13.5px;
  break-inside: avoid;
}

.links-backlinks a {
  font-weight: 500;
  color: var(--vp-c-brand-1);
  text-decoration: none;
}

.links-backlinks a:hover {
  text-decoration: underline;
}
</style>
