import type { BlueprintBlock, SolutionBlueprint } from './types'

export type BlueprintNavigation = {
  selectedBlock: BlueprintBlock | null
  focusedBlock: BlueprintBlock | null
}

export function resolveBlueprintNavigation(
  blueprint: SolutionBlueprint | null,
  selectedBlockId: string | null,
  focusedBlockId: string | null,
): BlueprintNavigation {
  if (!blueprint) return { selectedBlock: null, focusedBlock: null }
  return {
    selectedBlock:
      blueprint.blocks.find((block) => block.id === selectedBlockId) ?? null,
    focusedBlock:
      blueprint.blocks.find((block) => block.id === focusedBlockId) ?? null,
  }
}

export function conciseBlueprintGoal(block: BlueprintBlock, limit = 32): string {
  const goal = (block.goal || block.description || '暂未定义业务目标').trim()
  const characters = Array.from(goal)
  return characters.length > limit
    ? `${characters.slice(0, limit).join('')}…`
    : goal
}

export function conciseRequirementGoal(value: unknown, limit = 48): string {
  if (typeof value !== 'string') return '暂未定义业务目标'
  const firstLine = value.trim().split(/\r?\n/, 1)[0] ?? ''
  const goal = firstLine.replace(/^业务目标\s*[:：]\s*/, '').trim()
  const characters = Array.from(goal || '暂未定义业务目标')
  return characters.length > limit
    ? `${characters.slice(0, limit).join('')}…`
    : characters.join('')
}

export function blueprintCandidateDisplayName(
  name: string,
  blocks: BlueprintBlock[],
): string {
  const embedsRequirement = /^业务目标\s*[:：]/.test(name.trim()) || /[\r\n]/.test(name)
  if (!embedsRequirement) return name
  if (!blocks.length) return '业务流程候选'
  if (blocks.length === 1) return `${blocks[0].display_name}流程`
  return `${blocks[0].display_name}至${blocks[blocks.length - 1].display_name}流程`
}

export function blueprintCanvasBusinessTitle(
  blueprint: SolutionBlueprint,
  requirementGoal: unknown,
): string {
  const name = blueprintCandidateDisplayName(blueprint.name, blueprint.blocks)
  const goal = conciseRequirementGoal(requirementGoal, 96)
  if (goal === '暂未定义业务目标' || goal === name) return `业务目标：${name}`
  return `业务目标：${name}——${goal}`
}
