import type {
  BlackboardMap,
  BlueprintNodeData,
  BossLevelMeta,
  EquipStageMeta,
  OperatorData,
  OperatorMeta,
  SkillLevelMeta,
  SkillMeta,
  TierState,
} from '../types/blueprint'

export interface ResolvedSnapshot {
  trait: BlackboardMap
  talents: Record<number, BlackboardMap>
  skill: BlackboardMap
  skillMeta: SkillLevelMeta | null
  skillsByIndex: Record<number, { bb: BlackboardMap; meta: SkillLevelMeta | null }>
  equip: BlackboardMap
  buff: BlackboardMap
  allSkillsMerged: BlackboardMap
}

export interface EvalContext {
  current: ResolvedSnapshot
  base: ResolvedSnapshot
  hasEquip: boolean
  activeEquipName: string | null
  activeEquipStage: number | null
  activeBuffKey?: string | null
}

export interface TextSegment {
  text: string
  isToken: boolean
  changedByEquip: boolean
  baseText?: string
  rawToken?: string
}

function normalizeBlackboard(bb?: BlackboardMap | null): BlackboardMap {
  if (!bb) return {}
  return { ...bb }
}

function lookupBB(
  bb: BlackboardMap | undefined,
  key: string,
  buffKey?: string | null,
): number | string | boolean | null | undefined {
  if (!bb) return undefined

  // 1. Exact match
  if (key in bb && bb[key] !== undefined && bb[key] !== null) {
    return bb[key]
  }

  // 2. Buff-scoped key match e.g. chen2_t_2[common].attack_speed
  if (buffKey) {
    const scopedDot = `${buffKey}.${key}`
    if (scopedDot in bb && bb[scopedDot] !== undefined && bb[scopedDot] !== null) {
      return bb[scopedDot]
    }
    const scopedAt = `${buffKey}@${key}`
    if (scopedAt in bb && bb[scopedAt] !== undefined && bb[scopedAt] !== null) {
      return bb[scopedAt]
    }
  }

  // 3. Case-insensitive exact match & buff-scoped match
  const lower = key.toLowerCase()
  const lowerScopedDot = buffKey ? `${buffKey}.${key}`.toLowerCase() : null
  const lowerScopedAt = buffKey ? `${buffKey}@${key}`.toLowerCase() : null
  for (const [k, v] of Object.entries(bb)) {
    if (v === undefined || v === null) continue
    const kl = k.toLowerCase()
    if (kl === lower || (lowerScopedDot && kl === lowerScopedDot) || (lowerScopedAt && kl === lowerScopedAt)) {
      return v
    }
  }

  // 4. Arknights action-scoped prefix fallback e.g. attack@def, attack@trigger_time
  const attackAt = `attack@${lower}`
  for (const [k, v] of Object.entries(bb)) {
    if (v === undefined || v === null) continue
    if (k.toLowerCase() === attackAt) {
      return v
    }
  }

  // 5. Suffix fallback for *.key or *@key (only when unambiguous or first match)
  const suffixDot = `.${lower}`
  const suffixAt = `@${lower}`
  for (const [k, v] of Object.entries(bb)) {
    if (v === undefined || v === null) continue
    const kl = k.toLowerCase()
    if (kl.endsWith(suffixDot) || kl.endsWith(suffixAt)) {
      return v
    }
  }

  return undefined
}

function findActiveEquipStage(meta: OperatorMeta, tier: TierState): EquipStageMeta | null {
  if (!tier.equipId || !meta.equips?.length) return null
  const equip = meta.equips.find((e) => e.id === tier.equipId)
  if (!equip || !equip.stages?.length) return null
  const exact = equip.stages.find((s) => s.stage === tier.equipStage)
  if (exact) return exact
  const eligible = equip.stages
    .filter((s) => s.stage <= tier.equipStage)
    .sort((a, b) => b.stage - a.stage)
  return eligible[0] ?? equip.stages[equip.stages.length - 1] ?? null
}

