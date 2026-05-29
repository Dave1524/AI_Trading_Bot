import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { AgentStatus } from '../../types'
import { HealthPanel, buildAgentStatuses } from './HealthPanel'

const _agents: AgentStatus[] = [
  { name: 'Data Ingestion', status: 'active', latency: '—', icon: '◉' },
  { name: 'Risk Manager', status: 'idle', latency: '—', icon: '◆' },
]

function _renderPanel(overrides: Partial<React.ComponentProps<typeof HealthPanel>> = {}) {
  const props: React.ComponentProps<typeof HealthPanel> = {
    botState: 'running',
    dockerStatus: 'running',
    onBotToggle: vi.fn(),
    winRate: 55,
    pnl: 10,
    tradesCount: 3,
    tradeSource: 'sqlite',
    tradesLoading: false,
    diagnostics: null,
    diagnosticsLoading: false,
    agentStatuses: _agents,
    ...overrides,
  }
  render(<HealthPanel {...props} />)
  return props
}

describe('HealthPanel', () => {
  it('fires onBotToggle when the power button is clicked', () => {
    const onBotToggle = vi.fn()
    _renderPanel({ botState: 'stopped', onBotToggle })
    fireEvent.click(screen.getByRole('button'))
    expect(onBotToggle).toHaveBeenCalledTimes(1)
  })

  it('disables the power button while starting', () => {
    _renderPanel({ botState: 'starting' })
    expect(screen.getByRole('button')).toBeDisabled()
  })

  it('disables the power button while stopping', () => {
    _renderPanel({ botState: 'stopping' })
    expect(screen.getByRole('button')).toBeDisabled()
  })

  it('enables the power button when stopped', () => {
    _renderPanel({ botState: 'stopped' })
    expect(screen.getByRole('button')).not.toBeDisabled()
  })

  it('renders the uppercased docker status', () => {
    _renderPanel({ dockerStatus: 'running' })
    expect(screen.getByText('DOCKER: RUNNING')).toBeInTheDocument()
  })

  it('renders the metric tile values it is given', () => {
    _renderPanel({ winRate: 62.5, tradesCount: 9 })
    expect(screen.getByText('62.5%')).toBeInTheDocument()
    expect(screen.getByText('9')).toBeInTheDocument()
  })

  it('renders one row per agent status', () => {
    _renderPanel()
    expect(screen.getByText('Data Ingestion')).toBeInTheDocument()
    expect(screen.getByText('Risk Manager')).toBeInTheDocument()
  })

  it('shows the online count when running and offline count otherwise', () => {
    _renderPanel({ botState: 'running' })
    expect(screen.getByText('5/5 ONLINE')).toBeInTheDocument()
  })

  it('shows the offline count when not running', () => {
    _renderPanel({ botState: 'stopped' })
    expect(screen.getByText('0/5 ONLINE')).toBeInTheDocument()
  })
})

describe('buildAgentStatuses', () => {
  it('returns an empty array when agents is undefined', () => {
    expect(buildAgentStatuses(undefined)).toEqual([])
  })

  it('maps known agent keys to display names and active/idle status', () => {
    const result = buildAgentStatuses({ ta: { connected: true }, risk: { connected: false } })
    expect(result).toEqual([
      { name: 'Technical Analysis', status: 'active', latency: '—', icon: '◈' },
      { name: 'Risk Manager', status: 'idle', latency: '—', icon: '◆' },
    ])
  })

  it('falls back to the raw key and a default icon for unknown agents', () => {
    const result = buildAgentStatuses({ mystery: { connected: true } })
    expect(result[0]).toMatchObject({ name: 'mystery', icon: '○', status: 'active' })
  })
})
