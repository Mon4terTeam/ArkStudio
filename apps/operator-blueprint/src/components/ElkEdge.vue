<script setup lang="ts">
import { computed, type CSSProperties } from 'vue'
import {
  BaseEdge,
  EdgeLabelRenderer,
  getSmoothStepPath,
  type GraphNode,
  type Position,
} from '@vue-flow/core'

export interface ElkPoint2D {
  x: number
  y: number
}

export interface ElkEdgeData {
  elkPoints?: ElkPoint2D[]
  elkSourcePos?: ElkPoint2D
  elkTargetPos?: ElkPoint2D
  labelBg?: string
  labelBorder?: string
  labelColor?: string
  isStateEdge?: boolean
  parallelIndex?: number
  parallelCount?: number
  [key: string]: unknown
}

defineOptions({
  inheritAttrs: false,
})

const props = defineProps<{
  id: string
  sourceX: number
  sourceY: number
  targetX: number
  targetY: number
  sourcePosition: Position
  targetPosition: Position
  sourceNode?: GraphNode
  targetNode?: GraphNode
  label?: string | object
  style?: CSSProperties
  labelStyle?: CSSProperties
  labelBgStyle?: CSSProperties
  markerStart?: string
  markerEnd?: string
  animated?: boolean
  interactionWidth?: number
  data?: ElkEdgeData
}>()

function simplifyPoints(raw: ElkPoint2D[]): ElkPoint2D[] {
  const dedup: ElkPoint2D[] = []
  for (const p of raw) {
    const prev = dedup[dedup.length - 1]
    if (!prev || Math.hypot(p.x - prev.x, p.y - prev.y) > 0.5) {
      dedup.push(p)
    }
  }
  if (dedup.length <= 2) return dedup

  const result: ElkPoint2D[] = [dedup[0]]
  for (let i = 1; i < dedup.length - 1; i++) {
    const a = result[result.length - 1]
    const b = dedup[i]
    const c = dedup[i + 1]
    const sameX = Math.abs(a.x - b.x) < 0.5 && Math.abs(b.x - c.x) < 0.5
    const sameY = Math.abs(a.y - b.y) < 0.5 && Math.abs(b.y - c.y) < 0.5
    if (!sameX && !sameY) {
      result.push(b)
    }
  }
  result.push(dedup[dedup.length - 1])
  return result
}

function buildRoundedOrthoPath(points: ElkPoint2D[], borderRadius = 10): string {
  if (points.length === 0) return ''
  if (points.length === 1) return `M ${points[0].x} ${points[0].y}`

  const parts: string[] = [`M ${points[0].x} ${points[0].y}`]
  for (let i = 1; i < points.length - 1; i++) {
    const prev = points[i - 1]
    const curr = points[i]
    const next = points[i + 1]

    const vx1 = curr.x - prev.x
    const vy1 = curr.y - prev.y
    const d1 = Math.hypot(vx1, vy1)

    const vx2 = next.x - curr.x
    const vy2 = next.y - curr.y
    const d2 = Math.hypot(vx2, vy2)

    const r = Math.min(borderRadius, d1 / 2, d2 / 2)
    if (r < 0.5 || d1 < 0.5 || d2 < 0.5) {
      parts.push(`L ${curr.x} ${curr.y}`)
    } else {
      const bx = curr.x - (vx1 / d1) * r
      const by = curr.y - (vy1 / d1) * r
      const ax = curr.x + (vx2 / d2) * r
      const ay = curr.y + (vy2 / d2) * r
      parts.push(`L ${bx} ${by} Q ${curr.x} ${curr.y} ${ax} ${ay}`)
    }
  }

  const last = points[points.length - 1]
  parts.push(`L ${last.x} ${last.y}`)
  return parts.join(' ')
}

