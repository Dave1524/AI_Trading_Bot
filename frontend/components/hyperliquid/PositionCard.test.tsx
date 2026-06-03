import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLPositionState } from '../../schemas/hyperliquid'
import { PositionCard } from './PositionCard'

const samplePosition: HLPositionState = {
  symbol: 'BTC',
  side: 'long',
  size: 0.4321,
  entryPrice: 65000,
  markPrice: 65250,
  unrealizedPnlUsd: 108.025,
  unrealizedPnlPct: 0.38,
  marginUsedUsd: 8800,
  leverage: 3,
  lastUpdated: 1710000005000,
  source: 'hl_executor_positions',
}

describe('PositionCard', () => {
  it('renders the flat state with no Close button when position is null', () => {
    render(<PositionCard position={null} closeDisabled={false} onClosePosition={vi.fn()} />)
    expect(screen.getByText(/flat/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /close/i })).not.toBeInTheDocument()
  })

  it('renders all six tile values fully visible', () => {
    render(<PositionCard position={samplePosition} closeDisabled={false} onClosePosition={vi.fn()} />)
    expect(screen.getByText('0.4321')).toBeInTheDocument()
    expect(screen.getByText('$65,000.00')).toBeInTheDocument()
    expect(screen.getByText('$65,250.00')).toBeInTheDocument()
    expect(screen.getByText('+$108.03')).toBeInTheDocument()
    expect(screen.getByText('+0.38%')).toBeInTheDocument()
    expect(screen.getByText('$8,800.00')).toBeInTheDocument()
  })

  it('calls onClosePosition with the opposite side and current size when clicked', () => {
    const onClosePosition = vi.fn()
    render(
      <PositionCard position={samplePosition} closeDisabled={false} onClosePosition={onClosePosition} />,
    )
    fireEvent.click(screen.getByRole('button', { name: /close/i }))
    expect(onClosePosition).toHaveBeenCalledWith('sell', 0.4321)
  })

  it('sends a buy side when the position is short', () => {
    const onClosePosition = vi.fn()
    render(
      <PositionCard
        position={{ ...samplePosition, side: 'short', size: 0.2 }}
        closeDisabled={false}
        onClosePosition={onClosePosition}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /close/i }))
    expect(onClosePosition).toHaveBeenCalledWith('buy', 0.2)
  })

  it('disables the Close button when closeDisabled is true', () => {
    render(
      <PositionCard position={samplePosition} closeDisabled={true} onClosePosition={vi.fn()} />,
    )
    expect(screen.getByRole('button', { name: /close/i })).toBeDisabled()
  })
})
