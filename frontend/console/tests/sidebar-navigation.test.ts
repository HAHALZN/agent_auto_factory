import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ConversationSidebar from '../src/components/shell/ConversationSidebar.vue'

describe('prototype sidebar navigation', () => {
  it('emits the requested product section', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: {
        activeSection: 'chat',
        projects: [],
        agents: [],
        recentActivities: [],
      },
    })

    await wrapper.get('[data-section="templates"]').trigger('click')

    expect(wrapper.emitted('navigate')?.[0]).toEqual(['templates'])
  })
})
