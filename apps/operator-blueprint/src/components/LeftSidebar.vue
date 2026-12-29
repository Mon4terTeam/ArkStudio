<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  CATEGORY_META,
  PROFESSION_LABELS,
  type BlueprintGraph,
  type BuffSubgraph,
  type GraphCategory,
  type OperatorData,
} from '../types/blueprint'
import {
  BUFF_ROLE_META,
  type CurationBuffRole,
  type OperatorCuration,
} from '../types/curation'
import { getActiveBossLevel } from '../utils/blackboard'
import { isNodeVisibleForEquipScope } from '../utils/graphBuilder'
import { applyCurationToGraph } from '../utils/curationRewriter'
import { getBuffXrefCount, isMarkerBuff } from '../utils/buffXref'

const props = defineProps<{
  operatorData: OperatorData | null
  curation: OperatorCuration | null
  viewLayer: 'curated' | 'raw'
  hidePresentation: boolean
  activeGraphId: string | null
  activeBuffKey: string | null
  equipId?: string | null
  equipStage?: number
  skillLevel?: number
}>()

const emit = defineEmits<{
  (e: 'select-graph', graphId: string): void
  (e: 'select-buff', buffKey: string): void
}>()

const collapsed = ref(false)
const buffSearch = ref('')
const bossStatsCollapsed = ref(false)
const handbookExpanded = ref(false)

const isBoss = computed(() => props.operatorData?.meta.entityType === 'boss')

const activeBossLevel = computed(() =>
  getActiveBossLevel(props.operatorData?.meta, props.skillLevel ?? 1),
)

const bossHandbookAbilities = computed(
  () => props.operatorData?.meta.bossHandbookAbilities ?? [],
)

const IMMUNITY_LABELS: Record<string, string> = {
  STUN: '晕眩',
  SILENCE: '沉默',
  SLEEP: '沉睡',
  FROZEN: '冻结',
  COLD: '寒冷',
  LEVITATE: '浮空',
  DISARM: '缴械',
  FEAR: '恐惧',
  SLIP: '失衡',
  UNBALANCE: '失衡',
  BIND: '束缚',
  SLOW: '停顿',
  TAUNT: '嘲讽',
  WEIGHTLESS: '失重',
  PARALYSIS: '麻痹',
  FRIGHTEN: '战栗',
  ATTRACT: '诱导',
  EP_BURST: '损伤爆发',
}

function formatImmunity(raw: string): string {
  const upper = raw.trim().toUpperCase()
  return IMMUNITY_LABELS[upper] ?? raw
}

function formatStatNumber(val: number | undefined): string {
  if (val === undefined || !Number.isFinite(val)) return '—'
  if (Number.isInteger(val)) {
    return val >= 1000 ? val.toLocaleString('en-US') : String(val)
  }
  return String(Number(val.toFixed(2)))
}

function cleanHandbookText(text: string): string {
  return text
    .replace(/<[^>]+>/g, '')
    .replace(/\\n/g, '\n')
    .trim()
}

const groupedGraphs = computed(() => {
  const graphs = props.operatorData?.graphs ?? []
  const map = new Map<GraphCategory, BlueprintGraph[]>()

  for (const g of graphs) {
    const cat = (g.category in CATEGORY_META ? g.category : 'skill') as GraphCategory
    if (!map.has(cat)) map.set(cat, [])
    map.get(cat)!.push(g)
  }

  return Array.from(map.entries())
    .sort((a, b) => CATEGORY_META[a[0]].order - CATEGORY_META[b[0]].order)
    .map(([category, list]) => ({
      category,
      label: category === 'overview' && isBoss.value ? '领袖总览' : CATEGORY_META[category].label,
      graphs: list,
    }))
})

const visibleTalentCount = computed(() =>
  (props.operatorData?.meta.talents ?? []).filter((t) => !t.isHidden).length,
)

