<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  KIND_STYLE_MAP,
  type BlueprintNodeData,
  type BuffSubgraph,
  type BuffXrefItem,
  type OperatorData,
} from '../types/blueprint'
import {
  BUFF_ROLE_META,
  MACRO_ROLE_META,
  parseEvRef,
  type CurationBuffRole,
  type MacroRole,
  type OperatorCuration,
} from '../types/curation'
import type { BypassedGlueItem } from '../utils/curationRewriter'
import type { ComposedNode } from '../utils/graphBuilder'
import {
  resolveNodeEvalContext,
  resolveSegments,
  withBuffBlackboard,
  type EvalContext,
} from '../utils/blackboard'
import { getBuffXrefs, isMarkerBuff } from '../utils/buffXref'
import ResolvedText from './ResolvedText.vue'
import MiniRangeGrid from './MiniRangeGrid.vue'
import BuffXrefPanel from './BuffXrefPanel.vue'

const props = defineProps<{
  selectedNode: ComposedNode | null
  inspectedBuffKey: string | null
  activeBuff: BuffSubgraph | null
  operatorData: OperatorData | null
  curation: OperatorCuration | null
  viewLayer: 'curated' | 'raw'
  bypassedGlue: BypassedGlueItem[]
  evalContext: EvalContext | null
  xrefScrollToken: number
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'enter-buff', buffKey: string): void
  (e: 'navigate-graph', graphId: string): void
  (e: 'navigate-xref', item: BuffXrefItem): void
  (e: 'navigate-ev-ref', evRef: string): void
  (e: 'inspect-macro-raw', node: BlueprintNodeData): void
}>()

const rawExpanded = ref(false)
const copiedRaw = ref(false)
const xrefSectionRef = ref<HTMLElement | null>(null)
const xrefFlashing = ref(false)
let flashTimer: ReturnType<typeof setTimeout> | null = null

watch(
  () => [props.selectedNode?.id, props.inspectedBuffKey] as const,
  () => {
    rawExpanded.value = false
    copiedRaw.value = false
  },
)

watch(
  () => props.xrefScrollToken,
  async (tok) => {
    if (!tok) return
    await nextTick()
    if (xrefSectionRef.value) {
      xrefSectionRef.value.scrollIntoView({ behavior: 'smooth', block: 'start' })
      xrefFlashing.value = true
      if (flashTimer) clearTimeout(flashTimer)
      flashTimer = setTimeout(() => {
        xrefFlashing.value = false
      }, 1300)
    }
  },
)

const node = computed(() => props.selectedNode?.node ?? null)
const isDrawerOpen = computed(() => Boolean(node.value || props.inspectedBuffKey))

const resolvedXrefBuffKey = computed<string | null>(() => {
  if (node.value?.buffKey) return node.value.buffKey
  if (props.inspectedBuffKey) return props.inspectedBuffKey
  if (props.activeBuff?.buffKey) return props.activeBuff.buffKey
  return null
})

const xrefBuffSubgraph = computed<BuffSubgraph | null>(() => {
  const key = resolvedXrefBuffKey.value
  if (!key || !props.operatorData?.buffSubgraphs) return null
  return props.operatorData.buffSubgraphs[key] ?? null
})

const xrefItems = computed<BuffXrefItem[]>(() =>
  getBuffXrefs(props.operatorData, resolvedXrefBuffKey.value),
)

const buffSubgraph = computed<BuffSubgraph | null>(() => {
  if (!props.operatorData?.buffSubgraphs) return null
  if (node.value?.buffKey && props.operatorData.buffSubgraphs[node.value.buffKey]) {
    return props.operatorData.buffSubgraphs[node.value.buffKey]
  }
  if (!node.value && props.inspectedBuffKey) {
    return props.operatorData.buffSubgraphs[props.inspectedBuffKey] ?? null
  }
  return null
})

const isBuffMarker = computed(() => isMarkerBuff(buffSubgraph.value ?? xrefBuffSubgraph.value))

const isMacroNode = computed(() => Boolean(node.value?.isMacro || node.value?.kind === 'macro'))
const macroRoleMeta = computed(() => {
  const r = (node.value?.macroRole ?? node.value?.keptRole) as MacroRole | undefined
  if (!r) return null
  return MACRO_ROLE_META[r] ?? null
})
const macroMemberCount = computed(() => node.value?.macroMemberNodes?.length ?? 0)

const curatedBuffRole = computed<CurationBuffRole | null>(() => {
  const key = resolvedXrefBuffKey.value
  if (!key || !props.curation?.buffRoles) return null
  return props.curation.buffRoles[key] ?? null
})

