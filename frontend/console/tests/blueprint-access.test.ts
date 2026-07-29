import { describe, expect, it } from 'vitest'

import { resolveBlueprintBlockAccess } from '../src/blueprint-access'
import type { SolutionBlueprint } from '../src/types'

describe('resolveBlueprintBlockAccess', () => {
  it('unlocks only roots and reports every unfinished serial ancestor', () => {
    const blueprint: SolutionBlueprint = {
      schema_version: 'solution.blueprint.v1',
      id: 'serial.blueprint',
      version: '1.0.0',
      name: '串行流程',
      description: '',
      required_inputs: [],
      required_outputs: [],
      blocks: ['first', 'second', 'third'].map((id) => ({
        id,
        display_name: id,
        goal: id,
        description: '',
        required_inputs: [],
        required_outputs: [],
        capability_scope: [],
        status: 'UNCONFIGURED',
        child_graph_revision: null,
      })),
      edges: [
        { source: 'first', target: 'second', kind: 'serial' },
        { source: 'second', target: 'third', kind: 'serial' },
      ],
    }

    const reports = new Map(
      resolveBlueprintBlockAccess(blueprint).map((item) => [item.block_id, item]),
    )

    expect(reports.get('first')?.allowed).toBe(true)
    expect(reports.get('second')?.blocked_by).toEqual(['first'])
    expect(reports.get('third')?.blocked_by).toEqual(['first', 'second'])
  })

  it('unlocks parallel siblings together but waits for all branches at the AND join', () => {
    const confirmed = { status: 'CONFIRMED' as const, child_graph_revision: 1 }
    const blueprint: SolutionBlueprint = {
      schema_version: 'solution.blueprint.v1',
      id: 'parallel.blueprint',
      version: '1.0.0',
      name: '并行流程',
      description: '',
      required_inputs: [],
      required_outputs: [],
      blocks: [
        { id: 'fork', display_name: '分叉', goal: '分叉', ...confirmed },
        { id: 'left', display_name: '左', goal: '左', status: 'UNCONFIGURED' as const, child_graph_revision: null },
        { id: 'right', display_name: '右', goal: '右', status: 'UNCONFIGURED' as const, child_graph_revision: null },
        { id: 'join', display_name: '汇聚', goal: '汇聚', status: 'UNCONFIGURED' as const, child_graph_revision: null },
      ].map((block) => ({
        description: '', required_inputs: [], required_outputs: [], capability_scope: [], ...block,
      })),
      edges: [
        { source: 'fork', target: 'left', kind: 'parallel', parallel_group_id: 'work' },
        { source: 'fork', target: 'right', kind: 'parallel', parallel_group_id: 'work' },
      ],
      and_joins: [{
        id: 'work_join', parallel_group_id: 'work', source_ids: ['left', 'right'], target_id: 'join', mode: 'AND',
      }],
    }

    const reports = new Map(
      resolveBlueprintBlockAccess(blueprint).map((item) => [item.block_id, item]),
    )

    expect(reports.get('left')?.allowed).toBe(true)
    expect(reports.get('right')?.allowed).toBe(true)
    expect(reports.get('join')?.blocked_by).toEqual(['left', 'right'])
  })
})
