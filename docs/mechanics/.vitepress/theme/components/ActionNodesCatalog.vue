<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { withBase } from 'vitepress'

type CategoryCode =
  | 'all'
  | 'flow'
  | 'blackboard'
  | 'buff'
  | 'damage'
  | 'target'
  | 'space'
  | 'unit'
  | 'skill'
  | 'visual'
  | 'special'

type ScopeFilter = 'all' | 'bson' | 'tail' | 'hot'
type SortMode = 'cnt_desc' | 'name_asc' | 'line_asc'

interface RawNodeItem {
  name: string
  cat: Exclude<CategoryCode, 'all'>
  summary: string
  rva: string
  line: number
  fields: string
  cnt: number
  refs: string[]
  hot: boolean
}

interface IndexedNodeItem extends RawNodeItem {
  _name: string
  _rva: string
  _hay: string
}

interface CatalogPayload {
  meta?: {
    clientVersion?: string
    dataVersion?: string
    total?: number
    bsonReferenced?: number
    bsonInstances?: number
    bsonTemplates?: number
    hotCount?: number
    counts?: Record<string, number>
  }
  items: RawNodeItem[]
}

const CATEGORY_TABS: Array<{ code: CategoryCode; label: string; short: string; aliases: string }> = [
  { code: 'all', label: '全部', short: '全部', aliases: '' },
  { code: 'flow', label: '流程与条件', short: '流程条件', aliases: 'flow 流程 条件 分支 逻辑' },
  { code: 'blackboard', label: '黑板与数值', short: '黑板数值', aliases: 'blackboard bb 黑板 数值 属性' },
  { code: 'buff', label: 'Buff 与异常状态', short: 'Buff/异常', aliases: 'buff 异常 状态 叠层' },
  { code: 'damage', label: '伤害治疗与元素', short: '伤治元素', aliases: 'damage heal ep 伤害 治疗 元素 护盾 闪避' },
  { code: 'target', label: '索敌筛选与校验', short: '索敌校验', aliases: 'target filter check 索敌 筛选 校验' },
  { code: 'space', label: '空间位移与地块', short: '空间地块', aliases: 'space tile physics 位移 地块 击退 拉拽 路线' },
  { code: 'unit', label: '单位召唤撤退与手牌', short: '单位手牌', aliases: 'unit summon card deck 召唤 撤退 手牌 牌库 费用' },
  { code: 'skill', label: '技能 SP 与弹药', short: '技能/SP', aliases: 'skill ability sp ammo 技能 能力 技力 弹药 冷却' },
  { code: 'visual', label: '弹道特效与表现', short: '弹道表现', aliases: 'visual projectile effect audio 弹道 特效 音效 动画 镜头 日志' },
  { code: 'special', label: '活动与玩法特化', short: '活动玩法', aliases: 'special act sandbox legion autochess roguelike 活动 玩法 生息 保全 肉鸽' },
]

const CATEGORY_META: Record<Exclude<CategoryCode, 'all'>, { label: string; short: string; aliases: string }> = {
  flow: CATEGORY_TABS[1],
  blackboard: CATEGORY_TABS[2],
  buff: CATEGORY_TABS[3],
  damage: CATEGORY_TABS[4],
  target: CATEGORY_TABS[5],
  space: CATEGORY_TABS[6],
  unit: CATEGORY_TABS[7],
  skill: CATEGORY_TABS[8],
  visual: CATEGORY_TABS[9],
  special: CATEGORY_TABS[10],
}

const SCOPE_OPTIONS: Array<{ code: ScopeFilter; label: string }> = [
  { code: 'all', label: '全部节点' },
  { code: 'bson', label: '仅 BSON 有引用' },
  { code: 'tail', label: '仅非高频节点' },
  { code: 'hot', label: '高频核心（37）' },
]

const VALID_CATS = new Set<string>(CATEGORY_TABS.map((t) => t.code))
const VALID_SCOPES = new Set<string>(SCOPE_OPTIONS.map((s) => s.code))
const VALID_SORTS = new Set<string>(['cnt_desc', 'name_asc', 'line_asc'])

const QUICK_EXAMPLES = [
  'Svash2',
  'DamageSplit',
  'Act44Side',
  '0x11196E0',
  '_buffKey 分摊',
  '手牌 费用',
]

const items = shallowRef<IndexedNodeItem[]>([])
const loading = ref(true)
const errorMsg = ref('')
const metaInfo = ref<NonNullable<CatalogPayload['meta']>>({})

