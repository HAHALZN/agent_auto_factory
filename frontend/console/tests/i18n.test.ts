import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import LocaleSwitcher from '../src/components/shell/LocaleSwitcher.vue'

describe('frontend internationalization', () => {
  it('uses Simplified Chinese by default', () => {
    const wrapper = mount(LocaleSwitcher)

    expect(wrapper.get('select').element.value).toBe('zh-CN')
    expect(wrapper.text()).toContain('界面语言')
    expect(document.documentElement.lang).toBe('zh-CN')
  })

  it('switches to English and persists the preference', async () => {
    const wrapper = mount(LocaleSwitcher)

    await wrapper.get('select').setValue('en-US')

    expect(wrapper.text()).toContain('Interface language')
    expect(window.localStorage.getItem('agent-auto-factory.locale')).toBe('en-US')
    expect(document.documentElement.lang).toBe('en-US')
  })
})
