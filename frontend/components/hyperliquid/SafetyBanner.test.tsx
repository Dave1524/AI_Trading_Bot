import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { HLSystemStatus } from '../../schemas/hyperliquid'
import { SafetyBanner } from './SafetyBanner'

const healthyStatus: HLSystemStatus = {
  automationStatus: 'active',
  paperMode: true,
  liveModeEnabled: false,
  stale: false,
  hlFeedStale: false,
  polyDataStale: false,
  halted: false,
  warning: null,
  killSwitchActive: false,
  circuitBreaker: { active: false, reason: null, consecutiveRejects: 0 },
  metrics: { signalsTotal: 0, fillsTotal: 0, rejectsTotal: 0, feedLatencyMs: null },
}

const haltedStatus: HLSystemStatus = {
  ...healthyStatus,
  automationStatus: 'halted',
  halted: true,
  warning: 'circuit_breaker_tripped (consecutive_rejects)',
  killSwitchActive: true,
  circuitBreaker: { active: true, reason: 'consecutive_rejects', consecutiveRejects: 5 },
}

describe('SafetyBanner', () => {
  it('renders nothing when system is healthy and connection is live', () => {
    const { container } = render(
      <SafetyBanner
        systemStatus={healthyStatus}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when systemStatus is null', () => {
    const { container } = render(
      <SafetyBanner
        systemStatus={null}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('renders a danger banner with Reset action when halted', () => {
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/system halted/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /reset circuit breaker/i })).toBeInTheDocument()
  })

  it('humanises snake_case codes in the description and preserves the raw code as a tooltip', () => {
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    const description = screen.getByTestId('safety-banner-description')
    expect(description).toHaveTextContent(/Circuit breaker tripped/i)
    expect(description).toHaveAttribute(
      'title',
      'circuit_breaker_tripped (consecutive_rejects)',
    )
  })

  it('allows long descriptions to wrap rather than clip', () => {
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    const description = screen.getByTestId('safety-banner-description')
    expect(description.className).toMatch(/break-words/)
    expect(description.className).toMatch(/whitespace-normal/)
  })

  it('invokes onResetHalt when the Reset button is clicked', () => {
    const onResetHalt = vi.fn()
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="idle"
        onResetHalt={onResetHalt}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /reset circuit breaker/i }))
    expect(onResetHalt).toHaveBeenCalledTimes(1)
  })

  it('disables the Reset button while resetState is pending', () => {
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="pending"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: /resetting/i })).toBeDisabled()
  })

  it('shows error copy when resetState is error', () => {
    render(
      <SafetyBanner
        systemStatus={haltedStatus}
        connection="live"
        resetState="error"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/reset failed/i)).toBeInTheDocument()
  })

  it('renders a degraded-connection warning banner without Reset button', () => {
    render(
      <SafetyBanner
        systemStatus={healthyStatus}
        connection="reconnecting"
        resetState="idle"
        onResetHalt={vi.fn()}
      />,
    )
    expect(screen.getByText(/reconnecting/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /reset circuit breaker/i })).not.toBeInTheDocument()
  })
})
