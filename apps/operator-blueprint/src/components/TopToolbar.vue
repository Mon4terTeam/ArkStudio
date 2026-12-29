<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  PROFESSION_LABELS,
  type OperatorData,
  type OperatorIndexEntry,
  type TierState,
} from '../types/blueprint'
import type { CurationsIndex } from '../types/curation'
import type { CurationRewriteStats } from '../utils/curationRewriter'
import {
  formatSkillLevelLabel,
  getActiveBossLevel,
  getActiveBossLevelIndex,
} from '../utils/blackboard'

const props = defineProps<{
  operators: OperatorIndexEntry[]
  selectedOperatorId: string | null
  operatorData: OperatorData | null
  curationsIndex: CurationsIndex | null
  hasCuration: boolean
  viewLayer: 'curated' | 'raw'
  curationStats: CurationRewriteStats | null
  isViewingBuff: boolean
  tier: TierState
  hidePresentation: boolean
  hiddenPresentationCount: number
  viewMode: 'canvas' | 'sequence'
  indexVersion?: string
}>()

const emit = defineEmits<{
  (e: 'select-operator', id: string): void
  (e: 'update:tier', tier: TierState): void
  (e: 'update:hidePresentation', value: boolean): void
  (e: 'update:viewMode', value: 'canvas' | 'sequence'): void
  (e: 'update:viewLayer', value: 'curated' | 'raw'): void
}>()

const dropdownOpen = ref(false)
const searchQuery = ref('')
const activeEntityTab = ref<'operator' | 'boss'>('operator')
const filterRarity = ref<'all' | '6' | '5' | 'low'>('all')
const onlyCurated = ref(false)
const selectorRef = ref<HTMLElement | null>(null)
const searchInputRef = ref<HTMLInputElement | null>(null)

const currentEntry = computed(() =>
  props.operators.find((op) => op.id === props.selectedOperatorId) ?? null,
)

const isBoss = computed(() => props.operatorData?.meta.entityType === 'boss')

const bossLevels = computed(() => props.operatorData?.meta.bossLevels ?? [])

const activeBossLevelIdx = computed(() =>
  getActiveBossLevelIndex(props.operatorData?.meta, props.tier.skillLevel),
)

const activeBossLevel = computed(() =>
  getActiveBossLevel(props.operatorData?.meta, props.tier.skillLevel),
)

const operatorCount = computed(() =>
  props.operators.reduce((acc, op) => acc + (op.entityType === 'boss' ? 0 : 1), 0),
)

const bossCount = computed(() =>
  props.operators.reduce((acc, op) => acc + (op.entityType === 'boss' ? 1 : 0), 0),
)

const activeTabPool = computed(() =>
  props.operators.filter((op) =>
    activeEntityTab.value === 'boss' ? op.entityType === 'boss' : op.entityType !== 'boss',
  ),
)

const curatedTotalCount = computed(() =>
  activeTabPool.value.reduce((acc, op) => acc + (isOperatorCurated(op.id) ? 1 : 0), 0),
)

function matchesSearch(op: OperatorIndexEntry, q: string): boolean {
  if (!q) return true
  const profZh = (PROFESSION_LABELS[op.profession] ?? '').toLowerCase()
  return (
    op.name.toLowerCase().includes(q) ||
    Boolean(op.appellation && op.appellation.toLowerCase().includes(q)) ||
    op.id.toLowerCase().includes(q) ||
    profZh.includes(q) ||
    op.subProfessionId.toLowerCase().includes(q)
  )
}

const filteredOperators = computed(() => {
  const q = searchQuery.value.trim().toLowerCase()
  const isBossTab = activeEntityTab.value === 'boss'
  const matched = activeTabPool.value.filter((op) => {
    if (onlyCurated.value && !isOperatorCurated(op.id)) return false
    if (!isBossTab) {
      if (filterRarity.value === '6' && op.rarity !== 6) return false
      if (filterRarity.value === '5' && op.rarity !== 5) return false
      if (filterRarity.value === 'low' && op.rarity > 4) return false
    }
    return matchesSearch(op, q)
  })
  matched.sort((a, b) => {
    const ca = isOperatorCurated(a.id) ? 1 : 0
    const cb = isOperatorCurated(b.id) ? 1 : 0
    if (ca !== cb) return cb - ca
    if (!isBossTab && a.rarity !== b.rarity) return b.rarity - a.rarity
    return a.id.localeCompare(b.id)
  })
  return matched.slice(0, 500)
})