function pickLabelPosition(
  points: ElkPoint2D[],
  parallelIndex = 0,
  parallelCount = 1,
): ElkPoint2D {
  if (points.length === 0) return { x: 0, y: 0 }
  if (points.length === 1) return points[0]

  interface SegInfo {
    a: ElkPoint2D
    b: ElkPoint2D
    len: number
    isHoriz: boolean
  }

  let bestHoriz: SegInfo | null = null
  let bestAny: SegInfo | null = null

  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i]
    const b = points[i + 1]
    const dx = Math.abs(b.x - a.x)
    const dy = Math.abs(b.y - a.y)
    const len = Math.hypot(dx, dy)
    const isHoriz = dy <= 1.5 && dx > 4

    const seg: SegInfo = { a, b, len, isHoriz }
    if (!bestAny || len > bestAny.len) {
      bestAny = seg
    }
    if (isHoriz && (!bestHoriz || dx > bestHoriz.len)) {
      bestHoriz = seg
    }
  }

  const chosen =
    bestHoriz && (bestHoriz.len >= 36 || !bestAny || bestHoriz.len >= bestAny.len * 0.4)
      ? bestHoriz
      : bestAny!

  let t = 0.5
  if (parallelCount > 1 && chosen.len >= 80) {
    const frac = parallelIndex / (parallelCount - 1)
    t = 0.34 + frac * 0.32
  }

  return {
    x: chosen.a.x + (chosen.b.x - chosen.a.x) * t,
    y: chosen.a.y + (chosen.b.y - chosen.a.y) * t,
  }
}

const useElkRoute = computed(() => {
  const pts = props.data?.elkPoints
  if (!pts || pts.length < 2) return false

  const srcRef = props.data?.elkSourcePos
  if (srcRef && props.sourceNode?.computedPosition) {
    const dx = Math.abs(props.sourceNode.computedPosition.x - srcRef.x)
    const dy = Math.abs(props.sourceNode.computedPosition.y - srcRef.y)
    if (dx > 1.5 || dy > 1.5) return false
  }

  const tgtRef = props.data?.elkTargetPos
  if (tgtRef && props.targetNode?.computedPosition) {
    const dx = Math.abs(props.targetNode.computedPosition.x - tgtRef.x)
    const dy = Math.abs(props.targetNode.computedPosition.y - tgtRef.y)
    if (dx > 1.5 || dy > 1.5) return false
  }

  return true
})

/**
 * Snap ELK's obstacle-avoiding orthogonal polyline onto Vue Flow's exact live
 * Handle coordinates (sourceX, sourceY) -> (targetX, targetY).
 *
 * Why: ELK computes startPoint/endPoint against estimated node heights and
 * spread side ports, whereas Vue Flow renders actual DOM cards with centered
 * Left/Right Handles. Keeping ELK's intermediate routing channels while
 * anchoring the start/end stubs to live Handle coordinates guarantees 0px gap
 * and preserves obstacle avoidance!
 */
function anchorOrthogonalPoints(
  rawElkPts: ElkPoint2D[],
  sx: number,
  sy: number,
  tx: number,
  ty: number,
): ElkPoint2D[] {
  const pts = simplifyPoints(rawElkPts)
  const start: ElkPoint2D = { x: sx, y: sy }
  const end: ElkPoint2D = { x: tx, y: ty }

  if (pts.length < 2) {
    return [start, end]
  }

  // Case 1: Direct 2-point horizontal link from ELK
  if (pts.length === 2) {
    if (Math.abs(sy - ty) <= 1.5) {
      return [start, end]
    }
    if (tx > sx + 24) {
      const midX = Math.round(((sx + tx) / 2) * 10) / 10
      return simplifyPoints([start, { x: midX, y: sy }, { x: midX, y: ty }, end])
    }
    return []
  }

  // Case 2: Standard 4-point Z-bend (horiz -> vert at x=p1.x -> horiz)
  if (pts.length === 4) {
    const p1 = pts[1]
    const p2 = pts[2]
    const isMiddleVert = Math.abs(p1.x - p2.x) <= 1.5
    if (isMiddleVert && p1.x > sx + 10 && p1.x < tx - 10) {
      return simplifyPoints([start, { x: p1.x, y: sy }, { x: p1.x, y: ty }, end])
    }
    return []
  }

  // Case 3: Multi-layer obstacle-avoiding route (pts.length >= 5)
  // Typical RIGHT-layered shape:
  //   p0 (src) -H-> p1 -V-> p2 -H-> ... -H-> p_{k-2} -V-> p_{k-1} -H-> p_k (tgt)
  const k = pts.length - 1
  const p1 = pts[1]
  const p2 = pts[2]
  const pm2 = pts[k - 2]
  const pm1 = pts[k - 1]

  const startVert = Math.abs(p1.x - p2.x) <= 1.5
  const endVert = Math.abs(pm2.x - pm1.x) <= 1.5

  if (!startVert || !endVert) {
    // Non-standard ELK shape (e.g. top/bottom entry): let smoothstep handle it cleanly
    return []
  }

  const out: ElkPoint2D[] = [start]

  // Anchor start stub onto live (sx, sy) while keeping ELK's vertical channel p1.x
  if (p1.x > sx + 10) {
    out.push({ x: p1.x, y: sy })
  } else {
    const exitX = sx + 22
    out.push({ x: exitX, y: sy }, { x: exitX, y: p2.y })
  }

  // Preserve ALL intermediate obstacle-avoiding ELK bends p2 .. p_{k-2}
  for (let i = 2; i <= k - 2; i++) {
    out.push(pts[i])
  }

  // Anchor end stub onto live (tx, ty) while keeping ELK's vertical channel pm1.x
  if (pm1.x < tx - 10) {
    out.push({ x: pm1.x, y: ty })
  } else {
    const entryX = tx - 22
    out.push({ x: entryX, y: pm2.y }, { x: entryX, y: ty })
  }

  out.push(end)

  // Verify strict orthogonality (every segment must be horizontal or vertical)
  const cleaned = simplifyPoints(out)
  for (let i = 0; i < cleaned.length - 1; i++) {
    const a = cleaned[i]
    const b = cleaned[i + 1]
    if (Math.abs(a.x - b.x) > 1.5 && Math.abs(a.y - b.y) > 1.5) {
      return []
    }
  }
  return cleaned
}

