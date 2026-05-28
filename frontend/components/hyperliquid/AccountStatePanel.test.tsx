import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLAccountState } from '../../schemas/hyperliquid'
import { AccountStatePanel } from './AccountStatePanel'

const _account: HLAccountState = {
  symbol: 'BTC',
  paperMode: true,
  liveModeEnabled: false,
  equityUsd: 1000,
  availableUsd: 800,
  marginUsedUsd: 200,
  unrealizedPnlUsd: 50,
  realizedPnlUsd: 25,
  openPositionCount: 2,
  killSwitchActive: false,
  automationStatus: 'active',
}

describe('AccountStatePanel', () => {
  it('shows em-dash placeholders when account is null', () => {
    render(<AccountStatePanel account={null} />)
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(3)
    expect(screen.getByText('0')).toBeInTheDocument()
  })

  it('renders Paper capital badge when paperMode is true', () => {
    render(<AccountStatePanel account={_account} />)
    expect(screen.getByText('Paper capital')).toBeInTheDocument()
  })

  it('renders Live capital badge when paperMode is false', () => {
    render(<AccountStatePanel account={{ ..._account, paperMode: false }} />)
    expect(screen.getByText('Live capital')).toBeInTheDocument()
  })

  it('renders formatted USD values and position count', () => {
    render(<AccountStatePanel account={_account} />)
    expect(screen.getByText('$1,000.00')).toBeInTheDocument()
    expect(screen.getByText('$800.00')).toBeInTheDocument()
    expect(screen.getByText('$200.00')).toBeInTheDocument()
    expect(screen.getByText('2')).toBeInTheDocument()
  })
})