function selectSkillLevel(skill: SkillMeta | undefined, skillLevel: number): SkillLevelMeta | null {
  if (!skill || !skill.levels?.length) return null
  const exact = skill.levels.find((l) => l.level === skillLevel)
  if (exact) return exact
  const below = skill.levels
    .filter((l) => l.level <= skillLevel)
    .sort((a, b) => b.level - a.level)
  if (below.length > 0) return below[0]
  return [...skill.levels].sort((a, b) => a.level - b.level)[0] ?? null
}

export function getActiveBossLevelIndex(
  meta: OperatorMeta | null | undefined,
  skillLevel: number,
): number {
  const levels = meta?.bossLevels
  if (!levels || levels.length === 0) return 0
  return Math.max(0, Math.min(levels.length - 1, skillLevel - 1))
}

export function getActiveBossLevel(
  meta: OperatorMeta | null | undefined,
  skillLevel: number,
): BossLevelMeta | null {
  if (!meta || meta.entityType !== 'boss' || !meta.bossLevels?.length) return null
  const lvIdx = getActiveBossLevelIndex(meta, skillLevel)
  return meta.bossLevels[lvIdx] ?? null
}

function buildSnapshot(
  meta: OperatorMeta,
  tier: TierState,
  activeSkillIndex: number | null | undefined,
  buffBlackboard?: BlackboardMap,
  applyEquip = true,
): ResolvedSnapshot {
  const equipStage = applyEquip ? findActiveEquipStage(meta, tier) : null
  const activeBossLevel = getActiveBossLevel(meta, tier.skillLevel)

  // 1. Trait blackboard
  let trait: BlackboardMap = {}
  if (meta.traitBlackboards?.length) {
    const eligible = meta.traitBlackboards
      .filter((t) => t.phase <= tier.phase)
      .sort((a, b) => b.phase - a.phase || b.level - a.level)
    const chosen = eligible[0] ?? meta.traitBlackboards[0]
    trait = normalizeBlackboard(chosen?.bb)
  }
  if (equipStage?.bb) {
    trait = { ...trait, ...equipStage.bb }
  }
  if (activeBossLevel?.talentBlackboard) {
    trait = { ...trait, ...normalizeBlackboard(activeBossLevel.talentBlackboard) }
  }

  // 2. Talents (potential in SCHEMA candidates is 0-indexed: 0..5, UI potential is 1..6)
  const potentialRank = Math.max(0, tier.potential - 1)
  const talents: Record<number, BlackboardMap> = {}
  if (meta.talents?.length) {
    meta.talents.forEach((talent, arrIdx) => {
      const idx = typeof talent.index === 'number' ? talent.index : arrIdx
      const candidates = talent.candidates ?? []
      const eligible = candidates
        .filter((c) => c.phase <= tier.phase && c.potential <= potentialRank)
        .sort((a, b) => b.phase - a.phase || b.potential - a.potential)
      const chosen =
        eligible[0] ??
        [...candidates].sort((a, b) => a.phase - b.phase || a.potential - b.potential)[0]
      let bb = normalizeBlackboard(chosen?.bb)

      const override = equipStage?.talentOverrides?.find((o) => o.talentIndex === idx)
      if (override?.bb) {
        bb = { ...bb, ...override.bb }
      }
      talents[idx] = bb
    })
  }
  if (equipStage?.talentOverrides?.length) {
    for (const ov of equipStage.talentOverrides) {
      if (!(ov.talentIndex in talents)) {
        talents[ov.talentIndex] = normalizeBlackboard(ov.bb)
      }
    }
  }
  if (activeBossLevel?.talentBlackboard) {
    talents[0] = {
      ...(talents[0] ?? {}),
      ...normalizeBlackboard(activeBossLevel.talentBlackboard),
    }
  }

  // 3. Equip blackboard
  let equip: BlackboardMap = normalizeBlackboard(equipStage?.bb)
  if (equipStage?.talentOverrides?.length) {
    for (const ov of equipStage.talentOverrides) {
      equip = { ...equip, ...ov.bb }
    }
  }

  // 4. Skills indexed map + active skill
  const skills = meta.skills ?? []
  const skillsByIndex: Record<number, { bb: BlackboardMap; meta: SkillLevelMeta | null }> = {}
  const allSkillsMerged: BlackboardMap = {}

  skills.forEach((sk, arrIdx) => {
    const idx = typeof sk.index === 'number' ? sk.index : arrIdx
    const lv = selectSkillLevel(sk, tier.skillLevel)
    const bossSkillEntry = activeBossLevel?.skills?.[sk.id]
    const bb: BlackboardMap = bossSkillEntry?.bb
      ? { ...normalizeBlackboard(lv?.bb), ...normalizeBlackboard(bossSkillEntry.bb) }
      : normalizeBlackboard(lv?.bb)
    skillsByIndex[idx] = { bb, meta: lv }
    Object.assign(allSkillsMerged, bb)
  })
  if (activeBossLevel?.skills) {
    for (const bossSk of Object.values(activeBossLevel.skills)) {
      if (bossSk?.bb) {
        Object.assign(allSkillsMerged, normalizeBlackboard(bossSk.bb))
      }
    }
  }

  let skillMeta: SkillLevelMeta | null = null
  let skill: BlackboardMap = {}
  if (activeSkillIndex !== null && activeSkillIndex !== undefined) {
    const entry = skillsByIndex[activeSkillIndex]
    if (entry) {
      skillMeta = entry.meta
      skill = entry.bb
    }
  }

  // 5. Buff blackboard
  const buff = normalizeBlackboard(buffBlackboard)

  return {
    trait,
    talents,
    skill,
    skillMeta,
    skillsByIndex,
    equip,
    buff,
    allSkillsMerged,
  }
}

