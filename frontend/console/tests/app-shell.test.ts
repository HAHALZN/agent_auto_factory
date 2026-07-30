import { mount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../src/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../src/api')>()
  return { ...original, post: vi.fn().mockResolvedValue({ access_token: 'test' }) }
})

import App from '../src/App.vue'

describe('prototype V2 app shell', () => {
  it('starts on the real creation conversation and keeps mock asset navigation', async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } })
    await flushPromises()

    expect(wrapper.get('[data-page="chat"]').text()).toContain('今天想创建什么？')
    await wrapper.get('[data-section="capabilities"]').trigger('click')
    expect(wrapper.get('[data-page="capabilities"]').text()).toContain('演示数据')
  })
})
