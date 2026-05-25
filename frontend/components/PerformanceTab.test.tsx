import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { PerformanceTab, type PerformanceColumn } from './PerformanceTab'

type Row = {
  market_slug: string
  trade_count: number
  win_rate: number
  total_pnl_usdc: number
  avg_pnl_usdc: number
}

const SAMPLE: Row[] = [
  { market_slug: 'btc-up', trade_count: 7, win_rate: 0.71, total_pnl_usdc: 12.5, avg_pnl_usdc: 1.78 },
  { market_slug: 'eth-up', trade_count: 3, win_rate: 0.33, total_pnl_usdc: -4.2, avg_pnl_usdc: -1.4 },
  { market_slug: 'sol-up', trade_count: 11, win_rate: 0.55, total_pnl_usdc: 8.1, avg_pnl_usdc: 0.74 },
]

const COLUMNS: ReadonlyArray<PerformanceColumn<Row>> = [
  { key: 'market_slug', label: 'Market', align: 'left' },
  { key: 'trade_count', label: 'Trades', align: 'right' },
  { key: 'win_rate', label: 'Win Rate', align: 'right' },
  { key: 'total_pnl_usdc', label: 'Total P&L', align: 'right' },
  { key: 'avg_pnl_usdc', label: 'Avg P&L', align: 'right' },
]

function makeFetcher(rows: Row[] | Promise<Row[]>) {
  return vi.fn(() => (rows instanceof Promise ? rows : Promise.resolve(rows)))
}

describe('PerformanceTab', () => {
  it('renders one body row per fetched record', async () => {
    render(
      <PerformanceTab<Row>
        columns={COLUMNS}
        fetcher={makeFetcher(SAMPLE)}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading market data..."
      />,
    )
    await waitFor(() => expect(screen.getByText('btc-up')).toBeInTheDocument())
    const rows = screen.getAllByRole('row')
    // 1 header row + 3 data rows
    expect(rows).toHaveLength(4)
  })

  it('toggles sort direction on repeated column header clicks', async () => {
    render(
      <PerformanceTab<Row>
        columns={COLUMNS}
        fetcher={makeFetcher(SAMPLE)}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading"
      />,
    )
    await waitFor(() => expect(screen.getByText('btc-up')).toBeInTheDocument())

    const firstSlug = () => {
      const dataRows = screen.getAllByRole('row').slice(1)
      return within(dataRows[0]).getAllByRole('cell')[0].textContent
    }

    // Default sort: trade_count desc → sol-up(11), btc-up(7), eth-up(3)
    expect(firstSlug()).toBe('sol-up')

    // Click 'Market' header — new column defaults to descending alpha (sol-up first)
    fireEvent.click(screen.getByText(/Market/))
    expect(firstSlug()).toBe('sol-up')

    // Click again on the same column toggles → ascending (btc-up first)
    fireEvent.click(screen.getByText(/Market/))
    expect(firstSlug()).toBe('btc-up')
  })

  it('shows the loading label before data arrives', () => {
    const never = new Promise<Row[]>(() => {})
    render(
      <PerformanceTab<Row>
        columns={COLUMNS}
        fetcher={makeFetcher(never)}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading market data..."
      />,
    )
    expect(screen.getByText('Loading market data...')).toBeInTheDocument()
  })

  it('shows the error message when the fetcher rejects', async () => {
    const fetcher = vi.fn(() => Promise.reject(new Error('boom')))
    render(
      <PerformanceTab<Row>
        columns={COLUMNS}
        fetcher={fetcher}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading"
      />,
    )
    await waitFor(() => expect(screen.getByText('boom')).toBeInTheDocument())
  })

  it('shows an empty state when the fetcher returns no rows', async () => {
    render(
      <PerformanceTab<Row>
        columns={COLUMNS}
        fetcher={makeFetcher([])}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading"
      />,
    )
    await waitFor(() =>
      expect(screen.getByText('No trades recorded yet.')).toBeInTheDocument(),
    )
  })

  it('applies a custom format callback', async () => {
    const columns: PerformanceColumn<Row>[] = [
      { key: 'market_slug', label: 'Market', align: 'left' },
      {
        key: 'win_rate',
        label: 'Win Rate',
        align: 'right',
        format: (row) => `${(row.win_rate * 100).toFixed(1)}%`,
      },
    ]
    render(
      <PerformanceTab<Row>
        columns={columns}
        fetcher={makeFetcher(SAMPLE)}
        rowKey={(r) => r.market_slug}
        loadingLabel="Loading"
      />,
    )
    await waitFor(() => expect(screen.getByText('71.0%')).toBeInTheDocument())
  })
})
