import { API } from '../api/client'
import { pnlTone } from '../lib/pnlTone'
import { formatSignedPct } from '../lib/signedFormatters'
import type { MarketSummary } from '../schemas/trade'
import { PerformanceTab, type PerformanceColumn } from './PerformanceTab'

const COLUMNS: ReadonlyArray<PerformanceColumn<MarketSummary>> = [
  { key: 'market_slug', label: 'Market', align: 'left' },
  { key: 'trade_count', label: 'Trades', align: 'right' },
  {
    key: 'win_rate',
    label: 'Win Rate',
    align: 'right',
    format: (row) => `${(row.win_rate * 100).toFixed(1)}%`,
    tone: (row) => (row.win_rate >= 0.5 ? 'success' : 'danger'),
  },
  {
    key: 'total_pnl_usdc',
    label: 'Total P&L',
    align: 'right',
    format: (row) => formatSignedPct(row.total_pnl_usdc * 100),
    tone: (row) => pnlTone(row.total_pnl_usdc),
  },
  {
    key: 'avg_pnl_usdc',
    label: 'Avg P&L',
    align: 'right',
    format: (row) => formatSignedPct(row.avg_pnl_usdc * 100),
    tone: (row) => pnlTone(row.avg_pnl_usdc),
  },
]

export function PerformanceByMarketTab() {
  return (
    <PerformanceTab<MarketSummary>
      columns={COLUMNS}
      fetcher={API.tradeLogMarkets}
      rowKey={(row) => row.market_slug}
      loadingLabel="Loading market data..."
    />
  )
}
