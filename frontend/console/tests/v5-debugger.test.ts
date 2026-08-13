import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import debuggerEnvelope from '../../../contracts/fixtures/v5/foundation/runtime-debugger.v5.json'
import RuntimeDebugger from '../src/components/v5/RuntimeDebugger.vue'
import type { RuntimeDebuggerV5View } from '../src/v5/contracts'

describe('V5 Runtime Debugger', () => {
  it('renders the Snapshot-bound Action, checkpoint, and ordered event projection', () => {
    const debuggerView = debuggerEnvelope.debugger as unknown as RuntimeDebuggerV5View
    const wrapper = mount(RuntimeDebugger, { props: { debuggerView } })
    expect(wrapper.attributes('data-v5-runtime-debugger')).toBeDefined()
    expect(wrapper.text()).toContain('Action Executions')
    expect(wrapper.text()).toContain('Checkpoints')
    expect(wrapper.text()).toContain('Events')
    expect(wrapper.text()).not.toContain('catalog_candidates')
  })
})
