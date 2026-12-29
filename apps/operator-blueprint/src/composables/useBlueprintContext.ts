import { inject, provide, type ComputedRef, type InjectionKey, type Ref } from 'vue'
import type { BlueprintNodeData, OperatorData } from '../types/blueprint'
import type { OperatorCuration } from '../types/curation'
import type { EvalContext } from '../utils/blackboard'
import type { ComposedNode } from '../utils/graphBuilder'
import type { CausalChainHighlight } from '../utils/graphTraversal'

export interface BlueprintRuntimeContext {
  operatorData: Ref<OperatorData | null>
  curation: Ref<OperatorCuration | null>
  viewLayer: Ref<'curated' | 'raw'>
  evalContext: ComputedRef<EvalContext | null>
  selectedNodeId: Ref<string | null>
  highlightedRawNodeIds: Ref<Set<string>>
  causalHighlight: ComputedRef<CausalChainHighlight | null>
  toggleInlineBuff: (composedNodeId: string) => void
  enterBuffSubgraph: (buffKey: string) => void
  openBuffXref: (item: ComposedNode, buffKey: string) => void
  navigateToGraph: (graphId: string) => void
  selectComposedNode: (item: ComposedNode) => void
  inspectMacroInRaw: (macroNode: BlueprintNodeData) => void
  navigateToEvRef: (evRef: string) => void
}

export const BLUEPRINT_CTX_KEY: InjectionKey<BlueprintRuntimeContext> = Symbol('BlueprintRuntimeContext')

export function provideBlueprintContext(ctx: BlueprintRuntimeContext) {
  provide(BLUEPRINT_CTX_KEY, ctx)
}

export function useBlueprintContext(): BlueprintRuntimeContext {
  const ctx = inject(BLUEPRINT_CTX_KEY)
  if (!ctx) {
    throw new Error('useBlueprintContext must be used inside a BlueprintRuntimeContext provider')
  }
  return ctx
}
