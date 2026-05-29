import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { formatNumber, formatTime } from './formatters'
import type { HLRecentTrade } from '../../schemas/hyperliquid'

type RecentTradesPaneProps = {
  symbol: string
  trades: HLRecentTrade[]
  loading: boolean
}

export function RecentTradesPane({ symbol, trades, loading }: RecentTradesPaneProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent Trades</CardTitle>
        <Badge variant="accent">{trades.length} prints</Badge>
      </CardHeader>
      <CardContent className="max-h-[320px] space-y-2 overflow-auto">
        {renderBody(symbol, trades, loading)}
      </CardContent>
    </Card>
  )
}

function renderBody(symbol: string, trades: HLRecentTrade[], loading: boolean) {
  if (loading && trades.length === 0) {
    return <SkeletonRows />
  }
  if (trades.length === 0) {
    return (
      <div
        data-testid="recent-trades-empty"
        className="rounded-2xl border border-dashed border-[var(--color-border)] px-3 py-6 text-center text-sm text-[var(--color-text-muted)]"
      >
        No prints for {symbol}.
      </div>
    )
  }
  return trades.map((trade) => <TradeRow key={trade.id} trade={trade} />)
}

function TradeRow({ trade }: { trade: HLRecentTrade }) {
  return (
    <div className="grid grid-cols-[1fr_auto_auto] gap-3 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-2 text-sm">
      <span className={`font-mono ${trade.side === 'buy' ? 'text-[var(--color-success)]' : 'text-[var(--color-danger)]'}`}>
        ${formatNumber(trade.price)}
      </span>
      <span className="font-mono text-[var(--color-text-muted)]">{formatNumber(trade.size, 4)}</span>
      <span className="text-[var(--color-text-faint)]">{formatTime(trade.timestamp)}</span>
    </div>
  )
}

function SkeletonRows() {
  return (
    <div data-testid="recent-trades-skeleton" className="space-y-2">
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          data-testid="recent-trades-skeleton-row"
          className="h-9 animate-pulse rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/40"
        />
      ))}
    </div>
  )
}
