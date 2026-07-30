import type { WorkflowRunEventV2, WorkflowRunV2 } from '../types'

export function mergeRunEvent(run: WorkflowRunV2, event: WorkflowRunEventV2): WorkflowRunV2 {
  if (event.run_id !== run.id) throw new Error(`Cannot merge event from different run: ${event.run_id}`)

  const events = run.events.some((item) => item.sequence === event.sequence || item.id === event.id)
    ? [...run.events]
    : [...run.events, event]
  events.sort((left, right) => left.sequence - right.sequence)
  const latest = events.at(-1)

  return {
    ...run,
    events,
    status: latest?.status ?? run.status,
    waiting_node_id: latest?.status === 'WAITING_USER' ? latest.node_id : null,
  }
}
