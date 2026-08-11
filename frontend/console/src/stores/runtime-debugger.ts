import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api, newIdempotencyKey, post } from '../api'
import type {
  CheckpointSummary,
  EdgeRuntimeState,
  GraphCheckpointState,
  GraphInterrupt,
  GraphNodeRuntimeStatus,
  GraphRunEvent,
  GraphRunSnapshot,
  GraphTopology,
  JsonObject,
  NodeRuntimeAggregate,
  StageExecution,
  WorkflowRunV2,
} from '../types'

const terminalStatuses = new Set(['SUCCEEDED', 'FAILED', 'CANCELLED'])

export const useRuntimeDebuggerStore = defineStore('runtime-debugger', () => {
  const run = ref<WorkflowRunV2 | null>(null)
  const topology = ref<GraphTopology | null>(null)
  const live = ref(true)
  const connected = ref(false)
  const selectedCheckpointId = ref<string | null>(null)
  const selectedNodeKey = ref<string | null>(null)
  const nodeStates = ref<Record<string, NodeRuntimeAggregate>>({})
  const edgeStates = ref<Record<string, EdgeRuntimeState>>({})
  const events = ref<GraphRunEvent[]>([])
  const checkpoints = ref<CheckpointSummary[]>([])
  const interrupts = ref<GraphInterrupt[]>([])
  const checkpointStates = ref<Record<string, GraphCheckpointState>>({})
  const stageExecutions = ref<StageExecution[]>([])
  const error = ref('')
  let source: EventSource | null = null
  let reconnectTimer: number | null = null

  const cursor = computed(() => events.value.at(-1)?.sequence ?? 0)
  const selectedCheckpoint = computed(() =>
    checkpoints.value.find((item) => item.checkpoint_id === selectedCheckpointId.value) ?? null,
  )
  const selectedState = computed(() =>
    selectedCheckpointId.value ? checkpointStates.value[selectedCheckpointId.value] ?? null : null,
  )
  const previousState = computed(() => {
    const selected = selectedCheckpoint.value
    if (!selected) return null
    const selectedIndex = checkpoints.value.findIndex((item) => item.checkpoint_id === selected.checkpoint_id)
    const previous = selectedIndex > 0 ? checkpoints.value[selectedIndex - 1] : undefined
    return previous ? checkpointStates.value[previous.checkpoint_id] ?? null : null
  })
  const stateDiff = computed(() => diffObjects(previousState.value?.values ?? {}, selectedState.value?.values ?? {}))
  const historicalProjection = computed(() => {
    if (live.value || !selectedCheckpoint.value) return null
    return projectRuntimeEvents(events.value.filter((event) => event.sequence <= selectedCheckpoint.value!.sequence))
  })
  const displayNodeStates = computed(() => historicalProjection.value?.nodes ?? nodeStates.value)
  const displayEdgeStates = computed(() => historicalProjection.value?.edges ?? edgeStates.value)
  const displayInterrupts = computed(() => historicalProjection.value?.interrupts ?? interrupts.value)

  async function attach(nextRun: WorkflowRunV2): Promise<void> {
    if (run.value?.id !== nextRun.id) resetRuntimeState()
    run.value = nextRun
    await synchronize()
    connect()
  }

  async function synchronize(): Promise<void> {
    if (!run.value) return
    const runId = run.value.id
    const [nextTopology, snapshot, checkpointList, stageExecutionList] = await Promise.all([
      api<GraphTopology>(`/control/api/v4/runs/${runId}/graph`),
      api<GraphRunSnapshot>(`/control/api/v4/runs/${runId}/snapshot`),
      api<{ checkpoints: CheckpointSummary[] }>(`/control/api/v4/runs/${runId}/checkpoints`),
      api<{ executions: StageExecution[] }>(`/control/api/v4/runs/${runId}/stage-executions`),
    ])
    if (run.value?.id !== runId) return
    topology.value = nextTopology
    applySnapshot(snapshot)
    checkpoints.value = checkpointList.checkpoints
    stageExecutions.value = stageExecutionList.executions
  }

  function applySnapshot(snapshot: GraphRunSnapshot): void {
    if (!run.value || snapshot.run_id !== run.value.id) return
    run.value = { ...run.value, status: snapshot.status }
    nodeStates.value = Object.fromEntries(snapshot.nodes.map((node) => [nodeKey(node.namespace, node.node_id), node]))
    edgeStates.value = Object.fromEntries(snapshot.edges.map((edge) => [edge.edge_id, edge]))
    interrupts.value = snapshot.interrupts
  }

  function connect(): void {
    if (!run.value || typeof EventSource === 'undefined' || terminalStatuses.has(run.value.status)) return
    source?.close()
    const runId = run.value.id
    source = new EventSource(`/control/api/v4/runs/${runId}/events?after_sequence=${cursor.value}`, { withCredentials: true })
    source.addEventListener('open', () => { connected.value = true })
    source.addEventListener('graph.run', (raw) => {
      const event = JSON.parse((raw as MessageEvent<string>).data) as GraphRunEvent
      mergeEvent(event)
    })
    source.addEventListener('stream.completed', () => {
      connected.value = false
      source?.close()
      void synchronize()
    })
    source.onerror = () => {
      connected.value = false
      source?.close()
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
      reconnectTimer = window.setTimeout(() => {
        if (!run.value || run.value.id !== runId || terminalStatuses.has(run.value.status)) return
        void synchronize().then(connect).catch((cause: unknown) => {
          error.value = cause instanceof Error ? cause.message : '恢复运行事件连接失败'
        })
      }, 1000)
    }
  }

  function mergeEvent(event: GraphRunEvent): void {
    if (!run.value || event.run_id !== run.value.id) return
    if (events.value.some((item) => item.source_event_id === event.source_event_id || item.sequence === event.sequence)) return
    events.value = [...events.value, event].sort((left, right) => left.sequence - right.sequence)
    const projection = projectRuntimeEvents(events.value)
    nodeStates.value = projection.nodes
    edgeStates.value = projection.edges
    interrupts.value = projection.interrupts
    if (event.type === 'checkpoint.created') void refreshCheckpoints()
    if (event.type.startsWith('stage.') || event.type === 'run.waiting_external') void refreshStageExecutions()
    run.value = { ...run.value, status: events.value.at(-1)?.status ?? run.value.status }
  }

  async function refreshCheckpoints(): Promise<void> {
    if (!run.value) return
    const response = await api<{ checkpoints: CheckpointSummary[] }>(`/control/api/v4/runs/${run.value.id}/checkpoints`)
    checkpoints.value = response.checkpoints
  }

  async function refreshStageExecutions(): Promise<void> {
    if (!run.value) return
    const response = await api<{ executions: StageExecution[] }>(`/control/api/v4/runs/${run.value.id}/stage-executions`)
    stageExecutions.value = response.executions
  }

  async function selectCheckpoint(checkpointId: string): Promise<void> {
    if (!run.value) return
    live.value = false
    selectedCheckpointId.value = checkpointId
    if (!checkpointStates.value[checkpointId]) {
      const state = await api<GraphCheckpointState>(`/control/api/v4/runs/${run.value.id}/checkpoints/${checkpointId}/state`)
      checkpointStates.value = { ...checkpointStates.value, [checkpointId]: state }
    }
    const selected = checkpoints.value.find((item) => item.checkpoint_id === checkpointId)
    const selectedIndex = checkpoints.value.findIndex((item) => item.checkpoint_id === selected?.checkpoint_id)
    const previous = selectedIndex > 0 ? checkpoints.value[selectedIndex - 1] : undefined
    if (previous && !checkpointStates.value[previous.checkpoint_id]) {
      const state = await api<GraphCheckpointState>(`/control/api/v4/runs/${run.value.id}/checkpoints/${previous.checkpoint_id}/state`)
      checkpointStates.value = { ...checkpointStates.value, [previous.checkpoint_id]: state }
    }
  }

  function returnLive(): void {
    live.value = true
    selectedCheckpointId.value = null
  }

  async function resume(interruptId: string, value: JsonObject): Promise<void> {
    if (!run.value) return
    run.value = await post<WorkflowRunV2>(
      `/control/api/v4/runs/${run.value.id}/resume`,
      { checkpoint_id: interrupts.value.find((item) => item.interrupt_id === interruptId)?.checkpoint_id, interrupts: { [interruptId]: value } },
      { 'Idempotency-Key': newIdempotencyKey() },
    )
    interrupts.value = interrupts.value.filter((item) => item.interrupt_id !== interruptId)
    await synchronize()
    connect()
  }

  async function cancel(): Promise<void> {
    if (!run.value) return
    run.value = await post<WorkflowRunV2>(`/control/api/v4/runs/${run.value.id}/cancel`, {}, { 'Idempotency-Key': newIdempotencyKey() })
    source?.close()
  }

  function dispose(): void {
    source?.close()
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer)
  }

  function resetRuntimeState(): void {
    dispose()
    topology.value = null
    events.value = []
    checkpoints.value = []
    interrupts.value = []
    nodeStates.value = {}
    edgeStates.value = {}
    checkpointStates.value = {}
    stageExecutions.value = []
    selectedCheckpointId.value = null
    selectedNodeKey.value = null
    live.value = true
  }

  return { run, topology, live, connected, selectedCheckpointId, selectedNodeKey, nodeStates, edgeStates, events, checkpoints, interrupts, stageExecutions, displayNodeStates, displayEdgeStates, displayInterrupts, selectedCheckpoint, selectedState, stateDiff, error, attach, synchronize, acceptEvent: mergeEvent, selectCheckpoint, returnLive, resume, cancel, dispose }
})

