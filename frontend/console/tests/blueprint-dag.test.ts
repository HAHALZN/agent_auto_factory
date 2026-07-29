import { shallowMount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import BlueprintDag from '../src/components/BlueprintDag.vue'

const blueprint = {
  schema_version: 'solution.blueprint.v1' as const,
  id: 'paper.blueprint',
  version: '1.0.0',
  name: '论文处理',
  description: '',
  required_inputs: ['message'],
  required_outputs: ['result'],
  blocks: [
    {
      id: 'acquisition',
      display_name: '文献获取',
      goal: '下载论文',
      description: '',
      required_inputs: ['message'],
      required_outputs: ['artifact_payload'],
      capability_scope: ['literature.fulltext-resolve'],
      status: 'UNCONFIGURED' as const,
      child_graph_revision: null,
    },
    {
      id: 'analysis',
      display_name: '论文分析',
      goal: '分析论文',
      description: '',
      required_inputs: ['artifact_payload'],
      required_outputs: ['result'],
      capability_scope: ['paper.normalize'],
      status: 'DRAFT' as const,
      child_graph_revision: 1,
    },
  ],
  edges: [{ source: 'acquisition', target: 'analysis', kind: 'serial' as const }],
  and_joins: [],
}

describe('BlueprintDag', () => {
  it('renders parent statuses and enters a block only on double click', async () => {
    const wrapper = shallowMount(BlueprintDag, {
      props: { blueprint, selectedBlockId: 'acquisition' },
    })
    const flow = wrapper.findComponent({ name: 'VueFlow' })
    const rendered = flow.props('nodes') as Array<{
      id: string
      class: string[]
      position: { x: number; y: number }
      data: {
        block: (typeof blueprint.blocks)[number]
        statusIcon: string
        statusLabel: string
      }
    }>

    expect(rendered.find((node) => node.id === 'analysis')?.class).toContain('status-draft')
    expect(rendered.find((node) => node.id === 'acquisition')?.class).toContain('selected')
    expect(rendered.find((node) => node.id === 'acquisition')?.data.statusIcon).toBe('○')
    expect(rendered.find((node) => node.id === 'analysis')?.data.statusLabel).toBe('细化中')
    expect(
      (rendered.find((node) => node.id === 'analysis')?.position.y ?? 0)
      - (rendered.find((node) => node.id === 'acquisition')?.position.y ?? 0),
    ).toBeGreaterThanOrEqual(280)

    const renderedEdges = flow.props('edges') as Array<{ markerEnd?: string }>
    expect(renderedEdges[0]?.markerEnd).toBeTruthy()

    const event = { node: rendered[0], event: new MouseEvent('dblclick') }
    flow.vm.$emit('node-click', event)
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('select')?.[0]?.[0]).toEqual(blueprint.blocks[0])
    expect(wrapper.emitted('enter')).toBeUndefined()

    flow.vm.$emit('node-double-click', event)
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('enter')?.[0]?.[0]).toEqual(blueprint.blocks[0])
  })

  it('keeps locked blocks selectable but prevents entering them', async () => {
    const wrapper = shallowMount(BlueprintDag, {
      props: {
        blueprint,
        blockAccess: [
          {
            block_id: 'acquisition',
            state: 'AVAILABLE',
            allowed: true,
            blocked_by: [],
            reason: '可以进入',
          },
          {
            block_id: 'analysis',
            state: 'LOCKED',
            allowed: false,
            blocked_by: ['acquisition'],
            reason: '请先完成并确认前置业务块：文献获取',
          },
        ],
      },
    })
    const flow = wrapper.findComponent({ name: 'VueFlow' })
    const rendered = flow.props('nodes') as Array<{
      id: string
      class: string
      draggable: boolean
      data: { block: (typeof blueprint.blocks)[number] }
    }>
    const locked = rendered.find((node) => node.id === 'analysis')!
    const event = { node: locked, event: new MouseEvent('dblclick') }

    expect(locked.class).toContain('access-locked')
    expect(locked.draggable).toBe(false)
    flow.vm.$emit('node-click', event)
    flow.vm.$emit('node-double-click', event)
    await wrapper.vm.$nextTick()

    expect(wrapper.emitted('select')?.[0]?.[0]).toEqual(blueprint.blocks[1])
    expect(wrapper.emitted('enter')).toBeUndefined()
  })
})
