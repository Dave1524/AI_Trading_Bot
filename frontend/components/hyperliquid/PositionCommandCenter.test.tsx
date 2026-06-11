import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PositionCommandCenter } from './PositionCommandCenter'
import type { ManualIntentHandlers } from '../../hooks/useManualIntents'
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

function makeIntents(): ManualIntentHandlers {
  return {
    close: vi.fn(),
    closePartial: vi.fn(),
    stopBreakeven: vi.fn(),
    adjustStop: vi.fn(),
    adjustTarget: vi.fn(),
  }
}

function renderCenter(
  intents: ManualIntentHandlers = makeIntents(),
  overrides: Partial<Parameters<typeof PositionCommandCenter>[0]> = {},
) {
  return render(
    <PositionCommandCenter
      intents={intents}
      intentPending={false}
      toast={null}
      onDismissToast={vi.fn()}
      {...overrides}
    />,
  )
}

afterEach(() => {
  resetHyperliquidStores()
})

describe('PositionCommandCenter', () => {
  it('renders the flat state with no ladder when there is no position', () => {
    seed(null)
    renderCenter()
    expect(screen.getByText(/flat/i)).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: /price ladder/i })).not.toBeInTheDocument()
  })

  it('renders the R hero, ladder and engine state for an open position', () => {
    seed(sample)
    renderCenter()
    expect(screen.getByText('+0.80R')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: /price ladder/i })).toBeInTheDocument()
    expect(screen.getByText('Trailing')).toBeInTheDocument()
    expect(screen.getByText('hl_mean_reversion')).toBeInTheDocument()
  })

  it('dispatches a close intent (no fake-book order)', () => {
    seed(sample)
    const intents = makeIntents()
    renderCenter(intents)
    fireEvent.click(screen.getByRole('button', { name: /^close$/i }))
    expect(intents.close).toHaveBeenCalledTimes(1)
  })

  it('dispatches a partial-close intent with the selected fraction', () => {
    seed(sample)
    const intents = makeIntents()
    renderCenter(intents)
    fireEvent.click(screen.getByRole('button', { name: '25%' }))
    fireEvent.click(screen.getByRole('button', { name: /close 25%/i }))
    expect(intents.closePartial).toHaveBeenCalledWith(0.25)
  })

  it('dispatches stop-breakeven and stop/target adjustments', () => {
    seed(sample)
    const intents = makeIntents()
    renderCenter(intents)
    fireEvent.click(screen.getByRole('button', { name: /stop → be/i }))
    expect(intents.stopBreakeven).toHaveBeenCalledTimes(1)

    fireEvent.change(screen.getByLabelText('Stop price'), { target: { value: '49900' } })
    fireEvent.click(screen.getByRole('button', { name: /set stop/i }))
    expect(intents.adjustStop).toHaveBeenCalledWith(49_900)

    fireEvent.change(screen.getByLabelText('Target price'), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: /set target/i }))
    expect(intents.adjustTarget).toHaveBeenCalledWith(0)
  })

  it('disables actions while an intent is pending', () => {
    seed(sample)
    renderCenter(makeIntents(), { intentPending: true })
    expect(screen.getByRole('button', { name: /^close$/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /stop → be/i })).toBeDisabled()
  })

  it('renders the ack toast', () => {
    seed(sample)
    renderCenter(makeIntents(), {
      toast: { status: 'rejected', action: 'adjust_stop', reason: 'stop_widen_blocked' },
    })
    expect(screen.getByRole('status')).toHaveTextContent('stop_widen_blocked')
  })
})
