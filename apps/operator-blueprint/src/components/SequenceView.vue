<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  KIND_STYLE_MAP,
  type BlueprintEdgeData,
  type BlueprintNodeData,
  type EdgeType,
  type OperatorData,
} from '../types/blueprint'
import { filterByEquipScope, filterPresentationNodes } from '../utils/graphBuilder'
import type { CurationRewriteStats } from '../utils/curationRewriter'
import { resolveNodeEvalContext, resolveText, type EvalContext } from '../utils/blackboard'
import SequenceTreeItem, { type SequenceTreeNode } from './SequenceTreeItem.vue'

const props = defineProps<{
  title: string
  rawNodes: BlueprintNodeData[]
  rawEdges: BlueprintEdgeData[]
  operatorData: OperatorData
  evalContext: EvalContext
  hidePresentation: boolean
  equipId?: string | null
  equipStage?: number
  selectedNodeId: string | null
  rootBuffKey?: string | null
  isCurated?: boolean
  curationStats?: CurationRewriteStats | null
}>()

const emit = defineEmits<{
  (e: 'select-node', node: BlueprintNodeData, ownerBuffKey?: string): void
  (e: 'enter-buff', buffKey: string): void
  (e: 'open-buff-xref', node: BlueprintNodeData, buffKey: string, ownerBuffKey?: string): void
  (e: 'navigate-graph', graphId: string): void
  (e: 'inspect-macro-raw', node: BlueprintNodeData): void
}>()

const expandSignal = ref({ version: 0, expand: true })
const copiedMd = ref(false)

function buildForest(
  nodes: BlueprintNodeData[],
  edges: BlueprintEdgeData[],
  buffAncestry: string[],
  ownerBuffKey?: string,
  keyPrefix = 'r',
): SequenceTreeNode[] {
  const equipFiltered = filterByEquipScope(
    nodes,
    edges,
    props.equipId ?? null,
    props.equipStage ?? 3,
  )
  const filtered = filterPresentationNodes(
    equipFiltered.nodes,
    equipFiltered.edges,
    props.hidePresentation,
  )
  const nodeMap = new Map<string, BlueprintNodeData>()
  const inDegree = new Map<string, number>()
  const outgoing = new Map<string, Array<{ target: string; label?: string | null; edgeType: EdgeType }>>()

  for (const n of filtered.nodes) {
    nodeMap.set(n.id, n)
    inDegree.set(n.id, 0)
    outgoing.set(n.id, [])
  }

  for (const e of filtered.edges) {
    if (!nodeMap.has(e.source) || !nodeMap.has(e.target)) continue
    inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1)
    outgoing.get(e.source)!.push({
      target: e.target,
      label: e.label,
      edgeType: e.edgeType,
    })
  }

  // Entry roots: in-degree 0, sorted with `event` nodes first
  const roots = filtered.nodes
    .filter((n) => (inDegree.get(n.id) ?? 0) === 0)
    .sort((a, b) => {
      const ae = a.kind === 'event' ? 0 : 1
      const be = b.kind === 'event' ? 0 : 1
      return ae - be
    })

  const globallyVisited = new Set<string>()
  const buffMap = props.operatorData.buffSubgraphs ?? {}

  function dfs(
    nodeId: string,
    pathVisited: Set<string>,
    edgeLabel?: string | null,
    edgeType?: EdgeType,
    idx = 0,
  ): SequenceTreeNode {
    const node = nodeMap.get(nodeId)!
    const myKey = `${keyPrefix}_${nodeId}_${idx}`
    if (pathVisited.has(nodeId)) {
      return {
        key: `${myKey}_cyc`,
        node,
        edgeLabel,
        edgeType,
        isCycleRef: true,
        ownerBuffKey,
        children: [],
      }
    }

    globallyVisited.add(nodeId)
    const nextPath = new Set(pathVisited)
    nextPath.add(nodeId)

    const outs = outgoing.get(nodeId) ?? []
    const children = outs.map((o, i) => dfs(o.target, nextPath, o.label, o.edgeType, i))

    // Prepare inline buff subtree if present
    let buffChildren: SequenceTreeNode[] | undefined
    let buffCycleBlocked = false
    if (node.buffKey && buffMap[node.buffKey]) {
      if (buffAncestry.includes(node.buffKey)) {
        buffCycleBlocked = true
      } else {
        const sub = buffMap[node.buffKey]
        buffChildren = buildForest(
          sub.nodes ?? [],
          sub.edges ?? [],
          [...buffAncestry, node.buffKey],
          node.buffKey,
          `${myKey}_b`,
        )
      }
    }

    return {
      key: myKey,
      node,
      edgeLabel,
      edgeType,
      ownerBuffKey,
      children,
      buffChildren,
      buffCycleBlocked,
    }
  }

  const forest: SequenceTreeNode[] = []
  roots.forEach((r, idx) => {
    forest.push(dfs(r.id, new Set(), undefined, undefined, idx))
  })

  // Cover any disconnected cyclic components not reached from in-degree 0 roots
  for (const n of filtered.nodes) {
    if (!globallyVisited.has(n.id)) {
      forest.push(dfs(n.id, new Set(), undefined, undefined, forest.length))
    }
  }

  return forest
}

