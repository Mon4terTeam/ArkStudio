<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { withBase } from 'vitepress'

type MainTab = 'abilities' | 'env'

type AbilityCatCode =
  | 'all'
  | 'attack'
  | 'buff_aura'
  | 'summon_token'
  | 'skill_sp'
  | 'move_space'
  | 'damage_heal'
  | 'check_select'
  | 'visual_anim'
  | 'special'

type EnvCatCode = 'all' | 'core_base' | 'mainline_rogue' | 'sidestory' | 'mode_special'

type ScopeFilter = 'all' | 'documented' | 'staged'
type SortMode = 'name_asc' | 'line_asc' | 'doc_first'

interface RawAbilityItem {
  name: string
  base: string
  cat: Exclude<AbilityCatCode, 'all'>
  summary: string
  fields: string
  entry: string
  rva: string
  line: number
  doc?: string
}

interface RawEnvItem {
  name: string
  base: string
  cat: Exclude<EnvCatCode, 'all'>
  summary: string
  fields: string
  entry: string
  rva: string
  line: number
  stages: string[]
  doc?: string
}

interface IndexedCatalogItem {
  name: string
  base: string
  cat: string
  summary: string
  fields: string
  entry: string
  rva: string
  line: number
  stages: string[]
  doc: string
  _name: string
  _rva: string
  _hay: string
}

interface LongtailPayload {
  meta?: {
    clientVersion?: string
    dataVersion?: string
    abilitiesTotal?: number
    abilitiesDocCount?: number
    envTotal?: number
    envDocCount?: number
    envStageMappedCount?: number
  }
  abilities: RawAbilityItem[]
  env_managers: RawEnvItem[]
}

const ABILITY_TABS: Array<{ code: AbilityCatCode; label: string; short: string; aliases: string }> = [
  { code: 'all', label: '全部', short: '全部', aliases: '' },
  { code: 'attack', label: '攻击与连击', short: '攻击连击', aliases: 'attack melee ranged 攻击 连击 弹道 充能 浮游' },
  { code: 'buff_aura', label: '光环与被动', short: '光环被动', aliases: 'buff aura passive 光环 被动 开关 叠层' },
  { code: 'summon_token', label: '召唤与装置', short: '召唤装置', aliases: 'summon token tile 召唤 装置 地块 监听 传送带' },
  { code: 'skill_sp', label: '技能与技力', short: '技能技力', aliases: 'skill sp group 技能 技力 能力组 弹药 装填 黑板' },
  { code: 'move_space', label: '空间范围与位移', short: '空间位移', aliases: 'move space range trace 范围 追踪 拉拽 位移 拦截' },
  { code: 'damage_heal', label: '伤害治疗与分摊', short: '伤治分摊', aliases: 'damage heal steal 伤害 治疗 元素奶 窃取 分摊 反击' },
  { code: 'check_select', label: '条件校验与多路选择', short: '校验选择', aliases: 'check checker select 条件 校验 选择器 免疫' },
  { code: 'visual_anim', label: '表现与特效', short: '表现特效', aliases: 'visual anim effect audio 动画 特效 音效 描边' },
  { code: 'special', label: '干员与玩法特化', short: '干员玩法', aliases: 'special operator boss mode 干员 首领 活动 肉鸽 竞速' },
]

const ENV_TABS: Array<{ code: EnvCatCode; label: string; short: string; aliases: string }> = [
  { code: 'all', label: '全部', short: '全部', aliases: '' },
  { code: 'core_base', label: '通用底座', short: '通用底座', aliases: 'core base periodic selector 通用 周期 天气 迷雾 狂欢 污染' },
  { code: 'mainline_rogue', label: '主线与肉鸽', short: '主线肉鸽', aliases: 'mainline rogue 主线 章节 肉鸽 集成战略' },
  { code: 'sidestory', label: '活动 SS', short: '活动 SS', aliases: 'sidestory act side 活动 剧情 月光 烟花 染色 雪崩' },
  { code: 'mode_special', label: '玩法模式', short: '玩法模式', aliases: 'mode sandbox coop arkdex halfidle 生息演算 联机 奇象 半放置 斗蛐蛐 足球' },
]

const CAT_SHORT_MAP: Record<string, string> = Object.fromEntries(
  [...ABILITY_TABS, ...ENV_TABS].map((t) => [t.code, t.short]),
)

