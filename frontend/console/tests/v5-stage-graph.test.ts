import { describe, expect, it } from 'vitest'

import workflowFixture from '../../../tests/fixtures/top_down_v5/p2/multi-action-human-workflow.v5.json'
import gateFixture from '../../../tests/fixtures/top_down_v5/p2/human-gate-workflow.v5.json'
import { toActionFlow, toStageFlow } from '../src/adapters/v5-stage-graph'
import type { WorkflowGraphV5 } from '../src/v5/contracts'

const workflow = workflowFixture as unknown as WorkflowGraphV5
const gateWorkflow = gateFixture as unknown as WorkflowGraphV5

describe('V5 Stage and Action projections', () => {
  it('projects Stage topology separately from the selected Stage ActionFlow', () => {
    const stageGraph = toStageFlow(workflow)
    const first = workflow.nodes.find((node) => node.kind === 'STAGE')
    if (!first || first.kind !== 'STAGE') throw new Error('fixture has no Stage')
    const actionGraph = toActionFlow(first.stage)

    expect(stageGraph.nodes.map((node) => node.id)).toEqual(['stage_research', 'stage_review'])
    expect(actionGraph.nodes.map((node) => node.id)).toEqual(['collect_sources', 'synthesize_findings'])
    expect(stageGraph.nodes.some((node) => node.id === 'collect_sources')).toBe(false)
  })

  it('keeps HUMAN_GATE visible without inventing HumanProvider topology', () => {
    const projection = toStageFlow(gateWorkflow)
    expect(projection.nodes.some((node) => node.data?.kind === 'HUMAN_GATE')).toBe(true)
    expect(JSON.stringify(projection)).not.toContain('human.template')
  })
})
