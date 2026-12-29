<script setup lang="ts">
import { computed, ref } from 'vue'
import type {
  BlueprintNodeData,
  EquipMeta,
  EquipStageMeta,
  OperatorData,
  TierState,
} from '../types/blueprint'
import { isNodeVisibleForEquipScope } from '../utils/graphBuilder'

const props = defineProps<{
  operatorData: OperatorData
  tier: TierState
  activeGraphId: string | null
  activeBuffKey: string | null
  activeGraphEquipNodes: BlueprintNodeData[]
}>()

const emit = defineEmits<{
  (e: 'focus-node', nodeId: string): void
  (e: 'navigate-graph', graphId: string): void
}>()

const collapsed = ref(false)

const activeEquip = computed<EquipMeta | null>(() => {
  if (!props.tier.equipId) return null
  return props.operatorData.meta.equips?.find((e) => e.id === props.tier.equipId) ?? null
})

const activeStage = computed<EquipStageMeta | null>(() => {
  const eq = activeEquip.value
  if (!eq || !eq.stages?.length) return null
  const exact = eq.stages.find((s) => s.stage === props.tier.equipStage)
  if (exact) return exact
  const eligible = eq.stages
    .filter((s) => s.stage <= props.tier.equipStage)
    .sort((a, b) => b.stage - a.stage)
  return eligible[0] ?? eq.stages[eq.stages.length - 1] ?? null
})

const traitOverrideText = computed(() => {
  const txt = activeStage.value?.traitOverride?.trim()
  return txt || null
})

interface TalentChangeEntry {
  key: string
  badge: string
  heading: string
  description: string
  isNew: boolean
}

const talentChanges = computed<TalentChangeEntry[]>(() => {
  const overrides = activeStage.value?.talentOverrides ?? []
  const visibleTalents = (props.operatorData.meta.talents ?? []).filter((t) => !t.isHidden)
  const result: TalentChangeEntry[] = []

  for (let i = 0; i < overrides.length; i++) {
    const ov = overrides[i]
    const desc = ov.description?.trim()
    if (!desc) continue

    if (ov.talentIndex >= 0) {
      const base =
        visibleTalents.find((t) => t.index === ov.talentIndex) ?? visibleTalents[ov.talentIndex]
      const baseName = base?.name?.trim()
      const newName = ov.name?.trim()
      let heading = `天赋 ${ov.talentIndex + 1} 升级`
      if (newName && baseName && newName !== baseName) {
        heading = `天赋 ${ov.talentIndex + 1} 升级为《${newName}》`
      } else if (newName || baseName) {
        heading = `天赋 ${ov.talentIndex + 1}《${newName || baseName}》升级`
      }
      result.push({
        key: `t-${ov.talentIndex}-${i}`,
        badge: '天赋升级',
        heading,
        description: desc,
        isNew: false,
      })
    } else {
      const newName = ov.name?.trim()
      result.push({
        key: `t-new-${i}`,
        badge: '模组新增',
        heading: newName ? `新增天赋《${newName}》` : '模组新增天赋',
        description: desc,
        isNew: true,
      })
    }
  }

  return result
})

const otherGraphsWithEquipNodes = computed(() => {
  if (!props.tier.equipId) return []
  const list: Array<{ graphId: string; label: string; count: number }> = []
  for (const g of props.operatorData.graphs ?? []) {
    if (!props.activeBuffKey && g.id === props.activeGraphId) continue
    let count = 0
    for (const n of g.nodes ?? []) {
      if (
        n.equipScope?.mode === 'equip_only' &&
        isNodeVisibleForEquipScope(n, props.tier.equipId, props.tier.equipStage)
      ) {
        count++
      }
    }
    if (count > 0) {
      list.push({ graphId: g.id, label: g.label, count })
    }
  }
  return list
})

const flatStatSummary = computed(() => {
  const bb = activeStage.value?.bb
  if (!bb) return []
  const labels: Record<string, string> = {
    max_hp: '生命',
    atk: '攻击',
    def: '防御',
    magic_resistance: '法抗',
    attack_speed: '攻速',
    cost: '部署费用',
    block_cnt: '阻挡数',
    respawn_time: '再部署',
  }
  const items: string[] = []
  for (const [k, label] of Object.entries(labels)) {
    const val = bb[k]
    if (typeof val === 'number' && val !== 0) {
      items.push(`${label} ${val > 0 ? '+' : ''}${val}`)
    }
  }
  return items
})
</script>

