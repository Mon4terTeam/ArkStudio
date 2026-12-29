import type { BuffSubgraph, BuffXrefItem, BuffXrefRole, OperatorData } from '../types/blueprint'

export interface BuffXrefGroup {
  role: BuffXrefRole
  label: string
  shortLabel: string
  items: BuffXrefItem[]
}

export function isMarkerBuff(buff: BuffSubgraph | null | undefined): boolean {
  if (!buff) return false
  if (typeof buff.isMarker === 'boolean') return buff.isMarker
  return (
    (buff.eventCount ?? 0) === 0 &&
    (buff.nodes?.length ?? 0) === 0 &&
    (buff.attributes?.length ?? 0) === 0 &&
    (buff.abnormalFlags?.length ?? 0) === 0 &&
    (buff.abnormalImmunes?.length ?? 0) === 0
  )
}

export function getBuffXrefs(
  operatorData: OperatorData | null | undefined,
  buffKey: string | null | undefined,
): BuffXrefItem[] {
  if (!operatorData || !buffKey) return []
  return operatorData.buffXrefs?.[buffKey] ?? []
}

export function getBuffXrefCount(
  operatorData: OperatorData | null | undefined,
  buffKey: string | null | undefined,
): number {
  if (!operatorData || !buffKey) return 0
  const sub = operatorData.buffSubgraphs?.[buffKey]
  const listLen = operatorData.buffXrefs?.[buffKey]?.length ?? 0
  if (typeof sub?.xrefCount === 'number') {
    return Math.max(sub.xrefCount, listLen)
  }
  return listLen
}

export function groupBuffXrefs(items: BuffXrefItem[]): BuffXrefGroup[] {
  const apply: BuffXrefItem[] = []
  const check: BuffXrefItem[] = []
  const remove: BuffXrefItem[] = []

  for (const item of items) {
    if (item.role === 'apply') apply.push(item)
    else if (item.role === 'check') check.push(item)
    else if (item.role === 'remove') remove.push(item)
  }

  return [
    { role: 'apply', label: '施加来源（Apply）', shortLabel: '施加', items: apply },
    { role: 'check', label: '读取 / 判定（Check）', shortLabel: '判定', items: check },
    { role: 'remove', label: '消耗 / 移除（Remove）', shortLabel: '移除', items: remove },
  ]
}
