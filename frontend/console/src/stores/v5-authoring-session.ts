import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { HttpV5ConsoleApi } from '../v5/api'
import type {
  AuthoringMessage,
  AuthoringSessionView,
  AuthoringTurnView,
  CreateAuthoringSessionRequest,
  WorkflowCandidateView,
  WorkflowRevision,
} from '../v5/contracts'

const client = new HttpV5ConsoleApi()

export const useV5AuthoringSessionStore = defineStore('v5-authoring-session', () => {
  const session = ref<AuthoringSessionView | null>(null)
  const messages = ref<AuthoringMessage[]>([])
  const turn = ref<AuthoringTurnView | null>(null)
  const candidate = ref<WorkflowCandidateView | null>(null)
  const revision = ref<WorkflowRevision | null>(null)
  const busy = ref(false)
  const error = ref('')
  const stale = ref(false)

  const canConfirmCandidate = computed(() => Boolean(
    candidate.value
      && candidate.value.validation_report.schema_valid
      && candidate.value.validation_report.semantic_valid
      && !candidate.value.validation_report.issues?.some((item) => item.severity === 'ERROR')
      && !stale.value,
  ))

  async function start(request: CreateAuthoringSessionRequest): Promise<void> {
    await run(async () => {
      session.value = await client.createAuthoringSession(request)
      messages.value = []
      turn.value = null
      candidate.value = null
      revision.value = null
      stale.value = false
    }, '创建 Authoring Session 失败')
  }

  async function close(): Promise<void> {
    if (!session.value) return
    await run(async () => {
      session.value = await client.closeAuthoringSession(session.value!.session.id)
      stale.value = false
    }, '关闭 Authoring Session 失败')
  }

  async function send(text: string): Promise<void> {
    if (!session.value) return
    await run(async () => {
      const view = await client.createAuthoringTurn(session.value!.session.id, { user_text: text })
      turn.value = view
      session.value = { session: view.session, candidate_links: session.value?.candidate_links ?? [] }
      messages.value = view.messages
      stale.value = view.turn.state === 'FAILED' && view.turn.error_code === 'STALE_REVISION'
      if (view.candidate) {
        candidate.value = view.candidate
        revision.value = null
      } else if (view.candidate_link?.status === 'CONFIRMED' && view.session.workflow_id) {
        revision.value = await client.getRevision(view.session.workflow_id, view.session.base_revision ?? 1)
        candidate.value = null
      }
    }, '生成对话回复失败', true)
  }

  async function confirm(): Promise<void> {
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

  async function resume(sessionId: string): Promise<void> {
    await run(async () => {
      session.value = await client.getAuthoringSession(sessionId)
      const page = await client.listAuthoringMessages(sessionId)
      messages.value = page.messages
      turn.value = null
      candidate.value = null
      stale.value = false
    }, '恢复 Authoring Session 失败')
  }

  async function run(operation: () => Promise<void>, fallback: string, markStale = false): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      if (markStale && typeof cause === 'object' && cause !== null && 'status' in cause && cause.status === 409) {
        stale.value = true
        error.value = '工作流基础已推进（STALE_REVISION），请重新发起会话'
      } else {
        error.value = cause instanceof Error ? cause.message : fallback
      }
      throw cause
    } finally {
      busy.value = false
    }
  }

  return {
    session, messages, turn, candidate, revision, busy, error, stale, canConfirmCandidate,
    start, close, send, confirm, resume,
  }
})
