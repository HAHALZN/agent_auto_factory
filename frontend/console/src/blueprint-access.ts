import type {
  BlockAccessReport,
  BlockAccessState,
  BlueprintBlock,
  SolutionBlueprint,
} from './types'

export function resolveBlueprintBlockAccess(
  blueprint: SolutionBlueprint,
  focusedBlockId: string | null = null,
): BlockAccessReport[] {
  const blockById = new Map(blueprint.blocks.map((block) => [block.id, block]))
  const predecessors = new Map(
    blueprint.blocks.map((block) => [block.id, new Set<string>()]),
  )
  for (const edge of blueprint.edges) predecessors.get(edge.target)?.add(edge.source)
  for (const join of blueprint.and_joins ?? []) {
    const targetPredecessors = predecessors.get(join.target_id)
    for (const sourceId of join.source_ids) targetPredecessors?.add(sourceId)
  }

  const ancestorCache = new Map<string, Set<string>>()
  function ancestors(blockId: string): Set<string> {
    const cached = ancestorCache.get(blockId)
    if (cached) return cached
    const result = new Set<string>()
    for (const predecessorId of predecessors.get(blockId) ?? []) {
      result.add(predecessorId)
      for (const ancestorId of ancestors(predecessorId)) result.add(ancestorId)
    }
    ancestorCache.set(blockId, result)
    return result
  }

  return blueprint.blocks.map((block) => {
    const blockedBy = [...ancestors(block.id)]
      .filter((blockId) => blockById.get(blockId)?.status !== 'CONFIRMED')
      .sort()
    if (blockedBy.length) {
      const names = blockedBy.map((blockId) => blockById.get(blockId)?.display_name ?? blockId)
      return {
        block_id: block.id,
        state: 'LOCKED',
        allowed: false,
        blocked_by: blockedBy,
        reason: `请先完成并确认前置业务块：${names.join('、')}`,
      }
    }
    return {
      block_id: block.id,
      state: accessibleState(block, focusedBlockId),
      allowed: true,
      blocked_by: [],
      reason: (predecessors.get(block.id)?.size ?? 0) > 0
        ? '前置业务块已确认，可以进入细化'
        : '起始业务块，可以进入细化',
    }
  })
}

export function effectiveBlueprintBlockAccess(
  blueprint: SolutionBlueprint,
  serverReports: BlockAccessReport[] | undefined,
  focusedBlockId: string | null,
): BlockAccessReport[] {
  const blockIds = new Set(blueprint.blocks.map((block) => block.id))
  if (
    serverReports?.length === blockIds.size
    && serverReports.every((report) => blockIds.has(report.block_id))
  ) return serverReports
  return resolveBlueprintBlockAccess(blueprint, focusedBlockId)
}

function accessibleState(
  block: BlueprintBlock,
  focusedBlockId: string | null,
): BlockAccessState {
  if (focusedBlockId === block.id) return 'ACTIVE'
  if (block.status === 'CONFIRMED') return 'CONFIRMED'
  if (block.status === 'AFFECTED') return 'AFFECTED'
  return 'AVAILABLE'
}