watch(searchQuery, (raw) => {
  const q = raw.trim().toLowerCase()
  if (!q || bossCount.value === 0) return
  const currentTabMatches = activeTabPool.value.some((op) => matchesSearch(op, q))
  if (!currentTabMatches) {
    const otherTab: 'operator' | 'boss' = activeEntityTab.value === 'boss' ? 'operator' : 'boss'
    const otherTabMatches = props.operators.some(
      (op) =>
        (otherTab === 'boss' ? op.entityType === 'boss' : op.entityType !== 'boss') &&
        matchesSearch(op, q),
    )
    if (otherTabMatches) {
      activeEntityTab.value = otherTab
    }
  }
})

watch(currentEntry, (entry) => {
  if (!entry || dropdownOpen.value) return
  activeEntityTab.value = entry.entityType === 'boss' && bossCount.value > 0 ? 'boss' : 'operator'
})

function formatQuickStat(val: number): string {
  if (!Number.isFinite(val)) return '—'
  return Number.isInteger(val) ? val.toLocaleString('en-US') : String(Number(val.toFixed(2)))
}

const availableEquips = computed(() => props.operatorData?.meta.equips ?? [])

function isOperatorCurated(opId: string): boolean {
  const entry = props.curationsIndex?.curations?.[opId]
  return Boolean(entry && entry.valid !== false)
}

const layerTooltip = computed(() => {
  if (!props.hasCuration) {
    return isBoss.value ? '该领袖暂无 AI 整理视图（未整理）' : '该干员暂无 AI 整理视图（未整理）'
  }
  if (props.isViewingBuff) return 'Buff 子图始终以完整节点展示，返回主子图即可查看 AI 整理视图'
  if (props.curationStats) {
    const s = props.curationStats
    return `AI 整理：${s.rawNodeCount} 原始节点 → ${s.curatedNodeCount} 整理节点（${s.macroCount} 整理节点 / 透传 ${s.glueBypassedCount} 胶水 / ${s.stateEdgeCount} 状态连线）`
  }
  return '切换 AI 整理与原始引擎 AST 视图'
})

const skillLevels = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
const potentials: Array<1 | 2 | 3 | 4 | 5 | 6> = [1, 2, 3, 4, 5, 6]
const phases: Array<0 | 1 | 2> = [0, 1, 2]
const equipStages: Array<1 | 2 | 3> = [1, 2, 3]

function toggleDropdown() {
  dropdownOpen.value = !dropdownOpen.value
  if (dropdownOpen.value) {
    searchQuery.value = ''
    activeEntityTab.value =
      currentEntry.value?.entityType === 'boss' && bossCount.value > 0 ? 'boss' : 'operator'
    setTimeout(() => searchInputRef.value?.focus(), 20)
  }
}

function chooseOperator(id: string) {
  dropdownOpen.value = false
  searchQuery.value = ''
  emit('select-operator', id)
}

function handleOutsideClick(ev: MouseEvent) {
  if (selectorRef.value && !selectorRef.value.contains(ev.target as Node)) {
    dropdownOpen.value = false
  }
}

onMounted(() => {
  window.addEventListener('mousedown', handleOutsideClick)
})
onBeforeUnmount(() => {
  window.removeEventListener('mousedown', handleOutsideClick)
})

function updateTier(partial: Partial<TierState>) {
  emit('update:tier', { ...props.tier, ...partial })
}

function onEquipSelectChange(ev: Event) {
  const val = (ev.target as HTMLSelectElement).value
  updateTier({ equipId: val || null })
}