export function createEvalContext(
  meta: OperatorMeta,
  tier: TierState,
  activeSkillIndex?: number | null,
  buffBlackboard?: BlackboardMap,
  activeBuffKey?: string | null,
): EvalContext {
  const current = buildSnapshot(meta, tier, activeSkillIndex, buffBlackboard, true)
  const base = buildSnapshot(meta, tier, activeSkillIndex, buffBlackboard, false)
  const activeEquip = tier.equipId ? meta.equips?.find((e) => e.id === tier.equipId) ?? null : null
  return {
    current,
    base,
    hasEquip: Boolean(activeEquip),
    activeEquipName: activeEquip ? `${activeEquip.typeName} · ${activeEquip.name}` : null,
    activeEquipStage: activeEquip ? tier.equipStage : null,
    activeBuffKey: activeBuffKey ?? null,
  }
}

export function withBuffBlackboard(
  ctx: EvalContext,
  buffBlackboard?: BlackboardMap,
  buffKey?: string | null,
): EvalContext {
  const hasBB = Boolean(buffBlackboard && Object.keys(buffBlackboard).length > 0)
  if (!hasBB && !buffKey) return ctx
  return {
    ...ctx,
    activeBuffKey: buffKey ?? ctx.activeBuffKey,
    current: hasBB
      ? { ...ctx.current, buff: { ...ctx.current.buff, ...buffBlackboard } }
      : ctx.current,
    base: hasBB
      ? { ...ctx.base, buff: { ...ctx.base.buff, ...buffBlackboard } }
      : ctx.base,
  }
}

export function withSkillIndex(ctx: EvalContext, skillIndex: number): EvalContext {
  const curEntry = ctx.current.skillsByIndex[skillIndex]
  const baseEntry = ctx.base.skillsByIndex[skillIndex]
  if (!curEntry) return ctx
  return {
    ...ctx,
    current: {
      ...ctx.current,
      skill: curEntry.bb,
      skillMeta: curEntry.meta,
    },
    base: {
      ...ctx.base,
      skill: baseEntry?.bb ?? curEntry.bb,
      skillMeta: baseEntry?.meta ?? curEntry.meta,
    },
  }
}

/**
 * Derives the best EvalContext for a specific node:
 * - Merges owning/referenced Buff blackboard & buffKey for scoped lookups
 * - Infers per-node skillIndex if the node links to a skill graph (e.g. overview skill cards)
 */