const curatedBuffRoleMeta = computed(() => {
  if (!curatedBuffRole.value) return null
  return BUFF_ROLE_META[curatedBuffRole.value.role] ?? null
})

interface ResolvedMacroSourceRef {
  ref: string
  category: 'graph_node' | 'buff' | 'buff_node' | 'unknown'
  title: string
  sublabel: string
  badge: string
  badgeColor?: string
  badgeBg?: string
  badgeBorder?: string
}

const resolvedMacroSourceRefs = computed<ResolvedMacroSourceRef[]>(() => {
  if (!isMacroNode.value || !node.value?.macroSourceRefs) return []
  const op = props.operatorData
  const cur = props.curation
  const items: ResolvedMacroSourceRef[] = []

  for (const refStr of node.value.macroSourceRefs) {
    const p = parseEvRef(refStr)
    if (!p) {
      items.push({
        ref: refStr,
        category: 'unknown',
        title: refStr,
        sublabel: '',
        badge: 'REF',
      })
      continue
    }

    if (p.kind === 'graph_node') {
      const g = op?.graphs?.find((x) => x.id === p.graphId)
      const n = g?.nodes?.find((x) => x.id === p.nodeId)
      const kindMeta = n ? KIND_STYLE_MAP[n.kind] : undefined
      items.push({
        ref: refStr,
        category: 'graph_node',
        title: n?.title || p.nodeId,
        sublabel: n?.className ? `${n.className} · ${p.nodeId}` : `${p.graphId}::${p.nodeId}`,
        badge: kindMeta?.label ?? '节点',
        badgeColor: kindMeta?.accentText ?? '#cbd5e1',
        badgeBg: kindMeta?.badgeBg ?? 'rgba(51, 65, 85, 0.45)',
        badgeBorder: kindMeta?.borderColor ?? '#475569',
      })
    } else if (p.kind === 'buff') {
      const bRole = cur?.buffRoles?.[p.buffKey]
      const bRoleMeta = bRole ? BUFF_ROLE_META[bRole.role] : null
      const bSub = op?.buffSubgraphs?.[p.buffKey]
      items.push({
        ref: refStr,
        category: 'buff',
        title: bRole?.title || bSub?.title || p.buffKey,
        sublabel: p.buffKey,
        badge: bRoleMeta ? `Buff · ${bRoleMeta.label}` : 'Buff 子图',
        badgeColor: bRoleMeta?.color ?? '#fdba74',
        badgeBg: bRoleMeta?.bg ?? 'rgba(194, 65, 12, 0.28)',
        badgeBorder: bRoleMeta?.border ?? 'rgba(251, 146, 60, 0.5)',
      })
    } else {
      const bSub = op?.buffSubgraphs?.[p.buffKey]
      const n = bSub?.nodes?.find((x) => x.id === p.nodeId)
      items.push({
        ref: refStr,
        category: 'buff_node',
        title: n?.title || p.nodeId,
        sublabel: `${p.buffKey}::${p.nodeId}`,
        badge: 'Buff 节点',
        badgeColor: '#fdba74',
        badgeBg: 'rgba(194, 65, 12, 0.28)',
        badgeBorder: 'rgba(251, 146, 60, 0.5)',
      })
    }
  }
  return items
})

const kindStyle = computed(() => {
  if (node.value) {
    if (isMacroNode.value) return KIND_STYLE_MAP.macro
    return KIND_STYLE_MAP[node.value.kind] ?? KIND_STYLE_MAP.action
  }
  if (isBuffMarker.value) {
    return {
      ...KIND_STYLE_MAP.buff,
      label: '标记 Buff',
      headerGradient: 'linear-gradient(135deg, #0891b2 0%, #155e75 100%)',
    }
  }
  return KIND_STYLE_MAP.buff
})

const headerTitle = computed(() => {
  if (node.value) return node.value.title
  if (curatedBuffRole.value?.title) return curatedBuffRole.value.title
  if (buffSubgraph.value?.title) return buffSubgraph.value.title
  return props.inspectedBuffKey ?? ''
})

const headerSubtitle = computed(() => {
  if (node.value) return node.value.className
  return props.inspectedBuffKey ?? ''
})

const isEquipOnlyNode = computed(() => node.value?.equipScope?.mode === 'equip_only')

const equipScopeSummary = computed(() => {
  const sc = node.value?.equipScope
  if (!sc || sc.mode !== 'equip_only') return null
  const eq = sc.equipId
    ? props.operatorData?.meta.equips?.find((e) => e.id === sc.equipId)
    : null
  const namePart = eq ? `${eq.typeName} · ${eq.name}` : sc.equipId ?? '模组专属'
  const minSt = sc.minStage ?? 1
  const maxSt = sc.maxStage ?? 3
  const stagePart = minSt === maxSt ? `Lv${minSt}` : `Lv${minSt}~Lv${maxSt}`
  return {
    badge: sc.talentIndex >= 0 ? '模组替换' : '模组新增',
    text: `${namePart}（${stagePart} 生效）`,
  }
})

