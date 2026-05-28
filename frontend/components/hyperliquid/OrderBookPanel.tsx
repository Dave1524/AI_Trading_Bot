import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { formatNumber } from './formatters'
import type { HLOrderBook, HLOrderBookLevel } from '../../schemas/hyperliquid'

type OrderBookPanelProps = {
  orderBook: HLOrderBook | null
  className?: string
}

export function OrderBookPanel({ orderBook, className }: OrderBookPanelProps) {
  return (
    <Card className={`min-h-[520px] ${className ?? ''}`}>
      <CardHeader>
        <CardTitle>Order Book</CardTitle>
        <Badge variant="neutral">
          {orderBook?.spreadBps != null ? `${formatNumber(orderBook.spreadBps)} bps` : 'No book'}
        </Badge>
      </CardHeader>
      <CardContent className="grid h-full grid-rows-[1fr_auto_1fr] gap-3">
        <div className="overflow-auto">
          <_LevelRows levels={orderBook?.asks ?? []} side="asks" />
        </div>
        <_SpreadTile spread={orderBook?.spread ?? null} />
        <div className="overflow-auto">
          <_LevelRows levels={orderBook?.bids ?? []} side="bids" />
        </div>
      </CardContent>
    </Card>
  )
}

function _LevelRows({ levels, side }: { levels: HLOrderBookLevel[]; side: 'bids' | 'asks' }) {
  const colorClass =
    side === 'bids' ? 'text-[var(--color-success)]' : 'text-[var(--color-danger)]'
  return (
    <div className="space-y-1.5">
      {levels.map((level) => (
        <div
          key={`${side}-${level.price}-${level.size}`}
          className="grid grid-cols-[1fr_1fr] rounded-xl border border-transparent px-3 py-2 text-xs hover:border-[var(--color-border)] hover:bg-[var(--color-surface)]/75"
        >
          <span className={`font-mono ${colorClass}`}>{formatNumber(level.price)}</span>
          <span className="font-mono text-right text-[var(--color-text-muted)]">
            {formatNumber(level.size, 4)}
          </span>
        </div>
      ))}
    </div>
  )
}

function _SpreadTile({ spread }: { spread: number | null }) {
  return (
    <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-3 text-center">
      <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
        Spread
      </div>
      <div className="font-mono text-xl font-semibold">
        {spread != null ? `$${formatNumber(spread, 2)}` : '—'}
      </div>
    </div>
  )
}