export function resolveNodeEvalContext(
  baseCtx: EvalContext,
  node: BlueprintNodeData,
  operatorData: OperatorData,
  ownerBuffKey?: string | null,
): EvalContext {
  let ctx = baseCtx

  // Infer skill index from targetGraphId (e.g. skill_0 / skill_1 / skill_2 on overview)
  if (node.targetGraphId) {
    const targetGraph = operatorData.graphs?.find((g) => g.id === node.targetGraphId)
    if (targetGraph && typeof targetGraph.skillIndex === 'number') {
      ctx = withSkillIndex(ctx, targetGraph.skillIndex)
    } else {
      const m = /^skill_(\d+)$/.exec(node.targetGraphId)
      if (m) {
        ctx = withSkillIndex(ctx, Number(m[1]))
      }
    }
  }

  const buffKey = node.buffKey ?? ownerBuffKey ?? null
  const buffSub = buffKey ? operatorData.buffSubgraphs?.[buffKey] : undefined
  if (buffKey || buffSub?.blackboard) {
    ctx = withBuffBlackboard(ctx, buffSub?.blackboard, buffKey)
  }

  return ctx
}

export function formatValue(val: number | string | boolean, formatSpec?: string): string {
  if (typeof val === 'boolean') return val ? 'true' : 'false'
  if (typeof val === 'string') return val

  if (formatSpec) {
    if (formatSpec.includes('%')) {
      const pct = val * 100
      const decimals = formatSpec.includes('.00') ? 2 : formatSpec.includes('.0') ? 1 : 0
      const rounded = Number(pct.toFixed(decimals))
      return `${rounded}%`
    }
    if (/[x×]$/i.test(formatSpec)) {
      if (formatSpec.includes('.00')) {
        return `${Number(val.toFixed(2))}×`
      }
      if (formatSpec.includes('.0')) {
        return `${Number(val.toFixed(1))}×`
      }
      const num = Number.isInteger(val) ? String(val) : String(Number(val.toFixed(4)))
      return `${num}×`
    }
  }

  if (Number.isInteger(val)) return String(val)
  return String(Number(val.toFixed(4)))
}