function onSkillLevelChange(ev: Event) {
  updateTier({ skillLevel: Number((ev.target as HTMLSelectElement).value) })
}

function onPotentialChange(ev: Event) {
  updateTier({ potential: Number((ev.target as HTMLSelectElement).value) as TierState['potential'] })
}
</script>

<template>
  <header class="top-toolbar">
    <!-- Brand + Operator Searchable Picker -->
    <div class="tb-left">
      <div class="brand-chip" :title="indexVersion ? `数据版本：${indexVersion}` : '单位蓝图查看器'">
        <span class="brand-icon">BP</span>
        <span class="brand-title">单位蓝图</span>
      </div>

      <div ref="selectorRef" class="op-picker">
        <button
          type="button"
          class="op-picker-trigger"
          :class="{ 'is-boss-trigger': currentEntry?.entityType === 'boss' }"
          @click="toggleDropdown"
        >
          <template v-if="currentEntry">
            <span
              v-if="currentEntry.entityType === 'boss'"
              class="op-rarity r-boss"
            >
              BOSS
            </span>
            <span
              v-else
              class="op-rarity"
              :class="`r-${currentEntry.rarity}`"
            >
              {{ currentEntry.rarity }}★
            </span>
            <span class="op-name">{{ currentEntry.name }}</span>
            <span
              v-if="hasCuration || isOperatorCurated(currentEntry.id)"
              class="op-curated-dot"
              title="已提供 AI 整理视图"
            >
              ✦
            </span>
            <span class="op-appellation">{{ currentEntry.appellation }}</span>
          </template>
          <span v-else class="op-placeholder">
            {{ operators.length > 0 ? '选择干员 / 领袖...' : '等待数据加载...' }}
          </span>
          <span class="op-caret">▾</span>
        </button>

        <div v-if="dropdownOpen" class="op-dropdown">
          <!-- Entity Type Tab Switcher (shown when Boss entries exist) -->
          <div v-if="bossCount > 0" class="op-entity-tabs">
            <button
              type="button"
              class="op-entity-tab"
              :class="{ 'is-active': activeEntityTab === 'operator' }"
              @click="activeEntityTab = 'operator'"
            >
              干员 ({{ operatorCount }})
            </button>
            <button
              type="button"
              class="op-entity-tab op-entity-tab-boss"
              :class="{ 'is-active': activeEntityTab === 'boss' }"
              @click="activeEntityTab = 'boss'"
            >
              领袖 Boss ({{ bossCount }})
            </button>
          </div>

          <div class="op-search-box">
            <input
              ref="searchInputRef"
              v-model="searchQuery"
              type="text"
              class="op-search-input"
              :placeholder="
                activeEntityTab === 'boss'
                  ? '搜索领袖中文名 / 代号 / enemy ID...'
                  : '搜索中文名 / 英文代号 / 职业 / ID...'
              "
              @keydown.esc="dropdownOpen = false"
            />
            <span class="op-search-count">{{ filteredOperators.length }}/{{ activeTabPool.length }}</span>
          </div>

          <div class="op-filter-bar">
            <div v-if="activeEntityTab !== 'boss'" class="op-filter-pills">
              <button
                type="button"
                class="op-f-pill"
                :class="{ 'is-active': filterRarity === 'all' }"
                @click="filterRarity = 'all'"
              >
                全星
              </button>
              <button
                type="button"
                class="op-f-pill"
                :class="{ 'is-active': filterRarity === '6' }"
                @click="filterRarity = '6'"
              >
                6★
              </button>
              <button
                type="button"
                class="op-f-pill"
                :class="{ 'is-active': filterRarity === '5' }"
                @click="filterRarity = '5'"
              >
                5★
              </button>
              <button
                type="button"
                class="op-f-pill"
                :class="{ 'is-active': filterRarity === 'low' }"
                @click="filterRarity = 'low'"
              >
                4★↓
              </button>
            </div>
            <div v-else class="op-boss-filter-hint">
              领袖单位
            </div>
            <button
              type="button"
              class="op-f-pill op-f-curated"
              :class="{ 'is-active': onlyCurated }"
              @click="onlyCurated = !onlyCurated"
            >
              ✦ 已整理 ({{ curatedTotalCount }})
            </button>
          </div>

          <div class="op-list">
            <div v-if="filteredOperators.length === 0" class="op-empty">
              {{ activeEntityTab === 'boss' ? '未找到匹配领袖 Boss' : '未找到匹配干员' }}
            </div>
            <button
              v-for="op in filteredOperators"
              :key="op.id"
              type="button"
              class="op-item"
              :class="{ 'is-active': op.id === selectedOperatorId }"
              @click="chooseOperator(op.id)"
            >
              <div class="op-item-main">
                <span v-if="op.entityType === 'boss'" class="op-rarity r-boss">BOSS</span>
                <span v-else class="op-rarity" :class="`r-${op.rarity}`">{{ op.rarity }}★</span>
                <span class="op-item-name">{{ op.name }}</span>
                <span
                  v-if="isOperatorCurated(op.id)"
                  class="op-curated-pill"
                  title="已提供 AI 整理视图"
                >
                  ✦ 已整理
                </span>
                <span class="op-item-prof">{{ PROFESSION_LABELS[op.profession] ?? op.profession }}</span>
              </div>
              <div class="op-item-sub">
                <span>{{ op.appellation }}</span>
                <span class="op-item-id">{{ op.id }}</span>
              </div>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Real-time Tier Control Strip -->
    <div class="tb-center">
      <!-- Boss Level & Quick Stats Strip -->
      <template v-if="isBoss">
        <div
          v-if="bossLevels.length > 0"
          class="ctrl-group"
          title="切换领袖等级（实时联动面板属性、天赋与技能数值）"
        >
          <span class="ctrl-label boss-ctrl-label">领袖等级</span>
          <div class="seg-group seg-boss">
            <button
              v-for="(lvMeta, idx) in bossLevels"
              :key="lvMeta.level"
              type="button"
              class="seg-btn"
              :class="{ 'is-active': activeBossLevelIdx === idx }"
              @click="updateTier({ skillLevel: idx + 1 })"
            >
              Lv.{{ lvMeta.level }}
            </button>
          </div>
        </div>

        <div
          v-if="activeBossLevel"
          class="boss-quick-stats"
          :title="`领袖 Lv.${activeBossLevel.level} 核心属性`"
        >
          <span class="bqs-item">
            <span class="bqs-k">HP</span>
            <span class="bqs-v bqs-hp">{{ formatQuickStat(activeBossLevel.attributes.maxHp) }}</span>
          </span>
          <span class="bqs-sep">·</span>
          <span class="bqs-item">
            <span class="bqs-k">ATK</span>
            <span class="bqs-v bqs-atk">{{ formatQuickStat(activeBossLevel.attributes.atk) }}</span>
          </span>
          <span class="bqs-sep">·</span>
          <span class="bqs-item">
            <span class="bqs-k">DEF</span>
            <span class="bqs-v bqs-def">{{ formatQuickStat(activeBossLevel.attributes.def) }}</span>
          </span>
          <span class="bqs-sep">·</span>
          <span class="bqs-item">
            <span class="bqs-k">RES</span>
            <span class="bqs-v bqs-res">{{ formatQuickStat(activeBossLevel.attributes.magicResistance) }}</span>
          </span>
        </div>
      </template>

      <!-- Operator Tier Controls -->
      <template v-else>
        <!-- Elite Phase -->
        <div class="ctrl-group" title="精英阶段">
          <span class="ctrl-label">精英</span>
          <div class="seg-group">
            <button
              v-for="p in phases"
              :key="p"
              type="button"
              class="seg-btn"
              :class="{ 'is-active': tier.phase === p }"
              @click="updateTier({ phase: p })"
            >
              精{{ p }}
            </button>
          </div>
        </div>

        <!-- Potential -->
        <div class="ctrl-group" title="潜能等级">
          <span class="ctrl-label">潜能</span>
          <select
            class="ctrl-select"
            :value="tier.potential"
            @change="onPotentialChange"
          >
            <option v-for="pot in potentials" :key="pot" :value="pot">
              {{ pot }}潜
            </option>
          </select>
        </div>

        <!-- Skill Level -->
        <div class="ctrl-group" title="技能等级 / 专精">
          <span class="ctrl-label">技能</span>
          <select
            class="ctrl-select ctrl-select-skill"
            :value="tier.skillLevel"
            @change="onSkillLevelChange"
          >
            <option v-for="lv in skillLevels" :key="lv" :value="lv">
              {{ formatSkillLevelLabel(lv) }}
            </option>
          </select>
        </div>

        <!-- Module & Stage -->
        <div class="ctrl-group" title="模组与等级（启用模组时变化数值会亮金高亮）">
          <span class="ctrl-label">模组</span>
          <select
            class="ctrl-select ctrl-select-equip"
            :class="{ 'has-equip': Boolean(tier.equipId) }"
            :value="tier.equipId ?? ''"
            @change="onEquipSelectChange"
          >
            <option value="">无模组</option>
            <option
              v-for="eq in availableEquips"
              :key="eq.id"
              :value="eq.id"
            >
              {{ eq.typeName }} · {{ eq.name }}
            </option>
          </select>

          <div v-if="tier.equipId" class="seg-group seg-equip">
            <button
              v-for="st in equipStages"
              :key="st"
              type="button"
              class="seg-btn"
              :class="{ 'is-active': tier.equipStage === st }"
              @click="updateTier({ equipStage: st })"
            >
              Lv{{ st }}
            </button>
          </div>
        </div>
      </template>
    </div>

    <!-- Right Controls: Curated/Raw Layer Switch + Presentation Filter + Dual View Switch -->
    <div class="tb-right">
      <div class="layer-switch" :title="layerTooltip">
        <button
          type="button"
          class="ls-btn ls-btn-curated"
          :class="{
            'is-active': viewLayer === 'curated' && hasCuration,
            'is-disabled': !hasCuration,
          }"
          :disabled="!hasCuration"
          :title="hasCuration ? 'AI 整理视图：宏折叠 + 胶水透传 + 跨节点状态因果边' : '当前干员尚未整理'"
          @click="emit('update:viewLayer', 'curated')"
        >
          <span>✦ AI 整理</span>
          <span
            v-if="viewLayer === 'curated' && hasCuration && curationStats && !isViewingBuff"
            class="ls-ratio-pill"
          >
            {{ curationStats.rawNodeCount }}→{{ curationStats.curatedNodeCount }}
          </span>
          <span v-else-if="!hasCuration" class="ls-unavail-pill">未整理</span>
        </button>
        <button
          type="button"
          class="ls-btn ls-btn-raw"
          :class="{ 'is-active': viewLayer === 'raw' || !hasCuration }"
          title="原始引擎 AST 视图：无损展示全部解包节点与边"
          @click="emit('update:viewLayer', 'raw')"
        >
          ⚙ 原始 AST
        </button>
      </div>

      <label
        class="toggle-chip"
        :class="{ 'is-on': hidePresentation }"
        title="过滤掉特效、音效、动画等纯表现节点，并自动保持逻辑边连通"
      >
        <input
          type="checkbox"
          :checked="hidePresentation"
          @change="emit('update:hidePresentation', ($event.target as HTMLInputElement).checked)"
        />
        <span class="toggle-dot" />
        <span>隐藏特效/音效</span>
        <span v-if="hiddenPresentationCount > 0" class="hidden-count">
          -{{ hiddenPresentationCount }}
        </span>
      </label>

      <div class="view-switch">
        <button
          type="button"
          class="vs-btn"
          :class="{ 'is-active': viewMode === 'canvas' }"
          @click="emit('update:viewMode', 'canvas')"
        >
          蓝图画布
        </button>
        <button
          type="button"
          class="vs-btn"
          :class="{ 'is-active': viewMode === 'sequence' }"
          @click="emit('update:viewMode', 'sequence')"
        >
          序列大纲
        </button>
      </div>
    </div>
  </header>
