import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { useRuntimeDebuggerStore } from '../src/stores/runtime-debugger'
import type { GraphRunEvent, WorkflowRunV2 } from '../src/types'

function run(): WorkflowRunV2 {
  return {
    id: 'run-1', release_id: 'release-1', workspace_id: 'workspace-1', graph_id: 'graph-1', graph_version: '1.0.0', entrypoint_id: 'main', status: 'RUNNING', input: {}, output: null, error: null, waiting_node_id: null, trace_id: 'trace-1', events: [], created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
  }
}

function event(sequence: number, type: GraphRunEvent['type'], overrides: Partial<GraphRunEvent> = {}): GraphRunEvent {
  return {
    source_event_id: `event-${sequence}`, sequence, run_id: 'run-1', thread_id: 'run-1', checkpoint_id: null, namespace: '', step: sequence, type, node_id: 'work', edge_id: null, task_id: 'task-1', attempt: 1, status: type === 'node.failed' ? 'FAILED' : 'RUNNING', payload: {}, occurred_at: `2026-01-01T00:00:0${sequence}Z`, ...overrides,
  }
}

describe('runtime debugger event reducer', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('sorts and deduplicates events while aggregating node attempts', () => {
    const store = useRuntimeDebuggerStore()
    store.run = run()
    store.acceptEvent(event(2, 'node.succeeded', { status: 'SUCCEEDED' }))
    store.acceptEvent(event(1, 'node.started'))
    store.acceptEvent(event(2, 'node.succeeded', { status: 'SUCCEEDED' }))

    expect(store.events.map((item) => item.sequence)).toEqual([1, 2])
    expect(store.nodeStates['::work'].status).toBe('SUCCEEDED')
    expect(store.nodeStates['::work'].attempt_count).toBe(1)
  })

  it('tracks traversed edges and ignores another run', () => {
    const store = useRuntimeDebuggerStore()
    store.run = run()
    store.acceptEvent(event(1, 'edge.traversed', { node_id: null, edge_id: 'work-end' }))
    store.acceptEvent(event(2, 'node.failed', { run_id: 'other-run' }))

    expect(store.edgeStates['work-end']).toMatchObject({ status: 'TRAVERSED', traversal_count: 1 })
    expect(store.events).toHaveLength(1)
  })

  it('freezes the canvas projection at a selected checkpoint while live events continue', () => {
    const store = useRuntimeDebuggerStore()
    store.run = run()
    store.acceptEvent(event(1, 'node.started'))
    store.acceptEvent(event(2, 'node.succeeded', { status: 'SUCCEEDED' }))
    store.acceptEvent(event(3, 'node.started', { task_id: 'task-2', attempt: 2 }))
    store.checkpoints = [{ checkpoint_id: 'checkpoint-1', sequence: 2, step: 1, node_id: 'work', namespace: '', created_at: '2026-01-01T00:00:02Z' }]
    store.selectedCheckpointId = 'checkpoint-1'
    store.live = false

    expect(store.nodeStates['::work'].status).toBe('RUNNING')
    expect(store.displayNodeStates['::work'].status).toBe('SUCCEEDED')
  })
})