const CAT_ALIAS_MAP: Record<string, string> = Object.fromEntries(
  [...ABILITY_TABS, ...ENV_TABS].map((t) => [t.code, t.aliases]),
)

const VALID_ABILITY_CATS = new Set<string>(ABILITY_TABS.map((t) => t.code))
const VALID_ENV_CATS = new Set<string>(ENV_TABS.map((t) => t.code))
const VALID_SCOPES = new Set<string>(['all', 'documented', 'staged'])
const VALID_SORTS = new Set<string>(['name_asc', 'line_asc', 'doc_first'])

const QUICK_EXAMPLES_ABILITY = [
  'Toggleable',
  'Checker',
  'Aura',
  'Svash2',
  'TileListener',
  '0xFFC260',
]

const QUICK_EXAMPLES_ENV = [
  'Act38Side',
  'PV-ST-1',
  'Mainline',
  'SandboxV3',
  '月光',
  '0x7C5970',
]

const abilityItems = shallowRef<IndexedCatalogItem[]>([])
const envItems = shallowRef<IndexedCatalogItem[]>([])
const loading = ref(true)
const errorMsg = ref('')
const metaInfo = ref<NonNullable<LongtailPayload['meta']>>({})

const activeTab = ref<MainTab>('abilities')
const query = ref('')
const activeCat = ref<string>('all')
const activeScope = ref<ScopeFilter>('all')
const sortMode = ref<SortMode>('name_asc')
const pageSize = ref(50)
const currentPage = ref(1)

const copiedKey = ref('')
let copyTimer: ReturnType<typeof setTimeout> | null = null
let hydrated = false

function normalizeTab(raw: string | null): MainTab {
  if (!raw) return 'abilities'
  const lower = raw.trim().toLowerCase()
  return lower === 'env' || lower === 'env_managers' ? 'env' : 'abilities'
}

function normalizeCat(tab: MainTab, raw: string | null): string {
  if (!raw) return 'all'
  const lower = raw.trim().toLowerCase()
  const valid = tab === 'abilities' ? VALID_ABILITY_CATS : VALID_ENV_CATS
  return valid.has(lower) ? lower : 'all'
}

function normalizeScope(tab: MainTab, raw: string | null): ScopeFilter {
  if (!raw) return 'all'
  const lower = raw.trim().toLowerCase()
  if (!VALID_SCOPES.has(lower)) return 'all'
  if (tab === 'abilities' && lower === 'staged') return 'all'
  return lower as ScopeFilter
}

function normalizeSort(raw: string | null): SortMode {
  if (!raw) return 'name_asc'
  const lower = raw.trim().toLowerCase()
  return VALID_SORTS.has(lower) ? (lower as SortMode) : 'name_asc'
}

