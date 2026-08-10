import type { Edge, Node } from '@vue-flow/core'

import type { WorkflowDraftV2, WorkflowNodeV2 } from '../types'
import type { NodeRuntimeAggregate } from '../types'

export interface WorkflowNodeData {
  node: WorkflowNodeV2
  title: string
  subtitle: string
  runtime: NodeRuntimeAggregate | null
}

export interface WorkflowFlow {
  nodes: Node<WorkflowNodeData>[]
  edges: Edge[]
}

function displayName(node: WorkflowNodeV2): string {
  const localized = node.metadata.display_name
  if (typeof localized === 'string' && localized.trim()) return localized
  if (node.kind === 'start') return '开始'
  if (node.kind === 'end') return '结束'
  return node.ref?.id ?? node.id
}

function edgeLabel(edge: WorkflowDraftV2['graph']['edges'][number]): string | undefined {
  if (edge.control.route) return edge.control.route
  if (edge.control.default) return '默认'
  if (edge.control.type !== 'success') return edge.control.type
  return undefined
}

export function toWorkflowFlow(draft: WorkflowDraftV2): WorkflowFlow {
  const graph = draft.graph
  const byId = new Map(graph.nodes.map((node) => [node.id, node]))
  const indegree = new Map(graph.nodes.map((node) => [node.id, 0]))
  const outgoing = new Map(graph.nodes.map((node) => [node.id, [] as string[]]))

  for (const edge of graph.edges) {
    if (!byId.has(edge.source) || !byId.has(edge.target)) {
      throw new Error(`Dangling workflow edge ${edge.id}: ${edge.source} -> ${edge.target}`)
    }
    indegree.set(edge.target, (indegree.get(edge.target) ?? 0) + 1)
    outgoing.get(edge.source)?.push(edge.target)
  }

  for (const targets of outgoing.values()) targets.sort()
  const queue = [...graph.nodes]
    .filter((node) => indegree.get(node.id) === 0)
    .map((node) => node.id)
    .sort()
  const layers = new Map(graph.nodes.map((node) => [node.id, 0]))
  const ordered: string[] = []

  while (queue.length) {
    const current = queue.shift()!
    ordered.push(current)
    for (const target of outgoing.get(current) ?? []) {
      layers.set(target, Math.max(layers.get(target) ?? 0, (layers.get(current) ?? 0) + 1))
      indegree.set(target, (indegree.get(target) ?? 1) - 1)
      if (indegree.get(target) === 0) {
        queue.push(target)
        queue.sort()
      }
    }
  }

  if (ordered.length !== graph.nodes.length) throw new Error(`Workflow graph ${graph.id} contains a cycle`)

  const layerMembers = new Map<number, string[]>()
  for (const id of ordered) {
    const layer = layers.get(id) ?? 0
    const members = layerMembers.get(layer) ?? []
    members.push(id)
    layerMembers.set(layer, members)
  }

  const positions = new Map<string, { x: number; y: number }>()
  for (const [layer, members] of [...layerMembers.entries()].sort(([a], [b]) => a - b)) {
    const totalHeight = (members.length - 1) * 132
    members.forEach((id, index) => positions.set(id, { x: 56 + layer * 230, y: 80 + index * 132 - totalHeight / 2 }))
  }

  return {
    nodes: ordered.map((id) => {
      const node = byId.get(id)!
      return {
        id,
        type: 'workflow',
        position: positions.get(id)!,
        data: { node, title: displayName(node), subtitle: node.ref ? `${node.ref.id}@${node.ref.version}` : node.kind, runtime: null },
      }
    }),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: edgeLabel(edge),
      type: 'smoothstep',
      animated: edge.control.type === 'fallback' || edge.control.type === 'failure',
      data: { control: edge.control, dataMapping: edge.data_mapping },
    })),
  }
}
