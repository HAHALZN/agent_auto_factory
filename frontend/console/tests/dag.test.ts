import { shallowMount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ManifestDag from '../src/components/ManifestDag.vue'

describe('ManifestDag', () => {
  it('keeps execution timeout settings out of the business canvas', () => {
    const manifest = {
      id: 'test.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'start' }],
      edges: [],
      nodes: [
        {
          id: 'compose',
          capability: { id: 'evaluation.schema-validity', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
    }
    const wrapper = shallowMount(ManifestDag, { props: { manifest } })
    expect(wrapper.find('input[type="number"]').exists()).toBe(false)
    expect(manifest.nodes[0]?.timeout_seconds).toBe(120)
  })

  it('marks Agent nodes and supports additive selection', async () => {
    const manifest = {
      id: 'agent.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'main', start_nodes: ['risk_agent'] }],
      edges: [{ source: 'risk_agent', target: 'review_agent' }],
      nodes: [
        {
          id: 'risk_agent',
          capability: { id: 'control.dynamic-agent', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
        {
          id: 'review_agent',
          capability: { id: 'review.agent', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
    }
    const capabilities = [
      {
        id: 'control.dynamic-agent',
        version: '1.0.0',
        kind: 'agent' as const,
        display_name: 'Dynamic Agent',
        description: '',
        tags: [],
        requires: [],
        provides: [],
      },
      {
        id: 'review.agent',
        version: '1.0.0',
        kind: 'agent' as const,
        display_name: 'Review Agent',
        description: '',
        tags: [],
        requires: [],
        provides: [],
      },
    ]
    const wrapper = shallowMount(ManifestDag, {
      props: { manifest, capabilities },
    })
    const flow = wrapper.findComponent({ name: 'VueFlow' })
    const renderedNodes = flow.props('nodes') as Array<{
      id: string
      data: { isAgent: boolean }
    }>
    expect(renderedNodes.every((node) => node.data.isAgent)).toBe(true)

    flow.vm.$emit('node-click', {
      node: { id: 'risk_agent', data: {} },
      event: new MouseEvent('click'),
    })
    flow.vm.$emit('node-click', {
      node: { id: 'review_agent', data: {} },
      event: new MouseEvent('click', { shiftKey: true }),
    })
    await wrapper.vm.$nextTick()

    expect(wrapper.emitted('selection')?.at(-1)?.[0]).toEqual([
      'risk_agent',
      'review_agent',
    ])
  })

  it('requests smart analysis instead of immediately queuing a node removal', async () => {
    const manifest = {
      id: 'paper.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'main', start_nodes: ['section'] }],
      edges: [{ source: 'section', target: 'knowledge' }],
      nodes: [
        {
          id: 'section',
          capability: { id: 'paper.section-analyze', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
        {
          id: 'knowledge',
          capability: { id: 'paper.knowledge-build', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
    }
    const wrapper = shallowMount(ManifestDag, { props: { manifest } })
    const flow = wrapper.findComponent({ name: 'VueFlow' })

    flow.vm.$emit('nodes-delete', [{ id: 'knowledge', data: {} }])
    await wrapper.vm.$nextTick()

    expect(wrapper.emitted('deleteRequest')?.at(-1)?.[0]).toEqual(['knowledge'])
    expect(wrapper.emitted('commands')).toBeUndefined()
  })
})
