import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLSystemStatus } from '../../schemas/hyperliquid'
import { SystemRibbon } from './SystemRibbon'

const nominal: HLSystemStatus = {
  automationStatus: 'active',
  paperMode: true,
  liveModeEnabled: false,
  stale: false,
  hlFeedStale: false,
  polyDataStale: false,
  halted: false,
  paused: false,
  warning: null,
  killSwitchActive: false,
  circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
  metrics: { signalsTotal: 0, fillsTotal: 0, rejectsTotal: 0, feedLatencyMs: null },
}

const halted: HLSystemStatus = {
  ...nominal,
  halted: true,
  automationStatus: 'halted',
  warning: 'circuit_breaker_tripped',
  killSwitchActive: true,
  circuitBreaker: { active: true, reason: 'consecutive_rejects', consecutiveRejects: 5 },
}

const paused: HLSystemStatus = { ...nominal, paused: true }

describe('SystemRibbon', () => {
  it('renders nothing when nominal and connection live', () => {
    const { container } = render(
      <SystemRibbon
        systemStatus={nominal}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when systemStatus is null', () => {
    const { container } = render(
      <SystemRibbon systemStatus={null} connection="live" resetState="idle" onResetHalt={vi.fn()} />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('shows halt ribbon with Reset button when halted', () => {
    render(
      <SystemRibbon
        systemStatus={halted}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/halted/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /reset/i })).toBeInTheDocument()
  })

  it('shows consecutive-rejects count in halt ribbon', () => {
    render(
      <SystemRibbon
        systemStatus={halted}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/5/)).toBeInTheDocument()
  })

  it('shows paused ribbon with Reset button (reset now clears the drawdown pause)', () => {
    render(
      <SystemRibbon
        systemStatus={paused}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/paused/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /reset/i })).toBeInTheDocument()
  })

  it('shows connection-degraded ribbon without Reset button', () => {
    render(
      <SystemRibbon
        systemStatus={nominal}
        connection="reconnecting"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/reconnecting/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /reset/i })).not.toBeInTheDocument()
  })

  it('calls onResetHalt when Reset is clicked', () => {
    const fn = vi.fn()
    render(
      <SystemRibbon systemStatus={halted} connection="live" resetState="idle" onResetHalt={fn} />,
    )
    fireEvent.click(screen.getByRole('button', { name: /reset/i }))
    expect(fn).toHaveBeenCalledTimes(1)
  })

  it('disables Reset while pending', () => {
    render(
      <SystemRibbon
        systemStatus={halted}
        connection="live"
        resetState="pending"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByRole('button')).toBeDisabled()
  })
})
