<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  VueFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeMouseEvent,
} from '@vue-flow/core'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'

import type {
  BusinessBlockDetail,
  CapabilityManifest,
  BusinessBlockSpec,
  GraphCommand,
  GraphLayout,
  NextNodeCandidate,
  SolutionManifest,
} from '../types'
import {
  capabilityBusinessName,
  type CapabilityDisplayLocale,
} from '../capability-presentation'
import { topDownNodePositions } from '../dag-layout'
import { nodeEditability } from '../node-editability'

const props = defineProps<{
  manifest: SolutionManifest
  candidate?: SolutionManifest | null
  layout?: GraphLayout
  capabilities?: CapabilityManifest[]
  executionNodeIds?: string[]
  selectedNodeIds?: string[]
  displayLocale?: CapabilityDisplayLocale
  flattenGroups?: boolean
  previewCandidates?: NextNodeCandidate[]
  previewCandidatePlacements?: Record<string, 'after' | 'branch' | 'parallel'>
  previewCandidateForkNodes?: Record<string, string>
  previewSourceNodeIds?: string[]
}>()
const emit = defineEmits<{
  commands: [commands: GraphCommand[]]
  layout: [layout: GraphLayout]
  selection: [nodeIds: string[]]
  capability: [capabilityId: string, version: string]
  businessBlock: [block: BusinessBlockDetail]
  deleteRequest: [nodeIds: string[]]
}>()

const nodes = ref<Node[]>([])
const edges = ref<Edge[]>([])
const commands = ref<GraphCommand[]>([])
const selectedNodeIds = ref<string[]>([])
const foldGroups = ref<FoldGroup[]>([])
const activeFoldGroupId = ref<string | null>(null)
const displayPositions = ref(new Map<string, { x: number; y: number }>())
let restoringSmartDeletion = false

type FoldGroup = {
  id: string
  title: string
  memberIds: string[]
  goal: string
  description: string
  executionMode: 'static' | 'dynamic' | null
}

const FOLD_GROUP_PREFIX = '__group__'
const BOUNDARY_NODE_PREFIX = '__boundary__'
const CANDIDATE_PREVIEW_NODE_PREFIX = '__candidate_preview__'
const START_NODE_ID = `${BOUNDARY_NODE_PREFIX}start`
const END_NODE_ID = `${BOUNDARY_NODE_PREFIX}end`
const FILE_PROCESSING_CAPABILITY_IDS = new Set([
  'artifact.bind',
  'artifact.inspect',
  'document.extract',
])
const LEGACY_ZH_CN_BUSINESS_BLOCK_NAMES: Record<string, string> = {
  document_preparation: '文件准备',
  paper_normalization: '论文标准化',
  semantic_analysis: '语义分析',
  knowledge_evidence: '知识与证据构建',
  result_delivery: '结果交付',
  literature_acquisition: '文献获取',
}

function nodeClass(nodeId: string, baseClass: string): string {
  return `${baseClass}${selectedNodeIds.value.includes(nodeId) ? ' selected-context' : ''}${
    props.executionNodeIds?.includes(nodeId) ? ' executed-context' : ''
  }`
}

function isFoldGroupNode(nodeId: string): boolean {
  return nodeId.startsWith(FOLD_GROUP_PREFIX)
}

function isBoundaryNode(nodeId: string): boolean {
  return nodeId.startsWith(BOUNDARY_NODE_PREFIX)
}

function isCandidatePreviewNode(nodeId: string): boolean {
  return nodeId.startsWith(CANDIDATE_PREVIEW_NODE_PREFIX)
}

function isVirtualDisplayNode(nodeId: string): boolean {
  return isFoldGroupNode(nodeId) || isBoundaryNode(nodeId) || isCandidatePreviewNode(nodeId)
}

function candidatePreviewNodeId(candidateId: string): string {
  return `${CANDIDATE_PREVIEW_NODE_PREFIX}${candidateId}`
}

function candidatePlacementLabel(placement: 'after' | 'branch' | 'parallel'): string {
  if (placement === 'branch') return '条件分支候选'
  if (placement === 'parallel') return '并行候选'
  return '串行候选'
}

function displayPosition(
  nodeId: string,
  fallback: { x: number; y: number },
): { x: number; y: number } {
  return displayPositions.value.get(nodeId) ?? fallback
}

