import type { MacroRole, StateEdgeKind } from './curation'

export type NodeKind =
  | 'event'
  | 'flow'
  | 'ability'
  | 'projectile'
  | 'buff'
  | 'action'
  | 'selector'
  | 'presentation'
  | 'macro'

export type EdgeType = 'exec' | 'data' | 'scope' | 'modifier' | `state:${StateEdgeKind}`

export type GraphCategory = 'overview' | 'mode' | 'talent' | 'skill' | 'token'

export interface SkillBrief {
  id: string
  name: string
}

export interface EquipBrief {
  id: string
  name: string
  typeName: string
}

export type EntityType = 'operator' | 'boss'

export interface OperatorIndexEntry {
  id: string
  name: string
  appellation: string
  profession: string
  subProfessionId: string
  rarity: number
  entityType?: EntityType
  skills: SkillBrief[]
  equips: EquipBrief[]
  tokens: string[]
  nodeCount: number
  buffCount: number
}

export interface IndexData {
  version: string
  operators: OperatorIndexEntry[]
}

export type BlackboardMap = Record<string, number | string | boolean | null | undefined>

export interface TraitBlackboardEntry {
  phase: number
  level: number
  bb: BlackboardMap
}

export interface TalentCandidate {
  phase: number
  potential: number
  description: string
  bb: BlackboardMap
}

export interface TalentMeta {
  index: number
  name: string
  isHidden?: boolean
  candidates: TalentCandidate[]
}

export interface SkillLevelMeta {
  level: number
  spCost: number
  initSp: number
  duration: number
  rangeId?: string | null
  description?: string
  bb: BlackboardMap
}

export interface SkillMeta {
  index: number
  id: string
  name: string
  iconId?: string
  spType?: string
  skillType?: string
  levels: SkillLevelMeta[]
}

export interface EquipTalentOverride {
  talentIndex: number
  name?: string
  description?: string
  bb: BlackboardMap
}

export interface EquipStageMeta {
  stage: number
  traitOverride?: string | null
  talentOverrides?: EquipTalentOverride[]
  bb?: BlackboardMap
}

export interface EquipMeta {
  id: string
  name: string
  typeName: string
  stages: EquipStageMeta[]
}

export interface TokenMeta {
  id: string
  name: string
}

export interface BossAttributes {
  maxHp: number
  atk: number
  def: number
  magicResistance: number
  moveSpeed: number
  baseAttackTime: number
  massLevel: number
  rangeRadius: number
  lifePointReduce: number
  epResistance?: number
  epDamageResistance?: number
}

export interface BossSkillLevelMeta {
  cooldown: number
  initCooldown: number
  priority: number
  spCost: number
  bb: BlackboardMap
}

export interface BossLevelMeta {
  level: number
  attributes: BossAttributes
  immunities: string[]
  talentBlackboard: BlackboardMap
  skills: Record<string, BossSkillLevelMeta>
}

export interface BossHandbookAbility {
  text: string
  textFormat?: string
}

export interface OperatorMeta {
  id: string
  name: string
  appellation: string
  profession: string
  subProfessionId: string
  rarity: number
  entityType?: EntityType
  description?: string
  traitBlackboards?: TraitBlackboardEntry[]
  talents?: TalentMeta[]
  skills?: SkillMeta[]
  equips?: EquipMeta[]
  tokens?: TokenMeta[]
  bossHandbookAbilities?: BossHandbookAbility[]
  bossLevels?: BossLevelMeta[]
}

export interface RangeGridCoord {
  row: number
  col: number
}

export interface NodePin {
  label: string
  value: string
  bbKey?: string | null
  scope?: string | null
}

export interface EquipScopeStageRange {
  equipId: string
  minStage: number
  maxStage: number
}

export interface EquipScope {
  mode: 'base_only' | 'equip_only'
  talentIndex: number
  equipId?: string | null
  minStage?: number
  maxStage?: number
  replacedByEquipStages?: EquipScopeStageRange[]
}

export type BuffXrefRole = 'apply' | 'check' | 'remove'

export interface BuffXrefItem {
  role: BuffXrefRole
  locationType: 'graph' | 'buff'
  locationId: string
  locationLabel: string
  nodeId: string
  nodeTitle: string
  nodeClassName?: string
  detail: string
}

export interface BlueprintNodeData {
  id: string
  kind: NodeKind
  title: string
  className: string
  isPresentation?: boolean
  summary?: string
  pins?: NodePin[]
  rangeId?: string | null
  buffKey?: string | null
  targetGraphId?: string | null
  wikiPath?: string | null
  equipScope?: EquipScope | null
  raw?: Record<string, unknown>
  // Curated DAG Macro / Kept metadata
  isMacro?: boolean
  macroRole?: MacroRole
  macroDetail?: string
  macroSourceRefs?: string[]
  macroMemberNodes?: BlueprintNodeData[]
  macroBbHighlights?: string[]
  macroBuffKeys?: string[]
  keptRole?: MacroRole
}

export type BlueprintNode = BlueprintNodeData

export interface BlueprintEdgeData {
  id: string
  source: string
  target: string
  edgeType: EdgeType
  label?: string | null
  stateEdgeKind?: StateEdgeKind
  stateEdgeBuffKey?: string
  stateEdgeRefs?: string[]
}

export interface BlueprintGraph {
  id: string
  category: GraphCategory
  label: string
  sublabel?: string
  skillIndex?: number | null
  nodes: BlueprintNodeData[]
  edges: BlueprintEdgeData[]
}

