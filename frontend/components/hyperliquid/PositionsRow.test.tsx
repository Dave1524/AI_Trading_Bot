import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { PositionsRow } from './PositionsRow'
import type { HLPositionState } from '../../schemas/hyperliquid'

const btcPosition: HLPositionState = {
  symbol: 'BTC',
  side: 'long',
  size: 0.1,
  entryPrice: 64000,
  markPrice: 65000,
  unrealizedPnlUsd: 100,
  unrealizedPnlPct: 1.56,
  marginUsedUsd: 450,
  leverage: 1,
  lastUpdated: Date.now(),
  source: 'test',
  stopPx: 63500,
  targetPx: 66000,
  lifecycle: 'ACTIVE',
  openedAtMs: Date.now() - 300_000,
  rMultiple: 0.4,
  rDistance: 500,
}

describe('PositionsRow', () => {
  it('renders symbol', () => {
    render(<PositionsRow position={btcPosition} isSelected={false} onSelect={vi.fn()} nowMs={Date.now()} />)
    expect(screen.getByText('BTC')).toBeInTheDocument()
  })

  it('renders side', () => {
    render(<PositionsRow position={btcPosition} isSelected={false} onSelect={vi.fn()} nowMs={Date.now()} />)
    expect(screen.getByText(/long/i)).toBeInTheDocument()
  })

  it('renders stop price', () => {
    render(<PositionsRow position={btcPosition} isSelected={false} onSelect={vi.fn()} nowMs={Date.now()} />)
    expect(screen.getByText(/63,500/)).toBeInTheDocument()
  })

  it('renders lifecycle state chip (ACTIVE maps to Protected)', () => {
    render(<PositionsRow position={btcPosition} isSelected={false} onSelect={vi.fn()} nowMs={Date.now()} />)
    // EngineStateChip maps lifecycle='ACTIVE' → label 'Protected'
    expect(screen.getByText(/protected/i)).toBeInTheDocument()
  })

  it('calls onSelect when row is clicked', () => {
    const onSelect = vi.fn()
    render(<PositionsRow position={btcPosition} isSelected={false} onSelect={onSelect} nowMs={Date.now()} />)
    fireEvent.click(screen.getByRole('row'))
    expect(onSelect).toHaveBeenCalledWith('BTC')
  })

  it('applies selected styling when isSelected', () => {
    render(<PositionsRow position={btcPosition} isSelected={true} onSelect={vi.fn()} nowMs={Date.now()} />)
    expect(screen.getByRole('row')).toHaveAttribute('aria-selected', 'true')
  })
})