function localizedBusinessBlock(block: BusinessBlockSpec): Pick<
  FoldGroup,
  'title' | 'goal' | 'description'
> {
  const localized = props.displayLocale ? block.i18n?.[props.displayLocale] : undefined
  return {
    title:
      localized?.display_name ||
      (props.displayLocale === 'zh-CN'
        ? LEGACY_ZH_CN_BUSINESS_BLOCK_NAMES[block.id]
        : undefined) ||
      block.display_name,
    goal: localized?.goal || block.goal || '',
    description: localized?.description || block.description || '',
  }
}

function collectFoldGroups(
  visibleNodes: SolutionManifest['nodes'],
  visibleEdges: SolutionManifest['edges'],
  visibleManifest: SolutionManifest,
): FoldGroup[] {
  const visibleIds = new Set(visibleNodes.map((node) => node.id))
  const groups: FoldGroup[] = []
  const assigned = new Set<string>()

  for (const block of visibleManifest.business_blocks ?? []) {
    const memberIds = block.node_ids.filter((nodeId) => visibleIds.has(nodeId))
    if (memberIds.length < 2 || memberIds.some((nodeId) => assigned.has(nodeId))) continue
    const localized = localizedBusinessBlock(block)
    groups.push({
      id: `${FOLD_GROUP_PREFIX}business-block__${block.id}`,
      ...localized,
      memberIds,
      executionMode: block.execution_mode,
    })
    memberIds.forEach((nodeId) => assigned.add(nodeId))
  }

  const fileNodeIds = visibleNodes
    .filter(
      (node) =>
        FILE_PROCESSING_CAPABILITY_IDS.has(node.capability.id) && !assigned.has(node.id),
    )
    .map((node) => node.id)
  const fileNodeIdSet = new Set(fileNodeIds)
  const adjacency = new Map(fileNodeIds.map((nodeId) => [nodeId, new Set<string>()]))
  for (const edge of visibleEdges) {
    if (!fileNodeIdSet.has(edge.source) || !fileNodeIdSet.has(edge.target)) continue
    adjacency.get(edge.source)?.add(edge.target)
    adjacency.get(edge.target)?.add(edge.source)
  }

  const visited = new Set<string>()
  for (const nodeId of fileNodeIds) {
    if (visited.has(nodeId)) continue
    const pending = [nodeId]
    const memberIds: string[] = []
    visited.add(nodeId)
    while (pending.length) {
      const current = pending.pop()
      if (!current) continue
      memberIds.push(current)
      for (const adjacent of adjacency.get(current) ?? []) {
        if (!visited.has(adjacent)) {
          visited.add(adjacent)
          pending.push(adjacent)
        }
      }
    }
    if (memberIds.length < 2) continue
    memberIds.sort()
    groups.push({
      id: `${FOLD_GROUP_PREFIX}file-processing__${memberIds.join('__')}`,
      title: props.displayLocale === 'zh-CN' ? '文件处理' : 'File processing',
      memberIds,
      goal: '',
      description: '',
      executionMode: null,
    })
  }
  return groups
}

function foldGroupNode(
  group: FoldGroup,
  memberNodes: Node[],
  expandedOnCanvas: boolean,
): Node {
  const minimumX = Math.min(...memberNodes.map((node) => node.position.x))
  const minimumY = Math.min(...memberNodes.map((node) => node.position.y))
  const executedCount = memberNodes.filter((node) => Boolean(node.data.executed)).length
  const fallbackPosition = {
    x: minimumX,
    y: expandedOnCanvas ? Math.max(0, minimumY - 92) : minimumY,
  }
  return {
    id: group.id,
    position: displayPosition(group.id, fallbackPosition),
    class: nodeClass(group.id, `fold-group-context${expandedOnCanvas ? ' expanded' : ''}`),
    draggable: true,
    connectable: false,
    deletable: false,
    data: {
      isFoldGroup: true,
      isExpandedOnCanvas: expandedOnCanvas,
      businessName: group.title,
      memberCount: memberNodes.length,
      businessBlock: {
        id: group.id,
        title: group.title,
        goal: group.goal,
        description: group.description,
        nodeIds: group.memberIds,
        executionMode: group.executionMode,
      } satisfies BusinessBlockDetail,
      executedCount,
      baseClass: `fold-group-context${expandedOnCanvas ? ' expanded' : ''}`,
    },
  }
}

