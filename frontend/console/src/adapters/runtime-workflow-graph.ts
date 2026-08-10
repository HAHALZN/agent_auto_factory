import type { Edge, Node } from '@vue-flow/core'

import type { EdgeRuntimeState, NodeRuntimeAggregate, WorkflowDraftV2, WorkflowEdgeV2, WorkflowNodeV2 } from '../types'

export interface RuntimeWorkflowNodeData {
  node: WorkflowNodeV2
  title: string
  subtitle: string
  runtime: NodeRuntimeAggregate | null
}

export interface RuntimeWorkflowEdgeData {
  edge: WorkflowEdgeV2
  runtime: EdgeRuntimeState | null
}

export interface RuntimeWorkflowFlow {
  nodes: Node<RuntimeWorkflowNodeData>[]
  edges: Edge<RuntimeWorkflowEdgeData>[]
}

const elk = import('elkjs/lib/elk.bundled.js').then(({ default: ELK }) => new ELK())
const layoutCache = new Map<string, Promise<Record<string, { x: number; y: number }>>>()

export async function layoutWorkflowGraph(graph: WorkflowDraftV2['graph']): Promise<RuntimeWorkflowFlow> {
  const cacheKey = JSON.stringify({ nodes: graph.nodes.map((node) => node.id), edges: graph.edges.map((edge) => [edge.source, edge.target]) })
  let pending = layoutCache.get(cacheKey)
  if (!pending) {
    pending = elk.then((engine) => engine.layout({
      id: graph.id,
      layoutOptions: {
        'elk.algorithm': 'layered',
        'elk.direction': 'RIGHT',
        'elk.spacing.nodeNode': '56',
        'elk.layered.spacing.nodeNodeBetweenLayers': '90',
        'elk.layered.cycleBreaking.strategy': 'GREEDY',
      },
      children: graph.nodes.map((node) => ({ id: node.id, width: node.kind === 'start' || node.kind === 'end' ? 136 : 188, height: 78 })),
      edges: graph.edges.map((edge) => ({ id: edge.id, sources: [edge.source], targets: [edge.target] })),
    })).then((result) => Object.fromEntries((result.children ?? []).map((node) => [node.id, { x: node.x ?? 0, y: node.y ?? 0 }])))
    layoutCache.set(cacheKey, pending)
  }
  const positions = await pending
  return {
    nodes: graph.nodes.map((node) => ({
      id: node.id,
      type: 'workflow',
      position: positions[node.id] ?? { x: 0, y: 0 },
      data: { node, title: displayName(node), subtitle: node.ref ? `${node.ref.id}@${node.ref.version}` : node.kind, runtime: null },
    })),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: edgeLabel(edge),
      type: 'smoothstep',
      data: { edge, runtime: null },
    })),
  }
}

function displayName(node: WorkflowNodeV2): string {
  const localized = node.metadata.display_name
  if (typeof localized === 'string' && localized.trim()) return localized
  if (node.kind === 'start') return '开始'
  if (node.kind === 'end') return '结束'
  return node.ref?.id ?? node.id
}

function edgeLabel(edge: WorkflowEdgeV2): string | undefined {
  if (edge.control.route) return edge.control.route
  if (edge.control.default) return '默认'
  if (edge.control.type !== 'success') return edge.control.type
  return undefined
}
