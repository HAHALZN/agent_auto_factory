import { describe, expect, it } from 'vitest'

import { toWorkflowFlow } from '../src/adapters/workflow-graph'
import type { WorkflowDraftV2 } from '../src/types'

function draft(): WorkflowDraftV2 {
  return {
    id: 'draft-1',
    session_id: 'session-1',
    capability_refs: [],
    requirement_bindings: {},
    explanations: [],
    risk_decisions: [],
    pending_decision: null,
    validation_errors: [],
    graph: {
      schema_version: 'workflow.graph.v2',
      id: 'graph-1',
      revision: 2,
      name: 'Branching graph',
      entrypoints: [{ id: 'default', start_node: 'start', input_schema: {}, output_schema: {} }],
      metadata: {},
      nodes: [
        { id: 'end-b', kind: 'end', ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} },
        { id: 'start', kind: 'start', ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} },
        { id: 'route', kind: 'router', ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: { display_name: '路由判断' } },
        { id: 'end-a', kind: 'end', ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} },
      ],
      edges: [
        { id: 'e-start', source: 'start', target: 'route', control: { type: 'success', route: null, default: false, expression: null }, data_mapping: [] },
        { id: 'e-a', source: 'route', target: 'end-a', control: { type: 'condition', route: 'accepted', default: false, expression: { field: 'approved' } }, data_mapping: [] },
        { id: 'e-b', source: 'route', target: 'end-b', control: { type: 'condition', route: null, default: true, expression: null }, data_mapping: [] },
      ],
    },
  }
}

describe('toWorkflowFlow', () => {
  it('uses real graph edges and lays branching nodes out deterministically', () => {
    const first = toWorkflowFlow(draft())
    const second = toWorkflowFlow(draft())

    expect(first).toEqual(second)
    expect(first.edges.map((edge) => [edge.source, edge.target])).toEqual([
      ['start', 'route'],
      ['route', 'end-a'],
      ['route', 'end-b'],
    ])
    expect(first.edges.find((edge) => edge.id === 'e-a')?.label).toBe('accepted')
    expect(first.edges.find((edge) => edge.id === 'e-b')?.label).toBe('默认')
    expect(first.nodes.find((node) => node.id === 'end-a')?.position.y).not.toBe(
      first.nodes.find((node) => node.id === 'end-b')?.position.y,
    )
  })

  it('rejects dangling edges instead of drawing a misleading flow', () => {
    const invalid = draft()
    invalid.graph.edges.push({
      id: 'dangling',
      source: 'missing',
      target: 'end-a',
      control: { type: 'success', route: null, default: false, expression: null },
      data_mapping: [],
    })

    expect(() => toWorkflowFlow(invalid)).toThrow(/dangling/i)
  })
})
