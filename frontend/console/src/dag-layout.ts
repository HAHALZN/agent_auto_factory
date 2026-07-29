export interface DagLayoutEdge {
  source: string
  target: string
}

export interface DagNodePosition {
  x: number
  y: number
}

export interface DagLayoutOptions {
  horizontalGap?: number
  verticalGap?: number
  paddingX?: number
  paddingY?: number
}

const DEFAULT_HORIZONTAL_GAP = 260
const DEFAULT_VERTICAL_GAP = 140
const DEFAULT_PADDING_X = 48
const DEFAULT_PADDING_Y = 56

export function topDownNodePositions(
  nodeIds: string[],
  edges: DagLayoutEdge[],
  options: DagLayoutOptions = {},
): Map<string, DagNodePosition> {
  const horizontalGap = options.horizontalGap ?? DEFAULT_HORIZONTAL_GAP
  const verticalGap = options.verticalGap ?? DEFAULT_VERTICAL_GAP
  const paddingX = options.paddingX ?? DEFAULT_PADDING_X
  const paddingY = options.paddingY ?? DEFAULT_PADDING_Y
  const orderedNodeIds = [...new Set(nodeIds)]
  const nodeOrder = new Map(orderedNodeIds.map((nodeId, index) => [nodeId, index]))
  const adjacency = new Map(orderedNodeIds.map((nodeId) => [nodeId, new Set<string>()]))

  for (const edge of edges) {
    if (!adjacency.has(edge.source) || !adjacency.has(edge.target)) continue
    adjacency.get(edge.source)?.add(edge.target)
  }

  let traversalIndex = 0
  const indexes = new Map<string, number>()
  const lowLinks = new Map<string, number>()
  const stack: string[] = []
  const onStack = new Set<string>()
  const components: string[][] = []

  function visit(nodeId: string): void {
    indexes.set(nodeId, traversalIndex)
    lowLinks.set(nodeId, traversalIndex)
    traversalIndex += 1
    stack.push(nodeId)
    onStack.add(nodeId)

    for (const target of adjacency.get(nodeId) ?? []) {
      if (!indexes.has(target)) {
        visit(target)
        lowLinks.set(
          nodeId,
          Math.min(lowLinks.get(nodeId) ?? 0, lowLinks.get(target) ?? 0),
        )
      } else if (onStack.has(target)) {
        lowLinks.set(
          nodeId,
          Math.min(lowLinks.get(nodeId) ?? 0, indexes.get(target) ?? 0),
        )
      }
    }

    if (lowLinks.get(nodeId) !== indexes.get(nodeId)) return
    const component: string[] = []
    while (stack.length) {
      const member = stack.pop()
      if (!member) break
      onStack.delete(member)
      component.push(member)
      if (member === nodeId) break
    }
    component.sort((left, right) => (nodeOrder.get(left) ?? 0) - (nodeOrder.get(right) ?? 0))
    components.push(component)
  }

  for (const nodeId of orderedNodeIds) {
    if (!indexes.has(nodeId)) visit(nodeId)
  }

  const componentByNode = new Map<string, number>()
  const componentOrder = components.map((component, componentIndex) => {
    for (const nodeId of component) componentByNode.set(nodeId, componentIndex)
    return Math.min(...component.map((nodeId) => nodeOrder.get(nodeId) ?? 0))
  })
  const outgoing = components.map(() => new Set<number>())
  const indegree = components.map(() => 0)

  for (const edge of edges) {
    const sourceComponent = componentByNode.get(edge.source)
    const targetComponent = componentByNode.get(edge.target)
    if (
      sourceComponent === undefined ||
      targetComponent === undefined ||
      sourceComponent === targetComponent ||
      outgoing[sourceComponent]?.has(targetComponent)
    ) {
      continue
    }
    outgoing[sourceComponent]?.add(targetComponent)
    indegree[targetComponent] = (indegree[targetComponent] ?? 0) + 1
  }

  const ranks = components.map(() => 0)
  const queue = components
    .map((_, index) => index)
    .filter((index) => indegree[index] === 0)
    .sort((left, right) => componentOrder[left] - componentOrder[right])

  while (queue.length) {
    const componentIndex = queue.shift()
    if (componentIndex === undefined) break
    for (const target of outgoing[componentIndex] ?? []) {
      ranks[target] = Math.max(ranks[target] ?? 0, (ranks[componentIndex] ?? 0) + 1)
      indegree[target] = (indegree[target] ?? 0) - 1
      if (indegree[target] === 0) {
        queue.push(target)
        queue.sort((left, right) => componentOrder[left] - componentOrder[right])
      }
    }
  }

  const rows = new Map<number, string[]>()
  components
    .map((component, index) => ({
      component,
      order: componentOrder[index] ?? 0,
      rank: ranks[index] ?? 0,
    }))
    .sort((left, right) => left.rank - right.rank || left.order - right.order)
    .forEach(({ component, rank }) => {
      rows.set(rank, [...(rows.get(rank) ?? []), ...component])
    })

  const widestRow = Math.max(1, ...[...rows.values()].map((row) => row.length))
  const positions = new Map<string, DagNodePosition>()
  for (const [rank, row] of rows) {
    const rowOffset = ((widestRow - row.length) * horizontalGap) / 2
    row.forEach((nodeId, column) => {
      positions.set(nodeId, {
        x: paddingX + rowOffset + column * horizontalGap,
        y: paddingY + rank * verticalGap,
      })
    })
  }
  return positions
}
