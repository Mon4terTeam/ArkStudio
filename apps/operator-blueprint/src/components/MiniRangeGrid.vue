<script setup lang="ts">
import { computed } from 'vue'
import type { RangeGridCoord } from '../types/blueprint'

const props = withDefaults(
  defineProps<{
    cells: RangeGridCoord[]
    rangeId?: string | null
    size?: 'sm' | 'md'
  }>(),
  {
    size: 'sm',
  },
)

const gridInfo = computed(() => {
  const attackSet = new Set<string>()
  let minRow = 0
  let maxRow = 0
  let minCol = 0
  let maxCol = 0

  for (const c of props.cells) {
    attackSet.add(`${c.row},${c.col}`)
    if (c.row < minRow) minRow = c.row
    if (c.row > maxRow) maxRow = c.row
    if (c.col < minCol) minCol = c.col
    if (c.col > maxCol) maxCol = c.col
  }

  const rows: number[] = []
  for (let r = minRow; r <= maxRow; r++) rows.push(r)
  const cols: number[] = []
  for (let c = minCol; c <= maxCol; c++) cols.push(c)

  return {
    rows,
    cols,
    attackSet,
    totalCells: props.cells.length,
  }
})

const cellPx = computed(() => {
  const maxDim = Math.max(gridInfo.value.rows.length, gridInfo.value.cols.length)
  if (props.size === 'md') {
    if (maxDim >= 9) return 14
    if (maxDim >= 7) return 16
    return 20
  }
  if (maxDim >= 9) return 10
  if (maxDim >= 7) return 12
  return 14
})
</script>

<template>
  <div class="mini-range-wrap" :class="`size-${size}`">
    <div class="mini-range-head">
      <span class="mini-range-label">攻击范围</span>
      <span v-if="rangeId" class="mini-range-id">{{ rangeId }}</span>
      <span class="mini-range-count">{{ gridInfo.totalCells }}格</span>
    </div>
    <div
      class="mini-range-grid"
      :style="{
        gridTemplateColumns: `repeat(${gridInfo.cols.length}, ${cellPx}px)`,
        gridTemplateRows: `repeat(${gridInfo.rows.length}, ${cellPx}px)`,
      }"
    >
      <template v-for="r in gridInfo.rows" :key="r">
        <div
          v-for="c in gridInfo.cols"
          :key="`${r},${c}`"
          class="range-cell"
          :class="{
            'is-origin': r === 0 && c === 0,
            'is-attack': gridInfo.attackSet.has(`${r},${c}`),
            'is-origin-attack': r === 0 && c === 0 && gridInfo.attackSet.has('0,0'),
          }"
          :title="`(${r}, ${c})${r === 0 && c === 0 ? ' 自身' : ''}${gridInfo.attackSet.has(`${r},${c}`) ? ' 攻击格' : ''}`"
        />
      </template>
    </div>
  </div>
</template>

<style scoped>
.mini-range-wrap {
  background: rgba(15, 23, 42, 0.72);
  border: 1px solid rgba(148, 163, 184, 0.2);
  border-radius: 6px;
  padding: 6px 8px;
  display: inline-flex;
  flex-direction: column;
  gap: 5px;
  max-width: 100%;
}

.mini-range-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 10px;
  color: #94a3b8;
}

.mini-range-label {
  font-weight: 600;
  color: #cbd5e1;
}

.mini-range-id {
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fb923c;
  background: rgba(249, 115, 22, 0.14);
  padding: 0 4px;
  border-radius: 3px;
}

.mini-range-count {
  margin-left: auto;
  color: #64748b;
}

.mini-range-grid {
  display: grid;
  gap: 2px;
  align-self: center;
}

.range-cell {
  border-radius: 2px;
  background: rgba(30, 41, 59, 0.45);
  border: 1px solid rgba(71, 85, 105, 0.25);
}

.range-cell.is-attack {
  background: rgba(248, 113, 113, 0.48);
  border-color: rgba(248, 113, 113, 0.85);
}

.range-cell.is-origin {
  background: #f97316;
  border-color: #fed7aa;
  box-shadow: 0 0 6px rgba(249, 115, 22, 0.65);
}

.range-cell.is-origin-attack {
  background: #f97316;
  border-color: #fca5a5;
  box-shadow: inset 0 0 0 1.5px #fef08a, 0 0 6px rgba(249, 115, 22, 0.65);
}
</style>