export interface BuffSubgraph {
  buffKey: string
  templateKey?: string
  title: string
  lifeTime?: number
  durationKey?: string | null
  overrideType?: string | null
  attributes?: string[]
  abnormalFlags?: string[]
  abnormalImmunes?: string[]
  blackboard?: BlackboardMap
  eventCount?: number
  isMarker?: boolean
  xrefCount?: number
  nodes: BlueprintNodeData[]
  edges: BlueprintEdgeData[]
  raw?: Record<string, unknown>
}

export interface OperatorData {
  meta: OperatorMeta
  ranges: Record<string, RangeGridCoord[]>
  graphs: BlueprintGraph[]
  buffSubgraphs: Record<string, BuffSubgraph>
  buffXrefs?: Record<string, BuffXrefItem[]>
}

export type OperatorBlueprint = OperatorData

export interface TierState {
  phase: 0 | 1 | 2
  potential: 1 | 2 | 3 | 4 | 5 | 6
  skillLevel: number // 1..10 (8=专一, 9=专二, 10=专三)
  equipId: string | null
  equipStage: 1 | 2 | 3
}

export interface BreadcrumbItem {
  type: 'graph' | 'buff'
  id: string
  label: string
  sublabel?: string
}

export interface KindStyleMeta {
  kind: NodeKind
  label: string
  headerColor: string
  headerGradient: string
  borderColor: string
  badgeBg: string
  accentText: string
}

export const KIND_STYLE_MAP: Record<NodeKind, KindStyleMeta> = {
  event: {
    kind: 'event',
    label: '事件',
    headerColor: '#991b1b',
    headerGradient: 'linear-gradient(135deg, #b91c1c 0%, #7f1d1d 100%)',
    borderColor: '#dc2626',
    badgeBg: 'rgba(185, 28, 28, 0.25)',
    accentText: '#fca5a5',
  },
  flow: {
    kind: 'flow',
    label: '流控',
    headerColor: '#475569',
    headerGradient: 'linear-gradient(135deg, #64748b 0%, #334155 100%)',
    borderColor: '#64748b',
    badgeBg: 'rgba(100, 116, 139, 0.25)',
    accentText: '#cbd5e1',
  },
  ability: {
    kind: 'ability',
    label: '能力',
    headerColor: '#1d4ed8',
    headerGradient: 'linear-gradient(135deg, #2563eb 0%, #1e3a8a 100%)',
    borderColor: '#3b82f6',
    badgeBg: 'rgba(37, 99, 235, 0.25)',
    accentText: '#93c5fd',
  },
  action: {
    kind: 'action',
    label: '动作',
    headerColor: '#2563eb',
    headerGradient: 'linear-gradient(135deg, #3b82f6 0%, #1d4ed8 100%)',
    borderColor: '#60a5fa',
    badgeBg: 'rgba(59, 130, 246, 0.25)',
    accentText: '#bfdbfe',
  },
  projectile: {
    kind: 'projectile',
    label: '投射物',
    headerColor: '#7e22ce',
    headerGradient: 'linear-gradient(135deg, #9333ea 0%, #581c87 100%)',
    borderColor: '#a855f7',
    badgeBg: 'rgba(147, 51, 234, 0.25)',
    accentText: '#d8b4fe',
  },
  buff: {
    kind: 'buff',
    label: 'Buff',
    headerColor: '#c2410c',
    headerGradient: 'linear-gradient(135deg, #ea580c 0%, #9a3412 100%)',
    borderColor: '#f97316',
    badgeBg: 'rgba(234, 88, 12, 0.25)',
    accentText: '#fdba74',
  },
  selector: {
    kind: 'selector',
    label: '目标选择',
    headerColor: '#0f766e',
    headerGradient: 'linear-gradient(135deg, #0d9488 0%, #115e59 100%)',
    borderColor: '#14b8a6',
    badgeBg: 'rgba(13, 148, 136, 0.25)',
    accentText: '#5eead4',
  },
  presentation: {
    kind: 'presentation',
    label: '表现',
    headerColor: '#52525b',
    headerGradient: 'linear-gradient(135deg, #71717a 0%, #3f3f46 100%)',
    borderColor: '#71717a',
    badgeBg: 'rgba(113, 113, 122, 0.25)',
    accentText: '#d4d4d8',
  },
  macro: {
    kind: 'macro',
    label: '整理节点',
    headerColor: '#0d9488',
    headerGradient: 'linear-gradient(135deg, #0d9488 0%, #3730a3 100%)',
    borderColor: '#2dd4bf',
    badgeBg: 'rgba(13, 148, 136, 0.28)',
    accentText: '#5eead4',
  },
}

export const PROFESSION_LABELS: Record<string, string> = {
  PIONEER: '先锋',
  WARRIOR: '近卫',
  SNIPER: '狙击',
  CASTER: '术师',
  TANK: '重装',
  MEDIC: '医疗',
  SUPPORT: '辅助',
  SPECIAL: '特种',
  BOSS: '领袖',
}

export const CATEGORY_META: Record<GraphCategory, { label: string; order: number }> = {
  overview: { label: '干员总览', order: 0 },
  mode: { label: '普攻与形态', order: 1 },
  talent: { label: '特性与天赋', order: 2 },
  skill: { label: '技能蓝图', order: 3 },
  token: { label: '召唤物', order: 4 },
}
