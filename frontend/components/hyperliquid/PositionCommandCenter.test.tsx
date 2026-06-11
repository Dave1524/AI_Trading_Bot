import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PositionCommandCenter } from './PositionCommandCenter'
import type { HLPositionState } from '../../schemas/hyperliquid'
import { resetHyperliquidStores, useAccountStore, useSessionStore } from '../../stores/hyperliquid'

const sample: HLPositionState = {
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
  rDistance: 250,
  lifecycle: 'TRAILING',
  openedAtMs: 1_700_000_000_000,
  maeR: -0.4,
  mfeR: 1.2,
  regimeAtEntry: 'trending_up',
  timeStopSec: 3600,
  setupId: 'hl_mean_reversion',
  confidence: 0.65,
  initialRiskUsd: 125,
  rMultiple: 0.8,
  stopDistancePct: -0.9,
  stopDistanceR: -1,
  targetDistancePct: 0.6,
  targetDistanceR: 2,
  trailActive: true,
  liqPx: null,
}

function seed(position: HLPositionState | null) {
  useAccountStore.setState({ position })
  useSessionStore.setState({ lastSyncAt: 1_700_000_300_000 })
}

afterEach(() => {
  resetHyperliquidStores()
})

describe('PositionCommandCenter', () => {
  it('renders the flat state with no ladder when there is no position', () => {
    seed(null)
    render(<PositionCommandCenter closeDisabled={false} onClosePosition={vi.fn()} />)
    expect(screen.getByText(/flat/i)).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: /price ladder/i })).not.toBeInTheDocument()
  })

  it('renders the R hero, ladder and engine state for an open position', () => {
    seed(sample)
    render(<PositionCommandCenter closeDisabled={false} onClosePosition={vi.fn()} />)
    expect(screen.getByText('+0.80R')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: /price ladder/i })).toBeInTheDocument()
    expect(screen.getByText('Trailing')).toBeInTheDocument()
    expect(screen.getByText('hl_mean_reversion')).toBeInTheDocument()
  })

  it('closes with the opposite side and current size (Slice A wiring preserved)', () => {
    seed(sample)
    const onClosePosition = vi.fn()
    render(<PositionCommandCenter closeDisabled={false} onClosePosition={onClosePosition} />)
    fireEvent.click(screen.getByRole('button', { name: /close/i }))
    expect(onClosePosition).toHaveBeenCalledWith('sell', 0.5)
  })

  it('disables the Close button when closeDisabled is true', () => {
    seed(sample)
    render(<PositionCommandCenter closeDisabled={true} onClosePosition={vi.fn()} />)
    expect(screen.getByRole('button', { name: /close/i })).toBeDisabled()
  })
})
