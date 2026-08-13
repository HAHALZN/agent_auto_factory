import type { WorkflowCandidateView } from '../v5/contracts'

export type PatchDiffGroupKind = 'WORKFLOW_TOPOLOGY' | 'STAGE_BOUNDARY' | 'ACTION_FLOW' | 'ACTION_CONTRACT'

export interface PatchDiffGroup {
  kind: PatchDiffGroupKind
  operations: WorkflowCandidateView['diff']
}

export function groupPatchDiff(candidate: WorkflowCandidateView): PatchDiffGroup[] {
  const groups = new Map<PatchDiffGroupKind, WorkflowCandidateView['diff']>()
  for (const operation of candidate.diff) {
    const kind = classify(operation.path)
    groups.set(kind, [...(groups.get(kind) ?? []), operation])
  }
  return (['WORKFLOW_TOPOLOGY', 'STAGE_BOUNDARY', 'ACTION_FLOW', 'ACTION_CONTRACT'] as const)
    .filter((kind) => groups.has(kind))
    .map((kind) => ({ kind, operations: groups.get(kind) ?? [] }))
}

function classify(path: string): PatchDiffGroupKind {
  if (path.includes('/contract')) return 'ACTION_CONTRACT'
  if (path.includes('/flow')) return 'ACTION_FLOW'
  if (path.includes('/stage')) return 'STAGE_BOUNDARY'
  return 'WORKFLOW_TOPOLOGY'
}