const effectiveCtx = computed(() => {
  if (!props.evalContext || !props.operatorData) return props.evalContext
  if (node.value) {
    return resolveNodeEvalContext(
      props.evalContext,
      node.value,
      props.operatorData,
      props.selectedNode?.ownerBuffKey,
    )
  }
  if (buffSubgraph.value) {
    return withBuffBlackboard(
      props.evalContext,
      buffSubgraph.value.blackboard,
      buffSubgraph.value.buffKey,
    )
  }
  return props.evalContext
})

const rangeCells = computed(() => {
  const rid = node.value?.rangeId
  if (!rid || !props.operatorData?.ranges) return null
  return props.operatorData.ranges[rid] ?? null
})

const wikiMdPath = computed(() => {
  const p = node.value?.wikiPath
  if (!p) return null
  const clean = p.replace(/^\/+/, '').replace(/\.html$/, '')
  return clean.endsWith('.md') ? clean : `${clean}.md`
})

const wikiUrl = computed(() => {
  const p = node.value?.wikiPath
  if (!p) return null
  const normalized = p.startsWith('/') ? p : `/${p}`
  if (typeof window !== 'undefined' && window.location.pathname.startsWith('/blueprint')) {
    return `/#/wiki/${wikiMdPath.value}`
  }
  const host = typeof window !== 'undefined' ? window.location.hostname : 'localhost'
  return `http://${host}:5173${normalized}`
})

function onWikiLinkClick(ev: MouseEvent) {
  if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return
  if (typeof window !== 'undefined' && window.parent && window.parent !== window && wikiMdPath.value) {
    ev.preventDefault()
    window.parent.postMessage({ type: 'arkstudio:open-wiki', path: wikiMdPath.value }, '*')
  }
}

const buffBlackboardEntries = computed(() => {
  const bb = buffSubgraph.value?.blackboard
  if (!bb) return []
  return Object.entries(bb).filter(([, v]) => v !== undefined && v !== null)
})

const canEnterBuffFromHeader = computed(() => {
  const bk = node.value?.buffKey ?? (!node.value ? props.inspectedBuffKey : null)
  if (!bk || !props.operatorData?.buffSubgraphs?.[bk]) return false
  if (props.activeBuff?.buffKey === bk) return false
  return true
})

const enterBuffTargetKey = computed(() =>
  node.value?.buffKey ?? (!node.value ? props.inspectedBuffKey : null),
)

const rawJsonText = computed(() => {
  const payload =
    node.value?.raw && Object.keys(node.value.raw).length > 0
      ? node.value.raw
      : buffSubgraph.value?.raw ?? node.value ?? buffSubgraph.value ?? {}
  try {
    return JSON.stringify(payload, null, 2)
  } catch {
    return String(payload)
  }
})

function pinHasEquipDiff(val: string): { changed: boolean; base?: string } {
  if (!effectiveCtx.value) return { changed: false }
  const segs = resolveSegments(val, effectiveCtx.value)
  const changedSeg = segs.find((s) => s.changedByEquip)
  if (!changedSeg) return { changed: false }
  return { changed: true, base: changedSeg.baseText }
}

async function copyRawJson() {
  try {
    await navigator.clipboard.writeText(rawJsonText.value)
    copiedRaw.value = true
    setTimeout(() => {
      copiedRaw.value = false
    }, 1500)
  } catch {
    // Fallback ignored
  }
}
</script>

