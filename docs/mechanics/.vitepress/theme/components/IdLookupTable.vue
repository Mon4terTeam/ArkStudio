<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { withBase } from 'vitepress'

type CategoryCode = 'all' | 'char' | 'token' | 'enemy' | 'skill' | 'talent' | 'equip' | 'buff'

interface RawLookupItem {
  c: Exclude<CategoryCode, 'all'>
  id: string
  n: string
  s?: string
  k?: string
}

interface IndexedItem extends RawLookupItem {
  _id: string
  _n: string
  _hay: string
}

interface LookupPayload {
  meta?: {
    clientVersion?: string
    dataVersion?: string
    total?: number
    counts?: Record<string, number>
  }
  items: RawLookupItem[]
}

const CATEGORY_TABS: Array<{ code: CategoryCode; label: string; aliases: string }> = [
  { code: 'all', label: '全部', aliases: '' },
  { code: 'char', label: '干员', aliases: '干员 operator char' },
  { code: 'token', label: '召唤物与装置', aliases: '召唤物 装置 token trap' },
  { code: 'enemy', label: '敌人', aliases: '敌人 enemy' },
  { code: 'skill', label: '技能', aliases: '技能 skill' },
  { code: 'talent', label: '天赋', aliases: '天赋 talent' },
  { code: 'equip', label: '模组', aliases: '模组 equip module' },
  { code: 'buff', label: 'Buff', aliases: 'buff 全局buff 状态' },
]

const CATEGORY_META: Record<Exclude<CategoryCode, 'all'>, { label: string; short: string; aliases: string }> = {
  char: { label: '干员', short: '干员', aliases: '干员 operator char' },
  token: { label: '召唤物与装置', short: '召唤/装置', aliases: '召唤物 装置 token trap' },
  enemy: { label: '敌人', short: '敌人', aliases: '敌人 enemy' },
  skill: { label: '技能', short: '技能', aliases: '技能 skill' },
  talent: { label: '天赋', short: '天赋', aliases: '天赋 talent' },
  equip: { label: '模组', short: '模组', aliases: '模组 equip module' },
  buff: { label: 'Buff', short: 'Buff', aliases: 'buff 全局buff 状态' },
}

const VALID_CATS = new Set<string>(CATEGORY_TABS.map((t) => t.code))
const QUICK_EXAMPLES = ['char_1045_svash2', 'enemy_1506_patrt', '真银斩', '银灰 技能', '领袖 萨卡兹', 'ba.fragile']

const items = shallowRef<IndexedItem[]>([])
const loading = ref(true)
const errorMsg = ref('')
const metaInfo = ref<{ clientVersion?: string; dataVersion?: string; total?: number }>({})

const query = ref('')
const activeCat = ref<CategoryCode>('all')
const exactMatch = ref(false)
const pageSize = ref(50)
const currentPage = ref(1)

const copiedKey = ref('')
let copyTimer: ReturnType<typeof setTimeout> | null = null
let hydrated = false

function normalizeCat(raw: string | null): CategoryCode {
  if (!raw) return 'all'
  const lower = raw.trim().toLowerCase()
  return VALID_CATS.has(lower) ? (lower as CategoryCode) : 'all'
}

function syncUrlQuery() {
  if (!hydrated || typeof window === 'undefined') return
  try {
    const url = new URL(window.location.href)
    const trimmed = query.value.trim()
    if (trimmed) {
      url.searchParams.set('q', trimmed)
    } else {
      url.searchParams.delete('q')
    }
    if (activeCat.value !== 'all') {
      url.searchParams.set('cat', activeCat.value)
    } else {
      url.searchParams.delete('cat')
    }
    if (exactMatch.value) {
      url.searchParams.set('exact', '1')
    } else {
      url.searchParams.delete('exact')
    }
    const nextUrl = `${url.pathname}${url.search}${url.hash}`
    window.history.replaceState(window.history.state, '', nextUrl)
  } catch {
    // Ignore history API errors in restricted environments
  }
}

