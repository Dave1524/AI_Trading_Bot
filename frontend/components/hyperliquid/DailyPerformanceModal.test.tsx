import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { DailyPerformanceModal } from './DailyPerformanceModal'
import { hlDailyPerformanceResponseSchema } from '../../schemas/hyperliquid'
import type { HLDailyPerformanceResponse } from '../../schemas/hyperliquid'

const performance: HLDailyPerformanceResponse = {
  date: '2026-06-12',
  timezone: 'Europe/Amsterdam',
  dayStartMs: 1781215200000,
  dayEndMs: 1781301600000,
  summary: {
    netPnlUsd: 8.6,
    grossPnlUsd: 10,
    totalFeesUsd: 1.3,
    builderFeesUsd: 0.05,
    fundingUsd: -0.1,
    trades: 1,
    wins: 1,
    losses: 0,
    source: 'estimated',
  },
  trades: [
    {
      tradeId: 'hl_BTC_inside',
      symbol: 'BTC',
      side: 'long',
      status: 'closed',
      entryTs: 1781247600000,
      entryPx: 65000,
      size: 0.1,
      setupId: 'hl_trend_continuation',
      exitTs: 1781247900000,
      exitPx: 65100,
      exitReason: 'target_hit',
      grossPnlUsd: 10,
      feeUsd: 1.3,
      builderFeeUsd: 0.05,
      fundingUsd: -0.1,
      netPnlUsd: 8.6,
      realizedR: 0.5,
      source: 'estimated',
      legs: [
        {
          kind: 'entry',
          label: 'Entry',
          ts: 1781247600000,
          px: 65000,
          size: 0.1,
          grossPnlUsd: 0,
          feeUsd: 0.65,
          fundingUsd: 0,
          netPnlUsd: -0.65,
          source: 'estimated',
        },
        {
          kind: 'exit',
          label: 'Exit',
          ts: 1781247900000,
          px: 65100,
          size: 0.1,
          grossPnlUsd: 10,
          feeUsd: 0.65,
          fundingUsd: -0.1,
          netPnlUsd: 9.25,
          source: 'estimated',
        },
      ],
    },
  ],
}

describe('DailyPerformanceModal', () => {
  it('schema validates the daily performance payload', () => {
    expect(hlDailyPerformanceResponseSchema.parse(performance).summary.netPnlUsd).toBe(8.6)
  })

  it('renders summary, source badge, and entry/exit legs', () => {
    render(
      <DailyPerformanceModal
        open
        loading={false}
        error={null}
        data={performance}
        onClose={vi.fn()}
      />,
    )

    expect(screen.getByRole('dialog', { name: /daily performance/i })).toBeInTheDocument()
    expect(screen.getByText('+$8.60')).toBeInTheDocument()
    expect(screen.getAllByText('Estimated').length).toBeGreaterThan(0)
    expect(screen.getByText('hl_BTC_inside')).toBeInTheDocument()
    expect(screen.getByText('Entry')).toBeInTheDocument()
    expect(screen.getByText('Exit')).toBeInTheDocument()
  })

  it('renders empty, loading, and error states', () => {
    const onClose = vi.fn()
    const { rerender } = render(
      <DailyPerformanceModal open loading data={null} error={null} onClose={onClose} />,
    )
    expect(screen.getByText(/loading performance/i)).toBeInTheDocument()

    rerender(<DailyPerformanceModal open loading={false} data={null} error="failed" onClose={onClose} />)
    expect(screen.getByText(/failed/i)).toBeInTheDocument()

    rerender(
      <DailyPerformanceModal
        open
        loading={false}
        error={null}
        data={{ ...performance, summary: { ...performance.summary, trades: 0 }, trades: [] }}
        onClose={onClose}
      />,
    )
    expect(screen.getByText(/no closed trades/i)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /close daily performance/i }))
    expect(onClose).toHaveBeenCalled()
  })
})