<template>
  <transition name="drawer-slide">
    <aside v-if="isDrawerOpen" class="inspector-drawer">
      <!-- Header -->
      <div
        class="ins-header"
        :style="{ background: kindStyle.headerGradient }"
      >
        <div class="ins-header-main">
          <div class="ins-badges">
            <span class="ins-kind-badge">
              {{ isMacroNode ? `◈ AI 整理 · 含 ${macroMemberCount} 节点` : kindStyle.label }}
            </span>
            <span
              v-if="macroRoleMeta"
              class="ins-role-badge"
              :style="{
                color: macroRoleMeta.color,
                background: macroRoleMeta.bg,
                borderColor: macroRoleMeta.border,
              }"
            >
              {{ macroRoleMeta.label }}
            </span>
            <span
              v-if="!node && curatedBuffRoleMeta"
              class="ins-role-badge"
              :style="{
                color: curatedBuffRoleMeta.color,
                background: curatedBuffRoleMeta.bg,
                borderColor: curatedBuffRoleMeta.border,
              }"
            >
              {{ curatedBuffRoleMeta.label }}
            </span>
            <span v-if="isBuffMarker && node" class="ins-marker-badge">标记 Buff</span>
            <span v-if="isEquipOnlyNode && equipScopeSummary" class="ins-equip-badge">
              ✦ {{ equipScopeSummary.badge }}
            </span>
            <span v-if="node?.isPresentation" class="ins-pres-badge">表现层</span>
          </div>
          <h2 class="ins-title">{{ headerTitle }}</h2>
          <div v-if="headerSubtitle" class="ins-classname">{{ headerSubtitle }}</div>
        </div>
        <button type="button" class="ins-close" title="关闭检查器" @click="emit('close')">
          ✕
        </button>
      </div>

      <!-- Scrollable Content -->
      <div class="ins-body">
        <!-- Module Scope Callout -->
        <div v-if="equipScopeSummary" class="ins-equip-callout">
          <span class="iec-pill">✦ {{ equipScopeSummary.badge }}</span>
          <span class="iec-text">{{ equipScopeSummary.text }}</span>
        </div>

        <!-- Quick Navigation Links -->
        <div
          v-if="isMacroNode || wikiUrl || canEnterBuffFromHeader || node?.targetGraphId"
          class="ins-actions-row"
        >
          <button
            v-if="isMacroNode && node"
            type="button"
            class="ins-link-btn ins-btn-macro-raw"
            @click="emit('inspect-macro-raw', node)"
          >
            ◈ 在原始 AST 中高亮全部成员 ({{ macroMemberCount }})
          </button>
          <a
            v-if="wikiUrl"
            :href="wikiUrl"
            target="_blank"
            rel="noopener noreferrer"
            class="ins-link-btn ins-btn-wiki"
            @click="onWikiLinkClick"
          >
            ↗ 打开主 Wiki 机制词条
          </a>
          <button
            v-if="canEnterBuffFromHeader && enterBuffTargetKey"
            type="button"
            class="ins-link-btn ins-btn-buff"
            @click="emit('enter-buff', enterBuffTargetKey)"
          >
            进入 Buff 子图 →
          </button>
          <button
            v-if="node?.targetGraphId"
            type="button"
            class="ins-link-btn ins-btn-graph"
            @click="emit('navigate-graph', node.targetGraphId)"
          >
            进入目标子图 →
          </button>
        </div>

        <!-- Curated Buff Semantic Role Callout -->
        <section
          v-if="curatedBuffRole && curatedBuffRoleMeta"
          class="ins-section ins-buff-role-card"
        >
          <div class="ins-brc-head">
            <span class="ins-brc-title">{{ curatedBuffRole.title }}</span>
            <span
              class="ins-role-badge"
              :style="{
                color: curatedBuffRoleMeta.color,
                background: curatedBuffRoleMeta.bg,
                borderColor: curatedBuffRoleMeta.border,
              }"
            >
              {{ curatedBuffRoleMeta.label }}
            </span>
          </div>
          <div class="ins-brc-summary">
            <ResolvedText :text="curatedBuffRole.summary" :ctx="effectiveCtx" />
          </div>
        </section>

        <!-- Buff Reverse Lookup (Prominently placed at top in Buff-only mode) -->
        <section
          v-if="!node && resolvedXrefBuffKey"
          ref="xrefSectionRef"
          class="ins-section ins-xref-section"
          :class="{ 'is-flashing': xrefFlashing }"
        >
          <BuffXrefPanel
            :buff-key="resolvedXrefBuffKey"
            :buff-subgraph="xrefBuffSubgraph"
            :xrefs="xrefItems"
            :eval-context="effectiveCtx"
            compact
            @navigate-xref="(item) => emit('navigate-xref', item)"
          />
        </section>

        <!-- Summary -->
        <section v-if="node?.summary" class="ins-section">
          <div class="ins-sec-title">{{ isMacroNode ? '整理节点机制摘要' : '机制摘要' }}</div>
          <div class="ins-summary-box">
            <ResolvedText :text="node.summary" :ctx="effectiveCtx" />
          </div>
        </section>

        <!-- Macro Deep Detail & Blackboard Highlights -->
        <section v-if="isMacroNode && node?.macroDetail" class="ins-section">
          <div class="ins-sec-title">机制详述</div>
          <div class="ins-summary-box ins-macro-detail-box">
            <ResolvedText :text="node.macroDetail" :ctx="effectiveCtx" />
          </div>
        </section>

        <section
          v-if="isMacroNode && node?.macroBbHighlights && node.macroBbHighlights.length > 0"
          class="ins-section"
        >
          <div class="ins-sec-title">关键黑板参数实值</div>
          <div class="ins-macro-bb-list">
            <span
              v-for="(expr, idx) in node.macroBbHighlights"
              :key="`ins-mbb-${idx}`"
              class="ins-macro-bb-chip"
            >
              <ResolvedText :text="expr" :ctx="effectiveCtx" />
            </span>
          </div>
        </section>

        <!-- Macro Folded Source Refs -->
        <section v-if="isMacroNode && resolvedMacroSourceRefs.length > 0" class="ins-section">
          <div class="ins-sec-title">
            折叠的原始节点与关联 Buff ({{ resolvedMacroSourceRefs.length }})
          </div>
          <div class="ins-source-ref-list">
            <button
              v-for="item in resolvedMacroSourceRefs"
              :key="item.ref"
              type="button"
              class="ins-sref-item"
              :class="{ 'is-buff': item.category === 'buff' || item.category === 'buff_node' }"
              :title="`点击跳转到原始视图：${item.ref}`"
              @click="emit('navigate-ev-ref', item.ref)"
            >
              <div class="sref-top">
                <span
                  class="sref-badge"
                  :style="{
                    color: item.badgeColor,
                    background: item.badgeBg,
                    borderColor: item.badgeBorder,
                  }"
                >
                  {{ item.badge }}
                </span>
                <span class="sref-title">{{ item.title }}</span>
                <span class="sref-arrow">↗</span>
              </div>
              <div v-if="item.sublabel" class="sref-sub">{{ item.sublabel }}</div>
            </button>
          </div>
        </section>

        <!-- Parameters / Pins -->
        <section v-if="node?.pins && node.pins.length > 0" class="ins-section">
          <div class="ins-sec-title">参数与黑板实值 ({{ node.pins.length }})</div>
          <div class="ins-pins-table">
            <div v-for="(pin, i) in node.pins" :key="i" class="ins-pin-row">
              <div class="ins-pin-meta">
                <span class="ins-pin-label">{{ pin.label }}</span>
                <div class="ins-pin-tags">
                  <span v-if="pin.scope" class="ins-mini-tag">{{ pin.scope }}</span>
                  <span v-if="pin.bbKey" class="ins-mini-tag ins-bb-tag">{{ pin.bbKey }}</span>
                </div>
              </div>
              <div class="ins-pin-val">
                <ResolvedText :text="pin.value" :ctx="effectiveCtx" />
                <div
                  v-if="pinHasEquipDiff(pin.value).changed"
                  class="ins-base-diff"
                >
                  无模组原值: {{ pinHasEquipDiff(pin.value).base }}
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- Range Grid -->
        <section v-if="rangeCells && rangeCells.length > 0" class="ins-section">
          <div class="ins-sec-title">攻击范围预览</div>
          <MiniRangeGrid :cells="rangeCells" :range-id="node?.rangeId" size="md" />
        </section>

        <!-- Buff Reverse Lookup (When a node with buffKey or inside a Buff subgraph is selected) -->
        <section
          v-if="node && resolvedXrefBuffKey"
          ref="xrefSectionRef"
          class="ins-section ins-xref-section"
          :class="{ 'is-flashing': xrefFlashing }"
        >
          <BuffXrefPanel
            :buff-key="resolvedXrefBuffKey"
            :buff-subgraph="xrefBuffSubgraph"
            :xrefs="xrefItems"
            :eval-context="effectiveCtx"
            compact
            @navigate-xref="(item) => emit('navigate-xref', item)"
          />
        </section>

        <!-- Buff Detail Panel -->
        <section v-if="buffSubgraph" class="ins-section ins-buff-section">
          <div class="ins-sec-title">Buff 机制明细</div>

          <div class="ins-kv-grid">
            <div class="ins-kv">
              <span class="kv-k">Buff Key</span>
              <span class="kv-v mono">{{ buffSubgraph.buffKey }}</span>
            </div>
            <div v-if="buffSubgraph.templateKey" class="ins-kv">
              <span class="kv-k">Template</span>
              <span class="kv-v mono">{{ buffSubgraph.templateKey }}</span>
            </div>
            <div v-if="buffSubgraph.overrideType" class="ins-kv">
              <span class="kv-k">覆盖策略</span>
              <span class="kv-v mono">{{ buffSubgraph.overrideType }}</span>
            </div>
            <div v-if="buffSubgraph.lifeTime !== undefined" class="ins-kv">
              <span class="kv-k">持续时长</span>
              <span class="kv-v">
                {{ buffSubgraph.lifeTime < 0 ? '无限 (-1)' : `${buffSubgraph.lifeTime}s` }}
                <span v-if="buffSubgraph.durationKey" class="kv-muted">
                  (key: {{ buffSubgraph.durationKey }})
                </span>
              </span>
            </div>
            <div class="ins-kv">
              <span class="kv-k">触发事件 / 节点</span>
              <span class="kv-v">
                {{ buffSubgraph.eventCount ?? 0 }} 触发事件 · {{ buffSubgraph.nodes?.length ?? 0 }} 节点
              </span>
            </div>
          </div>

          <!-- Attribute Modifiers -->
          <div v-if="buffSubgraph.attributes && buffSubgraph.attributes.length > 0" class="ins-sub-block">
            <div class="ins-sub-label">属性修饰 (AttributeModifiers)</div>
            <ul class="ins-attr-list">
              <li v-for="(attr, idx) in buffSubgraph.attributes" :key="idx">
                <ResolvedText :text="attr" :ctx="effectiveCtx" />
              </li>
            </ul>
          </div>

          <!-- Abnormal Flags -->
          <div v-if="buffSubgraph.abnormalFlags && buffSubgraph.abnormalFlags.length > 0" class="ins-sub-block">
            <div class="ins-sub-label">异常状态标志 (AbnormalFlags)</div>
            <div class="ins-chip-row">
              <span v-for="f in buffSubgraph.abnormalFlags" :key="f" class="ins-flag-chip">
                {{ f }}
              </span>
            </div>
          </div>

          <!-- Abnormal Immunes -->
          <div v-if="buffSubgraph.abnormalImmunes && buffSubgraph.abnormalImmunes.length > 0" class="ins-sub-block">
            <div class="ins-sub-label">异常免疫 (AbnormalImmunes)</div>
            <div class="ins-chip-row">
              <span v-for="im in buffSubgraph.abnormalImmunes" :key="im" class="ins-immune-chip">
                {{ im }}
              </span>
            </div>
          </div>

          <!-- Buff Default Blackboard -->
          <div v-if="buffBlackboardEntries.length > 0" class="ins-sub-block">
            <div class="ins-sub-label">Buff 默认黑板</div>
            <div class="ins-bb-mini-table">
              <div v-for="[k, v] in buffBlackboardEntries" :key="k" class="ins-bb-mini-row">
                <span class="mono">{{ k }}</span>
                <span class="mono val">{{ v }}</span>
              </div>
            </div>
          </div>
        </section>

        <!-- Collapsible Raw Prefab / BSON JSON -->
        <section class="ins-section">
          <div class="raw-header">
            <button
              type="button"
              class="raw-toggle"
              @click="rawExpanded = !rawExpanded"
            >
              <span>{{ rawExpanded ? '▾' : '▸' }} 原始 Prefab / BSON 数据 (raw JSON)</span>
            </button>
            <button
              v-if="rawExpanded"
              type="button"
              class="raw-copy-btn"
              @click="copyRawJson"
            >
              {{ copiedRaw ? '已复制 ✓' : '复制' }}
            </button>
          </div>
          <pre v-if="rawExpanded" class="raw-json">{{ rawJsonText }}</pre>
        </section>
      </div>
    </aside>
  </transition>
