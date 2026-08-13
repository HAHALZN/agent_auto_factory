import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ConversationSidebar from '../src/components/shell/ConversationSidebar.vue'

describe('V5 sidebar navigation', () => {
  it('exposes only the workflow and human task product sections', async () => {
    const wrapper = mount(ConversationSidebar, {
      props: { activeSection: 'v5-workflows' },
    })

    expect(wrapper.find('[data-section="templates"]').exists()).toBe(false)
    await wrapper.get('[data-section="human-tasks"]').trigger('click')

    expect(wrapper.emitted('navigate')?.[0]).toEqual(['human-tasks'])
  })
})
