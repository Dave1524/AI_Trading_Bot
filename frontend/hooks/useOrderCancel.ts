import { useCallback, useState } from 'react'

import { cancelHLOrder } from '../api/hyperliquid'

type UseOrderCancelResult = {
  cancellingOrderId: string | null
  cancelOrder: (orderId: string) => Promise<void>
}

export function useOrderCancel(refreshSnapshot: () => Promise<void>): UseOrderCancelResult {
  const [cancellingOrderId, setCancellingOrderId] = useState<string | null>(null)

  const cancelOrder = useCallback(
    async (orderId: string) => {
      if (cancellingOrderId) return
      setCancellingOrderId(orderId)
      try {
        await cancelHLOrder(orderId)
        await refreshSnapshot()
      } finally {
        setCancellingOrderId(null)
      }
    },
    [cancellingOrderId, refreshSnapshot],
  )

  return { cancellingOrderId, cancelOrder }
}