function uniqueEdges(displayEdges: Edge[]): Edge[] {
  const seen = new Set<string>()
  return displayEdges.filter((edge) => {
    const key = `${edge.source}|${edge.target}|${edge.label ?? ''}|${edge.class ?? ''}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

function downstreamNodeIds(startNodeIds: string[], displayEdges: Edge[]): Set<string> {
  const adjacency = new Map<string, string[]>()
  for (const edge of displayEdges) {
    adjacency.set(edge.source, [...(adjacency.get(edge.source) ?? []), edge.target])
  }
  const visited = new Set<string>()
  const pending = [...startNodeIds]
  while (pending.length) {
    const nodeId = pending.pop()
    if (!nodeId || visited.has(nodeId)) continue
    visited.add(nodeId)
    for (const target of adjacency.get(nodeId) ?? []) pending.push(target)
  }
  return visited
}

function applyFoldGroups(
  inputNodes: Node[],
  inputEdges: Edge[],
  groups: FoldGroup[],
): { nodes: Node[]; edges: Edge[] } {
  let displayNodes = [...inputNodes]
  let displayEdges = [...inputEdges]

  for (const group of groups) {
    const memberIdSet = new Set(group.memberIds)
    const memberNodes = displayNodes.filter((node) => memberIdSet.has(node.id))
    if (memberNodes.length < 2) continue
    const expandedOnCanvas = activeFoldGroupId.value === group.id
    const groupNode = foldGroupNode(group, memberNodes, expandedOnCanvas)

    if (expandedOnCanvas) {
      const internalEdges = displayEdges.filter(
        (edge) => memberIdSet.has(edge.source) && memberIdSet.has(edge.target),
      )
      const incomingEdges = displayEdges.filter(
        (edge) => !memberIdSet.has(edge.source) && memberIdSet.has(edge.target),
      )
      const outgoingEdges = displayEdges.filter(
        (edge) => memberIdSet.has(edge.source) && !memberIdSet.has(edge.target),
      )
      const untouchedEdges = displayEdges.filter(
        (edge) => !memberIdSet.has(edge.source) && !memberIdSet.has(edge.target),
      )
      const internalIncoming = new Set(internalEdges.map((edge) => edge.target))
      const internalOutgoing = new Set(internalEdges.map((edge) => edge.source))
      const entryIds = group.memberIds.filter((nodeId) => !internalIncoming.has(nodeId))
      const exitIds = group.memberIds.filter((nodeId) => !internalOutgoing.has(nodeId))
      const mainLaneNodes = displayNodes.filter((node) => !memberIdSet.has(node.id))
      const laneX = Math.max(
        groupNode.position.x + 320,
        ...mainLaneNodes.map((node) => node.position.x + 220),
      )
      const innerLayout = topDownNodePositions(group.memberIds, internalEdges)
      const minimumInnerX = Math.min(
        ...group.memberIds.map((nodeId) => innerLayout.get(nodeId)?.x ?? 0),
      )
      const minimumInnerY = Math.min(
        ...group.memberIds.map((nodeId) => innerLayout.get(nodeId)?.y ?? 0),
      )
      const sideLaneHeight = Math.max(
        ...group.memberIds.map((nodeId) => (innerLayout.get(nodeId)?.y ?? 0) - minimumInnerY),
      ) + 64
      const downstreamIds = downstreamNodeIds(
        [...new Set(outgoingEdges.map((edge) => edge.target))],
        displayEdges,
      )
      const expandedSpacing = Math.max(0, sideLaneHeight + 92 - 140)
      const spacedMainLaneNodes = mainLaneNodes.map((node) =>
        downstreamIds.has(node.id) && !displayPositions.value.has(node.id)
          ? {
              ...node,
              position: { x: node.position.x, y: node.position.y + expandedSpacing },
            }
          : node,
      )
      const sideLaneNodes = memberNodes.map((node) => {
        const innerPosition = innerLayout.get(node.id) ?? { x: 0, y: 0 }
        const fallbackPosition = {
          x: laneX + innerPosition.x - minimumInnerX,
          y: groupNode.position.y + 108 + innerPosition.y - minimumInnerY,
        }
        return {
          ...node,
          position: displayPosition(node.id, fallbackPosition),
        }
      })
      const mainIncomingEdges = incomingEdges.map((edge) => ({
        ...edge,
        target: group.id,
        deletable: false,
      }))
      const bypassEdges = outgoingEdges.map((edge) => ({
        ...edge,
        id: `bypass-${group.id}-${edge.target}`,
        source: group.id,
        class: 'expanded-bypass',
        deletable: false,
      }))
      const detailEntryEdges = entryIds.map((target) => ({
        id: `expanded-entry-${group.id}-${target}`,
        source: group.id,
        target,
        animated: true,
        class: 'expanded-detail-edge',
        deletable: false,
      }))
      const detailExitEdges = exitIds.flatMap((source) =>
        outgoingEdges.map((edge, index) => ({
          id: `expanded-exit-${group.id}-${source}-${edge.target}-${index}`,
          source,
          target: edge.target,
          animated: true,
          class: 'expanded-detail-edge',
          deletable: false,
        })),
      )
      displayNodes = [...spacedMainLaneNodes, groupNode, ...sideLaneNodes]
      displayEdges = uniqueEdges([
        ...untouchedEdges,
        ...internalEdges,
        ...mainIncomingEdges,
        ...bypassEdges,
        ...detailEntryEdges,
        ...detailExitEdges,
      ])
      continue
    }

    displayNodes = displayNodes.filter((node) => !memberIdSet.has(node.id))
    displayNodes.push(groupNode)
    displayEdges = uniqueEdges(
      displayEdges
        .filter(
          (edge) =>
            !(memberIdSet.has(edge.source) && memberIdSet.has(edge.target)),
        )
        .map((edge) => ({
          ...edge,
          source: memberIdSet.has(edge.source) ? group.id : edge.source,
          target: memberIdSet.has(edge.target) ? group.id : edge.target,
          deletable: false,
        })),
    )
  }
  return { nodes: displayNodes, edges: displayEdges }
}

function addBoundaryBlocks(
  displayNodes: Node[],
  displayEdges: Edge[],
): { nodes: Node[]; edges: Edge[] } {
  const visibleNodes = displayNodes.filter((node) => !isBoundaryNode(node.id))
  const visibleNodeIds = new Set(visibleNodes.map((node) => node.id))
  const incoming = new Set(
    displayEdges
      .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
      .map((edge) => edge.target),
  )
  const outgoing = new Set(
    displayEdges
      .filter((edge) => visibleNodeIds.has(edge.source) && visibleNodeIds.has(edge.target))
      .map((edge) => edge.source),
  )
  const startNodeIds = visibleNodes
    .filter((node) => !incoming.has(node.id))
    .map((node) => node.id)
  const endNodeIds = visibleNodes
    .filter((node) => !outgoing.has(node.id))
    .map((node) => node.id)
  if (!startNodeIds.length || !endNodeIds.length) {
    return { nodes: displayNodes, edges: displayEdges }
  }

  const startNodes = visibleNodes.filter((node) => startNodeIds.includes(node.id))
  const endNodes = visibleNodes.filter((node) => endNodeIds.includes(node.id))
  const startX = Math.min(...startNodes.map((node) => node.position.x))
  const endX = Math.min(...endNodes.map((node) => node.position.x))
  const startY = Math.max(0, Math.min(...startNodes.map((node) => node.position.y)) - 130)
  const endY = Math.max(...endNodes.map((node) => node.position.y)) + 130
  const boundaryNodes: Node[] = [
    {
      id: START_NODE_ID,
      position: displayPosition(START_NODE_ID, { x: startX, y: startY }),
      class: 'boundary-node start',
      draggable: true,
      connectable: false,
      deletable: false,
      selectable: true,
      data: { isBoundary: true, boundaryLabel: '开始' },
    },
    {
      id: END_NODE_ID,
      position: displayPosition(END_NODE_ID, { x: endX, y: endY }),
      class: 'boundary-node end',
      draggable: true,
      connectable: false,
      deletable: false,
      selectable: true,
      data: { isBoundary: true, boundaryLabel: '结束' },
    },
  ]
  const boundaryEdges: Edge[] = [
    ...startNodeIds.map((target, index) => ({
      id: `boundary-start-${index}-${target}`,
      source: START_NODE_ID,
      target,
      animated: true,
      deletable: false,
      class: 'boundary-edge',
    })),
    ...endNodeIds.map((source, index) => ({
      id: `boundary-end-${index}-${source}`,
      source,
      target: END_NODE_ID,
      animated: true,
      deletable: false,
      class: 'boundary-edge',
    })),
  ]
  return {
    nodes: [...displayNodes, ...boundaryNodes],
    edges: [...displayEdges, ...boundaryEdges],
  }
}

function rebuild(resetCommands = true): void {
  const positions = new Map(
    (props.layout?.nodes ?? []).map((item) => [item.node_id, { x: item.x, y: item.y }]),
  )
  const nextNodes: Node[] = []
  const visibleManifest = props.candidate ?? props.manifest
  const baselineNodes = new Map(props.manifest.nodes.map((node) => [node.id, node]))
  const candidateNodes = new Map(visibleManifest.nodes.map((node) => [node.id, node]))
  const visibleNodes = [...visibleManifest.nodes]
  if (props.candidate) {
    visibleNodes.push(
      ...props.manifest.nodes.filter((node) => !candidateNodes.has(node.id)),
    )
  }
  const layoutEdges = props.candidate
    ? [...visibleManifest.edges, ...props.manifest.edges]
    : visibleManifest.edges
  const realNodeIds = new Set(visibleNodes.map((node) => node.id))
  const realOutgoingNodeIds = new Set(
    visibleManifest.edges
      .filter((edge) => realNodeIds.has(edge.source) && realNodeIds.has(edge.target))
      .map((edge) => edge.source),
  )
  const terminalNodeIds = visibleNodes
    .filter((node) => !realOutgoingNodeIds.has(node.id))
    .map((node) => node.id)
  const previewCandidates = props.previewCandidates ?? []
  const previewEdges = previewCandidates.flatMap((candidate) => {
    const previewNodeId = candidatePreviewNodeId(candidate.candidate_id)
    const explicitForkNode = props.previewCandidateForkNodes?.[candidate.candidate_id]
    const preferredSources = explicitForkNode
      ? [explicitForkNode]
      : props.previewSourceNodeIds?.length
        ? props.previewSourceNodeIds
        : terminalNodeIds
    return preferredSources
      .filter((source) => realNodeIds.has(source))
      .map((source, index) => ({
        id: `candidate-preview-${candidate.candidate_id}-${index}-${source}`,
        source,
        target: previewNodeId,
        label: candidatePlacementLabel(
          props.previewCandidatePlacements?.[candidate.candidate_id]
            ?? candidate.placement
            ?? 'after',
        ),
        class: 'candidate-preview-edge',
        deletable: false,
      } satisfies Edge))
  })
  const automaticPositions = topDownNodePositions(
    [
      ...visibleNodes.map((node) => node.id),
      ...previewCandidates.map((candidate) => candidatePreviewNodeId(candidate.candidate_id)),
    ],
    [...layoutEdges, ...previewEdges],
    { horizontalGap: 300, verticalGap: 220 },
  )
  visibleNodes.forEach((node, index) => {
    const baseline = baselineNodes.get(node.id)
    const candidate = candidateNodes.get(node.id)
    const change = !baseline
      ? 'added'
      : !candidate
        ? 'removed'
        : JSON.stringify(baseline) !== JSON.stringify(candidate)
          ? 'modified'
          : 'unchanged'
    const capability = props.capabilities?.find(
      (item) =>
        item.id === node.capability.id && item.version === node.capability.version,
    )
    const isAgent =
      capability?.kind === 'agent' || node.capability.id === 'control.dynamic-agent'
    const executed = props.executionNodeIds?.includes(node.id) ?? false
    const editability = nodeEditability(
      node,
      visibleManifest,
      props.capabilities ?? [],
    )
    nextNodes.push({
      id: node.id,
      position: displayPosition(
        node.id,
        positions.get(node.id) ??
          automaticPositions.get(node.id) ?? {
            x: 48,
            y: 56 + index * 190,
          },
      ),
      data: {
        label: node.id,
        businessName: capabilityBusinessName(
          capability ?? node.capability.id,
          props.displayLocale,
        ),
        capabilityId: node.capability.id,
        capabilityVersion: node.capability.version,
        capability: `${node.capability.id}@${node.capability.version}`,
        isAgent,
        executed,
        canConfigure: editability.canConfigure,
        canEditStructure: editability.canEditStructure,
        canDeleteDirectly: editability.canDeleteDirectly,
        change,
        baseClass: `diff-${change}${isAgent ? ' agent-kind' : ''}`,
      },
      class: nodeClass(node.id, `diff-${change}${isAgent ? ' agent-kind' : ''}`),
      draggable: true,
    })
  })
  previewCandidates.forEach((candidate, index) => {
    const previewNodeId = candidatePreviewNodeId(candidate.candidate_id)
    const placement = props.previewCandidatePlacements?.[candidate.candidate_id]
      ?? candidate.placement
      ?? 'after'
    nextNodes.push({
      id: previewNodeId,
      position: displayPosition(
        previewNodeId,
        visibleNodes.length === 0
          ? { x: 48 + index * 300, y: 190 }
          : automaticPositions.get(previewNodeId) ?? { x: 48 + index * 300, y: 276 },
      ),
      class: 'candidate-preview-node',
      draggable: true,
      selectable: false,
      connectable: false,
      deletable: false,
      data: {
        isCandidatePreview: true,
        candidateId: candidate.candidate_id,
        rank: candidate.final_rank,
        businessName: candidate.display_name,
        capability: `${candidate.capability.id}@${candidate.capability.version}`,
        placementLabel: candidatePlacementLabel(placement),
        reason: candidate.reason,
        baseClass: 'candidate-preview-node',
      },
    })
  })
  const nextEdges: Edge[] = []
  visibleManifest.edges.forEach((edge, index) => {
    const existed = props.manifest.edges.some(
      (item) => item.source === edge.source && item.target === edge.target,
    )
    nextEdges.push({
      id: `e-${index}-${edge.source}-${edge.target}`,
      source: edge.source,
      target: edge.target,
      animated: true,
      label: edge.condition ? String(edge.condition.operator ?? '条件') : undefined,
      class: props.candidate && !existed ? 'diff-added' : 'diff-unchanged',
    })
  })
  if (props.candidate) {
    for (const edge of props.manifest.edges) {
      const remains = visibleManifest.edges.some(
        (item) => item.source === edge.source && item.target === edge.target,
      )
      if (!remains) {
        nextEdges.push({
          id: `removed-${edge.source}-${edge.target}`,
          source: edge.source,
          target: edge.target,
          label: '待删除',
          class: 'diff-removed',
        })
      }
    }
  }
  nextEdges.push(...previewEdges)
  const detectedFoldGroups = props.flattenGroups
    ? []
    : collectFoldGroups(
        visibleNodes,
        visibleManifest.edges,
        visibleManifest,
      )
  foldGroups.value = detectedFoldGroups
  if (
    activeFoldGroupId.value &&
    !detectedFoldGroups.some((group) => group.id === activeFoldGroupId.value)
  ) {
    activeFoldGroupId.value = null
  }
  const foldedDisplay = applyFoldGroups(
    nextNodes,
    nextEdges,
    detectedFoldGroups,
  )
  const display = addBoundaryBlocks(foldedDisplay.nodes, foldedDisplay.edges)
  nodes.value = display.nodes
  edges.value = display.edges
  if (resetCommands) commands.value = []
}

watch(
  () => [
    props.manifest,
    props.candidate,
    props.layout,
    props.capabilities,
    props.executionNodeIds,
    props.selectedNodeIds,
    props.displayLocale,
    props.flattenGroups,
    props.previewCandidates,
    props.previewCandidatePlacements,
    props.previewCandidateForkNodes,
    props.previewSourceNodeIds,
  ],
  () => rebuild(),
  { deep: true, immediate: true },
)

watch(
  () => props.selectedNodeIds,
  (nodeIds) => {
    selectedNodeIds.value = [...(nodeIds ?? [])]
    for (const node of nodes.value) {
      node.class = nodeClass(node.id, String(node.data.baseClass ?? ''))
    }
  },
  { deep: true },
)

function queue(command: GraphCommand): void {
  commands.value.push(command)
  emit('commands', [...commands.value])
}

function onConnect(connection: Connection): void {
  if (!connection.source || !connection.target) return
  if (isVirtualDisplayNode(connection.source) || isVirtualDisplayNode(connection.target)) return
  if (edges.value.some((edge) => edge.source === connection.source && edge.target === connection.target)) {
    return
  }
  edges.value.push({
    id: `pending-${crypto.randomUUID()}`,
    source: connection.source,
    target: connection.target,
    animated: true,
  })
  queue({
    command: 'connect_nodes',
    edge: {
      source: connection.source,
      target: connection.target,
      source_port: 'output',
      target_port: 'input',
      condition: null,
    },
  })
}

function onNodesDelete(deleted: Node[]): void {
  const nodeIds = deleted
    .filter(
      (node) => !Boolean(
        node.data.isFoldGroup || node.data.isBoundary || node.data.isCandidatePreview,
      ),
    )
    .map((node) => node.id)
  if (deleted.length !== nodeIds.length) rebuild(false)
  if (!nodeIds.length) return
  restoringSmartDeletion = true
  selectedNodeIds.value = nodeIds
  emit('selection', nodeIds)
  emit('deleteRequest', nodeIds)
  void nextTick(() => {
    rebuild()
    restoringSmartDeletion = false
  })
}

function onDeleteKey(event: KeyboardEvent): void {
  const editableSelection = selectedNodeIds.value.filter(
    (nodeId) => !isVirtualDisplayNode(nodeId),
  )
  if (!['Delete', 'Backspace'].includes(event.key) || !editableSelection.length) {
    return
  }
  const target = event.target
  if (
    target instanceof HTMLInputElement ||
    target instanceof HTMLTextAreaElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  ) {
    return
  }
  event.preventDefault()
  emit('deleteRequest', editableSelection)
}

onMounted(() => window.addEventListener('keydown', onDeleteKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onDeleteKey))

function onEdgesDelete(deleted: Edge[]): void {
  if (restoringSmartDeletion) return
  for (const edge of deleted) {
    if (isVirtualDisplayNode(edge.source) || isVirtualDisplayNode(edge.target)) continue
    queue({
      command: 'disconnect_nodes',
      source: edge.source,
      target: edge.target,
    })
  }
}

function onNodeClick(payload: NodeMouseEvent): void {
  const { node, event } = payload
  if (node.data.isCandidatePreview) return
  if (node.data.isFoldGroup || node.data.isBoundary) {
    selectedNodeIds.value = [node.id]
    for (const item of nodes.value) {
      item.class = nodeClass(item.id, String(item.data.baseClass ?? ''))
    }
    if (node.data.isFoldGroup) {
      emit('selection', [])
      emit('businessBlock', node.data.businessBlock as BusinessBlockDetail)
    } else {
      emit('selection', [])
    }
    return
  }
  const additive = event.shiftKey || event.ctrlKey || event.metaKey
  if (additive) {
    selectedNodeIds.value = selectedNodeIds.value.includes(node.id)
      ? selectedNodeIds.value.filter((item) => item !== node.id)
      : [...selectedNodeIds.value, node.id]
  } else {
    selectedNodeIds.value = [node.id]
  }
  for (const item of nodes.value) {
    item.class = nodeClass(item.id, String(item.data.baseClass ?? ''))
  }
  emit('selection', [...selectedNodeIds.value])
  const capabilityId = node.data.capabilityId
  const capabilityVersion = node.data.capabilityVersion
  if (typeof capabilityId === 'string' && typeof capabilityVersion === 'string') {
    emit('capability', capabilityId, capabilityVersion)
  }
}

function onNodeDoubleClick(payload: NodeMouseEvent): void {
  const { node } = payload
  if (!node.data.isFoldGroup) return
  const groupId = node.id
  activeFoldGroupId.value = activeFoldGroupId.value === groupId ? null : groupId
  rebuild(false)
}

function clearSelection(): void {
  selectedNodeIds.value = []
  for (const node of nodes.value) {
    node.class = nodeClass(node.id, String(node.data.baseClass ?? ''))
  }
  emit('selection', [])
}

function rememberNodePositions(): void {
  const nextPositions = new Map(displayPositions.value)
  for (const node of nodes.value) {
    nextPositions.set(node.id, { x: node.position.x, y: node.position.y })
  }
  displayPositions.value = nextPositions
  const layoutNodes: GraphLayout['nodes'] = []
  for (const node of nodes.value) {
    if (Boolean(node.data.isFoldGroup || node.data.isBoundary || node.data.isCandidatePreview)) {
      continue
    }
    layoutNodes.push({
      node_id: node.id,
      x: node.position.x,
      y: node.position.y,
    })
  }
  emit('layout', { nodes: layoutNodes })
}

function onDrop(event: DragEvent): void {
  event.preventDefault()
  const raw = event.dataTransfer?.getData('application/agent-capability')
  if (!raw) return
  const capability = JSON.parse(raw) as CapabilityManifest
  const base = capability.id.replace(/[^a-zA-Z0-9_-]/g, '_').toLowerCase()
  let nodeId = base
  let suffix = 2
  while (nodes.value.some((node) => node.id === nodeId)) {
    nodeId = `${base}_${suffix}`
    suffix += 1
  }
  const position = { x: Math.max(event.offsetX - 100, 0), y: Math.max(event.offsetY - 40, 0) }
  nodes.value.push({
    id: nodeId,
    position,
    draggable: true,
    data: {
      label: nodeId,
      businessName: capabilityBusinessName(capability, props.displayLocale),
      capabilityId: capability.id,
      capabilityVersion: capability.version,
      capability: `${capability.id}@${capability.version}`,
    },
  })
  queue({
    command: 'add_node',
    node: {
      id: nodeId,
      capability: {
        id: capability.id,
        version: capability.version,
        content_sha256: capability.content_sha256,
      },
      config: {},
      input_mapping: {},
      output_mapping: {},
      timeout_seconds: capability.execution_profile?.hard_timeout_seconds ?? 120,
      retry: {
        max_attempts: 1,
        initial_backoff_seconds: 1,
        max_backoff_seconds: 30,
        strategy: 'exponential',
      },
      approval: {
        required: false,
        role: 'Reviewer',
        expires_after_seconds: null,
      },
      allowed_capabilities: null,
    },
  })
  void nextTick(rememberNodePositions)
}
</script>

<template>
  <div
    class="dag-shell"
    data-testid="manifest-dag"
    @drop="onDrop"
    @dragover.prevent
  >
    <VueFlow
      v-model:nodes="nodes"
      v-model:edges="edges"
      :fit-view-on-init="true"
      :delete-key-code="null"
      :nodes-draggable="true"
      @connect="onConnect"
      @nodes-delete="onNodesDelete"
      @edges-delete="onEdgesDelete"
      @node-drag-stop="rememberNodePositions"
      @node-click="onNodeClick($event)"
      @node-double-click="onNodeDoubleClick($event)"
      @pane-click="clearSelection"
    >
      <template #node-default="{ data }">
        <div v-if="data.isBoundary" class="boundary-block-node">
          {{ data.boundaryLabel }}
        </div>
        <div v-else-if="data.isFoldGroup" class="fold-group-node">
          <div class="fold-group-title">
            <strong>{{ data.businessName }}</strong>
            <span>{{ data.memberCount }} 个原子能力</span>
          </div>
          <small v-if="data.executedCount">
            已执行 {{ data.executedCount }}/{{ data.memberCount }}
          </small>
          <small>
            {{ data.isExpandedOnCanvas ? '双击收起子流程' : '双击在主画布右侧展开子流程' }}
          </small>
        </div>
        <div v-else-if="data.isCandidatePreview" class="candidate-preview-card">
          <div class="candidate-preview-title">
            <span>候选 #{{ data.rank }}</span>
            <small>{{ data.placementLabel }}</small>
          </div>
          <strong>{{ data.businessName }}</strong>
          <span>{{ data.capability }}</span>
          <small>{{ data.reason }}</small>
          <em>虚化预览 · 可拖动调整间距 · 尚未应用</em>
        </div>
        <div v-else class="agent-node">
          <div class="node-title">
            <strong>{{ data.businessName }}</strong>
            <div class="node-title-badges">
              <span v-if="data.executed" class="execution-badge">✓ 已命中</span>
              <span v-if="data.isAgent" class="agent-badge">Agent</span>
            </div>
          </div>
          <span>{{ data.capability }}</span>
          <small>{{ data.label }}</small>
          <div class="node-permissions">
            <span v-if="data.canConfigure" class="permission-badge configurable">
              配置可改
            </span>
            <span v-if="data.canEditStructure" class="permission-badge structural">
              结构可改
            </span>
            <span v-if="!data.canDeleteDirectly" class="permission-badge locked">
              不可直接删除
            </span>
          </div>
          <small v-if="data.change !== 'unchanged'">{{ data.change }}</small>
        </div>
      </template>
    </VueFlow>
  </div>
</template>