function syncUrlQuery() {
  if (!hydrated || typeof window === 'undefined') return
  try {
    const url = new URL(window.location.href)
    if (activeTab.value !== 'abilities') {
      url.searchParams.set('tab', activeTab.value)
    } else {
      url.searchParams.delete('tab')
    }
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
    if (sortMode.value !== 'name_asc') {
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

function indexAbility(it: RawAbilityItem): IndexedCatalogItem {
  const nameLower = it.name.toLowerCase()
  const baseLower = (it.base || '').toLowerCase()
  const rvaLower = (it.rva || '').toLowerCase()
  const entryLower = (it.entry || '').toLowerCase()
  const sumLower = it.summary.toLowerCase()
  const fieldsLower = (it.fields || '').toLowerCase()
  const docLower = (it.doc || '').toLowerCase()
  const catAlias = CAT_ALIAS_MAP[it.cat] ?? ''
  return {
    name: it.name,
    base: it.base,
    cat: it.cat,
    summary: it.summary,
    fields: it.fields || '',
    entry: it.entry || '',
    rva: it.rva || '',
    line: it.line,
    stages: [],
    doc: it.doc || '',
    _name: nameLower,
    _rva: rvaLower,
    _hay: `${nameLower} ${baseLower} ${sumLower} ${entryLower} ${rvaLower} l${it.line} ${fieldsLower} ${docLower} ${catAlias}`,
  }
}

function indexEnv(it: RawEnvItem): IndexedCatalogItem {
  const nameLower = it.name.toLowerCase()
  const baseLower = (it.base || '').toLowerCase()
  const rvaLower = (it.rva || '').toLowerCase()
  const entryLower = (it.entry || '').toLowerCase()
  const sumLower = it.summary.toLowerCase()
  const fieldsLower = (it.fields || '').toLowerCase()
  const stages = Array.isArray(it.stages) ? it.stages : []
  const stagesLower = stages.length ? stages.join(' ').toLowerCase() : ''
  const docLower = (it.doc || '').toLowerCase()
  const catAlias = CAT_ALIAS_MAP[it.cat] ?? ''
  return {
    name: it.name,
    base: it.base,
    cat: it.cat,
    summary: it.summary,
    fields: it.fields || '',
    entry: it.entry || '',
    rva: it.rva || '',
    line: it.line,
    stages,
    doc: it.doc || '',
    _name: nameLower,
    _rva: rvaLower,
    _hay: `${nameLower} ${baseLower} ${sumLower} ${entryLower} ${rvaLower} l${it.line} ${fieldsLower} ${stagesLower} ${docLower} ${catAlias}`,
  }
}

onMounted(async () => {
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search)
    const tabParam = normalizeTab(params.get('tab'))
    activeTab.value = tabParam
    const qParam = params.get('q')
    if (qParam) query.value = qParam
    activeCat.value = normalizeCat(tabParam, params.get('cat'))
    activeScope.value = normalizeScope(tabParam, params.get('scope'))
    sortMode.value = normalizeSort(params.get('sort'))
  }
  hydrated = true

  try {
    const res = await fetch(withBase('/data/longtail-catalog.json'))
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`)
    }
    const data = (await res.json()) as LongtailPayload
    metaInfo.value = data.meta ?? {}
    abilityItems.value = (data.abilities ?? []).map(indexAbility)
    envItems.value = (data.env_managers ?? []).map(indexEnv)
  } catch (err) {
    errorMsg.value = err instanceof Error ? `数据加载失败：${err.message}` : '数据加载失败'
  } finally {
    loading.value = false
  }
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})

const activeList = computed<IndexedCatalogItem[]>(() =>
  activeTab.value === 'abilities' ? abilityItems.value : envItems.value,
)

const currentCatTabs = computed(() =>
  activeTab.value === 'abilities' ? ABILITY_TABS : ENV_TABS,
)

const currentQuickExamples = computed(() =>
  activeTab.value === 'abilities' ? QUICK_EXAMPLES_ABILITY : QUICK_EXAMPLES_ENV,
)

const scopeOptions = computed<Array<{ code: ScopeFilter; label: string }>>(() => {
  if (activeTab.value === 'env') {
    return [
      { code: 'all', label: '全部条目' },
      { code: 'documented', label: '已有专题详述' },
      { code: 'staged', label: '已映射关卡' },
    ]
  }
  return [
    { code: 'all', label: '全部条目' },
    { code: 'documented', label: '已有专题详述' },
  ]
})

const scopeAndQueryMatched = computed<IndexedCatalogItem[]>(() => {
  const all = activeList.value
  const scope = activeScope.value
  const raw = query.value.trim().toLowerCase()
  const tokens = raw ? raw.split(/\s+/).filter(Boolean) : []

  const matched: Array<{ item: IndexedCatalogItem; score: number }> = []
  for (let i = 0; i < all.length; i++) {
    const it = all[i]
    if (scope === 'documented' && !it.doc) continue
    if (scope === 'staged' && it.stages.length === 0) continue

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
    if (mode === 'doc_first') {
      const ad = a.item.doc ? 0 : 1
      const bd = b.item.doc ? 0 : 1
      if (ad !== bd) return ad - bd
      return a.item._name.localeCompare(b.item._name)
    }
    if (mode === 'line_asc') {
      return a.item.line - b.item.line
    }
    return a.item._name.localeCompare(b.item._name)
  })

  return matched.map((entry) => entry.item)
})

const categoryCounts = computed<Record<string, number>>(() => {
  const counts: Record<string, number> = { all: scopeAndQueryMatched.value.length }
  const tabs = currentCatTabs.value
  for (let i = 0; i < tabs.length; i++) {
    if (tabs[i].code !== 'all') counts[tabs[i].code] = 0
  }
  const list = scopeAndQueryMatched.value
  for (let i = 0; i < list.length; i++) {
    const c = list[i].cat
    counts[c] = (counts[c] ?? 0) + 1
  }
  return counts
})

const filteredItems = computed<IndexedCatalogItem[]>(() => {
  if (activeCat.value === 'all') return scopeAndQueryMatched.value
  const cat = activeCat.value
  return scopeAndQueryMatched.value.filter((it) => it.cat === cat)
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredItems.value.length / pageSize.value)))
const safePage = computed(() => Math.min(Math.max(1, currentPage.value), totalPages.value))

const pagedItems = computed<IndexedCatalogItem[]>(() => {
  const start = (safePage.value - 1) * pageSize.value
  return filteredItems.value.slice(start, start + pageSize.value)
})

const rangeLabel = computed(() => {
  const total = filteredItems.value.length
  const unit = activeTab.value === 'abilities' ? '个能力组件' : '个环境管理器'
  if (total === 0) return `共 0 ${unit}`
  const start = (safePage.value - 1) * pageSize.value + 1
  const end = Math.min(total, start + pageSize.value - 1)
  return `显示 ${start}–${end} / 共 ${total.toLocaleString()} ${unit}`
})

function switchMainTab(tab: MainTab) {
  if (activeTab.value === tab) return
  activeTab.value = tab
  activeCat.value = 'all'
  if (tab === 'abilities' && activeScope.value === 'staged') {
    activeScope.value = 'all'
  }
  currentPage.value = 1
}

watch([activeTab, query, activeCat, activeScope, sortMode, pageSize], () => {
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
  sortMode.value = 'name_asc'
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

function formatDocLabel(docUrl: string): string {
  if (!docUrl) return ''
  if (docUrl === '/unit/ability-components') return '能力组件详述'
  if (docUrl.startsWith('/special/')) return '机制专题'
  if (docUrl.startsWith('/stage/')) return '关卡专题'
  if (docUrl.startsWith('/unit/skill/')) return '技能专题'
  return '详述'
}
</script>

<template>
  <div class="ltc-root">
    <!-- Top Dual Main Tabs -->
    <div class="ltc-main-tabs" role="tablist" aria-label="速查大类切换">
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'abilities'"
        class="ltc-main-tab"
        :class="{ active: activeTab === 'abilities' }"
        @click="switchMainTab('abilities')"
      >
        <span class="ltc-main-tab-title">能力组件 Abilities</span>
        <span class="ltc-main-tab-count">
          {{ (metaInfo.abilitiesTotal ?? abilityItems.length).toLocaleString() }}
        </span>
      </button>
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'env'"
        class="ltc-main-tab"
        :class="{ active: activeTab === 'env' }"
        @click="switchMainTab('env')"
      >
        <span class="ltc-main-tab-title">环境管理器 EnvManager</span>
        <span class="ltc-main-tab-count">
          {{ (metaInfo.envTotal ?? envItems.length).toLocaleString() }}
        </span>
      </button>
    </div>

    <!-- Controls card -->
    <div class="ltc-controls">
      <div class="ltc-search-row">
        <div class="ltc-input-wrap">
          <input
            v-model="query"
            type="search"
            class="ltc-input"
            :placeholder="
              activeTab === 'abilities'
                ? '多关键词空格 AND 检索：类名 / 父类 / 中文摘要 / 序列化字段 / 入口方法 / RVA（如：Checker _minHpRatio）'
                : '多关键词空格 AND 检索：类名 / 关卡代号 / 活动关名 / 中文摘要 / 配置字段 / RVA（如：Act38Side PV-ST-1）'
            "
            aria-label="检索能力组件与环境管理器"
            autocomplete="off"
            spellcheck="false"
          />
          <button
            v-if="query"
            type="button"
            class="ltc-clear-btn"
            title="清空检索关键词"
            @click="query = ''"
          >
            清空
          </button>
        </div>

        <label class="ltc-sort-select">
          <span>排序</span>
          <select v-model="sortMode" aria-label="排序方式">
            <option value="name_asc">按类名 A–Z</option>
            <option value="line_asc">按 dump.cs 行号</option>
            <option value="doc_first">优先已有专题详述</option>
          </select>
        </label>
      </div>

      <!-- Scope filter & quick examples -->
      <div class="ltc-sub-row">
        <div class="ltc-scope-group" role="group" aria-label="快捷范围筛选">
          <button
            v-for="opt in scopeOptions"
            :key="opt.code"
            type="button"
            class="ltc-scope-btn"
            :class="{ active: activeScope === opt.code }"
            @click="activeScope = opt.code"
          >
            {{ opt.label }}
          </button>
        </div>

        <div class="ltc-examples">
          <span class="ltc-examples-label">示例：</span>
          <button
            v-for="ex in currentQuickExamples"
            :key="ex"
            type="button"
            class="ltc-example-chip"
            @click="applyQuickExample(ex)"
          >
            {{ ex }}
          </button>
        </div>
      </div>

      <!-- Sub-category filter tabs -->
      <div class="ltc-tabs" role="tablist" aria-label="功能子分类筛选">
        <button
          v-for="tab in currentCatTabs"
          :key="tab.code"
          type="button"
          role="tab"
          :aria-selected="activeCat === tab.code"
          class="ltc-tab"
          :class="{ active: activeCat === tab.code }"
          @click="activeCat = tab.code"
        >
          <span>{{ tab.label }}</span>
          <span class="ltc-tab-count">{{ (categoryCounts[tab.code] ?? 0).toLocaleString() }}</span>
        </button>
      </div>
    </div>

    <!-- Top status & pagination bar -->
    <div class="ltc-toolbar">
      <div class="ltc-summary">
        <span v-if="loading">正在加载全量能力组件与环境管理器索引…</span>
        <span v-else-if="errorMsg" class="ltc-error">{{ errorMsg }}</span>
        <span v-else>
          {{ rangeLabel }}
          <template v-if="activeTab === 'abilities' && metaInfo.abilitiesTotal">
            （全量 {{ metaInfo.abilitiesTotal.toLocaleString() }} 类 · 专题直达 {{ (metaInfo.abilitiesDocCount ?? 0).toLocaleString() }} 类）
          </template>
          <template v-else-if="activeTab === 'env' && metaInfo.envTotal">
            （全量 {{ metaInfo.envTotal.toLocaleString() }} 类 · 关卡映射 {{ (metaInfo.envStageMappedCount ?? 0).toLocaleString() }} 类 · 专题直达 {{ (metaInfo.envDocCount ?? 0).toLocaleString() }} 类）
          </template>
        </span>
      </div>

      <div v-if="!loading && !errorMsg" class="ltc-page-controls">
        <label class="ltc-size-select">
          <span>每页</span>
          <select v-model.number="pageSize" aria-label="每页显示条数">
            <option :value="50">50</option>
            <option :value="100">100</option>
            <option :value="200">200</option>
          </select>
          <span>条</span>
        </label>

        <div class="ltc-pager">
          <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
          <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
          <span class="ltc-page-num">{{ safePage }} / {{ totalPages }}</span>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
          <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
        </div>
      </div>
    </div>

    <!-- Strictly 4-column table -->
    <div class="ltc-table-wrap">
      <table class="ltc-table">
        <thead>
          <tr>
            <th class="col-cls">分类与类名</th>
            <th class="col-desc">中文摘要与核心字段</th>
            <th class="col-rel">
              {{ activeTab === 'abilities' ? '父类与入口方法' : '关联关卡与入口' }}
            </th>
            <th class="col-src">源码定位（RVA / 行号）</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading">
            <td colspan="4" class="ltc-empty">正在读取静态索引（<code>longtail-catalog.json</code>）…</td>
          </tr>
          <tr v-else-if="errorMsg">
            <td colspan="4" class="ltc-empty ltc-error">{{ errorMsg }}</td>
          </tr>
          <tr v-else-if="pagedItems.length === 0">
            <td colspan="4" class="ltc-empty">
              未找到匹配的条目。
              <button
                v-if="query || activeCat !== 'all' || activeScope !== 'all'"
                type="button"
                class="ltc-reset-link"
                @click="clearFilters"
              >
                重置全部筛选
              </button>
            </td>
          </tr>
          <tr v-for="item in pagedItems" v-else :key="`${activeTab}:${item.name}`">
            <!-- Column 1: Category + Doc Link + Class Name + Copy -->
            <td class="col-cls">
              <div class="ltc-badges">
                <span class="ltc-cat-badge" :class="`cat-${item.cat}`">
                  {{ CAT_SHORT_MAP[item.cat] || item.cat }}
                </span>
                <a
                  v-if="item.doc"
                  :href="withBase(item.doc)"
                  class="ltc-doc-badge"
                  :title="`前往专题页：${item.doc}`"
                >
                  {{ formatDocLabel(item.doc) }}
                </a>
              </div>
              <div class="ltc-name-row">
                <code class="ltc-name-code">{{ item.name }}</code>
                <button
                  type="button"
                  class="ltc-copy-btn"
                  :class="{ copied: copiedKey === `n:${item.name}` }"
                  :title="`复制类名 ${item.name}`"
                  @click="copyText(item.name, `n:${item.name}`)"
                >
                  {{ copiedKey === `n:${item.name}` ? '已复制' : '复制' }}
                </button>
              </div>
            </td>

            <!-- Column 2: Summary + Top 5 Fields -->
            <td class="col-desc">
              <div class="ltc-desc-summary">{{ item.summary }}</div>
              <div v-if="item.fields" class="ltc-desc-fields">
                <span class="ltc-fields-label">字段：</span>
                <code class="ltc-fields-code">{{ item.fields }}</code>
              </div>
            </td>

            <!-- Column 3: Base/Entry (Abilities) OR Stages/Entry (Env) -->
            <td class="col-rel">
              <template v-if="activeTab === 'abilities'">
                <div class="ltc-rel-row">
                  <span class="ltc-rel-label">继承：</span>
                  <code class="ltc-rel-chip">{{ item.base || '—' }}</code>
                </div>
                <div v-if="item.entry" class="ltc-rel-row ltc-rel-sub">
                  <span class="ltc-rel-label">入口：</span>
                  <code class="ltc-entry-code">{{ item.entry }}</code>
                </div>
              </template>
              <template v-else>
                <div v-if="item.stages.length > 0" class="ltc-stage-list">
                  <span v-for="st in item.stages" :key="st" class="ltc-stage-chip">{{ st }}</span>
                </div>
                <div class="ltc-rel-row" :class="{ 'ltc-rel-sub': item.stages.length > 0 }">
                  <span class="ltc-rel-label">继承：</span>
                  <code class="ltc-rel-chip">{{ item.base || '—' }}</code>
                </div>
                <div v-if="item.entry" class="ltc-rel-row ltc-rel-sub">
                  <span class="ltc-rel-label">入口：</span>
                  <code class="ltc-entry-code">{{ item.entry }}</code>
                </div>
              </template>
            </td>

            <!-- Column 4: RVA + Copy + dump.cs Line -->
            <td class="col-src">
              <div class="ltc-rva-row">
                <code class="ltc-rva-code">{{ item.rva || '—' }}</code>
                <button
                  v-if="item.rva"
                  type="button"
                  class="ltc-copy-btn"
                  :class="{ copied: copiedKey === `r:${item.name}` }"
                  :title="`复制 RVA ${item.rva}`"
                  @click="copyText(item.rva, `r:${item.name}`)"
                >
                  {{ copiedKey === `r:${item.name}` ? '已复制' : '复制' }}
                </button>
              </div>
              <div class="ltc-line-text">dump.cs:L{{ item.line }}</div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Bottom pagination -->
    <div v-if="!loading && !errorMsg && totalPages > 1" class="ltc-toolbar ltc-toolbar-bottom">
      <div class="ltc-summary">{{ rangeLabel }}</div>
      <div class="ltc-pager">
        <button type="button" :disabled="safePage <= 1" @click="goPage(1)">首页</button>
        <button type="button" :disabled="safePage <= 1" @click="goPage(safePage - 1)">上一页</button>
        <span class="ltc-page-num">{{ safePage }} / {{ totalPages }}</span>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(safePage + 1)">下一页</button>
        <button type="button" :disabled="safePage >= totalPages" @click="goPage(totalPages)">末页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ltc-root {
  margin: 20px 0 28px;
}

.ltc-main-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.ltc-main-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 9px 16px;
  font-size: 14px;
  font-weight: 600;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft);
  border: 1px solid var(--vp-c-divider);
  border-radius: 9px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.ltc-main-tab:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-main-tab.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.ltc-main-tab-count {
  padding: 1px 7px;
  font-size: 12px;
  font-family: var(--vp-font-family-mono);
  background-color: var(--vp-c-bg);
  border-radius: 999px;
  border: 1px solid var(--vp-c-divider);
}

.ltc-main-tab.active .ltc-main-tab-count {
  border-color: var(--vp-c-brand-1);
}

.ltc-controls {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg-soft);
}

.ltc-search-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.ltc-input-wrap {
  position: relative;
  flex: 1 1 340px;
  display: flex;
  align-items: center;
}

.ltc-input {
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

.ltc-input:focus {
  border-color: var(--vp-c-brand-1);
  box-shadow: 0 0 0 2px var(--vp-c-brand-soft);
}

.ltc-clear-btn {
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

.ltc-clear-btn:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-sort-select {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--vp-c-text-2);
  white-space: nowrap;
}

.ltc-sort-select select {
  padding: 6px 8px;
  font-size: 13px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 7px;
}

.ltc-sub-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.ltc-scope-group {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ltc-scope-btn {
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

.ltc-scope-btn:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-scope-btn.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.ltc-examples {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-3);
}

.ltc-examples-label {
  white-space: nowrap;
}

.ltc-example-chip {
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

.ltc-example-chip:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ltc-tab {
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

.ltc-tab:hover {
  color: var(--vp-c-text-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-tab.active {
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-color: var(--vp-c-brand-1);
}

.ltc-tab-count {
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  opacity: 0.85;
}

.ltc-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 14px 0 10px;
  font-size: 13px;
  color: var(--vp-c-text-2);
}

.ltc-toolbar-bottom {
  margin-top: 12px;
  margin-bottom: 0;
}

.ltc-page-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.ltc-size-select {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.ltc-size-select select {
  padding: 3px 6px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
}

.ltc-pager {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.ltc-pager button {
  padding: 3px 9px;
  font-size: 12.5px;
  color: var(--vp-c-text-1);
  background-color: var(--vp-c-bg);
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
  cursor: pointer;
}

.ltc-pager button:hover:not(:disabled) {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-pager button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.ltc-page-num {
  min-width: 56px;
  text-align: center;
  font-family: var(--vp-font-family-mono);
  font-size: 12.5px;
}

.ltc-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--vp-c-divider);
  border-radius: 10px;
  background-color: var(--vp-c-bg);
}

/* Override .vp-doc table { display: block } to preserve crisp 4-column layout without vertical CJK wrapping */
.ltc-table {
  display: table !important;
  width: 100%;
  min-width: 920px;
  margin: 0 !important;
  border-collapse: collapse;
  font-size: 13.5px;
  line-height: 1.55;
}

.ltc-table thead tr {
  border-top: none;
  background-color: var(--vp-c-bg-soft);
}

.ltc-table th {
  padding: 9px 12px;
  text-align: left;
  font-weight: 600;
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft) !important;
  white-space: nowrap;
  border-bottom: 1px solid var(--vp-c-divider);
}

.ltc-table td {
  padding: 9px 12px;
  vertical-align: top;
  border-top: 1px solid var(--vp-c-divider);
}

.ltc-table tbody tr:first-child td {
  border-top: none;
}

.ltc-table tbody tr:last-child {
  border-bottom: none;
}

.col-cls {
  width: 265px;
  min-width: 230px;
}

.col-desc {
  min-width: 280px;
}

.col-rel {
  width: 240px;
  min-width: 205px;
}

.col-src {
  width: 160px;
  min-width: 148px;
  white-space: nowrap;
}

.ltc-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-bottom: 5px;
}

.ltc-cat-badge {
  display: inline-block;
  padding: 1px 7px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.45;
  border-radius: 5px;
  white-space: nowrap;
}

.ltc-doc-badge {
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

.ltc-doc-badge:hover {
  text-decoration: underline !important;
}

:global(.dark) .ltc-doc-badge {
  color: #fcd34d;
  background-color: rgba(245, 158, 11, 0.22);
}

/* Category color palette (light + dark) */
.cat-attack { color: #b91c1c; background-color: rgba(239, 68, 68, 0.14); }
.cat-buff_aura { color: #be185d; background-color: rgba(236, 72, 153, 0.14); }
.cat-summon_token { color: #1d4ed8; background-color: rgba(59, 130, 246, 0.14); }
.cat-skill_sp { color: #7e22ce; background-color: rgba(168, 85, 247, 0.14); }
.cat-move_space { color: #15803d; background-color: rgba(34, 197, 94, 0.14); }
.cat-damage_heal { color: #c2410c; background-color: rgba(249, 115, 22, 0.14); }
.cat-check_select { color: #0f766e; background-color: rgba(20, 184, 166, 0.14); }
.cat-visual_anim { color: #b45309; background-color: rgba(245, 158, 11, 0.15); }
.cat-special { color: #475569; background-color: rgba(100, 116, 139, 0.15); }

.cat-core_base { color: #0369a1; background-color: rgba(14, 165, 233, 0.14); }
.cat-mainline_rogue { color: #4338ca; background-color: rgba(99, 102, 241, 0.14); }
.cat-sidestory { color: #be185d; background-color: rgba(236, 72, 153, 0.14); }
.cat-mode_special { color: #15803d; background-color: rgba(34, 197, 94, 0.14); }

:global(.dark) .cat-attack { color: #fca5a5; background-color: rgba(239, 68, 68, 0.22); }
:global(.dark) .cat-buff_aura { color: #f9a8d4; background-color: rgba(236, 72, 153, 0.22); }
:global(.dark) .cat-summon_token { color: #93c5fd; background-color: rgba(59, 130, 246, 0.22); }
:global(.dark) .cat-skill_sp { color: #d8b4fe; background-color: rgba(168, 85, 247, 0.22); }
:global(.dark) .cat-move_space { color: #86efac; background-color: rgba(34, 197, 94, 0.22); }
:global(.dark) .cat-damage_heal { color: #fdba74; background-color: rgba(249, 115, 22, 0.22); }
:global(.dark) .cat-check_select { color: #5eead4; background-color: rgba(20, 184, 166, 0.22); }
:global(.dark) .cat-visual_anim { color: #fcd34d; background-color: rgba(245, 158, 11, 0.22); }
:global(.dark) .cat-special { color: #cbd5e1; background-color: rgba(148, 163, 184, 0.22); }

:global(.dark) .cat-core_base { color: #7dd3fc; background-color: rgba(14, 165, 233, 0.22); }
:global(.dark) .cat-mainline_rogue { color: #a5b4fc; background-color: rgba(99, 102, 241, 0.22); }
:global(.dark) .cat-sidestory { color: #f9a8d4; background-color: rgba(236, 72, 153, 0.22); }
:global(.dark) .cat-mode_special { color: #86efac; background-color: rgba(34, 197, 94, 0.22); }

.ltc-name-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.ltc-name-code {
  font-size: 12.5px;
  font-weight: 600;
  font-family: var(--vp-font-family-mono);
  word-break: break-word;
  overflow-wrap: anywhere;
}

.ltc-copy-btn {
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

.ltc-copy-btn:hover {
  color: var(--vp-c-brand-1);
  border-color: var(--vp-c-brand-1);
}

.ltc-copy-btn.copied {
  color: #059669;
  border-color: #059669;
  background-color: rgba(16, 185, 129, 0.12);
}

:global(.dark) .ltc-copy-btn.copied {
  color: #34d399;
  border-color: #34d399;
}

.ltc-desc-summary {
  font-weight: 500;
  color: var(--vp-c-text-1);
  word-break: normal;
  overflow-wrap: break-word;
}

.ltc-desc-fields {
  margin-top: 4px;
  font-size: 12px;
  color: var(--vp-c-text-3);
  line-height: 1.45;
  word-break: break-word;
}

.ltc-fields-label {
  user-select: none;
}

.ltc-fields-code {
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-2);
  background: transparent !important;
  padding: 0 !important;
}

.ltc-rel-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px;
  font-size: 12px;
  line-height: 1.45;
}

.ltc-rel-sub {
  margin-top: 4px;
}

.ltc-rel-label {
  color: var(--vp-c-text-3);
  white-space: nowrap;
  user-select: none;
}

.ltc-rel-chip {
  display: inline-block;
  max-width: 100%;
  padding: 1px 5px !important;
  font-size: 11px !important;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-2);
  background-color: var(--vp-c-bg-soft) !important;
  border: 1px solid var(--vp-c-divider);
  border-radius: 4px;
  word-break: break-word;
}

.ltc-entry-code {
  font-size: 11.5px !important;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-brand-1);
  background: transparent !important;
  padding: 0 !important;
  word-break: break-word;
}

.ltc-stage-list {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.ltc-stage-chip {
  display: inline-block;
  padding: 1px 6px;
  font-size: 11.5px;
  line-height: 1.45;
  color: var(--vp-c-brand-1);
  background-color: var(--vp-c-brand-soft);
  border-radius: 5px;
  word-break: normal;
  overflow-wrap: break-word;
}

.ltc-rva-row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.ltc-rva-code {
  font-size: 12.5px;
  font-family: var(--vp-font-family-mono);
  white-space: nowrap;
}

.ltc-line-text {
  margin-top: 3px;
  font-size: 11.5px;
  font-family: var(--vp-font-family-mono);
  color: var(--vp-c-text-3);
}

.ltc-empty {
  padding: 28px 16px !important;
  text-align: center;
  color: var(--vp-c-text-3);
}

.ltc-error {
  color: var(--vp-c-danger-1, #e5484d);
}

.ltc-reset-link {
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
