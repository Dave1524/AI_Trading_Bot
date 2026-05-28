import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { OrderRow } from './OrderRow'
import type { HLOpenOrder } from '../../schemas/hyperliquid'

type OpenOrdersPanelProps = {
  openOrders: HLOpenOrder[]
  cancellingOrderId: string | null
  onCancel: (orderId: string) => void
  symbol: string
  className?: string
}

export function OpenOrdersPanel({
  openOrders,
  cancellingOrderId,
  onCancel,
  symbol,
  className,
}: OpenOrdersPanelProps) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Open Orders</CardTitle>
        <Badge variant="neutral">{openOrders.length}</Badge>
      </CardHeader>
      <CardContent className="max-h-[280px] space-y-2 overflow-auto">
        {openOrders.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-[var(--color-border)] px-3 py-6 text-center text-sm text-[var(--color-text-muted)]">
            No open orders for {symbol}.
          </div>
        ) : (
          openOrders.map((order) => (
            <OrderRow
              key={order.orderId}
              order={order}
              cancelling={cancellingOrderId === order.orderId}
              onCancel={onCancel}
            />
          ))
        )}
      </CardContent>
    </Card>
  )
}