</template>

<style scoped>
.top-toolbar {
  min-height: 52px;
  padding: 6px 14px;
  background: linear-gradient(180deg, #1b2029 0%, #141820 100%);
  border-bottom: 1px solid #2a3140;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  z-index: 40;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.35);
}

.tb-left,
.tb-center,
.tb-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.brand-chip {
  display: flex;
  align-items: center;
  gap: 7px;
  padding-right: 4px;
  user-select: none;
}

.brand-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 6px;
  background: linear-gradient(135deg, #2563eb 0%, #7e22ce 100%);
  color: #ffffff;
  font-weight: 800;
  font-size: 11px;
  letter-spacing: 0.04em;
  box-shadow: 0 2px 8px rgba(37, 99, 235, 0.45);
}

.brand-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #f1f5f9;
  white-space: nowrap;
}

/* Operator Searchable Selector */
.op-picker {
  position: relative;
}

.op-picker-trigger {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  min-width: 210px;
  max-width: 290px;
  padding: 0 10px;
  background: #0f131a;
  border: 1px solid #334155;
  border-radius: 6px;
  color: #f8fafc;
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.op-picker-trigger:hover {
  border-color: #60a5fa;
}

.op-picker-trigger.is-boss-trigger {
  border-color: rgba(220, 38, 38, 0.55);
}

.op-picker-trigger.is-boss-trigger:hover {
  border-color: #ef4444;
}

.op-rarity {
  font-size: 10.5px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 4px;
  flex-shrink: 0;
}

.op-rarity.r-boss {
  background: rgba(220, 38, 38, 0.24);
  color: #fca5a5;
  border: 1px solid rgba(239, 68, 68, 0.65);
  letter-spacing: 0.04em;
}

.op-rarity.r-6 {
  background: rgba(249, 115, 22, 0.22);
  color: #fb923c;
  border: 1px solid rgba(249, 115, 22, 0.45);
}
.op-rarity.r-5 {
  background: rgba(234, 179, 8, 0.2);
  color: #facc15;
  border: 1px solid rgba(234, 179, 8, 0.4);
}
.op-rarity.r-4 {
  background: rgba(168, 85, 247, 0.2);
  color: #c084fc;
  border: 1px solid rgba(168, 85, 247, 0.4);
}
.op-rarity.r-3,
.op-rarity.r-2,
.op-rarity.r-1 {
  background: rgba(56, 189, 248, 0.18);
  color: #7dd3fc;
  border: 1px solid rgba(56, 189, 248, 0.35);
}

.op-name {
  font-weight: 700;
  font-size: 13px;
  white-space: nowrap;
}

.op-appellation {
  font-size: 11px;
  color: #94a3b8;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
  text-align: left;
}

.op-placeholder {
  color: #94a3b8;
  font-size: 12.5px;
  flex: 1;
  text-align: left;
}

.op-caret {
  color: #64748b;
  font-size: 11px;
}

.op-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  width: 340px;
  max-height: 440px;
  background: #141922;
  border: 1px solid #334155;
  border-radius: 8px;
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.65);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  z-index: 100;
}

