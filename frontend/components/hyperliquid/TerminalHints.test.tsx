import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLTerminalHint } from '../../schemas/hyperliquid'
import { TerminalHints } from './TerminalHints'

const _staleSignal: HLTerminalHint = {
  kind: 'stale_signal',
  signalAgeSec: 42,
  message: 'Last signal was 42s ago',
}

const _staleFeatures: HLTerminalHint = {
  kind: 'stale_features',
  feedLatencyMs: 1500,
  message: 'Feature feed is lagging',
}

const _fills: HLTerminalHint = {
  kind: 'fills_on_other_symbols',
  symbols: ['ETH'],
  counts: { ETH: 2 },
  message: '2 fills on ETH',
}

describe('TerminalHints', () => {
  it('renders nothing when hints is empty', () => {
    const { container } = render(<TerminalHints hints={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders stale_signal as warning banner with title "Stale strategy signal"', () => {
    render(<TerminalHints hints={[_staleSignal]} />)
    expect(screen.getByText('Stale strategy signal')).toBeInTheDocument()
    expect(screen.getByText(_staleSignal.message)).toBeInTheDocument()
  })

  it('renders stale_features with title "Stale feature feed"', () => {
    render(<TerminalHints hints={[_staleFeatures]} />)
    expect(screen.getByText('Stale feature feed')).toBeInTheDocument()
  })

  it('renders fills_on_other_symbols with title "Activity on other symbols"', () => {
    render(<TerminalHints hints={[_fills]} />)
    expect(screen.getByText('Activity on other symbols')).toBeInTheDocument()
  })
})
