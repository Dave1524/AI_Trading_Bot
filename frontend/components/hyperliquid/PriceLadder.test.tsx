import { render, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLPositionState } from '../../schemas/hyperliquid'
import { PriceLadder } from './PriceLadder'

const base: HLPositionState = {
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

function rungKinds(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll('[data-rung]')).map(
    (el) => el.getAttribute('data-rung') ?? '',
  )
}

describe('PriceLadder', () => {
  it('renders rungs top→bottom in price order for a LONG, liq last', () => {
    const { container } = render(<PriceLadder position={base} />)
    expect(rungKinds(container)).toEqual(['target', 'mark', 'entry', 'stop', 'liq'])
  })

  it('places the stop above the target for a SHORT (side-aware)', () => {
    const short: HLPositionState = {
      ...base,
      side: 'short',
      stopPx: 50_250,
      targetPx: 49_000,
      markPrice: 49_800,
    }
    const kinds = rungKinds(render(<PriceLadder position={short} />).container)
    expect(kinds.indexOf('stop')).toBeLessThan(kinds.indexOf('target'))
  })

  it('shows the stop distance in % and R', () => {
    const { container } = render(<PriceLadder position={base} />)
    const stop = container.querySelector('[data-rung="stop"]') as HTMLElement
    expect(within(stop).getByText(/-0\.9%/)).toBeInTheDocument()
    expect(within(stop).getByText(/-1\.00R/)).toBeInTheDocument()
  })

  it('renders the liq rung as — at 1x paper', () => {
    const { container } = render(<PriceLadder position={base} />)
    const liq = container.querySelector('[data-rung="liq"]') as HTMLElement
    expect(within(liq).getByText('—')).toBeInTheDocument()
    expect(within(liq).getByText(/1× paper/)).toBeInTheDocument()
  })

  it('omits the target rung for a stop-only trade', () => {
    const { container } = render(<PriceLadder position={{ ...base, targetPx: null }} />)
    expect(rungKinds(container)).toEqual(['mark', 'entry', 'stop', 'liq'])
  })
})
