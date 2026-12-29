export type MacroRole =
  | 'trigger'
  | 'condition'
  | 'effect'
  | 'state'
  | 'buff_chain'
  | 'module'
  | 'summon'

export type StateEdgeKind =
  | 'marks'
  | 'consumes'
  | 'triggers'
  | 'enhances'
  | 'switches_mode'
  | 'dataflow'

export type BuffRoleKind =
  | 'marker'
  | 'trigger_shell'
  | 'stat_buff'
  | 'dot_or_cc'
  | 'module_override'
  | 'ui_guard'

export type QuirkSeverity = 'info' | 'important' | 'edge_case'

export interface CurationHighlight {
  label: string
  detail: string
  refs: string[]
}

export interface CurationQuirk {
  id: string
  title: string
  detail: string
  severity: QuirkSeverity
  scope?: string | null
  refs: string[]
}

export interface CurationEquipNote {
  equipId: string
  typeName?: string
  summary: string
  refs: string[]
}

export interface CurationSummary {
  headline: string
  coreLoop: string
  highlights: CurationHighlight[]
  quirks: CurationQuirk[]
  equipNotes: CurationEquipNote[]
}

export interface CurationMacro {
  id: string
  graphId: string
  title: string
  role: MacroRole
  summary: string
  detail?: string
  bbHighlights?: string[]
  sourceRefs: string[]
}

export interface CurationGlue {
  ref: string
  reason: string
}

export interface CurationKept {
  ref: string
  title?: string
  summary?: string
  role?: MacroRole
}

export interface CurationStateEdge {
  id: string
  graphId: string
  source: string
  target: string
  kind: StateEdgeKind
  label: string
  buffKey?: string | null
  refs?: string[]
}

export interface CurationBuffRole {
  title: string
  role: BuffRoleKind
  summary: string
  foldedIntoMacroId?: string | null
}

export interface OperatorCuration {
  schemaVersion: string
  charId: string
  operatorName: string
  curatedAt?: string
  curator?: string
  summary: CurationSummary
  macros: CurationMacro[]
  glue: CurationGlue[]
  kept: CurationKept[]
  stateEdges: CurationStateEdge[]
  buffRoles: Record<string, CurationBuffRole>
}

export interface CurationsIndexStats {
  totalNonPresNodes: number
  accountedNonPresNodes: number
  nodeCoveragePct: number
  macroCount: number
  glueCount: number
  keptCount: number
  stateEdgeCount: number
  totalBuffs: number
  classifiedBuffs: number
  buffCoveragePct: number
  quirkCount: number
}

export interface CurationsIndexEntry {
  charId: string
  operatorName?: string
  valid: boolean
  curatedAt?: string
  headline?: string
  stats?: CurationsIndexStats
  error?: string
}

export interface CurationsIndex {
  schemaVersion: string
  updatedAt: string
  count: number
  curations: Record<string, CurationsIndexEntry>
}

export type ParsedEvRef =
  | {
      raw: string
      charId: string
      kind: 'graph_node'
      graphId: string
      nodeId: string
    }
  | {
      raw: string
      charId: string
      kind: 'buff'
      buffKey: string
      nodeId: null
    }
  | {
      raw: string
      charId: string
      kind: 'buff_node'
      buffKey: string
      nodeId: string
    }

/**
 * Parse canonical evidence reference matching compiler/arkbp.py `parse_ev`:
 * - ev:<char_id>:g/<graph_id>::<node_id>
 * - ev:<char_id>:b/<buff_key>
 * - ev:<char_id>:b/<buff_key>::<node_id>
 */
export function parseEvRef(ref: string): ParsedEvRef | null {
  if (typeof ref !== 'string' || !ref.startsWith('ev:')) return null
  const rest = ref.slice(3)
  const sep = rest.indexOf(':')
  if (sep <= 0) return null
  const charId = rest.slice(0, sep)
  const body = rest.slice(sep + 1)

  if (body.startsWith('g/')) {
    const payload = body.slice(2)
    const idx = payload.indexOf('::')
    if (idx <= 0) return null
    const graphId = payload.slice(0, idx)
    const nodeId = payload.slice(idx + 2)
    if (!graphId || !nodeId) return null
    return { raw: ref, charId, kind: 'graph_node', graphId, nodeId }
  }

  if (body.startsWith('b/')) {
    const payload = body.slice(2)
    if (!payload) return null
    const idx = payload.indexOf('::')
    if (idx !== -1) {
      const buffKey = payload.slice(0, idx)
      const nodeId = payload.slice(idx + 2)
      if (!buffKey || !nodeId) return null
      return { raw: ref, charId, kind: 'buff_node', buffKey, nodeId }
    }
    return { raw: ref, charId, kind: 'buff', buffKey: payload, nodeId: null }
  }

  return null
}

export const MACRO_ROLE_META: Record<
  MacroRole,
  { label: string; color: string; bg: string; border: string }