function graphVisibleCount(g: BlueprintGraph): number {
  const stage = props.equipStage ?? 3
  if (props.viewLayer === 'curated' && props.curation) {
    const res = applyCurationToGraph(g, props.curation, {
      equipId: props.equipId ?? null,
      equipStage: stage,
      showPresentation: !props.hidePresentation,
    })
    return res.stats.curatedNodeCount
  }
  return (g.nodes ?? []).filter(
    (n) =>
      isNodeVisibleForEquipScope(n, props.equipId, stage) &&
      (!props.hidePresentation || (!n.isPresentation && n.kind !== 'presentation')),
  ).length
}

function graphCountTooltip(g: BlueprintGraph): string {
  const stage = props.equipStage ?? 3
  if (props.viewLayer === 'curated' && props.curation) {
    const res = applyCurationToGraph(g, props.curation, {
      equipId: props.equipId ?? null,
      equipStage: stage,
      showPresentation: !props.hidePresentation,
    })
    return `AI 整理：${res.stats.curatedNodeCount} 节点（原始 ${res.stats.rawNodeCount} 节点，${res.stats.macroCount} 整理节点，透传 ${res.stats.glueBypassedCount} 胶水）`
  }
  return `原始视图：${graphVisibleCount(g)} 节点`
}

function getBuffRole(buffKey: string): CurationBuffRole | null {
  return props.curation?.buffRoles?.[buffKey] ?? null
}

function getBuffRoleMeta(buffKey: string) {
  const r = getBuffRole(buffKey)
  if (!r) return null
  return BUFF_ROLE_META[r.role] ?? null
}

function graphHasActiveEquipNodes(g: BlueprintGraph): boolean {
  if (!props.equipId) return false
  const stage = props.equipStage ?? 3
  return (g.nodes ?? []).some(
    (n) => n.equipScope?.mode === 'equip_only' && isNodeVisibleForEquipScope(n, props.equipId, stage),
  )
}

const allBuffs = computed<BuffSubgraph[]>(() => {
  const dict = props.operatorData?.buffSubgraphs ?? {}
  return Object.values(dict).sort((a, b) => {
    const evDiff = (b.eventCount ?? b.nodes?.length ?? 0) - (a.eventCount ?? a.nodes?.length ?? 0)
    if (evDiff !== 0) return evDiff
    const xDiff =
      getBuffXrefCount(props.operatorData, b.buffKey) -
      getBuffXrefCount(props.operatorData, a.buffKey)
    if (xDiff !== 0) return xDiff
    return a.buffKey.localeCompare(b.buffKey)
  })
})

function buffIsMarker(buff: BuffSubgraph): boolean {
  return isMarkerBuff(buff)
}

function buffXrefCount(buff: BuffSubgraph): number {
  return getBuffXrefCount(props.operatorData, buff.buffKey)
}

const filteredBuffs = computed(() => {
  const q = buffSearch.value.trim().toLowerCase()
  if (!q) return allBuffs.value
  return allBuffs.value.filter((b) => {
    const role = getBuffRole(b.buffKey)
    return (
      b.buffKey.toLowerCase().includes(q) ||
      b.title.toLowerCase().includes(q) ||
      (b.templateKey && b.templateKey.toLowerCase().includes(q)) ||
      (role?.title && role.title.toLowerCase().includes(q)) ||
      (role?.summary && role.summary.toLowerCase().includes(q))
    )
  })
})
</script>