const treeRoots = computed<SequenceTreeNode[]>(() => {
  const initialAncestry = props.rootBuffKey ? [props.rootBuffKey] : []
  return buildForest(
    props.rawNodes,
    props.rawEdges,
    initialAncestry,
    props.rootBuffKey ?? undefined,
  )
})

function expandAll(expand: boolean) {
  expandSignal.value = {
    version: expandSignal.value.version + 1,
    expand,
  }
}

function renderMarkdownLines(items: SequenceTreeNode[], indent = 0): string[] {
  const lines: string[] = []
  const pad = '  '.repeat(indent)

  for (const item of items) {
    const n = item.node
    const kindLabel = n.isMacro
      ? `AI 整理·${n.macroMemberNodes?.length ?? 0}节点`
      : KIND_STYLE_MAP[n.kind]?.label ?? n.kind
    const ctx = resolveNodeEvalContext(
      props.evalContext,
      n,
      props.operatorData,
      item.ownerBuffKey,
    )

    const edgePrefix = item.edgeLabel ? `\`${item.edgeLabel}\` → ` : ''
    const classPart = n.className ? ` (\`${n.className}\`)` : ''
    const summaryPart = n.summary ? ` — ${resolveText(n.summary, ctx)}` : ''
    const pinsPart =
      n.pins && n.pins.length > 0
        ? ` [${n.pins.map((p) => `${p.label}=${resolveText(p.value, ctx)}`).join(', ')}]`
        : ''
    const cyclePart = item.isCycleRef ? ' *(循环引用)*' : ''

    lines.push(`${pad}- ${edgePrefix}**[${kindLabel}] ${n.title}**${classPart}${summaryPart}${pinsPart}${cyclePart}`)

    if (n.buffKey && props.operatorData.buffSubgraphs?.[n.buffKey] && !item.buffCycleBlocked) {
      const sub = props.operatorData.buffSubgraphs[n.buffKey]
      const attrs = (sub.attributes ?? []).map((a) => resolveText(a, ctx)).join('; ')
      if (attrs || (item.buffChildren && item.buffChildren.length > 0)) {
        lines.push(`${pad}  - *Buff 内部 \`${sub.buffKey}\`*${attrs ? `: ${attrs}` : ''}`)
        if (item.buffChildren && item.buffChildren.length > 0) {
          lines.push(...renderMarkdownLines(item.buffChildren, indent + 2))
        }
      }
    }

    if (item.children.length > 0) {
      lines.push(...renderMarkdownLines(item.children, indent + 1))
    }
  }
  return lines
}

