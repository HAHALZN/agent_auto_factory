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
      data: { isAgent?: boolean; isBoundary?: boolean }
    }>
    expect(
      renderedNodes
        .filter((node) => !node.data.isBoundary)
        .every((node) => node.data.isAgent),
    ).toBe(true)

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

  it('shows every atomic node when a child flow uses flat group mode', () => {
    const manifest = {
      id: 'child-flow.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'main', start_nodes: ['extract'] }],
      edges: [{ source: 'extract', target: 'inspect' }],
      nodes: [
        {
          id: 'extract',
          capability: { id: 'document.extract', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
        {
          id: 'inspect',
          capability: { id: 'artifact.inspect', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
      business_blocks: [
        {
          id: 'document_preparation',
          display_name: 'Document preparation',
          goal: 'Prepare the document',
          description: '',
          node_ids: ['extract', 'inspect'],
          execution_mode: 'static' as const,
          customer_configurable: false,
        },
      ],
    }
    const wrapper = shallowMount(ManifestDag, {
      props: { manifest, flattenGroups: true },
    })
    const flow = wrapper.findComponent({ name: 'VueFlow' })
    const renderedNodes = flow.props('nodes') as Array<{ id: string; data: { isFoldGroup?: boolean } }>

    expect(renderedNodes.some((node) => node.id === 'extract')).toBe(true)
    expect(renderedNodes.some((node) => node.id === 'inspect')).toBe(true)
    expect(renderedNodes.some((node) => node.data.isFoldGroup)).toBe(false)
  })

  it('renders next-node candidates as movable but non-editable ghost previews at suggested positions', async () => {
    const manifest = {
      id: 'document-preparation.solution',
      version: '1.0.0',
      entrypoints: [{ name: 'main', start_nodes: ['artifact_bind'] }],
      edges: [],
      nodes: [
        {
          id: 'artifact_bind',
          capability: { id: 'artifact.bind', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
      business_blocks: [],
    }
    const previewCandidates = [
      {
        candidate_id: 'candidate_artifact_inspect',
        capability: { id: 'artifact.inspect', version: '1.0.0' },
        display_name: '检查上传文件',
        placement: 'after' as const,
        greedy_score: 0.9,
        final_rank: 1,
        ranking_mode: 'greedy' as const,
        reason: '先检查文件，再进入内容解析。',
        requires: ['artifact_ref'],
        provides: ['artifact_profile'],
        covered_outputs: [],
        missing_dependencies: [],
        warnings: [],
      },
      {
        candidate_id: 'candidate_document_extract',
        capability: { id: 'document.extract', version: '1.0.0' },
        display_name: '解析文档内容',
        placement: 'after' as const,
        greedy_score: 0.8,
        final_rank: 2,
        ranking_mode: 'greedy' as const,
        reason: '提取正文。',
        requires: ['artifact_ref'],
        provides: ['document_content'],
        covered_outputs: [],
        missing_dependencies: [],
        warnings: [],
      },
    ]
    const wrapper = shallowMount(ManifestDag, {
      props: { manifest, previewCandidates, flattenGroups: true },
    })
    const flow = wrapper.findComponent({ name: 'VueFlow' })
    const renderedNodes = flow.props('nodes') as Array<{
      id: string
      draggable?: boolean
      deletable?: boolean
      position: { x: number; y: number }
      data: { isCandidatePreview?: boolean; rank?: number }
    }>
    const renderedEdges = flow.props('edges') as Array<{
      source: string
      target: string
      class?: string
    }>
    const ghosts = renderedNodes.filter((node) => node.data.isCandidatePreview)

    expect(ghosts).toHaveLength(2)
    expect(ghosts.map((node) => node.data.rank)).toEqual([1, 2])
    expect(ghosts.every((node) => node.draggable === true && node.deletable === false)).toBe(true)
    expect(
      renderedEdges.filter((edge) => edge.class === 'candidate-preview-edge'),
    ).toEqual(expect.arrayContaining([
      expect.objectContaining({
        source: 'artifact_bind',
        target: '__candidate_preview__candidate_artifact_inspect',
      }),
      expect.objectContaining({
        source: 'artifact_bind',
        target: '__candidate_preview__candidate_document_extract',
      }),
    ]))

    flow.vm.$emit('node-click', {
      node: ghosts[0],
      event: new MouseEvent('click'),
    })
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('selection')).toBeUndefined()

    ghosts[0]!.position = { x: 640, y: 360 }
    flow.vm.$emit('node-drag-stop')
    await wrapper.setProps({ previewCandidates: [...previewCandidates] })
    const repositionedNodes = flow.props('nodes') as Array<{
      id: string
      position: { x: number; y: number }
      data: { isCandidatePreview?: boolean }
    }>
    expect(
      repositionedNodes.find((node) => node.id === ghosts[0]!.id)?.position,
    ).toEqual({ x: 640, y: 360 })
  })
})
