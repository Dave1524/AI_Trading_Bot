import { describe, expect, it } from 'vitest'

import type { HLPositionState } from '../../schemas/hyperliquid'
import { buildLadderRungs } from './positionLadder'

const longPosition: HLPositionState = {
  symbol: 'BTC',
  side: 'long',
  size: 0.5,
  entryPrice: 50_000,
  markPrice: 50_200,
  unrealizedPnlUsd: 100,
  unrealizedPnlPct: 0.4,
  marginUsedUsd: 25_100,
  leverage: 1,
  lastUpdated: 1,
  source: 'hl_executor_positions',
  stopPx: 49_750,
  targetPx: 50_500,
  stopDistancePct: -0.9,
  stopDistanceR: -1,
  targetDistancePct: 0.6,
  targetDistanceR: 2,
  liqPx: null,
}

describe('buildLadderRungs', () => {
  it('orders rungs by price descending for a LONG (target above stop)', () => {
    const rungs = buildLadderRungs(longPosition)
    const kinds = rungs.map((r) => r.kind)
    expect(kinds).toEqual(['target', 'mark', 'entry', 'stop', 'liq'])
  })

  it('orders rungs side-aware for a SHORT (stop above target)', () => {
    const short: HLPositionState = {
      ...longPosition,
      side: 'short',
      stopPx: 50_250,
      targetPx: 49_000,
      markPrice: 49_800,
    }
    const kinds = buildLadderRungs(short).map((r) => r.kind)
    expect(kinds.indexOf('stop')).toBeLessThan(kinds.indexOf('target'))
    expect(kinds[kinds.length - 1]).toBe('liq')
  })

  it('carries side-aware signed distances onto the stop and target rungs', () => {
    const rungs = buildLadderRungs(longPosition)
    const stop = rungs.find((r) => r.kind === 'stop')!
    const target = rungs.find((r) => r.kind === 'target')!
    expect(stop.distanceR).toBe(-1)
    expect(stop.tone).toBe('danger')
    expect(target.distanceR).toBe(2)
    expect(target.tone).toBe('success')
  })

  it('omits the target rung when there is no take-profit', () => {
    const rungs = buildLadderRungs({ ...longPosition, targetPx: null })
    expect(rungs.find((r) => r.kind === 'target')).toBeUndefined()
  })

  it('always emits a liq rung with a null price (— at 1x paper)', () => {
    const liq = buildLadderRungs(longPosition).find((r) => r.kind === 'liq')!
    expect(liq.price).toBeNull()
  })

  it('flags the mark rung', () => {
    const mark = buildLadderRungs(longPosition).find((r) => r.kind === 'mark')!
    expect(mark.isMark).toBe(true)
  })

  it('renders_tp_ladder_with_filled_state: one filled + one pending TP rung', () => {
    const pos: HLPositionState = {
      ...longPosition,
      targetPx: null,
      tpTargetsPx: [50_500, 50_800],
      tpFractions: [0.3, 0.3],
      tranchesFilled: 1,
      runnerFraction: 0.4,
    }
    const rungs = buildLadderRungs(pos)
    const tp1 = rungs.find((r) => r.label === 'TP1')!
    const tp2 = rungs.find((r) => r.label === 'TP2')!
    expect(tp1).toBeDefined()
    expect(tp2).toBeDefined()
    expect(tp1.isFilled).toBe(true)
    expect(tp1.price).toBe(50_500)
    expect(tp2.isFilled).toBeFalsy()
    expect(tp2.price).toBe(50_800)
  })

  it('renders_runner_chip_when_all_tranches_filled: mark rung gets isRunner=true', () => {
    const pos: HLPositionState = {
      ...longPosition,
      targetPx: null,
      tpTargetsPx: [50_500, 50_800],
      tpFractions: [0.3, 0.3],
      tranchesFilled: 2,
      runnerFraction: 0.4,
    }
    const rungs = buildLadderRungs(pos)
    const mark = rungs.find((r) => r.isMark)!
    expect(mark.isRunner).toBe(true)
  })
})