> = {
  trigger: {
    label: '触发器',
    color: '#fca5a5',
    bg: 'rgba(185, 28, 28, 0.28)',
    border: 'rgba(248, 113, 113, 0.5)',
  },
  condition: {
    label: '条件判定',
    color: '#cbd5e1',
    bg: 'rgba(71, 85, 105, 0.35)',
    border: 'rgba(148, 163, 184, 0.5)',
  },
  effect: {
    label: '核心效果',
    color: '#93c5fd',
    bg: 'rgba(37, 99, 235, 0.28)',
    border: 'rgba(96, 165, 250, 0.55)',
  },
  state: {
    label: '状态管理',
    color: '#67e8f9',
    bg: 'rgba(8, 145, 178, 0.28)',
    border: 'rgba(34, 211, 238, 0.55)',
  },
  buff_chain: {
    label: 'Buff 链路',
    color: '#fdba74',
    bg: 'rgba(194, 65, 12, 0.28)',
    border: 'rgba(251, 146, 60, 0.55)',
  },
  module: {
    label: '模组覆写',
    color: '#fde047',
    bg: 'rgba(202, 138, 4, 0.28)',
    border: 'rgba(250, 204, 21, 0.58)',
  },
  summon: {
    label: '召唤物',
    color: '#d8b4fe',
    bg: 'rgba(126, 34, 206, 0.28)',
    border: 'rgba(192, 132, 252, 0.55)',
  },
}

export const STATE_EDGE_KIND_META: Record<
  StateEdgeKind,
  {
    label: string
    stroke: string
    labelBg: string
    labelBorder: string
    labelColor: string
    dashArray: string
  }
> = {
  marks: {
    label: '打标',
    stroke: '#22d3ee',
    labelBg: '#083344',
    labelBorder: '#06b6d4',
    labelColor: '#a5f3fc',
    dashArray: '7 4',
  },
  consumes: {
    label: '消耗',
    stroke: '#fb923c',
    labelBg: '#431407',
    labelBorder: '#ea580c',
    labelColor: '#fed7aa',
    dashArray: '5 4',
  },
  triggers: {
    label: '触发',
    stroke: '#f43f5e',
    labelBg: '#4c0519',
    labelBorder: '#e11d48',
    labelColor: '#fecdd3',
    dashArray: '8 4',
  },
  enhances: {
    label: '强化',
    stroke: '#facc15',
    labelBg: '#422006',
    labelBorder: '#ca8a04',
    labelColor: '#fef08a',
    dashArray: '6 4',
  },
  switches_mode: {
    label: '切形态',
    stroke: '#c084fc',
    labelBg: '#3b0764',
    labelBorder: '#9333ea',
    labelColor: '#e9d5ff',
    dashArray: '8 4',
  },
  dataflow: {
    label: '数据流',
    stroke: '#34d399',
    labelBg: '#064e3b',
    labelBorder: '#10b981',
    labelColor: '#a7f3d0',
    dashArray: '4 4',
  },
}

export const BUFF_ROLE_META: Record<
  BuffRoleKind,
  { label: string; color: string; bg: string; border: string }
> = {
  marker: {
    label: '标记',
    color: '#67e8f9',
    bg: 'rgba(8, 51, 68, 0.85)',
    border: 'rgba(34, 211, 238, 0.55)',
  },
  trigger_shell: {
    label: '触发壳',
    color: '#fdba74',
    bg: 'rgba(154, 52, 18, 0.35)',
    border: 'rgba(251, 146, 60, 0.55)',
  },
  stat_buff: {
    label: '属性 Buff',
    color: '#6ee7b7',
    bg: 'rgba(6, 95, 70, 0.35)',
    border: 'rgba(52, 211, 153, 0.5)',
  },
  dot_or_cc: {
    label: '伤害/控制',
    color: '#fca5a5',
    bg: 'rgba(153, 27, 27, 0.35)',
    border: 'rgba(248, 113, 113, 0.5)',
  },
  module_override: {
    label: '模组覆写',
    color: '#fde047',
    bg: 'rgba(161, 98, 7, 0.35)',
    border: 'rgba(250, 204, 21, 0.55)',
  },
  ui_guard: {
    label: 'UI 守卫',
    color: '#cbd5e1',
    bg: 'rgba(51, 65, 85, 0.45)',
    border: 'rgba(148, 163, 184, 0.45)',
  },
}

export const QUIRK_SEVERITY_META: Record<
  QuirkSeverity,
  { label: string; color: string; bg: string; border: string }
> = {
  info: {
    label: '引擎细节',
    color: '#93c5fd',
    bg: 'rgba(30, 58, 138, 0.35)',
    border: 'rgba(96, 165, 250, 0.48)',
  },
  important: {
    label: '关键机制',
    color: '#fde047',
    bg: 'rgba(161, 98, 7, 0.35)',
    border: 'rgba(250, 204, 21, 0.55)',
  },
  edge_case: {
    label: '边界特判',
    color: '#fda4af',
    bg: 'rgba(159, 18, 57, 0.35)',
    border: 'rgba(251, 113, 133, 0.55)',
  },
}

export function getMacroRoleLabel(role?: string | null): string {
  if (!role) return ''
  return MACRO_ROLE_META[role as MacroRole]?.label ?? role
}
