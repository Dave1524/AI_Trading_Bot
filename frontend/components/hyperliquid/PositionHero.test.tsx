import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { PositionHero } from './PositionHero'

describe('PositionHero', () => {
  it('shows unrealized PnL in R with $ and % underneath', () => {
    render(<PositionHero rMultiple={0.45} unrealizedPnlUsd={13.9} unrealizedPnlPct={0.32} />)
    expect(screen.getByText('+0.45R')).toBeInTheDocument()
    expect(screen.getByText(/\+\$13\.90/)).toBeInTheDocument()
    expect(screen.getByText(/\+0\.32%/)).toBeInTheDocument()
  })

  it('renders an em dash for R when rMultiple is unknown (no stop)', () => {
    render(<PositionHero rMultiple={null} unrealizedPnlUsd={-5} unrealizedPnlPct={-0.1} />)
    expect(screen.getByText('—')).toBeInTheDocument()
    expect(screen.getByText(/-\$5\.00/)).toBeInTheDocument()
  })
})
