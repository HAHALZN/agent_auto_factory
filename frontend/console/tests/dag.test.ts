import { shallowMount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ManifestDag from '../src/components/ManifestDag.vue'

describe('ManifestDag', () => {
  it('emits a constrained timeout edit instead of mutating the manifest', async () => {
    const manifest = {
      id: 'test.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'start' }],
      edges: [],
      nodes: [
        {
          id: 'compose',
          capability: { id: 'response.compose', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
    }
    const wrapper = shallowMount(ManifestDag, { props: { manifest } })
    await wrapper.get('input[type="number"]').setValue(90)
    expect(wrapper.emitted('timeout')?.[0]).toEqual([0, 90])
    expect(manifest.nodes[0]?.timeout_seconds).toBe(120)
  })
})
