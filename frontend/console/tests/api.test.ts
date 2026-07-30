import { afterEach, describe, expect, it, vi } from 'vitest'

import { api, ApiError, newIdempotencyKey, postEventStream } from '../src/api'

describe('newIdempotencyKey', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('uses the native randomUUID implementation when available', () => {
    vi.stubGlobal('crypto', {
      randomUUID: () => '11111111-2222-4333-8444-555555555555',
    })

    expect(newIdempotencyKey()).toBe('11111111-2222-4333-8444-555555555555')
  })

  it('creates a UUID v4 with getRandomValues in an insecure context', () => {
    vi.stubGlobal('crypto', {
      getRandomValues: (bytes: Uint8Array) => {
        bytes.fill(0xab)
        return bytes
      },
    })

    expect(newIdempotencyKey()).toBe('abababab-abab-4bab-abab-abababababab')
  })
})

describe('api', () => {
  it('uses cookie credentials and exposes server errors', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'denied' }), {
        status: 403,
        headers: { 'content-type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(api('/control/api/v2/agent-sessions/session-1')).rejects.toEqual(
      new ApiError(403, 'denied'),
    )
    expect(fetchMock).toHaveBeenCalledWith(
      '/control/api/v2/agent-sessions/session-1',
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('parses named SSE events split across network chunks', async () => {
    const encoder = new TextEncoder()
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: session.status\ndata: {"stage":"planning",'))
        controller.enqueue(encoder.encode('"label":"正在规划"}\n\nevent: assistant.delta\n'))
        controller.enqueue(encoder.encode('data: {"message_id":"a1","delta":"方案"}\n\n'))
        controller.close()
      },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { status: 200 })))
    const events: Array<{ event: string; data: unknown }> = []

    await postEventStream('/control/api/v2/agent-session-turn-streams', { message: '创建流程' }, (event) => {
      events.push(event)
    })

    expect(events).toEqual([
      {
        event: 'session.status',
        data: { stage: 'planning', label: '正在规划' },
      },
      {
        event: 'assistant.delta',
        data: { message_id: 'a1', delta: '方案' },
      },
    ])
  })
})