<template>
  <aside class="left-sidebar" :class="{ 'is-collapsed': collapsed }">
    <button
      type="button"
      class="collapse-handle"
      :title="collapsed ? '展开左侧目录' : '收起左侧目录'"
      @click="collapsed = !collapsed"
    >
      {{ collapsed ? '▸' : '◂' }}
    </button>

    <div v-if="!collapsed" class="sidebar-inner">
      <!-- Operator / Boss Meta Card -->
      <div v-if="operatorData" class="op-summary-card" :class="{ 'is-boss': isBoss }">
        <div class="op-card-top">
          <div class="op-card-name-wrap">
            <span v-if="isBoss" class="op-card-boss-badge">BOSS</span>
            <span v-else class="op-card-rarity" :class="`r-${operatorData.meta.rarity}`">
              {{ operatorData.meta.rarity }}★
            </span>
            <span class="op-card-name">{{ operatorData.meta.name }}</span>
            <span
              v-if="curation"
              class="op-card-curated-pill"
              :title="isBoss ? '已加载领袖 AI 整理视图' : '已加载干员 AI 整理视图'"
            >
              ✦ 已整理
            </span>
          </div>
          <span class="op-card-prof" :class="{ 'is-boss': isBoss }">
            {{ PROFESSION_LABELS[operatorData.meta.profession] ?? operatorData.meta.profession }}
            <template v-if="operatorData.meta.subProfessionId && !isBoss">
              · {{ operatorData.meta.subProfessionId }}
            </template>
          </span>
        </div>
        <div class="op-card-app">{{ operatorData.meta.appellation }} · {{ operatorData.meta.id }}</div>
        <div class="op-card-stats">
          <template v-if="isBoss && activeBossLevel">
            <span class="boss-lv-chip">Lv.{{ activeBossLevel.level }}</span>
            <span>·</span>
          </template>
          <span>{{ visibleTalentCount }} 天赋</span>
          <span>·</span>
          <span>{{ operatorData.meta.skills?.length ?? 0 }} 技能</span>
          <template v-if="!isBoss && operatorData.meta.equips?.length">
            <span>·</span>
            <span>{{ operatorData.meta.equips.length }} 模组</span>
          </template>
        </div>
      </div>

      <!-- Boss Attributes, Immunities & Handbook Panel -->
      <div
        v-if="operatorData && isBoss && (activeBossLevel || bossHandbookAbilities.length > 0)"
        class="boss-panel"
      >
        <button
          type="button"
          class="boss-panel-header"
          @click="bossStatsCollapsed = !bossStatsCollapsed"
        >
          <span class="boss-panel-title">
            领袖属性与免疫
            <span v-if="activeBossLevel" class="boss-panel-lv">Lv.{{ activeBossLevel.level }}</span>
          </span>
          <span class="boss-panel-caret">{{ bossStatsCollapsed ? '▸' : '▾' }}</span>
        </button>

        <div v-if="!bossStatsCollapsed" class="boss-panel-body">
          <div v-if="activeBossLevel" class="boss-stat-grid">
            <div class="bs-cell">
              <span class="bs-label">生命</span>
              <span class="bs-val bs-hp">{{ formatStatNumber(activeBossLevel.attributes.maxHp) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">攻击</span>
              <span class="bs-val bs-atk">{{ formatStatNumber(activeBossLevel.attributes.atk) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">防御</span>
              <span class="bs-val bs-def">{{ formatStatNumber(activeBossLevel.attributes.def) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">法抗</span>
              <span class="bs-val bs-res">{{ formatStatNumber(activeBossLevel.attributes.magicResistance) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">移速</span>
              <span class="bs-val">{{ formatStatNumber(activeBossLevel.attributes.moveSpeed) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">重量</span>
              <span class="bs-val">{{ formatStatNumber(activeBossLevel.attributes.massLevel) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">扣血</span>
              <span class="bs-val bs-lp">{{ formatStatNumber(activeBossLevel.attributes.lifePointReduce) }}</span>
            </div>
            <div class="bs-cell">
              <span class="bs-label">攻击间隔</span>
              <span class="bs-val">{{ formatStatNumber(activeBossLevel.attributes.baseAttackTime) }}s</span>
            </div>
            <div
              v-if="(activeBossLevel.attributes.epResistance ?? 0) > 0"
              class="bs-cell"
            >
              <span class="bs-label">元素抗性</span>
              <span class="bs-val bs-ep">{{ formatStatNumber(activeBossLevel.attributes.epResistance) }}</span>
            </div>
            <div
              v-if="(activeBossLevel.attributes.epDamageResistance ?? 0) > 0"
              class="bs-cell"
            >
              <span class="bs-label">损伤抗性</span>
              <span class="bs-val bs-ep">{{ formatStatNumber(activeBossLevel.attributes.epDamageResistance) }}</span>
            </div>
          </div>

          <div
            v-if="activeBossLevel && activeBossLevel.immunities?.length > 0"
            class="boss-immunities"
          >
            <span class="bi-imm-label">免疫</span>
            <div class="bi-imm-pills">
              <span
                v-for="imm in activeBossLevel.immunities"
                :key="imm"
                class="bi-imm-pill"
                :title="imm"
              >
                {{ formatImmunity(imm) }}
              </span>
            </div>
          </div>

          <div v-if="bossHandbookAbilities.length > 0" class="boss-handbook">
            <button
              type="button"
              class="boss-handbook-toggle"
              @click="handbookExpanded = !handbookExpanded"
            >
              <span>{{ handbookExpanded ? '▾' : '▸' }} 图鉴能力描述 ({{ bossHandbookAbilities.length }})</span>
            </button>
            <div v-if="handbookExpanded" class="boss-handbook-list">
              <div
                v-for="(ab, idx) in bossHandbookAbilities"
                :key="idx"
                class="boss-handbook-item"
                :class="{
                  'is-title': ab.textFormat === 'TITLE',
                  'is-silence': ab.textFormat === 'SILENCE',
                }"
              >
                <span v-if="ab.textFormat === 'SILENCE'" class="bh-silence-tag">可沉默</span>
                <span>{{ cleanHandbookText(ab.text) }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Grouped Subgraph Directory -->
      <div class="section-scroll graphs-section">
        <div class="section-title">蓝图子图目录</div>

        <div v-if="groupedGraphs.length === 0" class="empty-hint">
          暂无子图数据
        </div>

        <div
          v-for="group in groupedGraphs"
          :key="group.category"
          class="graph-group"
        >
          <div class="group-heading">{{ group.label }}</div>
          <button
            v-for="g in group.graphs"
            :key="g.id"
            type="button"
            class="graph-item"
            :class="{ 'is-active': !activeBuffKey && activeGraphId === g.id }"
            @click="emit('select-graph', g.id)"
          >
            <div class="gi-top">
              <span class="gi-label">{{ g.label }}</span>
              <span class="gi-badges">
                <span
                  v-if="graphHasActiveEquipNodes(g)"
                  class="gi-equip-dot"
                  title="当前模组已替换/新增此子图节点"
                >
                  ✦
                </span>
                <span
                  class="gi-count"
                  :class="{ 'is-curated': viewLayer === 'curated' && Boolean(curation) }"
                  :title="graphCountTooltip(g)"
                >
                  {{ graphVisibleCount(g) }}
                </span>
              </span>
            </div>
            <div v-if="g.sublabel" class="gi-sub">{{ g.sublabel }}</div>
          </button>
        </div>
      </div>

      <!-- Buffs List -->
      <div class="buffs-section">
        <div class="buffs-header">
          <span class="section-title">
            {{ isBoss ? '本领袖涉及的 Buff' : '本干员涉及的 Buff' }} ({{ allBuffs.length }})
          </span>
          <input
            v-model="buffSearch"
            type="text"
            class="buff-search"
            placeholder="筛选 Buff key / 名称..."
          />
        </div>

        <div class="buff-list">
          <div v-if="filteredBuffs.length === 0" class="empty-hint">
            {{ allBuffs.length === 0 ? '无关联 Buff' : '无匹配 Buff' }}
          </div>

          <button
            v-for="buff in filteredBuffs"
            :key="buff.buffKey"
            type="button"
            class="buff-item"
            :class="{
              'is-active': activeBuffKey === buff.buffKey,
              'is-marker': buffIsMarker(buff),
            }"
            :title="buff.buffKey"
            @click="emit('select-buff', buff.buffKey)"
          >
            <div class="bi-top">
              <span class="bi-dot" :class="{ 'is-marker': buffIsMarker(buff) }" />
              <span class="bi-title">
                {{ getBuffRole(buff.buffKey)?.title || buff.title }}
              </span>
              <span
                v-if="getBuffRoleMeta(buff.buffKey)"
                class="bi-role-tag"
                :style="{
                  color: getBuffRoleMeta(buff.buffKey)!.color,
                  background: getBuffRoleMeta(buff.buffKey)!.bg,
                  borderColor: getBuffRoleMeta(buff.buffKey)!.border,
                }"
                :title="getBuffRole(buff.buffKey)?.summary"
              >
                {{ getBuffRoleMeta(buff.buffKey)!.label }}
              </span>
              <span v-else-if="buffIsMarker(buff)" class="bi-marker-tag">标记</span>
              <span
                v-if="(buff.nodes?.length ?? 0) > 0"
                class="bi-nodes"
                title="内部节点数"
              >
                {{ buff.nodes?.length ?? 0 }}
              </span>
            </div>
            <div class="bi-bottom">
              <span class="bi-key">{{ buff.buffKey }}</span>
              <span
                v-if="buffXrefCount(buff) > 0"
                class="bi-xref-count"
                :title="`全干员共 ${buffXrefCount(buff)} 处施加/判定/移除引用`"
              >
                {{ buffXrefCount(buff) }} 处引用
              </span>
            </div>
          </button>
        </div>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.left-sidebar {
  width: 268px;
  flex-shrink: 0;
  background: #141820;
  border-right: 1px solid #262e3d;
  display: flex;
  flex-direction: column;
  position: relative;
  transition: width 0.18s ease;
  overflow: visible;
  z-index: 20;
}

.left-sidebar.is-collapsed {
  width: 26px;
}

.collapse-handle {
  position: absolute;
  top: 10px;
  right: -12px;
  width: 22px;
  height: 28px;
  background: #1e2533;
  border: 1px solid #334155;
  border-radius: 5px;
  color: #cbd5e1;
  font-size: 11px;
  cursor: pointer;
  z-index: 25;
  display: flex;
  align-items: center;
  justify-content: center;
}

.collapse-handle:hover {
  background: #2b3549;
  color: #ffffff;
}

.sidebar-inner {
  display: flex;
  flex-direction: column;
  height: 100%;
  overflow: hidden;
}

.op-summary-card {
  padding: 10px 12px;
  border-bottom: 1px solid #232a38;
  background: linear-gradient(135deg, rgba(37, 99, 235, 0.12), rgba(15, 23, 42, 0.4));
  flex-shrink: 0;
}

.op-summary-card.is-boss {
  background: linear-gradient(135deg, rgba(185, 28, 28, 0.24), rgba(15, 23, 42, 0.5));
  border-bottom-color: rgba(220, 38, 38, 0.32);
}

.op-card-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
}

.op-card-boss-badge {
  font-size: 9.5px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(220, 38, 38, 0.26);
  color: #fca5a5;
  border: 1px solid rgba(239, 68, 68, 0.65);
  letter-spacing: 0.04em;
  flex-shrink: 0;
}

.op-card-rarity {
  font-size: 9.5px;
  font-weight: 800;
  padding: 0.5px 4.5px;
  border-radius: 4px;
  flex-shrink: 0;
}

.op-card-rarity.r-6 {
  background: rgba(249, 115, 22, 0.22);
  color: #fb923c;
  border: 1px solid rgba(249, 115, 22, 0.45);
}

.op-card-rarity.r-5 {
  background: rgba(234, 179, 8, 0.2);
  color: #facc15;
  border: 1px solid rgba(234, 179, 8, 0.4);
}

.op-card-rarity.r-4 {
  background: rgba(168, 85, 247, 0.2);
  color: #c084fc;
  border: 1px solid rgba(168, 85, 247, 0.4);
}

.op-card-rarity.r-3,
.op-card-rarity.r-2,
.op-card-rarity.r-1 {
  background: rgba(56, 189, 248, 0.18);
  color: #7dd3fc;
  border: 1px solid rgba(56, 189, 248, 0.35);
}

.op-card-name {
  font-size: 14px;
  font-weight: 700;
  color: #f8fafc;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.op-card-prof {
  font-size: 10.5px;
  color: #93c5fd;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  flex-shrink: 0;
}

.op-card-prof.is-boss {
  color: #fca5a5;
}

.boss-lv-chip {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10px;
  font-weight: 700;
  color: #fecaca;
  background: rgba(220, 38, 38, 0.24);
  border: 1px solid rgba(239, 68, 68, 0.42);
  padding: 0 5px;
  border-radius: 3px;
}

/* Boss Attributes & Immunities Panel */
.boss-panel {
  flex-shrink: 0;
  border-bottom: 1px solid #262e3d;
  background: #10141c;
}

.boss-panel-header {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: rgba(127, 29, 29, 0.16);
  border: none;
  border-bottom: 1px solid rgba(220, 38, 38, 0.18);
  color: #fca5a5;
  cursor: pointer;
  transition: background 0.12s ease;
}

.boss-panel-header:hover {
  background: rgba(127, 29, 29, 0.28);
}

.boss-panel-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
}

.boss-panel-lv {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10px;
  color: #fecaca;
  background: rgba(220, 38, 38, 0.28);
  padding: 0 5px;
  border-radius: 3px;
}

.boss-panel-caret {
  font-size: 10.5px;
  color: #94a3b8;
}

.boss-panel-body {
  padding: 8px 10px;
  max-height: 225px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.boss-stat-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 6px;
}

.bs-cell {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 4px;
  padding: 3px 6px;
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid #1f2937;
  border-radius: 4px;
}

.bs-label {
  font-size: 10px;
  color: #94a3b8;
  white-space: nowrap;
}

.bs-val {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  font-weight: 700;
  color: #e2e8f0;
  white-space: nowrap;
}

.bs-hp {
  color: #fca5a5;
}

.bs-atk {
  color: #fdba74;
}

.bs-def {
  color: #93c5fd;
}

.bs-res {
  color: #d8b4fe;
}

.bs-lp {
  color: #f87171;
}

.bs-ep {
  color: #67e8f9;
}

.boss-immunities {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.bi-imm-label {
  font-size: 10px;
  font-weight: 700;
  color: #94a3b8;
  padding-top: 2px;
  flex-shrink: 0;
}

.bi-imm-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.bi-imm-pill {
  font-size: 10px;
  font-weight: 600;
  color: #fecaca;
  background: rgba(185, 28, 28, 0.24);
  border: 1px solid rgba(239, 68, 68, 0.45);
  padding: 1px 5px;
  border-radius: 4px;
  line-height: 1.3;
}

.boss-handbook {
  border-top: 1px solid #1e293b;
  padding-top: 5px;
}

.boss-handbook-toggle {
  width: 100%;
  text-align: left;
  background: transparent;
  border: none;
  padding: 2px 0;
  font-size: 11px;
  font-weight: 600;
  color: #cbd5e1;
  cursor: pointer;
  transition: color 0.12s ease;
}

.boss-handbook-toggle:hover {
  color: #f8fafc;
}

.boss-handbook-list {
  margin-top: 5px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.boss-handbook-item {
  font-size: 11px;
  line-height: 1.45;
  color: #cbd5e1;
  padding: 3px 6px;
  background: rgba(15, 23, 42, 0.65);
  border-left: 2px solid #475569;
  border-radius: 0 4px 4px 0;
  white-space: pre-line;
}

.boss-handbook-item.is-title {
  color: #fecaca;
  font-weight: 700;
  background: rgba(127, 29, 29, 0.22);
  border-left-color: #ef4444;
}

.boss-handbook-item.is-silence {
  border-left-color: #38bdf8;
}

.bh-silence-tag {
  display: inline-block;
  margin-right: 4px;
  font-size: 9.5px;
  font-weight: 700;
  color: #7dd3fc;
  background: rgba(14, 165, 233, 0.18);
  border: 1px solid rgba(56, 189, 248, 0.4);
  padding: 0 4px;
  border-radius: 3px;
}

.op-card-app {
  margin-top: 2px;
  font-size: 10.5px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.op-card-stats {
  margin-top: 4px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  color: #94a3b8;
}

.section-title {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #94a3b8;
}

.graphs-section {
  flex: 1 1 54%;
  overflow-y: auto;
  padding: 10px 10px 8px;
  border-bottom: 1px solid #262e3d;
}

.graph-group {
  margin-top: 10px;
}

.group-heading {
  font-size: 10.5px;
  font-weight: 700;
  color: #64748b;
  padding: 2px 6px 4px;
}

.graph-item {
  width: 100%;
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 6px 8px;
  margin-bottom: 3px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.graph-item:hover {
  background: rgba(51, 65, 85, 0.42);
}

.graph-item.is-active {
  background: rgba(37, 99, 235, 0.22);
  border-color: rgba(59, 130, 246, 0.55);
}

.gi-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.gi-label {
  font-size: 12.5px;
  font-weight: 600;
  color: #e2e8f0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.graph-item.is-active .gi-label {
  color: #ffffff;
}

.gi-badges {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.gi-equip-dot {
  font-size: 10px;
  color: #facc15;
  text-shadow: 0 0 6px rgba(250, 204, 21, 0.7);
}

.gi-count {
  font-size: 10px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #94a3b8;
  background: rgba(15, 23, 42, 0.7);
  padding: 1px 5px;
  border-radius: 4px;
  flex-shrink: 0;
}

.gi-sub {
  margin-top: 2px;
  font-size: 10.5px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Buffs section */
.buffs-section {
  flex: 1 1 46%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  padding: 10px 10px 8px;
  background: #11151c;
}

.buffs-header {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 6px;
}

.buff-search {
  width: 100%;
  height: 28px;
  padding: 0 8px;
  background: #0b0e14;
  border: 1px solid #2b3446;
  border-radius: 5px;
  color: #e2e8f0;
  font-size: 11.5px;
  outline: none;
}

.buff-search:focus {
  border-color: #ea580c;
}

.buff-list {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.buff-item {
  width: 100%;
  text-align: left;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 5px;
  padding: 5px 7px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.buff-item:hover {
  background: rgba(194, 65, 12, 0.15);
}

.buff-item.is-active {
  background: rgba(194, 65, 12, 0.28);
  border-color: rgba(251, 146, 60, 0.58);
}

.buff-item.is-marker:hover {
  background: rgba(6, 182, 212, 0.14);
}

.buff-item.is-marker.is-active {
  background: rgba(6, 182, 212, 0.22);
  border-color: rgba(34, 211, 238, 0.55);
}

.bi-top {
  display: flex;
  align-items: center;
  gap: 5px;
}

.bi-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #f97316;
  flex-shrink: 0;
}

.bi-dot.is-marker {
  background: #22d3ee;
  box-shadow: 0 0 5px rgba(34, 211, 238, 0.6);
}

.bi-title {
  font-size: 12px;
  font-weight: 600;
  color: #ffedd5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.buff-item.is-marker .bi-title {
  color: #cffafe;
}

.bi-marker-tag {
  font-size: 9.5px;
  font-weight: 800;
  color: #67e8f9;
  background: rgba(8, 51, 68, 0.85);
  border: 1px solid rgba(34, 211, 238, 0.55);
  padding: 0 5px;
  border-radius: 3px;
  flex-shrink: 0;
}

.bi-nodes {
  font-size: 10px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fdba74;
  background: rgba(194, 65, 12, 0.3);
  padding: 0 5px;
  border-radius: 3px;
  flex-shrink: 0;
}

.bi-bottom {
  margin-top: 2px;
  padding-left: 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.bi-key {
  font-size: 10px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  flex: 1;
}

.bi-xref-count {
  font-size: 9.5px;
  font-weight: 600;
  color: #7dd3fc;
  background: rgba(14, 165, 233, 0.14);
  border: 1px solid rgba(56, 189, 248, 0.3);
  padding: 0 5px;
  border-radius: 3px;
  flex-shrink: 0;
  white-space: nowrap;
}

.op-card-name-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.op-card-curated-pill {
  font-size: 9.5px;
  font-weight: 700;
  color: #6ee7b7;
  background: rgba(16, 185, 129, 0.16);
  border: 1px solid rgba(52, 211, 153, 0.45);
  padding: 0.5px 5px;
  border-radius: 4px;
  flex-shrink: 0;
}

.gi-count.is-curated {
  color: #5eead4;
  background: rgba(13, 148, 136, 0.2);
  border: 1px solid rgba(45, 212, 191, 0.32);
}

.bi-role-tag {
  font-size: 9.5px;
  font-weight: 700;
  padding: 0 5px;
  border-radius: 3px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.empty-hint {
  padding: 14px 6px;
  font-size: 11.5px;
  color: #64748b;
  text-align: center;
}
</style>
