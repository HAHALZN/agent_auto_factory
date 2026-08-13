import { mount, flushPromises } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../src/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../src/api')>()
  return { ...original, post: vi.fn().mockResolvedValue({ access_token: 'test' }) }
})

import App from '../src/App.vue'

describe('V5 product shell', () => {
  it('starts on Workflow V5 and navigates to the V5 task center', async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } })
    await flushPromises()

    expect(wrapper.get('[data-page="v5-workflow"]').text()).toContain('V5 Workflow Console')
    expect(wrapper.find('[data-section="capabilities"]').exists()).toBe(false)
    await wrapper.get('[data-section="human-tasks"]').trigger('click')
    expect(wrapper.get('[data-page="human-tasks"]').text()).toContain('人工任务池')
  })
})