const query = ref('')
const activeCat = ref<CategoryCode>('all')
const activeScope = ref<ScopeFilter>('all')
const sortMode = ref<SortMode>('cnt_desc')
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

function normalizeScope(raw: string | null): ScopeFilter {
  if (!raw) return 'all'
  const lower = raw.trim().toLowerCase()
  return VALID_SCOPES.has(lower) ? (lower as ScopeFilter) : 'all'
}

function normalizeSort(raw: string | null): SortMode {
  if (!raw) return 'cnt_desc'
  const lower = raw.trim().toLowerCase()
  return VALID_SORTS.has(lower) ? (lower as SortMode) : 'cnt_desc'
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
    if (activeScope.value !== 'all') {
      url.searchParams.set('scope', activeScope.value)
    } else {
      url.searchParams.delete('scope')
    }
    if (sortMode.value !== 'cnt_desc') {
      url.searchParams.set('sort', sortMode.value)
    } else {
      url.searchParams.delete('sort')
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
    const scopeParam = params.get('scope')
    const sortParam = params.get('sort')
    if (qParam) query.value = qParam
    if (catParam) activeCat.value = normalizeCat(catParam)
    if (scopeParam) activeScope.value = normalizeScope(scopeParam)
    if (sortParam) sortMode.value = normalizeSort(sortParam)
  }
  hydrated = true

  try {
    const res = await fetch(withBase('/data/action-nodes-catalog.json'))
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`)
    }
    const data = (await res.json()) as CatalogPayload
    metaInfo.value = data.meta ?? {}
    const indexed: IndexedNodeItem[] = new Array(data.items.length)
    for (let i = 0; i < data.items.length; i++) {
      const it = data.items[i]
      const nameLower = it.name.toLowerCase()
      const rvaLower = (it.rva || '').toLowerCase()
      const sumLower = it.summary.toLowerCase()
      const fieldsLower = (it.fields || '').toLowerCase()
      const refsLower = it.refs.length ? it.refs.join(' ').toLowerCase() : ''
      const catAlias = CATEGORY_META[it.cat]?.aliases ?? ''
      indexed[i] = {
        ...it,
        _name: nameLower,
        _rva: rvaLower,
        _hay: `${nameLower} ${sumLower} ${rvaLower} l${it.line} ${fieldsLower} ${refsLower} ${catAlias}`,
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

const scopeAndQueryMatched = computed<IndexedNodeItem[]>(() => {
  const all = items.value
  const scope = activeScope.value
  const raw = query.value.trim().toLowerCase()
  const tokens = raw ? raw.split(/\s+/).filter(Boolean) : []

  const matched: Array<{ item: IndexedNodeItem; score: number }> = []
  for (let i = 0; i < all.length; i++) {
    const it = all[i]
    if (scope === 'bson' && it.cnt <= 0) continue
    if (scope === 'tail' && it.hot) continue
    if (scope === 'hot' && !it.hot) continue

    if (tokens.length === 0) {
      matched.push({ item: it, score: 3 })
      continue
    }

    let ok = true
    for (let t = 0; t < tokens.length; t++) {
      if (!it._hay.includes(tokens[t])) {
        ok = false
        break
      }
    }
    if (!ok) continue

    let score = 3
    if (it._name === raw || it._rva === raw) {
      score = 0
    } else if (it._name.startsWith(raw) || it._rva.startsWith(raw)) {
      score = 1
    } else if (it._name.includes(raw) || tokens.some((tok) => it._name.includes(tok))) {
      score = 2
    }
    matched.push({ item: it, score })
  }

  const mode = sortMode.value
  matched.sort((a, b) => {
    if (tokens.length > 0 && a.score !== b.score) {
      return a.score - b.score
    }
    if (mode === 'name_asc') {
      return a.item._name.localeCompare(b.item._name)
    }
    if (mode === 'line_asc') {
      return a.item.line - b.item.line
    }
    if (b.item.cnt !== a.item.cnt) {
      return b.item.cnt - a.item.cnt
    }
    return a.item._name.localeCompare(b.item._name)
  })

  return matched.map((entry) => entry.item)
})

const categoryCounts = computed<Record<CategoryCode, number>>(() => {
  const counts: Record<CategoryCode, number> = {
    all: scopeAndQueryMatched.value.length,
    flow: 0,
    blackboard: 0,
    buff: 0,
    damage: 0,
    target: 0,
    space: 0,
    unit: 0,
    skill: 0,
    visual: 0,
    special: 0,
  }
  const list = scopeAndQueryMatched.value
  for (let i = 0; i < list.length; i++) {
    counts[list[i].cat] += 1
  }
  return counts
})

const filteredItems = computed<IndexedNodeItem[]>(() => {
  if (activeCat.value === 'all') return scopeAndQueryMatched.value
  const cat = activeCat.value
  return scopeAndQueryMatched.value.filter((it) => it.cat === cat)
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredItems.value.length / pageSize.value)))
const safePage = computed(() => Math.min(Math.max(1, currentPage.value), totalPages.value))

const pagedItems = computed<IndexedNodeItem[]>(() => {
  const start = (safePage.value - 1) * pageSize.value
  return filteredItems.value.slice(start, start + pageSize.value)
})

const rangeLabel = computed(() => {
  const total = filteredItems.value.length
  if (total === 0) return '共 0 个节点'
  const start = (safePage.value - 1) * pageSize.value + 1
  const end = Math.min(total, start + pageSize.value - 1)
  return `显示 ${start}–${end} / 共 ${total.toLocaleString()} 个节点`
})

const hotDocHref = computed(() => withBase('/status/action-nodes'))

watch([query, activeCat, activeScope, sortMode, pageSize], () => {
  currentPage.value = 1
  syncUrlQuery()
})

function applyQuickExample(example: string) {
  activeCat.value = 'all'
  activeScope.value = 'all'
  query.value = example
}

function clearFilters() {
  query.value = ''
  activeCat.value = 'all'
  activeScope.value = 'all'
  sortMode.value = 'cnt_desc'
}

async function copyText(text: string, key: string) {
  if (typeof window === 'undefined' || !text) return
  let ok = false
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text)
      ok = true
    }
  } catch {
    ok = false
  }

  if (!ok && typeof document !== 'undefined') {
    try {
      const textarea = document.createElement('textarea')
      textarea.value = text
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
  <div class="anc-root">
    <!-- Controls card -->
    <div class="anc-controls">
      <div class="anc-search-row">
        <div class="anc-input-wrap">
          <input
            v-model="query"
            type="search"
            class="anc-input"
            placeholder="多关键词空格 AND 检索：节点名 / 中文摘要 / RVA / 字段名 / BSON 模板键（如：_buffKey 分摊）"
            aria-label="检索 Action.Nodes 动作节点"
            autocomplete="off"
            spellcheck="false"
          />
          <button
            v-if="query"
            type="button"
            class="anc-clear-btn"
            title="清空检索关键词"
            @click="query = ''"
          >
            清空
          </button>
        </div>

        <label class="anc-sort-select">
          <span>排序</span>
          <select v-model="sortMode" aria-label="排序方式">
            <option value="cnt_desc">按引用频次降序</option>
            <option value="name_asc">按节点名 A–Z</option>
            <option value="line_asc">按 dump.cs 行号</option>
          </select>
        </label>
      </div>

      <!-- Scope filter & quick examples -->
      <div class="anc-sub-row">
        <div class="anc-scope-group" role="group" aria-label="快捷范围筛选">
          <button
            v-for="opt in SCOPE_OPTIONS"
            :key="opt.code"
            type="button"
            class="anc-scope-btn"
            :class="{ active: activeScope === opt.code }"
            @click="activeScope = opt.code"
          >
            {{ opt.label }}
          </button>
        </div>

        <div class="anc-examples">
          <span class="anc-examples-label">示例：</span>
          <button
            v-for="ex in QUICK_EXAMPLES"
            :key="ex"
            type="button"
            class="anc-example-chip"
            @click="applyQuickExample(ex)"
          >
            {{ ex }}
          </button>
        </div>
      </div>

      <!-- 10-category filter tabs -->
      <div class="anc-tabs" role="tablist" aria-label="功能大类筛选">
        <button
          v-for="tab in CATEGORY_TABS"
          :key="tab.code"
          type="button"
          role="tab"
          :aria-selected="activeCat === tab.code"
          class="anc-tab"
          :class="{ active: activeCat === tab.code }"
          @click="activeCat = tab.code"
        >
          <span>{{ tab.label }}</span>
          <span class="anc-tab-count">{{ categoryCounts[tab.code].toLocaleString() }}</span>
        </button>
      </div>
    </div>

    <!-- Top status & pagination bar -->
    <div class="anc-toolbar">
      <div class="anc-summary">
        <span v-if="loading">正在加载全量 Action.Nodes 索引…</span>
        <span v-else-if="errorMsg" class="anc-error">{{ errorMsg }}</span>
        <span v-else>
          {{ rangeLabel }}
          <template v-if="metaInfo.total">
            （全量 {{ metaInfo.total.toLocaleString() }} 类 · BSON 实引 {{ (metaInfo.bsonReferenced ?? 0).toLocaleString() }} 类）
          </template>
        </span>
      </div>

      <div v-if="!loading && !errorMsg" class="anc-page-controls">
        <label class="anc-size-select">
          <span>每页</span>
          <select v-model.number="pageSize" aria-label="每页显示条数">
            <option :value="50">50</option>
            <option :value="100">100</option>
            <option :value="200">200</option>
          </select>
          <span>条</span>
        </label>

        <div class="anc-pager">
          <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
          <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
          <span class="anc-page-num">{{ safePage }} / {{ totalPages }}</span>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
        </div>
      </div>
    </div>

    <!-- Strictly 4-column table -->
    <div class="anc-table-wrap">
      <table class="anc-table">
        <thead>
          <tr>
            <th class="col-node">分类与节点名</th>
            <th class="col-desc">简要摘要与关键字段</th>
            <th class="col-refs">BSON 引用点（频次）</th>
            <th class="col-src">源码定位（RVA / 行号）</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="4" class="anc-empty">正在读取静态索引（<code>action-nodes-catalog.json</code>）…</td>
          </tr>
          <tr v-else-if="errorMsg">
            <td colspan="4" class="anc-empty anc-error">{{ errorMsg }}</td>
          </tr>
          <tr v-else-if="pagedItems.length === 0">
            <td colspan="4" class="anc-empty">
              未找到匹配的 Action.Nodes 节点。
              <button
                v-if="query || activeCat !== 'all' || activeScope !== 'all'"
                type="button"
                class="anc-reset-link"
                @click="clearFilters"
              >
                重置全部筛选
              </button>
            </td>
          </tr>
          <tr v-for="item in pagedItems" v-else :key="item.name">
            <!-- Column 1: Category + Node Name + Copy -->
            <td class="col-node">
              <div class="anc-node-badges">
                <span class="anc-cat-badge" :class="`cat-${item.cat}`">
                  {{ CATEGORY_META[item.cat].short }}
                </span>
                <a
                  v-if="item.hot"
                  :href="hotDocHref"
                  class="anc-hot-badge"
                  title="见高频 Action.Nodes 词典详述"
                >
                  高频详解
                </a>
              </div>
              <div class="anc-node-name-row">
                <code class="anc-node-code">{{ item.name }}</code>
                <button
                  type="button"
                  class="anc-copy-btn"
                  :class="{ copied: copiedKey === `n:${item.name}` }"
                  :title="`复制节点类名 ${item.name}`"
                  @click="copyText(item.name, `n:${item.name}`)"
                >
                  {{ copiedKey === `n:${item.name}` ? '已复制' : '复制' }}
                </button>
              </div>
            </td>

            <!-- Column 2: Summary + Key Serialized Fields -->
            <td class="col-desc">
              <div class="anc-desc-summary">{{ item.summary }}</div>
              <div v-if="item.fields" class="anc-desc-fields">
                <span class="anc-fields-label">字段：</span>
                <code class="anc-fields-code">{{ item.fields }}</code>
              </div>
            </td>

            <!-- Column 3: BSON Ref Count + Representative Template Keys -->
            <td class="col-refs">
              <div class="anc-refs-top">
                <span class="anc-cnt-pill" :class="{ zero: item.cnt === 0 }">
                  {{ item.cnt > 0 ? `${item.cnt.toLocaleString()} 次` : '0 次（非 BSON 直引）' }}
                </span>
              </div>
              <div v-if="item.refs.length > 0" class="anc-ref-list">
                <code v-for="r in item.refs" :key="r" class="anc-ref-chip">{{ r }}</code>
              </div>
            </td>

            <!-- Column 4: RVA + Copy + dump.cs Line -->
            <td class="col-src">
              <div class="anc-rva-row">
                <code class="anc-rva-code">{{ item.rva || '—' }}</code>
                <button
                  v-if="item.rva"
                  type="button"
                  class="anc-copy-btn"
                  :class="{ copied: copiedKey === `r:${item.name}` }"
                  :title="`复制 RVA ${item.rva}`"
                  @click="copyText(item.rva, `r:${item.name}`)"
                >
                  {{ copiedKey === `r:${item.name}` ? '已复制' : '复制' }}
                </button>
              </div>
              <div class="anc-line-text">dump.cs:L{{ item.line }}</div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Bottom pagination -->
    <div v-if="!loading && !errorMsg && totalPages > 1" class="anc-toolbar anc-toolbar-bottom">
      <div class="anc-summary">{{ rangeLabel }}</div>
      <div class="anc-pager">
        <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
        <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
        <span class="anc-page-num">{{ safePage }} / {{ totalPages }}</span>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.anc-root {
  margin: 20px 0 28px;
}

.anc-controls {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg-soft);
}

.anc-search-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.anc-input-wrap {
  position: relative;
  flex: 1 1 340px;
  display: flex;
  align-items: center;
}

.anc-input {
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

.anc-input:focus {
  border-color: var(--vp-c-brand-1);
  box-shadow: 0 0 0 2px var(--vp-c-brand-soft);
}

.anc-clear-btn {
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

.anc-clear-btn:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.anc-sort-select {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--vp-c-text-2);
  white-space: nowrap;
}

.anc-sort-select select {
  padding: 6px 8px;
  font-size: 13px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 7px;
}

.anc-sub-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.anc-scope-group {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}

.anc-scope-btn {
  padding: 4px 10px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.anc-scope-btn:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.anc-scope-btn.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.anc-examples {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-3);
}

.anc-examples-label {
  white-space: nowrap;
}

.anc-example-chip {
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

.anc-example-chip:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.anc-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.anc-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  font-size: 12.5px;
  font-weight: 500;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 7px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.anc-tab:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.anc-tab.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.anc-tab-count {
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  opacity: 0.85;
}

.anc-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 14px 0 10px;
  font-size: 13px;
  color: var(--vp-c-text-2);
}

.anc-toolbar-bottom {
  margin-top: 12px;
  margin-bottom: 0;
}

.anc-page-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.anc-size-select {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.anc-size-select select {
  padding: 3px 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
}

.anc-pager {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.anc-pager button {
  padding: 3px 9px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
  cursor: pointer;
}

.anc-pager button:hover:not(:disabled) {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.anc-pager button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.anc-page-num {
  min-width: 56px;
  text-align: center;
  font-family: var(--vp-font-family-mono);
  font-size: 12.5px;
}

.anc-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg);
}

/* Override .vp-doc table { display: block } to preserve crisp 4-column layout */
.anc-table {
  display: table !important;
  width: 100%;
  min-width: 900px;
  margin: 0 !important;
  border-collapse: collapse;
  font-size: 13.5px;
  line-height: 1.55;
}

.anc-table thead tr {
  border-top: none;
  background-color: var(--vp-c-bg-soft);
}

.anc-table th {
  padding: 9px 12px;
  text-align: left;
  font-weight: 600;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft) !important;
  white-space: nowrap;
  border-bottom: 1px solid var(--vp-c-divider);
}

.anc-table td {
  padding: 9px 12px;
  vertical-align: top;
  border-top: 1px solid var(--vp-c-divider);
}

.anc-table tbody tr:first-child td {
  border-top: none;
}

.anc-table tbody tr:last-child {
  border-bottom: none;
}

.col-node {
  width: 265px;
  min-width: 230px;
}

.col-desc {
  min-width: 280px;
}

.col-refs {
  width: 230px;
  min-width: 195px;
}

.col-src {
  width: 155px;
  min-width: 145px;
  white-space: nowrap;
}

.anc-node-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-bottom: 5px;
}

.anc-cat-badge {
  display: inline-block;
  padding: 1px 7px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.45;
  border-radius: 5px;
  white-space: nowrap;
}

.anc-hot-badge {
  display: inline-block;
  padding: 1px 6px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.45;
  color: #b45309;
  background-color: rgba(245, 158, 11, 0.16);
  border-radius: 5px;
  text-decoration: none !important;
  white-space: nowrap;
}

.anc-hot-badge:hover {
  text-decoration: underline !important;
}

:global(.dark) .anc-hot-badge {
  color: #fcd34d;
  background-color: rgba(245, 158, 11, 0.22);
}

/* 10-category color palette (light + dark) */
.cat-flow { color: #4338ca; background-color: rgba(99, 102, 241, 0.14); }
.cat-blackboard { color: #0369a1; background-color: rgba(14, 165, 233, 0.14); }
.cat-buff { color: #be185d; background-color: rgba(236, 72, 153, 0.14); }
.cat-damage { color: #b91c1c; background-color: rgba(239, 68, 68, 0.14); }
.cat-target { color: #0f766e; background-color: rgba(20, 184, 166, 0.14); }
.cat-space { color: #15803d; background-color: rgba(34, 197, 94, 0.14); }
.cat-unit { color: #1d4ed8; background-color: rgba(59, 130, 246, 0.14); }
.cat-skill { color: #7e22ce; background-color: rgba(168, 85, 247, 0.14); }
.cat-visual { color: #b45309; background-color: rgba(245, 158, 11, 0.15); }
.cat-special { color: #475569; background-color: rgba(100, 116, 139, 0.15); }

:global(.dark) .cat-flow { color: #a5b4fc; background-color: rgba(99, 102, 241, 0.22); }
:global(.dark) .cat-blackboard { color: #7dd3fc; background-color: rgba(14, 165, 233, 0.22); }
:global(.dark) .cat-buff { color: #f9a8d4; background-color: rgba(236, 72, 153, 0.22); }
:global(.dark) .cat-damage { color: #fca5a5; background-color: rgba(239, 68, 68, 0.22); }
:global(.dark) .cat-target { color: #5eead4; background-color: rgba(20, 184, 166, 0.22); }
:global(.dark) .cat-space { color: #86efac; background-color: rgba(34, 197, 94, 0.22); }
:global(.dark) .cat-unit { color: #93c5fd; background-color: rgba(59, 130, 246, 0.22); }
:global(.dark) .cat-skill { color: #d8b4fe; background-color: rgba(168, 85, 247, 0.22); }
:global(.dark) .cat-visual { color: #fcd34d; background-color: rgba(245, 158, 11, 0.22); }
:global(.dark) .cat-special { color: #cbd5e1; background-color: rgba(148, 163, 184, 0.22); }

.anc-node-name-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.anc-node-code {
  font-size: 12.5px;
  font-weight: 600;
  font-family: var(--vp-font-family-mono);
  word-break: break-word;
  overflow-wrap: anywhere;
}

.anc-copy-btn {
  padding: 1px 6px;
  font-size: 11px;
  line-height: 1.4;
  color: var(--vp-c-text-3);
  background-color: var(--vp-c-bg-soft);
  border: 1px solid var(--vp-c-divider);
  border-radius: 5px;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.15s ease;
}

.anc-copy-btn:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.anc-copy-btn.copied {
  color: #059669;
  border-color: #059669;
  background-color: rgba(16, 185, 129, 0.12);
}

:global(.dark) .anc-copy-btn.copied {
  color: #34d399;
  border-color: #34d399;
}

.anc-desc-summary {
  font-weight: 500;
  color: var(--vp-c-text-1);
  word-break: normal;
  overflow-wrap: break-word;
}

.anc-desc-fields {
  margin-top: 4px;
  font-size: 12px;
  color: var(--vp-c-text-3);
  line-height: 1.45;
  word-break: break-word;
}

.anc-fields-label {
  user-select: none;
}

.anc-fields-code {
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-2);
  background: transparent !important;
  padding: 0 !important;
}

.anc-refs-top {
  margin-bottom: 4px;
}

.anc-cnt-pill {
  display: inline-block;
  padding: 1px 7px;
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  font-weight: 600;
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-radius: 5px;
  white-space: nowrap;
}

.anc-cnt-pill.zero {
  color: var(--vp-c-text-3);
  background-color: var(--vp-c-bg-soft);
  font-weight: 400;
}

.anc-ref-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.anc-ref-chip {
  display: inline-block;
  max-width: 100%;
  padding: 1px 5px !important;
  font-size: 11px !important;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft) !important;
  border: 1px solid var(--vp-c-divider);
  border-radius: 4px;
  word-break: break-all;
}

.anc-rva-row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.anc-rva-code {
  font-size: 12.5px;
  font-family: var(--vp-font-family-mono);
  white-space: nowrap;
}

.anc-line-text {
  margin-top: 3px;
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-3);
}

.anc-empty {
  padding: 28px 16px !important;
  text-align: center;
  color: var(--vp-c-text-3);
}

.anc-error {
  color: var(--vp-c-danger-1, #e5484d);
}

.anc-reset-link {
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
