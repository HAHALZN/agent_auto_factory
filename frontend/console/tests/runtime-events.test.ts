import { describe, expect, it } from 'vitest'

import { mergeRunEvent } from '../src/adapters/runtime-events'
import type { WorkflowRunEventV2, WorkflowRunV2 } from '../src/types'

const run = {
  id: 'run-1', release_id: 'release-1', workspace_id: 'workspace-1', graph_id: 'graph-1', graph_version: '1.0.0', entrypoint_id: 'main', status: 'RUNNING', input: {}, output: null, error: null, waiting_node_id: null, trace_id: 'trace-1', events: [], created_at: '', updated_at: '',
} satisfies WorkflowRunV2

function event(sequence: number, status: WorkflowRunEventV2['status'], nodeId: string | null = null): WorkflowRunEventV2 {
  return { id: `event-${sequence}`, run_id: 'run-1', sequence, event_type: 'NODE', status, node_id: nodeId, capability_id: null, payload: {}, occurred_at: '' }
}

describe('mergeRunEvent', () => {
  it('deduplicates, sorts, and projects waiting state without mutating the input', () => {
    const withFirst = mergeRunEvent(run, event(1, 'RUNNING', 'analyze'))
    const withSecond = mergeRunEvent(withFirst, event(2, 'WAITING_USER', 'approve'))
    const duplicate = mergeRunEvent(withSecond, event(1, 'SUCCEEDED', 'analyze'))

    expect(run.events).toEqual([])
    expect(duplicate.events.map((item) => item.sequence)).toEqual([1, 2])
    expect(duplicate.status).toBe('WAITING_USER')
    expect(duplicate.waiting_node_id).toBe('approve')
  })

  it('rejects events from a different run', () => {
    expect(() => mergeRunEvent(run, { ...event(1, 'RUNNING'), run_id: 'run-2' })).toThrow(/different run/i)
  })
})
