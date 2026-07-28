import { describe, expect, it } from 'vitest'

import { nodeEditability } from '../src/node-editability'
import type {
  CapabilityManifest,
  SolutionManifest,
} from '../src/types'

describe('node editability', () => {
  it('distinguishes open configuration from structural and deletion constraints', () => {
    const manifest: SolutionManifest = {
      id: 'paper',
      version: '1.0.0',
      entrypoints: [{ name: 'main', start_nodes: ['ingest'] }],
      edges: [
        { source: 'ingest', target: 'analyze' },
        { source: 'analyze', target: 'export' },
      ],
      nodes: [
        {
          id: 'ingest',
          capability: { id: 'paper.normalize', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
        {
          id: 'analyze',
          capability: { id: 'paper.section-analyze', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
        {
          id: 'export',
          capability: { id: 'paper.export', version: '1.0.0' },
          timeout_seconds: 120,
          config: {},
        },
      ],
    }
    const capabilities: CapabilityManifest[] = [
      {
        id: 'paper.normalize',
        version: '1.0.0',
        kind: 'tool',
        display_name: 'ingest',
        description: '',
        tags: [],
        requires: ['paper_source'],
        provides: ['paper_chunks'],
        customer_overridable_fields: ['/output_language'],
      },
      {
        id: 'paper.section-analyze',
        version: '1.0.0',
        kind: 'agent',
        display_name: 'analyze',
        description: '',
        tags: [],
        requires: ['paper_chunks'],
        provides: ['section_analyses'],
        customer_overridable_fields: ['/analysis_depth'],
      },
      {
        id: 'paper.export',
        version: '1.0.0',
        kind: 'tool',
        display_name: 'export',
        description: '',
        tags: [],
        requires: ['section_analyses'],
        provides: ['result'],
      },
    ]

    const ingest = nodeEditability(manifest.nodes[0]!, manifest, capabilities)
    const analyze = nodeEditability(manifest.nodes[1]!, manifest, capabilities)
    const output = nodeEditability(manifest.nodes[2]!, manifest, capabilities)

    expect(ingest.canConfigure).toBe(true)
    expect(ingest.canEditStructure).toBe(false)
    expect(ingest.canDeleteDirectly).toBe(false)
    expect(analyze.canConfigure).toBe(true)
    expect(analyze.canEditStructure).toBe(true)
    expect(analyze.canDeleteDirectly).toBe(false)
    expect(output.canConfigure).toBe(false)
    expect(output.canEditStructure).toBe(false)
    expect(output.canDeleteDirectly).toBe(false)
  })
})
