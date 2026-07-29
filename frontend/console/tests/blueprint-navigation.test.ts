import { describe, expect, it } from 'vitest'

import {
  blueprintCanvasBusinessTitle,
  blueprintCandidateDisplayName,
  conciseBlueprintGoal,
  conciseRequirementGoal,
  resolveBlueprintNavigation,
} from '../src/blueprint-navigation'
import type { SolutionBlueprint } from '../src/types'

const blueprint: SolutionBlueprint = {
  schema_version: 'solution.blueprint.v1',
  id: 'paper.blueprint',
  version: '1.0.0',
  name: '论文处理',
  description: '',
  required_inputs: ['message'],
  required_outputs: ['result'],
  blocks: [
    {
      id: 'acquisition',
      display_name: '文献获取',
      goal: '下载论文',
      description: '',
      required_inputs: ['message'],
      required_outputs: ['artifact_payload'],
      capability_scope: ['literature.fulltext-resolve'],
      status: 'UNCONFIGURED',
      child_graph_revision: null,
    },
  ],
  edges: [],
}

describe('resolveBlueprintNavigation', () => {
  it('keeps a single-click selection in the parent graph until a block is focused', () => {
    const selected = resolveBlueprintNavigation(blueprint, 'acquisition', null)

    expect(selected.selectedBlock?.id).toBe('acquisition')
    expect(selected.focusedBlock).toBeNull()

    const entered = resolveBlueprintNavigation(blueprint, 'acquisition', 'acquisition')
    expect(entered.focusedBlock?.id).toBe('acquisition')
  })

  it('keeps the left-panel business goal concise', () => {
    const block = {
      ...blueprint.blocks[0],
      goal: '下载用户指定的论文全文并保存到本地临时文件，同时保留可追踪的来源信息',
    }

    expect(conciseBlueprintGoal(block, 12)).toBe('下载用户指定的论文全文并…')
  })

  it('separates a structured business goal from an old candidate name', () => {
    const structured = '业务目标：下载论文到本地临时文件\n输入说明：论文检索条件'

    expect(conciseRequirementGoal(structured)).toBe('下载论文到本地临时文件')
    expect(blueprintCandidateDisplayName(structured, blueprint.blocks)).toBe('文献获取流程')
  })

  it('shows a detailed business target in the canvas heading', () => {
    expect(
      blueprintCanvasBusinessTitle(
        { ...blueprint, name: '文献检索与下载' },
        '根据文献检索结果，下载可合法获取的文献全文文件到运行环境。',
      ),
    ).toBe(
      '业务目标：文献检索与下载——根据文献检索结果，下载可合法获取的文献全文文件到运行环境。',
    )
  })
})