<template>
  <div v-if="activeEquip && activeStage" class="module-summary-bar" :class="{ 'is-collapsed': collapsed }">
    <div class="ms-top-row">
      <div class="ms-badge-group">
        <span class="ms-gold-pill">
          ✦ 模组生效 · {{ activeEquip.typeName }} {{ activeEquip.name }} Lv{{ tier.equipStage }}
        </span>
        <span
          v-for="stat in flatStatSummary"
          :key="stat"
          class="ms-stat-chip"
        >
          {{ stat }}
        </span>
      </div>

      <div class="ms-right-tools">
        <span v-if="activeGraphEquipNodes.length > 0" class="ms-canvas-count">
          当前画布 +{{ activeGraphEquipNodes.length }} 个模组节点
        </span>
        <button
          type="button"
          class="ms-toggle-btn"
          @click="collapsed = !collapsed"
        >
          {{ collapsed ? '▾ 展开变更' : '▴ 收起' }}
        </button>
      </div>
    </div>

    <div v-if="!collapsed" class="ms-body">
      <div v-if="traitOverrideText" class="ms-line">
        <span class="ms-line-tag tag-trait">特性变更</span>
        <span class="ms-line-text">{{ traitOverrideText }}</span>
      </div>

      <div
        v-for="tc in talentChanges"
        :key="tc.key"
        class="ms-line"
      >
        <span class="ms-line-tag" :class="tc.isNew ? 'tag-new' : 'tag-talent'">
          {{ tc.badge }}
        </span>
        <span class="ms-line-text">
          <strong class="ms-talent-head">{{ tc.heading }}：</strong>{{ tc.description }}
        </span>
      </div>

      <div
        v-if="activeGraphEquipNodes.length > 0 || otherGraphsWithEquipNodes.length > 0"
        class="ms-nodes-row"
      >
        <template v-if="activeGraphEquipNodes.length > 0">
          <span class="ms-nodes-label">画布模组节点：</span>
          <button
            v-for="n in activeGraphEquipNodes"
            :key="n.id"
            type="button"
            class="ms-node-chip"
            title="点击聚焦到该模组节点"
            @click="emit('focus-node', n.id)"
          >
            ✦ {{ n.title }}
          </button>
        </template>

        <template v-if="otherGraphsWithEquipNodes.length > 0">
          <span class="ms-nodes-label">其他子图变更：</span>
          <button
            v-for="og in otherGraphsWithEquipNodes"
            :key="og.graphId"
            type="button"
            class="ms-jump-chip"
            title="点击查看包含模组替换/新增节点的子图"
            @click="emit('navigate-graph', og.graphId)"
          >
            {{ og.label }} (+{{ og.count }} 模组节点) →
          </button>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped>
.module-summary-bar {
  background: linear-gradient(90deg, rgba(161, 98, 7, 0.16) 0%, rgba(20, 25, 34, 0.96) 55%);
  border-bottom: 1px solid rgba(250, 204, 21, 0.32);
  padding: 6px 14px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  font-size: 11.5px;
}

.ms-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.ms-badge-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.ms-gold-pill {
  font-size: 11px;
  font-weight: 800;
  color: #fef08a;
  background: linear-gradient(135deg, rgba(202, 138, 4, 0.34), rgba(161, 98, 7, 0.45));
  border: 1px solid rgba(250, 204, 21, 0.58);
  padding: 2px 8px;
  border-radius: 5px;
  letter-spacing: 0.01em;
}

.ms-stat-chip {
  font-size: 10.5px;
  font-family: 'JetBrains Mono', ui-monospace, monospace;
  color: #fde68a;
  background: rgba(113, 63, 18, 0.3);
  border: 1px solid rgba(250, 204, 21, 0.28);
  padding: 1px 6px;
  border-radius: 4px;
}

.ms-right-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.ms-canvas-count {
  font-size: 10.5px;
  font-weight: 700;
  color: #fde047;
  background: rgba(234, 179, 8, 0.18);
  border: 1px solid rgba(250, 204, 21, 0.4);
  padding: 1.5px 7px;
  border-radius: 999px;
}

.ms-toggle-btn {
  background: rgba(15, 23, 42, 0.65);
  border: 1px solid #334155;
  border-radius: 4px;
  color: #94a3b8;
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 7px;
  cursor: pointer;
}

.ms-toggle-btn:hover {
  color: #f8fafc;
  border-color: #64748b;
}

.ms-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 2px;
}

.ms-line {
  display: flex;
  align-items: baseline;
  gap: 7px;
  line-height: 1.48;
  color: #e2e8f0;
}

.ms-line-tag {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 3px;
}

.tag-trait {
  background: rgba(16, 185, 129, 0.2);
  border: 1px solid rgba(52, 211, 153, 0.42);
  color: #6ee7b7;
}

.tag-talent {
  background: rgba(234, 179, 8, 0.22);
  border: 1px solid rgba(250, 204, 21, 0.5);
  color: #fde047;
}

.tag-new {
  background: rgba(249, 115, 22, 0.24);
  border: 1px solid rgba(251, 146, 60, 0.55);
  color: #fdba74;
}

.ms-line-text {
  font-size: 11.5px;
  color: #cbd5e1;
}

.ms-talent-head {
  color: #fef08a;
  font-weight: 700;
}

.ms-nodes-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding-top: 2px;
}

.ms-nodes-label {
  font-size: 10.5px;
  color: #94a3b8;
  font-weight: 600;
}

.ms-node-chip {
  font-size: 10.5px;
  font-weight: 600;
  color: #fef08a;
  background: rgba(202, 138, 4, 0.22);
  border: 1px solid rgba(250, 204, 21, 0.5);
  border-radius: 4px;
  padding: 1.5px 7px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.ms-node-chip:hover {
  background: rgba(202, 138, 4, 0.42);
  color: #ffffff;
}

.ms-jump-chip {
  font-size: 10.5px;
  font-weight: 600;
  color: #7dd3fc;
  background: rgba(14, 165, 233, 0.16);
  border: 1px solid rgba(56, 189, 248, 0.45);
  border-radius: 4px;
  padding: 1.5px 7px;
  cursor: pointer;
  transition: all 0.12s ease;
}

.ms-jump-chip:hover {
  background: rgba(14, 165, 233, 0.32);
  color: #ffffff;
}
</style>
