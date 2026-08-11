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
  const normalizedNodes = graph.nodes.map((node) => ({
    ...node,
    ref: node.ref ?? null,
    bindings: node.bindings ?? {},
    input_schema: node.input_schema ?? node.stage?.input_schema ?? {},
    output_schema: node.output_schema ?? node.stage?.output_schema ?? {},
    config: node.config ?? {},
  }))
  const normalizedEdges = graph.edges.map((edge) => ({ data_mapping: [], ...edge }))
  const cacheKey = JSON.stringify({ nodes: normalizedNodes.map((node) => node.id), edges: normalizedEdges.map((edge) => [edge.source, edge.target]) })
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
      children: normalizedNodes.map((node) => ({ id: node.id, width: ['start', 'end', 'START', 'END'].includes(node.kind) ? 136 : 188, height: 78 })),
      edges: normalizedEdges.map((edge) => ({ id: edge.id, sources: [edge.source], targets: [edge.target] })),
    })).then((result) => Object.fromEntries((result.children ?? []).map((node) => [node.id, { x: node.x ?? 0, y: node.y ?? 0 }])))
    layoutCache.set(cacheKey, pending)
  }
  const positions = await pending
  return {
    nodes: normalizedNodes.map((node) => ({
      id: node.id,
      type: 'workflow',
      position: positions[node.id] ?? { x: 0, y: 0 },
      data: { node, title: displayName(node), subtitle: node.stage?.execution_policy.mode ?? (node.ref ? `${node.ref.id}@${node.ref.version}` : node.kind), runtime: null },
    })),
    edges: normalizedEdges.map((edge) => ({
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
  if (node.kind === 'start' || node.kind === 'START') return '开始'
  if (node.kind === 'end' || node.kind === 'END') return '结束'
  if (node.kind === 'business_stage' || node.kind === 'BUSINESS_STAGE') return node.stage?.name ?? node.id
  return node.ref?.id ?? node.id
}

function edgeLabel(edge: WorkflowEdgeV2): string | undefined {
  if (edge.control.route) return edge.control.route
  if (edge.control.default) return '默认'
  if (!['success', 'SUCCESS'].includes(edge.control.type)) return edge.control.type
  return undefined
}