.op-entity-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px;
  padding: 6px 8px;
  background: #0b0e14;
  border-bottom: 1px solid #262e3d;
}

.op-entity-tab {
  border: 1px solid #2b3446;
  background: #141922;
  color: #94a3b8;
  font-size: 11.5px;
  font-weight: 700;
  padding: 5px 8px;
  border-radius: 5px;
  cursor: pointer;
  transition: all 0.14s ease;
}

.op-entity-tab:hover {
  color: #f1f5f9;
  border-color: #475569;
}

.op-entity-tab.is-active {
  background: rgba(37, 99, 235, 0.28);
  border-color: #3b82f6;
  color: #dbeafe;
}

.op-entity-tab-boss.is-active {
  background: rgba(220, 38, 38, 0.26);
  border-color: #ef4444;
  color: #fecaca;
}

.op-boss-filter-hint {
  font-size: 11px;
  font-weight: 600;
  color: #fca5a5;
}

.op-search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid #262e3d;
  background: #0f131a;
}

.op-filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 6px 10px;
  border-bottom: 1px solid #262e3d;
  background: rgba(15, 23, 42, 0.65);
}

.op-filter-pills {
  display: flex;
  align-items: center;
  gap: 4px;
}

.op-f-pill {
  padding: 2px 7px;
  border-radius: 4px;
  border: 1px solid #334155;
  background: #1e2430;
  color: #94a3b8;
  font-size: 11px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.op-f-pill:hover {
  color: #e2e8f0;
  border-color: #475569;
}

.op-f-pill.is-active {
  background: rgba(59, 130, 246, 0.24);
  border-color: #3b82f6;
  color: #dbeafe;
  font-weight: 600;
}

.op-f-curated.is-active {
  background: rgba(16, 185, 129, 0.22);
  border-color: #10b981;
  color: #a7f3d0;
}

.op-search-input {
  flex: 1;
  background: transparent;
  border: none;
  outline: none;
  color: #f8fafc;
  font-size: 12.5px;
}

.op-search-count {
  font-size: 11px;
  color: #64748b;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
}

.op-list {
  overflow-y: auto;
  max-height: 380px;
  padding: 4px;
}

.op-empty {
  padding: 20px;
  text-align: center;
  color: #64748b;
  font-size: 12px;
}

.op-item {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 9px;
  border: none;
  background: transparent;
  border-radius: 5px;
  text-align: left;
  cursor: pointer;
  transition: background 0.12s ease;
}

.op-item:hover {
  background: rgba(59, 130, 246, 0.14);
}

.op-item.is-active {
  background: rgba(37, 99, 235, 0.28);
}

.op-item-main {
  display: flex;
  align-items: center;
  gap: 7px;
}

.op-item-name {
  color: #f1f5f9;
  font-weight: 600;
  font-size: 12.5px;
}

.op-item-prof {
  margin-left: auto;
  font-size: 10.5px;
  color: #94a3b8;
  background: rgba(148, 163, 184, 0.12);
  padding: 1px 5px;
  border-radius: 3px;
}

.op-item-sub {
  display: flex;
  justify-content: space-between;
  font-size: 10.5px;
  color: #64748b;
}

.op-item-id {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
}

/* Tier Controls */
.ctrl-group {
  display: flex;
  align-items: center;
  gap: 5px;
}

.ctrl-label {
  font-size: 11px;
  color: #94a3b8;
  font-weight: 600;
  white-space: nowrap;
}

.seg-group {
  display: inline-flex;
  background: #0f131a;
  border: 1px solid #2b3446;
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}

.seg-btn {
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 11.5px;
  font-weight: 600;
  padding: 3px 7px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.seg-btn:hover {
  color: #e2e8f0;
}

.seg-btn.is-active {
  background: #2563eb;
  color: #ffffff;
  box-shadow: 0 1px 4px rgba(37, 99, 235, 0.45);
}

.seg-equip .seg-btn.is-active {
  background: linear-gradient(135deg, #ca8a04, #16a34a);
  color: #ffffff;
}

.boss-ctrl-label {
  color: #fca5a5;
}

.seg-boss {
  border-color: rgba(220, 38, 38, 0.4);
}

.seg-boss .seg-btn.is-active {
  background: linear-gradient(135deg, #dc2626, #991b1b);
  color: #ffffff;
  box-shadow: 0 1px 6px rgba(220, 38, 38, 0.45);
}

.boss-quick-stats {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px;
  background: rgba(127, 29, 29, 0.18);
  border: 1px solid rgba(220, 38, 38, 0.35);
  border-radius: 6px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  white-space: nowrap;
}

.bqs-item {
  display: inline-flex;
  align-items: baseline;
  gap: 3px;
}

.bqs-k {
  font-size: 9.5px;
  font-weight: 700;
  color: #94a3b8;
}

.bqs-v {
  font-weight: 700;
  color: #f8fafc;
}

.bqs-hp {
  color: #fca5a5;
}

.bqs-atk {
  color: #fdba74;
}

.bqs-def {
  color: #93c5fd;
}

.bqs-res {
  color: #d8b4fe;
}

.bqs-sep {
  color: #475569;
}

.ctrl-select {
  height: 30px;
  background: #0f131a;
  border: 1px solid #2b3446;
  border-radius: 6px;
  color: #e2e8f0;
  font-size: 12px;
  font-weight: 600;
  padding: 0 8px;
  cursor: pointer;
  outline: none;
}

.ctrl-select:focus {
  border-color: #3b82f6;
}

.ctrl-select-equip {
  max-width: 175px;
}

.ctrl-select-equip.has-equip {
  border-color: rgba(250, 204, 21, 0.65);
  color: #fde047;
  background: rgba(234, 179, 8, 0.1);
}

/* Presentation Toggle */
.toggle-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px;
  border-radius: 6px;
  background: #0f131a;
  border: 1px solid #2b3446;
  color: #94a3b8;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  user-select: none;
  transition: all 0.14s ease;
}

.toggle-chip input {
  display: none;
}

.toggle-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #475569;
  transition: all 0.14s ease;
}

.toggle-chip.is-on {
  border-color: rgba(56, 189, 248, 0.45);
  color: #bae6fd;
  background: rgba(14, 165, 233, 0.12);
}

.toggle-chip.is-on .toggle-dot {
  background: #38bdf8;
  box-shadow: 0 0 6px #38bdf8;
}

.hidden-count {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10.5px;
  color: #7dd3fc;
  background: rgba(56, 189, 248, 0.18);
  padding: 0 4px;
  border-radius: 3px;
}

/* View Switch */
.view-switch {
  display: inline-flex;
  background: #0f131a;
  border: 1px solid #2b3446;
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}

.vs-btn {
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 12px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.14s ease;
}

.vs-btn:hover {
  color: #f1f5f9;
}

.vs-btn.is-active {
  background: #334155;
  color: #ffffff;
}

.op-curated-dot {
  color: #34d399;
  font-size: 11px;
  flex-shrink: 0;
  text-shadow: 0 0 6px rgba(52, 211, 153, 0.7);
}

.op-curated-pill {
  font-size: 9.5px;
  font-weight: 700;
  color: #6ee7b7;
  background: rgba(16, 185, 129, 0.16);
  border: 1px solid rgba(52, 211, 153, 0.42);
  padding: 0.5px 5px;
  border-radius: 4px;
  flex-shrink: 0;
}

/* Curated DAG / Raw AST Segmented Switch */
.layer-switch {
  display: inline-flex;
  align-items: center;
  background: #0b0f17;
  border: 1px solid #2b364a;
  border-radius: 7px;
  padding: 2px;
  gap: 2px;
}

.ls-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 11.5px;
  font-weight: 700;
  padding: 4px 9px;
  border-radius: 5px;
  cursor: pointer;
  transition: all 0.14s ease;
  white-space: nowrap;
}

.ls-btn:hover:not(:disabled) {
  color: #f1f5f9;
}

.ls-btn.is-disabled {
  opacity: 0.48;
  cursor: not-allowed;
}

.ls-btn-curated.is-active {
  background: linear-gradient(135deg, #0d9488 0%, #3730a3 100%);
  color: #ffffff;
  box-shadow: 0 1px 8px rgba(13, 148, 136, 0.45);
}

.ls-btn-raw.is-active {
  background: #334155;
  color: #f8fafc;
}

.ls-ratio-pill {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10px;
  font-weight: 700;
  color: #ccfbf1;
  background: rgba(0, 0, 0, 0.34);
  padding: 0.5px 5px;
  border-radius: 4px;
}

.ls-unavail-pill {
  font-size: 9.5px;
  font-weight: 600;
  color: #94a3b8;
  background: rgba(51, 65, 85, 0.45);
  padding: 0.5px 4px;
  border-radius: 3px;
}
</style>
