import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { useMockAssetsStore } from '../src/stores/mock-assets'

describe('mock asset isolation', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('never treats demo agents as executable V2 assets', () => {
    const store = useMockAssetsStore()

    expect(store.agents.every((agent) => agent.source === 'mock')).toBe(true)
    expect(store.canExecute(store.agents[0]?.id ?? '')).toBe(false)
  })

  it('accepts only explicit V2 projections as executable assets', () => {
    const store = useMockAssetsStore()
    store.addV2Projection({
      id: 'session-1',
      source: 'v2',
      name: '真实 Agent',
      description: '来自真实 V2 会话',
      projectId: 'v2-workspace',
      projectName: '当前工作区',
      version: 'v1.0.0',
      status: 'draft',
      appStatus: '待发布',
      updatedAt: '刚刚',
    })

    expect(store.canExecute('session-1')).toBe(true)
    expect(store.agents[0]?.source).toBe('v2')
  })
})
