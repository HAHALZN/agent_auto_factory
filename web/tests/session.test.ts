import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useSessionStore } from '../src/stores/session'

describe('memory-only session', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ access_token: 'not-stored', expires_in: 3600 }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      ),
    )
  })

  it('marks the session authenticated without browser persistence', async () => {
    const store = useSessionStore()
    await store.login()
    expect(store.authenticated).toBe(true)
    expect(store.subject).toBe('designer@example.test')
    expect('localStorage' in store).toBe(false)
    expect('sessionStorage' in store).toBe(false)
  })
})