const computedGeometry = computed(() => {
  if (useElkRoute.value && props.data?.elkPoints) {
    const anchored = anchorOrthogonalPoints(
      props.data.elkPoints,
      props.sourceX,
      props.sourceY,
      props.targetX,
      props.targetY,
    )
    if (anchored.length >= 2) {
      const path = buildRoundedOrthoPath(anchored, 10)
      const labelPos = pickLabelPosition(
        anchored,
        props.data.parallelIndex ?? 0,
        props.data.parallelCount ?? 1,
      )
      return { path, labelX: labelPos.x, labelY: labelPos.y }
    }
  }

  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX: props.sourceX,
    sourceY: props.sourceY,
    sourcePosition: props.sourcePosition,
    targetX: props.targetX,
    targetY: props.targetY,
    targetPosition: props.targetPosition,
    borderRadius: 10,
  })
  return { path, labelX, labelY }
})

const labelText = computed(() => (typeof props.label === 'string' ? props.label.trim() : ''))

const labelPillStyle = computed<CSSProperties>(() => {
  const opacity = props.labelStyle?.opacity ?? props.style?.opacity ?? 1
  const isState = Boolean(props.data?.isStateEdge)
  return {
    transform: `translate(-50%, -50%) translate(${computedGeometry.value.labelX}px, ${computedGeometry.value.labelY}px)`,
    backgroundColor: props.data?.labelBg ?? (props.labelBgStyle?.fill as string) ?? '#1e293b',
    borderColor: props.data?.labelBorder ?? (props.labelBgStyle?.stroke as string) ?? '#475569',
    color: props.data?.labelColor ?? (props.labelStyle?.fill as string) ?? '#f1f5f9',
    fontWeight: isState ? 700 : 600,
    opacity,
    zIndex: isState ? 19 : 16,
  }
})
</script>

<template>
  <BaseEdge
    :id="id"
    :path="computedGeometry.path"
    :marker-start="markerStart"
    :marker-end="markerEnd"
    :interaction-width="interactionWidth ?? 16"
    :style="style"
  />
  <EdgeLabelRenderer v-if="labelText">
    <div
      class="elk-edge-label nodrag nopan"
      :class="{ 'is-state': Boolean(data?.isStateEdge) }"
      :style="labelPillStyle"
      :title="labelText"
    >
      {{ labelText }}
    </div>
  </EdgeLabelRenderer>
</template>

<style scoped>
.elk-edge-label {
  position: absolute;
  top: 0;
  left: 0;
  pointer-events: all;
  max-width: 176px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid #475569;
  font-size: 10.5px;
  line-height: 1.35;
  font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, monospace;
  box-shadow:
    0 0 0 3px rgba(19, 22, 27, 0.92),
    0 2px 8px rgba(0, 0, 0, 0.5);
  transition: opacity 0.18s ease;
  user-select: none;
}

.elk-edge-label.is-state {
  border-radius: 6px;
  border-width: 1.2px;
}
</style>
