import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLEventLogEntry } from '../../schemas/hyperliquid'
import { EventLogPanel } from './EventLogPanel'

const _baseEvent: HLEventLogEntry = {
  id: 'e1',
  timestamp: 1710000000000,
  symbol: 'BTC',
  kind: 'system',
  level: 'info',
  title: 'Heartbeat',
  detail: 'OK',
  status: null,
  reasonCode: null,
}

describe('EventLogPanel', () => {
  it('renders the count badge matching the events array length', () => {
    render(<EventLogPanel events={[_baseEvent, { ..._baseEvent, id: 'e2' }]} />)
    expect(screen.getByText('2 events')).toBeInTheDocument()
  })

  it('renders no event rows when events is empty', () => {
    render(<EventLogPanel events={[]} />)
    expect(screen.queryByText(/heartbeat/i)).not.toBeInTheDocument()
    expect(screen.getByText('0 events')).toBeInTheDocument()
  })

  it('renders title and detail for each event', () => {
    render(<EventLogPanel events={[_baseEvent]} />)
    expect(screen.getByText('Heartbeat')).toBeInTheDocument()
    expect(screen.getByText('OK')).toBeInTheDocument()
  })

  it('renders no status badge when status is null', () => {
    render(<EventLogPanel events={[{ ..._baseEvent, status: null }]} />)
    expect(screen.queryByText(/halted/i)).not.toBeInTheDocument()
  })

  it('renders the humanised status when status is present', () => {
    render(
      <EventLogPanel
        events={[{ ..._baseEvent, status: 'circuit_breaker_tripped', level: 'error' }]}
      />,
    )
    expect(screen.getByText(/circuit breaker tripped/i)).toBeInTheDocument()
  })

  it('renders a humanised kind chip beside each event title', () => {
    render(
      <EventLogPanel
        events={[
          { ..._baseEvent, kind: 'exit', title: 'LONG take-profit', level: 'success', reasonCode: 'exit.target_hit' },
        ]}
      />,
    )
    expect(screen.getByText('Exit')).toBeInTheDocument()
    expect(screen.getByText('LONG take-profit')).toBeInTheDocument()
  })

  it('exposes the raw reason code as the kind chip tooltip', () => {
    render(
      <EventLogPanel
        events={[{ ..._baseEvent, kind: 'exit', level: 'success', reasonCode: 'exit.target_hit' }]}
      />,
    )
    expect(screen.getByText('Exit')).toHaveAttribute('title', 'exit.target_hit')
  })
})
