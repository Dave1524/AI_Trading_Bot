import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { formatNumber } from './formatters'
import type { HLOpenOrder } from '../../schemas/hyperliquid'

type OrderRowProps = {
  order: HLOpenOrder
  cancelling: boolean
  onCancel: (orderId: string) => void
}

const _CANCELLABLE_STATUSES = new Set(['open', 'pending'])

export function OrderRow({ order, cancelling, onCancel }: OrderRowProps) {
  const canCancel = _CANCELLABLE_STATUSES.has(order.status)
  return (
    <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-3">
      <div className="mb-1 flex items-center justify-between gap-2">
        <span className="font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">
          {order.side} {order.orderType}
        </span>
        <Badge variant={order.status === 'filled' ? 'success' : order.status === 'cancelled' ? 'danger' : 'accent'}>
          {order.status}
        </Badge>
      </div>
      <div className="grid grid-cols-2 gap-2 text-sm text-[var(--color-text-muted)]">
        <span>{order.symbol}</span>
        <span className="text-right font-mono">{formatNumber(order.size, 4)}</span>
        <span>Lev {formatNumber(order.leverage, 1)}x</span>
        <span className="text-right font-mono">
          {order.limitPrice != null ? `$${formatNumber(order.limitPrice)}` : 'Market'}
        </span>
      </div>
      {canCancel && (
        <div className="mt-2 flex justify-end">
          <Button
            size="sm"
            variant="ghost"
            disabled={cancelling}
            onClick={() => onCancel(order.orderId)}
          >
            {cancelling ? 'Cancelling…' : 'Cancel'}
          </Button>
        </div>
      )}
    </div>
  )
}
