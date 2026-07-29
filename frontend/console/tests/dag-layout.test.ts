import { describe, expect, it } from 'vitest'

import { topDownNodePositions } from '../src/dag-layout'

describe('topDownNodePositions', () => {
  it('places a serial flow from top to bottom', () => {
    const positions = topDownNodePositions(
      ['ingest', 'analyze', 'publish'],
      [
        { source: 'ingest', target: 'analyze' },
        { source: 'analyze', target: 'publish' },
      ],
    )

    expect(positions.get('ingest')?.y).toBeLessThan(positions.get('analyze')?.y ?? 0)
    expect(positions.get('analyze')?.y).toBeLessThan(positions.get('publish')?.y ?? 0)
    expect(positions.get('ingest')?.x).toBe(positions.get('analyze')?.x)
  })

  it('keeps parallel branches on the same row and handles cycles', () => {
    const positions = topDownNodePositions(
      ['start', 'left', 'right', 'review', 'retry'],
      [
        { source: 'start', target: 'left' },
        { source: 'start', target: 'right' },
        { source: 'left', target: 'review' },
        { source: 'right', target: 'review' },
        { source: 'review', target: 'retry' },
        { source: 'retry', target: 'review' },
      ],
    )

    expect(positions.get('left')?.y).toBe(positions.get('right')?.y)
    expect(positions.get('left')?.x).not.toBe(positions.get('right')?.x)
    expect(positions.get('review')?.y).toBeGreaterThan(positions.get('left')?.y ?? 0)
    expect(Number.isFinite(positions.get('retry')?.x)).toBe(true)
    expect(Number.isFinite(positions.get('retry')?.y)).toBe(true)
  })

  it('accepts wider spacing for parent business-flow canvases', () => {
    const positions = topDownNodePositions(
      ['acquire', 'prepare', 'analyze'],
      [
        { source: 'acquire', target: 'prepare' },
        { source: 'prepare', target: 'analyze' },
      ],
      { horizontalGap: 360, verticalGap: 280, paddingX: 80, paddingY: 70 },
    )

    expect(positions.get('acquire')).toEqual({ x: 80, y: 70 })
    expect((positions.get('prepare')?.y ?? 0) - (positions.get('acquire')?.y ?? 0)).toBe(280)
  })
})
