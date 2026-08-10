import { describe, expect, it } from 'vitest'

import { layoutWorkflowGraph } from '../src/adapters/runtime-workflow-graph'
import type { WorkflowDraftV2 } from '../src/types'

describe('runtime graph layout', () => {
  it('lays out a cyclic graph without rejecting it', async () => {
    const graph = {
      schema_version: 'workflow.graph.v2' as const,
      id: 'cyclic', revision: 1, name: 'Cyclic', metadata: {},
      entrypoints: [{ id: 'main', start_node: 'a', input_schema: {}, output_schema: {} }],
      nodes: ['a', 'b'].map((id) => ({ id, kind: 'router' as const, ref: null, bindings: {}, input_schema: {}, output_schema: {}, config: {}, metadata: {} })),
      edges: [
        { id: 'a-b', source: 'a', target: 'b', control: { type: 'success' as const, route: null, default: false, expression: null }, data_mapping: [] },
        { id: 'b-a', source: 'b', target: 'a', control: { type: 'success' as const, route: null, default: false, expression: null }, data_mapping: [] },
      ],
    } satisfies WorkflowDraftV2['graph']

    const flow = await layoutWorkflowGraph(graph)
    expect(flow.nodes).toHaveLength(2)
    expect(flow.edges.map((edge) => edge.id)).toEqual(['a-b', 'b-a'])
    expect(flow.nodes.every((node) => Number.isFinite(node.position.x))).toBe(true)
  })
})
