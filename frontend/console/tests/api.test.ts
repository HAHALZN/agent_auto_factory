import { afterEach, describe, expect, it, vi } from 'vitest'

import { consumeSseFrames, newIdempotencyKey } from '../src/api'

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

describe('consumeSseFrames', () => {
  it('keeps incomplete frames and parses completed generic stream events', () => {
    const events: Array<{ event_id: string; event_type: string }> = []
    const first = consumeSseFrames(
      'event: conversation.event\ndata: {"schema_version":"conversation-stream.event.v1",',
      (event) => events.push(event),
    )
    const remainder = consumeSseFrames(
      `${first}"event_id":"evt-1","seq":1,"event_type":"assistant.delta","occurred_at":"2026-01-01T00:00:00Z","correlation_id":null,"display":{"title":"助手","summary":null,"status":null,"node_id":null,"capability_id":null},"payload":{"delta":"你好"}}\n\n`,
      (event) => events.push(event),
    )

    expect(remainder).toBe('')
    expect(events.map(({ event_id, event_type }) => ({ event_id, event_type }))).toEqual([
      { event_id: 'evt-1', event_type: 'assistant.delta' },
    ])
  })
})
