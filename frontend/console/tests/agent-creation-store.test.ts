import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAgentCreationStore } from '../src/stores/agent-creation'
import type { AgentSessionViewV2 } from '../src/types'

const readySession: AgentSessionViewV2 = {
  id: 'session-1',
  workspace_id: 'workspace-1',
  phase: 'SOLUTION_REVIEW',
  messages: [],
  requirement_context: { session_id: 'session-1', revision: 1, facts: [] },
  understanding: {},
  solution: null,
  pending_decision: null,
  draft: null,
  sandbox_run: null,
  release: null,
  events: [],
}

function streamResponse(frames: string): Response {
  const encoder = new TextEncoder()
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(frames))
      controller.close()
    },
  }), { status: 200, headers: { 'content-type': 'text/event-stream' } })
}

describe('V2 agent creation store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.stubGlobal('crypto', { randomUUID: () => '11111111-2222-4333-8444-555555555555' })
  })

  it('commits the server session only when the stream completes', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(
      'event: session.status\ndata: {"stage":"planning","label":"正在规划"}\n\n' +
      'event: assistant.delta\ndata: {"message_id":"a1","delta":"计划"}\n\n' +
      `event: session.completed\ndata: ${JSON.stringify({ session: readySession })}\n\n`,
    )))
    const store = useAgentCreationStore()

    await store.sendMessage('创建文献助手')

    expect(store.session).toEqual(readySession)
    expect(store.streamingReply).toBe('')
    expect(store.streamingStage).toBe('')
    expect(store.retryEnvelope).toBeNull()
  })

  it('keeps the submitted message and retry envelope after an SSE failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const store = useAgentCreationStore()

    await store.sendMessage('创建文献助手')

    expect(store.composerDraft).toBe('创建文献助手')
    expect(store.retryEnvelope?.message).toBe('创建文献助手')
    expect(store.error).toBe('offline')
  })

  it('does not clear text typed while a submitted turn is running', async () => {
    let completeRequest: ((response: Response) => void) | undefined
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise<Response>((resolve) => {
      completeRequest = resolve
    })))
    const store = useAgentCreationStore()
    const request = store.sendMessage('创建文献助手')
    store.composerDraft = '补充：每周运行'

    completeRequest?.(streamResponse(
      `event: session.completed\ndata: ${JSON.stringify({ session: readySession })}\n\n`,
    ))
    await request

    expect(store.composerDraft).toBe('补充：每周运行')
  })
})