</template>

<style scoped>
.inspector-drawer {
  width: 368px;
  max-width: 92vw;
  flex-shrink: 0;
  background: #141922;
  border-left: 1px solid #2b3446;
  display: flex;
  flex-direction: column;
  height: 100%;
  box-shadow: -8px 0 28px rgba(0, 0, 0, 0.45);
  z-index: 30;
  overflow: hidden;
}

.drawer-slide-enter-active,
.drawer-slide-leave-active {
  transition: transform 0.18s ease, opacity 0.18s ease;
}

.drawer-slide-enter-from,
.drawer-slide-leave-to {
  transform: translateX(24px);
  opacity: 0;
}

.ins-header {
  padding: 12px 14px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  border-bottom: 1px solid rgba(0, 0, 0, 0.35);
}

.ins-header-main {
  min-width: 0;
  flex: 1;
}

.ins-badges {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.ins-kind-badge,
.ins-pres-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 1.5px 6px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.34);
  color: #ffffff;
}

.ins-role-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 1.5px 6px;
  border-radius: 4px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.ins-btn-macro-raw {
  width: 100%;
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.34), rgba(55, 48, 163, 0.42));
  border-color: rgba(45, 212, 191, 0.65);
  color: #ccfbf1;
}

.ins-btn-macro-raw:hover {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.56), rgba(55, 48, 163, 0.58));
  border-color: #5eead4;
  color: #ffffff;
}

