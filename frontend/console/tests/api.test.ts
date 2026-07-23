import { afterEach, describe, expect, it, vi } from 'vitest'

import { newIdempotencyKey } from '../src/api'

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