function nodeKey(namespace: string, nodeId: string): string {
  return `${namespace}::${nodeId}`
}

function projectRuntimeEvents(orderedEvents: GraphRunEvent[]): {
  nodes: Record<string, NodeRuntimeAggregate>
  edges: Record<string, EdgeRuntimeState>
  interrupts: GraphInterrupt[]
} {
  const nodes: Record<string, NodeRuntimeAggregate> = {}
  const edges: Record<string, EdgeRuntimeState> = {}
  let interrupts: GraphInterrupt[] = []
  for (const event of orderedEvents) {
    if (event.edge_id) {
      const current = edges[event.edge_id]
      edges[event.edge_id] = {
        edge_id: event.edge_id,
        status: event.type === 'node.failed' ? 'FAILED' : 'TRAVERSED',
        traversal_count: (current?.traversal_count ?? 0) + 1,
      }
    }
    if (event.node_id) {
      const key = nodeKey(event.namespace, event.node_id)
      const current = nodes[key] ?? {
        node_id: event.node_id,
        namespace: event.namespace,
        status: 'IDLE' as GraphNodeRuntimeStatus,
        attempt_count: 0,
        tasks: [],
      }
      const status = eventStatus(event)
      const taskId = event.task_id ?? `${event.run_id}:${key}`
      const existingTask = current.tasks.find((item) => item.task_id === taskId)
      const task = {
        task_id: taskId,
        attempt: event.attempt ?? existingTask?.attempt ?? 1,
        status,
        checkpoint_id: event.checkpoint_id ?? existingTask?.checkpoint_id ?? null,
        input: objectValue(event.payload.input) ?? existingTask?.input ?? {},
        output: objectValue(event.payload.output) ?? existingTask?.output ?? {},
        metrics: objectValue(event.payload.metrics) ?? existingTask?.metrics ?? {},
        error: typeof event.payload.error === 'string' ? event.payload.error : existingTask?.error ?? null,
        started_at: event.type === 'node.started' ? event.occurred_at : existingTask?.started_at ?? null,
        finished_at: ['node.succeeded', 'node.failed', 'node.interrupted'].includes(event.type) ? event.occurred_at : existingTask?.finished_at ?? null,
      }
      const tasks = [...current.tasks.filter((item) => item.task_id !== taskId), task]
      nodes[key] = {
        ...current,
        status,
        attempt_count: Math.max(current.attempt_count, task.attempt, tasks.length),
        tasks,
      }
    }
    if (event.type === 'node.interrupted' && event.node_id) {
      const interruptId = String(event.payload.interrupt_id ?? event.node_id)
      interrupts = [
        ...interrupts.filter((item) => item.interrupt_id !== interruptId),
        {
          interrupt_id: interruptId,
          node_id: event.node_id,
          namespace: event.namespace,
          checkpoint_id: event.checkpoint_id,
          value: event.payload,
        },
      ]
    }
  }
  return { nodes, edges, interrupts }
}

function eventStatus(event: GraphRunEvent): GraphNodeRuntimeStatus {
  if (event.type === 'node.started') return 'RUNNING'
  if (event.type === 'node.succeeded') return 'SUCCEEDED'
  if (event.type === 'node.failed') return 'FAILED'
  if (event.type === 'node.interrupted') return 'INTERRUPTED'
  if (event.type === 'stage.provider_selected' || event.type === 'stage.provider_failed') return 'RUNNING'
  if (event.type === 'stage.delegation_required' || event.type === 'run.waiting_external') return 'INTERRUPTED'
  if (event.type === 'stage.succeeded') return 'SUCCEEDED'
  return 'IDLE'
}

function objectValue(value: unknown): JsonObject | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : null
}

function diffObjects(before: JsonObject, after: JsonObject): JsonObject {
  const diff: JsonObject = {}
  for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) diff[key] = { before: before[key] ?? null, after: after[key] ?? null }
  }
  return diff
}