.ins-buff-role-card {
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.12), rgba(49, 46, 129, 0.18));
  border: 1px solid rgba(45, 212, 191, 0.38);
  border-radius: 8px;
  padding: 9px 11px;
}

.ins-brc-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.ins-brc-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #99f6e4;
}

.ins-brc-summary {
  font-size: 12px;
  line-height: 1.5;
  color: #cbd5e1;
}

.ins-macro-detail-box {
  border-color: rgba(45, 212, 191, 0.28);
  background: rgba(15, 23, 42, 0.85);
}

.ins-macro-bb-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ins-macro-bb-chip {
  font-size: 11.5px;
  font-weight: 600;
  color: #e0f2fe;
  background: rgba(15, 23, 42, 0.9);
  border: 1px solid rgba(45, 212, 191, 0.4);
  border-radius: 5px;
  padding: 3px 8px;
}

.ins-source-ref-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ins-sref-item {
  width: 100%;
  text-align: left;
  background: #0f131a;
  border: 1px solid #262e3d;
  border-radius: 6px;
  padding: 7px 9px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.ins-sref-item:hover {
  border-color: #2dd4bf;
  background: rgba(13, 148, 136, 0.14);
}

.ins-sref-item.is-buff:hover {
  border-color: #fb923c;
  background: rgba(194, 65, 12, 0.16);
}

.sref-top {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sref-badge {
  font-size: 9.5px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.sref-title {
  font-size: 12px;
  font-weight: 600;
  color: #f1f5f9;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sref-arrow {
  font-size: 11px;
  color: #64748b;
  flex-shrink: 0;
}

.ins-sref-item:hover .sref-arrow {
  color: #5eead4;
}

.sref-sub {
  margin-top: 3px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 10px;
  color: #64748b;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ins-marker-badge {
  font-size: 10px;
  font-weight: 800;
  padding: 1.5px 6px;
  border-radius: 4px;
  background: rgba(8, 51, 68, 0.88);
  border: 1px solid rgba(34, 211, 238, 0.72);
  color: #67e8f9;
}

.ins-equip-badge {
  font-size: 10px;
  font-weight: 800;
  padding: 1.5px 6px;
  border-radius: 4px;
  background: linear-gradient(135deg, #eab308 0%, #ca8a04 100%);
  color: #1c1917;
}

.ins-equip-callout {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  padding: 7px 9px;
  border-radius: 6px;
  background: rgba(202, 138, 4, 0.14);
  border: 1px solid rgba(250, 204, 21, 0.45);
  font-size: 11.5px;
  color: #fef08a;
}

.iec-pill {
  font-size: 10px;
  font-weight: 800;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(234, 179, 8, 0.28);
  color: #fde047;
}

.iec-text {
  color: #fde68a;
}

.ins-xref-section {
  background: rgba(8, 47, 73, 0.28);
  border: 1px solid rgba(34, 211, 238, 0.38);
  border-radius: 8px;
  padding: 10px 11px;
  transition: box-shadow 0.25s ease, border-color 0.25s ease;
}

.ins-xref-section.is-flashing {
  border-color: #22d3ee;
  box-shadow: 0 0 0 2px rgba(34, 211, 238, 0.45), 0 0 20px rgba(6, 182, 212, 0.35);
}

.ins-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #ffffff;
  line-height: 1.3;
  word-break: break-word;
}

.ins-classname {
  margin-top: 4px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  color: rgba(241, 245, 249, 0.88);
  background: rgba(0, 0, 0, 0.28);
  padding: 2px 6px;
  border-radius: 4px;
  display: inline-block;
  word-break: break-all;
}

.ins-close {
  width: 26px;
  height: 26px;
  border-radius: 5px;
  border: 1px solid rgba(255, 255, 255, 0.25);
  background: rgba(0, 0, 0, 0.25);
  color: #ffffff;
  font-size: 12px;
  cursor: pointer;
  flex-shrink: 0;
}

.ins-close:hover {
  background: rgba(0, 0, 0, 0.5);
}

.ins-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 14px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ins-actions-row {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.ins-link-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11.5px;
  font-weight: 600;
  padding: 6px 10px;
  border-radius: 6px;
  text-decoration: none;
  cursor: pointer;
  border: 1px solid transparent;
  transition: all 0.14s ease;
}

.ins-btn-wiki {
  background: rgba(16, 185, 129, 0.16);
  border-color: rgba(52, 211, 153, 0.45);
  color: #6ee7b7;
}

.ins-btn-wiki:hover {
  background: rgba(16, 185, 129, 0.3);
  color: #ffffff;
}

.ins-btn-buff {
  background: rgba(234, 88, 12, 0.2);
  border-color: rgba(251, 146, 60, 0.45);
  color: #fdba74;
}

.ins-btn-buff:hover {
  background: rgba(234, 88, 12, 0.35);
  color: #ffffff;
}

.ins-btn-graph {
  background: rgba(37, 99, 235, 0.2);
  border-color: rgba(96, 165, 250, 0.45);
  color: #93c5fd;
}

.ins-btn-graph:hover {
  background: rgba(37, 99, 235, 0.35);
  color: #ffffff;
}

.ins-section {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.ins-sec-title {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: #94a3b8;
}

.ins-summary-box {
  background: #0f131a;
  border: 1px solid #262e3d;
  border-radius: 6px;
  padding: 9px 11px;
  font-size: 12.5px;
  line-height: 1.55;
  color: #e2e8f0;
  white-space: pre-wrap;
}

.ins-pins-table {
  display: flex;
  flex-direction: column;
  background: #0f131a;
  border: 1px solid #262e3d;
  border-radius: 6px;
  overflow: hidden;
}

.ins-pin-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  border-bottom: 1px solid #1d2432;
}

.ins-pin-row:last-child {
  border-bottom: none;
}

.ins-pin-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.ins-pin-label {
  font-size: 12px;
  color: #cbd5e1;
  font-weight: 600;
}

.ins-pin-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.ins-mini-tag {
  font-size: 9.5px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #94a3b8;
  background: rgba(51, 65, 85, 0.45);
  padding: 0.5px 4px;
  border-radius: 3px;
}

.ins-bb-tag {
  color: #7dd3fc;
  background: rgba(14, 165, 233, 0.14);
}

.ins-pin-val {
  text-align: right;
  font-size: 12.5px;
  color: #f8fafc;
  flex-shrink: 0;
  max-width: 55%;
}

.ins-base-diff {
  margin-top: 2px;
  font-size: 10px;
  color: #94a3b8;
}

/* Buff section */
.ins-buff-section {
  background: rgba(194, 65, 12, 0.08);
  border: 1px solid rgba(251, 146, 60, 0.32);
  border-radius: 8px;
  padding: 10px 11px;
}

.ins-kv-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ins-kv {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
}

.kv-k {
  color: #94a3b8;
  flex-shrink: 0;
}

.kv-v {
  color: #ffedd5;
  text-align: right;
  word-break: break-all;
}

.kv-muted {
  color: #94a3b8;
  font-size: 10.5px;
}

.mono {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
}

.ins-sub-block {
  margin-top: 6px;
  padding-top: 7px;
  border-top: 1px dashed rgba(251, 146, 60, 0.28);
}

.ins-sub-label {
  font-size: 10.5px;
  font-weight: 700;
  color: #fdba74;
  margin-bottom: 5px;
}

.ins-attr-list {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #fef3c7;
}

.ins-chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.ins-flag-chip {
  font-size: 10.5px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fca5a5;
  background: rgba(153, 27, 27, 0.35);
  border: 1px solid rgba(239, 68, 68, 0.4);
  padding: 2px 6px;
  border-radius: 4px;
}

.ins-immune-chip {
  font-size: 10.5px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #6ee7b7;
  background: rgba(6, 95, 70, 0.35);
  border: 1px solid rgba(16, 185, 129, 0.4);
  padding: 2px 6px;
  border-radius: 4px;
}

.ins-bb-mini-table {
  display: flex;
  flex-direction: column;
  gap: 3px;
  background: rgba(15, 23, 42, 0.55);
  border-radius: 5px;
  padding: 6px 8px;
}

.ins-bb-mini-row {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #cbd5e1;
}

.ins-bb-mini-row .val {
  color: #7dd3fc;
}

/* Raw JSON */
.raw-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.raw-toggle {
  flex: 1;
  text-align: left;
  background: #0f131a;
  border: 1px solid #262e3d;
  border-radius: 6px;
  color: #94a3b8;
  font-size: 11.5px;
  font-weight: 600;
  padding: 7px 10px;
  cursor: pointer;
}

.raw-toggle:hover {
  border-color: #475569;
  color: #e2e8f0;
}

.raw-copy-btn {
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 5px;
  color: #cbd5e1;
  font-size: 11px;
  padding: 6px 9px;
  cursor: pointer;
}

.raw-copy-btn:hover {
  color: #ffffff;
  border-color: #60a5fa;
}

.raw-json {
  margin: 0;
  padding: 10px;
  background: #0b0e14;
  border: 1px solid #232a38;
  border-radius: 6px;
  color: #a5b4fc;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  font-size: 11px;
  line-height: 1.45;
  overflow-x: auto;
  max-height: 360px;
  white-space: pre;
}
</style>