onMounted(async () => {
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search)
    const qParam = params.get('q')
    const catParam = params.get('cat')
    const exactParam = params.get('exact')
    if (qParam) query.value = qParam
    if (catParam) activeCat.value = normalizeCat(catParam)
    if (exactParam === '1' || exactParam === 'true') exactMatch.value = true
  }
  hydrated = true

  try {
    const res = await fetch(withBase('/data/id-lookup.json'))
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`)
    }
    const data = (await res.json()) as LookupPayload
    metaInfo.value = data.meta ?? {}
    const indexed: IndexedItem[] = new Array(data.items.length)
    for (let i = 0; i < data.items.length; i++) {
      const it = data.items[i]
      const idLower = it.id.toLowerCase()
      const nLower = it.n.toLowerCase()
      const sLower = it.s ? it.s.toLowerCase() : ''
      const kLower = it.k ? it.k.toLowerCase() : ''
      const catAlias = CATEGORY_META[it.c]?.aliases ?? ''
      indexed[i] = {
        ...it,
        _id: idLower,
        _n: nLower,
        _hay: `${idLower} ${nLower} ${sLower} ${kLower} ${catAlias}`,
      }
    }
    items.value = indexed
  } catch (err) {
    errorMsg.value = err instanceof Error ? `数据加载失败：${err.message}` : '数据加载失败'
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

// Query-matched items across all categories (used both for tab counts and filtered table)
const queryMatched = computed<IndexedItem[]>(() => {
  const all = items.value
  const raw = query.value.trim().toLowerCase()
  if (!raw) return all

  if (exactMatch.value) {
    const out: IndexedItem[] = []
    for (let i = 0; i < all.length; i++) {
      const it = all[i]
      if (it._id === raw || it._n === raw) {
        out.push(it)
      }
    }
    return out
  }

  const tokens = raw.split(/\s+/).filter(Boolean)
  const scored: Array<{ item: IndexedItem; score: number }> = []

  for (let i = 0; i < all.length; i++) {
    const it = all[i]
    let ok = true
    for (let t = 0; t < tokens.length; t++) {
      if (!it._hay.includes(tokens[t])) {
        ok = false
        break
      }
    }
    if (!ok) continue

    let score = 3
    if (it._id === raw || it._n === raw) {
      score = 0
    } else if (it._id.startsWith(raw) || it._n.startsWith(raw)) {
      score = 1
    } else if (it._id.includes(raw) || it._n.includes(raw)) {
      score = 2
    } else if (tokens.length > 1 && tokens.some((tok) => it._id.includes(tok) || it._n.includes(tok))) {
      score = 2
    }
    scored.push({ item: it, score })
  }

  scored.sort((a, b) => a.score - b.score)
  return scored.map((entry) => entry.item)
})

const categoryCounts = computed<Record<CategoryCode, number>>(() => {
  const counts: Record<CategoryCode, number> = {
    all: queryMatched.value.length,
    char: 0,
    token: 0,
    enemy: 0,
    skill: 0,
    talent: 0,
    equip: 0,
    buff: 0,
  }
  const list = queryMatched.value
  for (let i = 0; i < list.length; i++) {
    counts[list[i].c] += 1
  }
  return counts
})

const filteredItems = computed<IndexedItem[]>(() => {
  if (activeCat.value === 'all') return queryMatched.value
  const cat = activeCat.value
  return queryMatched.value.filter((it) => it.c === cat)
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredItems.value.length / pageSize.value)))

const safePage = computed(() => Math.min(Math.max(1, currentPage.value), totalPages.value))

const pagedItems = computed<IndexedItem[]>(() => {
  const start = (safePage.value - 1) * pageSize.value
  return filteredItems.value.slice(start, start + pageSize.value)
})

const rangeLabel = computed(() => {
  const total = filteredItems.value.length
  if (total === 0) return '共 0 条'
  const start = (safePage.value - 1) * pageSize.value + 1
  const end = Math.min(total, start + pageSize.value - 1)
  return `显示 ${start}–${end} / 共 ${total.toLocaleString()} 条`
})

watch([query, activeCat, exactMatch, pageSize], () => {
  currentPage.value = 1
  syncUrlQuery()
})

function applyQuickExample(example: string) {
  exactMatch.value = false
  activeCat.value = 'all'
  query.value = example
}

function clearSearch() {
  query.value = ''
  exactMatch.value = false
  activeCat.value = 'all'
}

async function copyId(item: IndexedItem) {
  if (typeof window === 'undefined') return
  const key = `${item.c}:${item.id}`
  let ok = false
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(item.id)
      ok = true
    }
  } catch {
    ok = false
  }

  if (!ok && typeof document !== 'undefined') {
    try {
      const textarea = document.createElement('textarea')
      textarea.value = item.id
      textarea.setAttribute('readonly', '')
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      ok = document.execCommand('copy')
      document.body.removeChild(textarea)
    } catch {
      ok = false
    }
  }

  if (ok) {
    copiedKey.value = key
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      if (copiedKey.value === key) copiedKey.value = ''
    }, 1500)
  }
}

function goPage(page: number) {
  currentPage.value = Math.min(Math.max(1, page), totalPages.value)
}
</script>

<template>
  <div class="id-lookup-root">
    <!-- Search bar & toggles -->
    <div class="id-lookup-controls">
      <div class="id-lookup-search-row">
        <div class="id-lookup-input-wrap">
          <input
            v-model="query"
            type="search"
            class="id-lookup-input"
            placeholder="输入客户端 ID、中文名、英文代号或多关键词（空格分隔，如：银灰 技能 / 领袖 萨卡兹）"
            aria-label="双向搜索 ID 或名称"
            autocomplete="off"
            spellcheck="false"
          />
          <button
            v-if="query"
            type="button"
            class="id-lookup-clear-btn"
            title="清空检索条件"
            @click="query = ''"
          >
            清空
          </button>
        </div>

        <label class="id-lookup-exact-toggle">
          <input v-model="exactMatch" type="checkbox" />
          <span>精确匹配</span>
        </label>
      </div>

      <div class="id-lookup-examples">
        <span class="id-lookup-examples-label">示例：</span>
        <button
          v-for="ex in QUICK_EXAMPLES"
          :key="ex"
          type="button"
          class="id-lookup-example-chip"
          @click="applyQuickExample(ex)"
        >
          {{ ex }}
        </button>
      </div>

      <!-- Category filter tabs -->
      <div class="id-lookup-tabs" role="tablist" aria-label="对象分类筛选">
        <button
          v-for="tab in CATEGORY_TABS"
          :key="tab.code"
          type="button"
          role="tab"
          :aria-selected="activeCat === tab.code"
          class="id-lookup-tab"
          :class="{ active: activeCat === tab.code }"
          @click="activeCat = tab.code"
        >
          <span>{{ tab.label }}</span>
          <span class="id-lookup-tab-count">{{ categoryCounts[tab.code].toLocaleString() }}</span>
        </button>
      </div>
    </div>

    <!-- Status / Pagination top bar -->
    <div class="id-lookup-toolbar">
      <div class="id-lookup-summary">
        <span v-if="loading">正在加载全量索引数据…</span>
        <span v-else-if="errorMsg" class="id-lookup-error">{{ errorMsg }}</span>
        <span v-else>
          {{ rangeLabel }}
          <template v-if="metaInfo.total && filteredItems.length !== metaInfo.total">
            （索引总量 {{ metaInfo.total.toLocaleString() }} 条）
          </template>
        </span>
      </div>

      <div v-if="!loading && !errorMsg" class="id-lookup-page-controls">
        <label class="id-lookup-size-select">
          <span>每页</span>
          <select v-model.number="pageSize" aria-label="每页显示条数">
            <option :value="50">50</option>
            <option :value="100">100</option>
            <option :value="200">200</option>
          </select>
          <span>条</span>
        </label>

        <div class="id-lookup-pager">
          <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
          <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
          <span class="id-lookup-page-num">{{ safePage }} / {{ totalPages }}</span>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
        </div>
      </div>
    </div>

    <!-- Main 4-column table -->
    <div class="id-lookup-table-wrap">
      <table class="id-lookup-table">
        <thead>
          <tr>
            <th class="col-cat">分类</th>
            <th class="col-id">客户端 ID</th>
            <th class="col-name">名称</th>
            <th class="col-sub">归属 / 备注</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="4" class="id-lookup-empty">正在读取静态索引（<code>id-lookup.json</code>）…</td>
          </tr>
          <tr v-else-if="errorMsg">
            <td colspan="4" class="id-lookup-empty id-lookup-error">{{ errorMsg }}</td>
          </tr>
          <tr v-else-if="pagedItems.length === 0">
            <td colspan="4" class="id-lookup-empty">
              未找到匹配条目。
              <button
                v-if="query || activeCat !== 'all' || exactMatch"
                type="button"
                class="id-lookup-reset-link"
                @click="clearSearch"
              >
                重置筛选条件
              </button>
            </td>
          </tr>
          <tr v-for="item in pagedItems" v-else :key="`${item.c}:${item.id}`">
            <td class="col-cat">
              <span class="id-cat-badge" :class="`cat-${item.c}`">
                {{ CATEGORY_META[item.c].short }}
              </span>
            </td>
            <td class="col-id">
              <div class="id-cell-inner">
                <code class="id-code">{{ item.id }}</code>
                <button
                  type="button"
                  class="id-copy-btn"
                  :class="{ copied: copiedKey === `${item.c}:${item.id}` }"
                  :title="`复制 ${item.id}`"
                  @click="copyId(item)"
                >
                  {{ copiedKey === `${item.c}:${item.id}` ? '已复制' : '复制' }}
                </button>
              </div>
            </td>
            <td class="col-name">
              <span class="id-name-text">{{ item.n }}</span>
            </td>
            <td class="col-sub">
              <span class="id-sub-text">{{ item.s || '—' }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Bottom pagination -->
    <div v-if="!loading && !errorMsg && totalPages > 1" class="id-lookup-toolbar id-lookup-toolbar-bottom">
      <div class="id-lookup-summary">{{ rangeLabel }}</div>
      <div class="id-lookup-pager">
        <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
        <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
        <span class="id-lookup-page-num">{{ safePage }} / {{ totalPages }}</span>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.id-lookup-root {
  margin: 20px 0 28px;
}

.id-lookup-controls {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg-soft);
}

.id-lookup-search-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.id-lookup-input-wrap {
  position: relative;
  flex: 1 1 320px;
  display: flex;
  align-items: center;
}

.id-lookup-input {
  width: 100%;
  padding: 9px 64px 9px 12px;
  font-size: 14px;
  line-height: 1.4;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 8px;
  outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}

.id-lookup-input:focus {
  border-color: var(--vp-c-brand-1);
  box-shadow: 0 0 0 2px var(--vp-c-brand-soft);
}

.id-lookup-clear-btn {
  position: absolute;
  right: 8px;
  padding: 3px 8px;
  font-size: 12px;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft);
  border: 1px solid var(--vp-c-divider);
  border-radius: 5px;
  cursor: pointer;
}

.id-lookup-clear-btn:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.id-lookup-exact-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  color: var(--vp-c-text-2);
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
}

.id-lookup-exact-toggle input {
  width: 15px;
  height: 15px;
  accent-color: var(--vp-c-brand-1);
  cursor: pointer;
}

.id-lookup-examples {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-3);
}

.id-lookup-examples-label {
  white-space: nowrap;
}

.id-lookup-example-chip {
  padding: 2px 8px;
  font-size: 12px;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 999px;
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease;
}

.id-lookup-example-chip:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.id-lookup-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.id-lookup-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  font-size: 13px;
  font-weight: 500;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 7px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.id-lookup-tab:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.id-lookup-tab.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.id-lookup-tab-count {
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  opacity: 0.85;
}

.id-lookup-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 14px 0 10px;
  font-size: 13px;
  color: var(--vp-c-text-2);
}

.id-lookup-toolbar-bottom {
  margin-top: 12px;
  margin-bottom: 0;
}

.id-lookup-page-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.id-lookup-size-select {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.id-lookup-size-select select {
  padding: 3px 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
}

.id-lookup-pager {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.id-lookup-pager button {
  padding: 3px 9px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
  cursor: pointer;
}

.id-lookup-pager button:hover:not(:disabled) {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.id-lookup-pager button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.id-lookup-page-num {
  min-width: 56px;
  text-align: center;
  font-family: var(--vp-font-family-mono);
  font-size: 12.5px;
}

.id-lookup-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg);
}

/* Override .vp-doc table { display: block } to keep crisp 4-column layout */
.id-lookup-table {
  display: table !important;
  width: 100%;
  min-width: 720px;
  margin: 0 !important;
  border-collapse: collapse;
  font-size: 13.5px;
  line-height: 1.55;
}

.id-lookup-table thead tr {
  border-top: none;
  background-color: var(--vp-c-bg-soft);
}

.id-lookup-table th {
  padding: 9px 12px;
  text-align: left;
  font-weight: 600;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft) !important;
  white-space: nowrap;
  border-bottom: 1px solid var(--vp-c-divider);
}

.id-lookup-table td {
  padding: 8px 12px;
  vertical-align: middle;
  border-top: 1px solid var(--vp-c-divider);
}

.id-lookup-table tbody tr:first-child td {
  border-top: none;
}

.id-lookup-table tbody tr:last-child {
  border-bottom: none;
}

.col-cat {
  width: 96px;
  white-space: nowrap;
}

.col-id {
  width: 280px;
  white-space: nowrap;
}

.col-name {
  min-width: 140px;
  width: 200px;
}

.col-sub {
  min-width: 220px;
}

.id-cat-badge {
  display: inline-block;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
  border-radius: 6px;
  white-space: nowrap;
}

.cat-char {
  color: #1d4ed8;
  background-color: rgba(59, 130, 246, 0.14);
}
.cat-token {
  color: #0f766e;
  background-color: rgba(20, 184, 166, 0.15);
}
.cat-enemy {
  color: #b91c1c;
  background-color: rgba(239, 68, 68, 0.14);
}
.cat-skill {
  color: #7e22ce;
  background-color: rgba(168, 85, 247, 0.15);
}
.cat-talent {
  color: #b45309;
  background-color: rgba(245, 158, 11, 0.16);
}
.cat-equip {
  color: #4338ca;
  background-color: rgba(99, 102, 241, 0.15);
}
.cat-buff {
  color: #be185d;
  background-color: rgba(236, 72, 153, 0.15);
}

:global(.dark) .cat-char {
  color: #93c5fd;
  background-color: rgba(59, 130, 246, 0.22);
}
:global(.dark) .cat-token {
  color: #5eead4;
  background-color: rgba(20, 184, 166, 0.22);
}
:global(.dark) .cat-enemy {
  color: #fca5a5;
  background-color: rgba(239, 68, 68, 0.22);
}
:global(.dark) .cat-skill {
  color: #d8b4fe;
  background-color: rgba(168, 85, 247, 0.22);
}
:global(.dark) .cat-talent {
  color: #fcd34d;
  background-color: rgba(245, 158, 11, 0.22);
}
:global(.dark) .cat-equip {
  color: #a5b4fc;
  background-color: rgba(99, 102, 241, 0.22);
}
:global(.dark) .cat-buff {
  color: #f9a8d4;
  background-color: rgba(236, 72, 153, 0.22);
}

.id-cell-inner {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
}

.id-code {
  font-size: 12.5px;
  font-family: var(--vp-font-family-mono);
  white-space: nowrap;
}

.id-copy-btn {
  padding: 2px 7px;
  font-size: 11.5px;
  line-height: 1.4;
  color: var(--vp-c-text-3);
  background-color: var(--vp-c-bg-soft);
  border: 1px solid var(--vp-c-divider);
  border-radius: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s ease;
}

.id-copy-btn:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.id-copy-btn.copied {
  color: #059669;
  border-color: #059669;
  background-color: rgba(16, 185, 129, 0.12);
}

:global(.dark) .id-copy-btn.copied {
  color: #34d399;
  border-color: #34d399;
}

.id-name-text {
  font-weight: 500;
  color: var(--vp-c-text-1);
  word-break: keep-all;
  overflow-wrap: break-word;
}

.id-sub-text {
  font-size: 13px;
  color: var(--vp-c-text-2);
  word-break: normal;
  overflow-wrap: break-word;
}

.id-lookup-empty {
  padding: 28px 16px !important;
  text-align: center;
  color: var(--vp-c-text-3);
}

.id-lookup-error {
  color: var(--vp-c-danger-1, #e5484d);
}

.id-lookup-reset-link {
  margin-left: 6px;
  padding: 0;
  font-size: inherit;
  color: var(--vp-c-brand-1);
  background: none;
  border: none;
  text-decoration: underline;
  cursor: pointer;
}
</style>
