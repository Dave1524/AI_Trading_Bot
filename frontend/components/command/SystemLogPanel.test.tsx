import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { Trade, TradeEvent } from '../../types'
import { SystemLogPanel, buildMergedLog, type LogEntry } from './SystemLogPanel'

const _event: TradeEvent = {
  trade_id: 't1',
  type: 'trade',
  time: '12:01:00',
  outcome: 'win',
  direction: 'YES',
  pnl_pct: 0.05,
  setup_id: 'spring',
  size: 20,
  msg: 'filled',
  market_id: 'market-1',
  exit_reason_code: 'tp',
  timestamp_placed: 1700000000,
  timestamp_fill: 1700000001,
  expected_cost_bps: 5,
  realized_cost_bps: 6,
  gas_usd: 0.1,
  llm_usd: 0.01,
}

const _logEntry: LogEntry = { kind: 'log', log: { time: '12:00:00', level: 'warn', msg: 'staleness warning' } }
const _tradeEntry: LogEntry = { kind: 'trade', event: _event }

describe('SystemLogPanel', () => {
  it('renders a plain log line with its level tag and message', () => {
    render(<SystemLogPanel mergedLog={[_logEntry]} trades={[]} onSelectTrade={vi.fn()} />)
    expect(screen.getByText('[WARN]')).toBeInTheDocument()
    expect(screen.getByText('staleness warning')).toBeInTheDocument()
  })

  it('renders a trade log entry with WIN label and signed pnl', () => {
    render(<SystemLogPanel mergedLog={[_tradeEntry]} trades={[]} onSelectTrade={vi.fn()} />)
    expect(screen.getByText('WIN')).toBeInTheDocument()
    expect(screen.getByText('+5.00%')).toBeInTheDocument()
  })

  it('fires onSelectTrade when a trade entry is clicked', () => {
    const onSelectTrade = vi.fn()
    render(<SystemLogPanel mergedLog={[_tradeEntry]} trades={[]} onSelectTrade={onSelectTrade} />)
    fireEvent.click(screen.getByText('WIN'))
    expect(onSelectTrade).toHaveBeenCalledWith(_event)
  })

  it('renders the risk-limit rows', () => {
    render(<SystemLogPanel mergedLog={[]} trades={[]} onSelectTrade={vi.fn()} />)
    expect(screen.getByText('Per Trade')).toBeInTheDocument()
    expect(screen.getByText('Daily Loss')).toBeInTheDocument()
    expect(screen.getByText('Open Positions')).toBeInTheDocument()
  })

  it('counts open positions from unfilled trades in the risk panel', () => {
    const trades: Trade[] = [{ filled: false }, { filled: true }, { filled: false }]
    render(<SystemLogPanel mergedLog={[]} trades={trades} onSelectTrade={vi.fn()} />)
    expect(screen.getByText('2 / 3')).toBeInTheDocument()
  })
})

describe('buildMergedLog', () => {
  it('merges logs and trade events into a single list', () => {
    const result = buildMergedLog(
      [{ time: '12:00:00', level: 'info', msg: 'a' }],
      [_event],
    )
    expect(result).toHaveLength(2)
  })

  it('sorts entries by time descending (most recent first)', () => {
    const result = buildMergedLog(
      [
        { time: '12:00:00', level: 'info', msg: 'older' },
        { time: '12:05:00', level: 'info', msg: 'newer' },
      ],
      [],
    )
    expect(result[0].kind === 'log' && result[0].log.msg).toBe('newer')
  })
})
