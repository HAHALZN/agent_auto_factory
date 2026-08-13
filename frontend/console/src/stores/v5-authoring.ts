import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { HttpV5ConsoleApi } from '../v5/api'
import type { WorkflowCandidateView, WorkflowRevision } from '../v5/contracts'

const client = new HttpV5ConsoleApi()

export const useV5AuthoringStore = defineStore('v5-authoring', () => {
  const revision = ref<WorkflowRevision | null>(null)
  const candidate = ref<WorkflowCandidateView | null>(null)
  const selectedStageId = ref<string | null>(null)
  const selectedActionId = ref<string | null>(null)
  const busy = ref(false)
  const stale = ref(false)
  const error = ref('')

  const selectedStage = computed(() => {
    const node = revision.value?.graph.nodes.find((item) => item.kind === 'STAGE' && item.id === selectedStageId.value)
    return node?.kind === 'STAGE' ? node.stage : null
  })
  const selectedAction = computed(() => selectedStage.value?.flow.actions.find((item) => item.id === selectedActionId.value) ?? null)
  const canConfirmCandidate = computed(() => Boolean(
    candidate.value
      && candidate.value.validation_report.schema_valid
      && candidate.value.validation_report.semantic_valid
      && !candidate.value.validation_report.issues?.some((item) => item.severity === 'ERROR')
      && !stale.value,
  ))

  async function loadRevision(workflowId: string, revisionNumber: number): Promise<void> {
    await run(async () => {
      revision.value = await client.getRevision(workflowId, revisionNumber)
      const stage = revision.value.graph.nodes.find((item) => item.kind === 'STAGE')
      selectedStageId.value = stage?.id ?? null
      selectedActionId.value = stage?.kind === 'STAGE' ? stage.stage.flow.actions[0]?.id ?? null : null
    }, '加载 V5 Workflow 失败')
  }

  async function loadCandidate(workflowId: string): Promise<void> {
    await run(async () => {
      candidate.value = await client.getCandidate(workflowId)
      stale.value = false
    }, '加载候选 Patch 失败')
  }

  function selectStage(stageId: string): void {
    selectedStageId.value = stageId
    selectedActionId.value = selectedStage.value?.flow.actions[0]?.id ?? null
  }

  function selectAction(actionId: string): void {
    selectedActionId.value = actionId
  }

  async function confirmCandidate(): Promise<void> {
    if (!candidate.value || !canConfirmCandidate.value) return
    const current = candidate.value
    await run(async () => {
      revision.value = await client.confirmCandidate(current.workflow_id, current.pending_patch.id, {
        candidate_id: current.candidate_id,
        base_revision: current.pending_patch.base_revision,
        base_content_sha256: current.pending_patch.base_content_sha256,
        patch_id: current.pending_patch.id,
        patch_content_sha256: current.pending_patch.content_sha256,
        candidate_content_sha256: current.content_hash,
      })
      candidate.value = null
      stale.value = false
    }, '确认候选 Patch 失败', true)
  }

  async function run(operation: () => Promise<void>, fallback: string, markStale = false): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      if (markStale && typeof cause === 'object' && cause !== null && 'status' in cause && cause.status === 409) stale.value = true
      error.value = cause instanceof Error ? cause.message : fallback
      throw cause
    } finally {
      busy.value = false
    }
  }

  return {
    revision, candidate, selectedStageId, selectedActionId, selectedStage, selectedAction,
    canConfirmCandidate, busy, stale, error, loadRevision, loadCandidate, selectStage,
    selectAction, confirmCandidate,
  }
})
