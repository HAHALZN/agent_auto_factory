import type { Edge, Node } from '@vue-flow/core'

import type { StageDefinition, WorkflowGraphV5 } from '../v5/contracts'

export interface V5GraphNodeData extends Record<string, unknown> {
  label: string
  kind: string
  coverage?: string
  parentStageId?: string
}

export function toStageFlow(graph: WorkflowGraphV5): { nodes: Node<V5GraphNodeData>[]; edges: Edge[] } {
  const visible = graph.nodes.filter((node) => node.kind === 'STAGE' || node.kind === 'HUMAN_GATE')
  const ids = new Set(visible.map((node) => node.id))
  return {
    nodes: visible.map((node, index) => ({
      id: node.id,
      position: { x: index * 260, y: node.kind === 'HUMAN_GATE' ? 90 : 0 },
      data: {
        label: node.kind === 'STAGE' ? node.stage.name : node.title,
        kind: node.kind,
      },
      type: 'default',
    })),
    edges: (graph.edges ?? [])
      .filter((edge) => ids.has(edge.source) && ids.has(edge.target))
      .map((edge) => ({ id: edge.id, source: edge.source, target: edge.target, label: edge.control?.route ?? undefined })),
  }
}

export function toActionFlow(stage: StageDefinition): { nodes: Node<V5GraphNodeData>[]; edges: Edge[] } {
  return {
    nodes: stage.flow.actions.map((action, index) => ({
      id: action.id,
      position: { x: index * 240, y: 0 },
      data: { label: action.contract.name, kind: 'ACTION', parentStageId: stage.id },
      type: 'default',
    })),
    edges: (stage.flow.edges ?? []).map((edge) => ({
      id: edge.id,
      source: edge.source_action_id,
      target: edge.target_action_id,
    })),
  }
}
