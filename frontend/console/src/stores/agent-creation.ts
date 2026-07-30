import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api, newIdempotencyKey, post, postEventStream } from '../api'
import { mergeRunEvent } from '../adapters/runtime-events'
import type {
  AgentSessionStreamEventV2,
  AgentSessionViewV2,
  JsonObject,
  RequirementValueType,
  WorkflowRunEventV2,
  WorkflowRunV2,
} from '../types'

export interface RetryEnvelope {
  sessionId: string | null
  message: string
  messageId: string
  clientSessionId: string
}

export const useAgentCreationStore = defineStore('agent-creation', () => {
  const session = ref<AgentSessionViewV2 | null>(null)
  const composerDraft = ref('')
  const decisionDraft = ref('')
  const sandboxInput = ref('{}')
  const releaseVersion = ref('1.0.0')
  const productionInput = ref('{}')
  const humanDecision = ref('{}')
  const productionRun = ref<WorkflowRunV2 | null>(null)
  const busy = ref(false)
  const error = ref('')
  const pendingUserMessage = ref('')
  const streamingReply = ref('')
  const streamingStage = ref('')
  const retryEnvelope = ref<RetryEnvelope | null>(null)
  let turnAbortController: AbortController | null = null
  let runEventSource: EventSource | null = null

  const activeFacts = computed(() =>
    (session.value?.requirement_context.facts ?? []).filter((fact) =>
      ['confirmed', 'assumed'].includes(fact.status),
    ),
  )

  async function sendMessage(rawMessage: string): Promise<void> {
    const message = rawMessage.trim()
    if (!message || busy.value) return
    const currentSessionId = session.value?.id ?? null
    const previous = retryEnvelope.value
    const retrying = previous?.message === message && previous.sessionId === currentSessionId
    const envelope: RetryEnvelope = retrying
      ? previous
      : {
          sessionId: currentSessionId,
          message,
          messageId: newIdempotencyKey(),
          clientSessionId: newIdempotencyKey(),
        }
    retryEnvelope.value = envelope
    if (composerDraft.value.trim() === message) composerDraft.value = ''
    busy.value = true
    error.value = ''
    pendingUserMessage.value = message
    streamingReply.value = ''
    streamingStage.value = '正在连接规划服务'
    turnAbortController = new AbortController()
    let completed = false
    let streamError = ''
    try {
      await postEventStream<AgentSessionStreamEventV2>(
        '/control/api/v2/agent-session-turn-streams',
        {
          session_id: currentSessionId,
          message,
          message_id: envelope.messageId,
          client_session_id: envelope.clientSessionId,
        },
        ({ event, data }) => {
          if (event === 'session.status' && 'label' in data) {
            streamingStage.value = data.label
          } else if (event === 'assistant.delta' && 'delta' in data) {
            streamingStage.value = ''
            streamingReply.value += data.delta
          } else if (event === 'session.completed' && 'session' in data) {
            session.value = data.session
            completed = true
          } else if (event === 'session.error' && 'detail' in data) {
            streamError = data.detail
          }
        },
        turnAbortController.signal,
      )
      if (streamError) throw new Error(streamError)
      if (!completed) throw new Error('流式响应未正常完成')
      retryEnvelope.value = null
    } catch (cause) {
      if (!composerDraft.value.trim()) composerDraft.value = message
      error.value = cause instanceof Error && cause.name === 'AbortError'
        ? '已停止本轮分析'
        : cause instanceof Error ? cause.message : '请求失败'
    } finally {
      pendingUserMessage.value = ''
      streamingReply.value = ''
      streamingStage.value = ''
      busy.value = false
      turnAbortController = null
    }
  }

  function stopTurn(): void {
    turnAbortController?.abort()
  }

  async function submitDecision(value?: unknown): Promise<void> {
    const current = session.value
    if (!current?.pending_decision || busy.value) return
    const decision = current.pending_decision
    const parsed = value === undefined
      ? parseDecisionValue(decision.fact_key, decisionDraft.value)
      : value
    await withBusy('提交确认失败', async () => {
      session.value = await post<AgentSessionViewV2>(
        `/control/api/v2/agent-sessions/${current.id}/decisions`,
        {
          decision_id: decision.id,
          fact_key: decision.fact_key,
          value: parsed,
          value_type: decisionValueType(parsed),
        },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
      decisionDraft.value = ''
    })
  }

  async function confirmPlan(): Promise<void> {
    const current = session.value
    if (!current?.solution || busy.value) return
    await withBusy('方案确认失败', async () => {
      session.value = await post<AgentSessionViewV2>(
        `/control/api/v2/agent-sessions/${current.id}/solution/confirm`,
        {
          solution_id: current.solution?.id,
          requirement_revision: current.requirement_context.revision,
        },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
    })
  }

  async function refreshSession(): Promise<void> {
    if (!session.value) return
    try {
      session.value = await api<AgentSessionViewV2>(
        `/control/api/v2/agent-sessions/${session.value.id}`,
      )
    } catch (cause) {
      error.value = errorMessage(cause, '读取会话失败')
    }
  }

  async function runSandbox(input: string = sandboxInput.value): Promise<void> {
    const current = session.value
    if (!current?.draft || busy.value) return
    await withBusy('沙箱测试失败', async () => {
      const parsed = parseJsonObject(input, '沙箱输入必须是 JSON 对象')
      session.value = await post<AgentSessionViewV2>(
        `/control/api/v2/workflow-drafts/${current.draft?.id}/sandbox-runs`,
        { input: parsed, mode: 'contract_mock' },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
    })
  }

  async function release(version: string = releaseVersion.value): Promise<void> {
    const current = session.value
    if (!current?.draft || current.phase !== 'READY_TO_RELEASE' || busy.value) return
    await withBusy('发布失败', async () => {
      session.value = await post<AgentSessionViewV2>(
        `/control/api/v2/workflow-drafts/${current.draft?.id}/releases`,
        { version },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
    })
  }

  async function startRun(input: string = productionInput.value): Promise<void> {
    const current = session.value
    if (!current?.release || busy.value) return
    await withBusy('运行启动失败', async () => {
      const parsed = parseJsonObject(input, '运行输入必须是 JSON 对象')
      productionRun.value = await post<WorkflowRunV2>(
        `/control/api/v2/workflow-releases/${current.release?.id}/runs`,
        { input: parsed, entrypoint_id: 'main' },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
      connectRunEvents(productionRun.value)
    })
  }

  async function resumeRun(payload: string = humanDecision.value): Promise<void> {
    const run = productionRun.value
    if (!run?.waiting_node_id || busy.value) return
    await withBusy('恢复运行失败', async () => {
      const decision = parseJsonObject(payload, '人工确认内容必须是 JSON 对象')
      productionRun.value = await post<WorkflowRunV2>(
        `/control/api/v2/runs/${run.id}/resume`,
        { node_id: run.waiting_node_id, decision },
        { 'Idempotency-Key': newIdempotencyKey() },
      )
      connectRunEvents(productionRun.value)
    })
  }

  function connectRunEvents(run: WorkflowRunV2): void {
    if (typeof EventSource === 'undefined') return
    runEventSource?.close()
    const cursor = run.events.at(-1)?.sequence ?? 0
    const source = new EventSource(
      `/control/api/v2/runs/${run.id}/events?after_sequence=${cursor}`,
      { withCredentials: true },
    )
    runEventSource = source
    source.addEventListener('workflow.run', (raw) => {
      const event = JSON.parse((raw as MessageEvent<string>).data) as WorkflowRunEventV2
      if (!productionRun.value || productionRun.value.id !== event.run_id) return
      productionRun.value = mergeRunEvent(productionRun.value, event)
    })
    source.addEventListener('stream.completed', () => {
      source.close()
      void refreshProductionRun(run.id)
    })
  }

  async function refreshProductionRun(runId: string): Promise<void> {
    try {
      productionRun.value = await api<WorkflowRunV2>(`/control/api/v2/runs/${runId}`)
    } catch (cause) {
      error.value = errorMessage(cause, '读取运行结果失败')
    }
  }

  function dispose(): void {
    turnAbortController?.abort()
    runEventSource?.close()
  }

  function resetSession(): void {
    dispose()
    session.value = null
    composerDraft.value = ''
    decisionDraft.value = ''
    sandboxInput.value = '{}'
    releaseVersion.value = '1.0.0'
    productionInput.value = '{}'
    humanDecision.value = '{}'
    productionRun.value = null
    busy.value = false
    error.value = ''
    pendingUserMessage.value = ''
    streamingReply.value = ''
    streamingStage.value = ''
    retryEnvelope.value = null
  }

  async function withBusy(fallback: string, operation: () => Promise<void>): Promise<void> {
    busy.value = true
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      error.value = errorMessage(cause, fallback)
    } finally {
      busy.value = false
    }
  }

  return {
    session,
    composerDraft,
    decisionDraft,
    sandboxInput,
    releaseVersion,
    productionInput,
    humanDecision,
    productionRun,
    busy,
    error,
    pendingUserMessage,
    streamingReply,
    streamingStage,
    retryEnvelope,
    activeFacts,
    sendMessage,
    stopTurn,
    submitDecision,
    confirmPlan,
    refreshSession,
    runSandbox,
    release,
    startRun,
    resumeRun,
    refreshProductionRun,
    dispose,
    resetSession,
  }
})

function parseDecisionValue(factKey: string, raw: string): unknown {
  if (factKey === 'output.fields' || raw.includes(',') || raw.includes('，')) {
    return raw.split(/[,，]/).map((item) => item.trim()).filter(Boolean)
  }
  return raw.trim()
}

function decisionValueType(value: unknown): RequirementValueType {
  if (Array.isArray(value)) return 'string_list'
  if (typeof value === 'boolean') return 'boolean'
  if (typeof value === 'number') return 'number'
  if (value !== null && typeof value === 'object') return 'object'
  return 'string'
}

function parseJsonObject(raw: string, errorText: string): JsonObject {
  const value = JSON.parse(raw) as unknown
  if (value === null || Array.isArray(value) || typeof value !== 'object') {
    throw new Error(errorText)
  }
  return value as JsonObject
}

function errorMessage(cause: unknown, fallback: string): string {
  return cause instanceof Error ? cause.message : fallback
}