const FORMAT_SPEC_RE = /^(?:[0#.,]+[%x×]?|[x×])$/i

function resolveTokenFromSnapshot(
  tokenExpr: string,
  snap: ResolvedSnapshot,
  buffKey?: string | null,
): { found: boolean; formatted: string } {
  const expr = tokenExpr.trim()
  let formatSpec: string | undefined

  // Handle bb:<scope>.<key>[:fmt]
  if (expr.startsWith('bb:')) {
    const rest = expr.slice(3)
    const dotIdx = rest.indexOf('.')
    if (dotIdx === -1) return { found: false, formatted: `{{${tokenExpr}}}` }
    const scope = rest.slice(0, dotIdx).trim()
    let keyPart = rest.slice(dotIdx + 1).trim()
    const colonIdx = keyPart.lastIndexOf(':')
    if (colonIdx !== -1) {
      const candidateFmt = keyPart.slice(colonIdx + 1)
      if (FORMAT_SPEC_RE.test(candidateFmt)) {
        formatSpec = candidateFmt
        keyPart = keyPart.slice(0, colonIdx)
      }
    }

    let val: number | string | boolean | null | undefined

    if (scope === 'skill') {
      val = lookupBB(snap.skill, keyPart, buffKey) ?? lookupBB(snap.allSkillsMerged, keyPart, buffKey)
    } else if (scope === 'trait') {
      val = lookupBB(snap.trait, keyPart, buffKey)
    } else if (scope === 'equip') {
      val = lookupBB(snap.equip, keyPart, buffKey)
    } else if (scope === 'buff') {
      val = lookupBB(snap.buff, keyPart, buffKey)
    } else if (/^talent(\d+)$/.test(scope)) {
      const idx = Number(scope.replace('talent', ''))
      val = lookupBB(snap.talents[idx], keyPart, buffKey)
    } else if (scope === 'any') {
      // Search order per SCHEMA.md: active skill -> equip -> talent -> trait -> buff default blackboard
      val = lookupBB(snap.skill, keyPart, buffKey)
      if (val === undefined) val = lookupBB(snap.equip, keyPart, buffKey)
      if (val === undefined) {
        const talentIndices = Object.keys(snap.talents)
          .map(Number)
          .sort((a, b) => a - b)
        for (const idx of talentIndices) {
          val = lookupBB(snap.talents[idx], keyPart, buffKey)
          if (val !== undefined) break
        }
      }
      if (val === undefined) val = lookupBB(snap.trait, keyPart, buffKey)
      if (val === undefined) val = lookupBB(snap.buff, keyPart, buffKey)
      if (val === undefined) val = lookupBB(snap.allSkillsMerged, keyPart, buffKey)
    }

    if (val !== undefined && val !== null) {
      return { found: true, formatted: formatValue(val, formatSpec) }
    }
    return { found: false, formatted: `${keyPart}(?)` }
  }

  // Handle skill.<field> e.g. {{skill.spCost}}, {{skill.initSp}}, {{skill.duration}}
  if (expr.startsWith('skill.')) {
    const field = expr.slice(6).trim()
    const sm = snap.skillMeta ?? snap.skillsByIndex[0]?.meta ?? null
    if (sm) {
      if (field === 'spCost') return { found: true, formatted: String(sm.spCost) }
      if (field === 'initSp') return { found: true, formatted: String(sm.initSp) }
      if (field === 'duration') {
        if (sm.duration < 0) return { found: true, formatted: '无限 (-1)' }
        if (sm.duration === 0) return { found: true, formatted: '瞬发 (0s)' }
        return { found: true, formatted: `${formatValue(sm.duration)}s` }
      }
      if (field === 'level') return { found: true, formatted: String(sm.level) }
      if (field === 'rangeId' && sm.rangeId) return { found: true, formatted: sm.rangeId }
      const bbVal = lookupBB(snap.skill, field, buffKey)
      if (bbVal !== undefined && bbVal !== null) {
        return { found: true, formatted: formatValue(bbVal) }
      }
    }
    return { found: false, formatted: `—` }
  }

  return { found: false, formatted: `{{${tokenExpr}}}` }
}

const PLACEHOLDER_RE = /\{\{([^{}]+)\}\}/g

export function resolveSegments(text: string | null | undefined, ctx: EvalContext): TextSegment[] {
  if (!text) return []
  const segments: TextSegment[] = []
  let lastIndex = 0
  let match: RegExpExecArray | null

  PLACEHOLDER_RE.lastIndex = 0
  while ((match = PLACEHOLDER_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({
        text: text.slice(lastIndex, match.index),
        isToken: false,
        changedByEquip: false,
      })
    }

    const tokenExpr = match[1]
    const curRes = resolveTokenFromSnapshot(tokenExpr, ctx.current, ctx.activeBuffKey)
    const baseRes = ctx.hasEquip
      ? resolveTokenFromSnapshot(tokenExpr, ctx.base, ctx.activeBuffKey)
      : curRes

    const changedByEquip =
      ctx.hasEquip && curRes.found && curRes.formatted !== baseRes.formatted

    segments.push({
      text: curRes.formatted,
      isToken: true,
      changedByEquip,
      baseText: changedByEquip ? (baseRes.found ? baseRes.formatted : '无') : undefined,
      rawToken: `{{${tokenExpr}}}`,
    })

    lastIndex = match.index + match[0].length
  }

  if (lastIndex < text.length) {
    segments.push({
      text: text.slice(lastIndex),
      isToken: false,
      changedByEquip: false,
    })
  }

  return segments
}

export function resolveText(text: string | null | undefined, ctx: EvalContext): string {
  return resolveSegments(text, ctx)
    .map((s) => s.text)
    .join('')
}

export function formatSkillLevelLabel(level: number): string {
  if (level <= 7) return `Lv.${level}`
  if (level === 8) return '专一'
  if (level === 9) return '专二'
  return '专三'
}