async function copyMarkdown() {
  const header = `# ${props.operatorData.meta.name} · ${props.title}\n\n`
  const body = renderMarkdownLines(treeRoots.value, 0).join('\n')
  const md = `${header}${body}\n`
  try {
    await navigator.clipboard.writeText(md)
    copiedMd.value = true
    setTimeout(() => {
      copiedMd.value = false
    }, 1800)
  } catch {
    // Fallback textarea copy
    const ta = document.createElement('textarea')
    ta.value = md
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
    copiedMd.value = true
    setTimeout(() => {
      copiedMd.value = false
    }, 1800)
  }
}
</script>

<template>
  <div class="sequence-view">
    <div class="seq-toolbar">
      <div class="seq-tb-left">
        <span class="seq-heading">执行序列大纲</span>
        <span v-if="isCurated" class="seq-curated-badge">
          ✦ AI 整理
          <template v-if="curationStats">
            ({{ curationStats.rawNodeCount }}→{{ curationStats.curatedNodeCount }})
          </template>
        </span>
        <span class="seq-count">{{ treeRoots.length }} 个入口链</span>
      </div>
      <div class="seq-tb-right">
        <button type="button" class="seq-tb-btn" @click="expandAll(true)">
          全部展开
        </button>
        <button type="button" class="seq-tb-btn" @click="expandAll(false)">
          全部折叠
        </button>
        <button
          type="button"
          class="seq-tb-btn seq-copy-btn"
          :class="{ 'is-copied': copiedMd }"
          @click="copyMarkdown"
        >
          {{ copiedMd ? '✓ 已复制 Markdown' : '📋 复制 Markdown' }}
        </button>
      </div>
    </div>

    <div class="seq-scroll">
      <div v-if="treeRoots.length === 0" class="seq-empty">
        当前子图暂无执行节点（可尝试关闭「隐藏特效/音效」或切换到其他子图）。
      </div>

      <SequenceTreeItem
        v-for="root in treeRoots"
        :key="root.key"
        :item="root"
        :depth="0"
        :operator-data="operatorData"
        :eval-context="evalContext"
        :selected-node-id="selectedNodeId"
        :expand-signal="expandSignal"
        @select-node="(n, bk) => emit('select-node', n, bk)"
        @enter-buff="(bk) => emit('enter-buff', bk)"
        @open-buff-xref="(n, bk, obk) => emit('open-buff-xref', n, bk, obk)"
        @navigate-graph="(gid) => emit('navigate-graph', gid)"
        @inspect-macro-raw="(n) => emit('inspect-macro-raw', n)"
      />
    </div>
  </div>
</template>

<style scoped>
.sequence-view {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: #13161b;
  overflow: hidden;
}

.seq-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 16px;
  background: #171c25;
  border-bottom: 1px solid #262e3d;
}

.seq-tb-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.seq-heading {
  font-size: 13.5px;
  font-weight: 700;
  color: #f1f5f9;
}

.seq-curated-badge {
  font-size: 10.5px;
  font-weight: 700;
  color: #5eead4;
  background: linear-gradient(135deg, rgba(13, 148, 136, 0.25), rgba(55, 48, 163, 0.3));
  border: 1px solid rgba(45, 212, 191, 0.5);
  padding: 2px 8px;
  border-radius: 4px;
}

.seq-count {
  font-size: 11px;
  color: #94a3b8;
  background: rgba(51, 65, 85, 0.5);
  padding: 2px 7px;
  border-radius: 4px;
}

.seq-tb-right {
  display: flex;
  align-items: center;
  gap: 7px;
}

.seq-tb-btn {
  background: #1e2533;
  border: 1px solid #334155;
  border-radius: 6px;
  color: #cbd5e1;
  font-size: 11.5px;
  font-weight: 600;
  padding: 5px 10px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.seq-tb-btn:hover {
  background: #2b3549;
  color: #ffffff;
}

.seq-copy-btn {
  background: rgba(37, 99, 235, 0.22);
  border-color: rgba(96, 165, 250, 0.45);
  color: #93c5fd;
}

.seq-copy-btn.is-copied {
  background: rgba(16, 185, 129, 0.25);
  border-color: #34d399;
  color: #6ee7b7;
}

.seq-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 14px 18px 28px;
}

.seq-empty {
  padding: 40px 20px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
}
</style>
