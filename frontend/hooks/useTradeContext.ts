import { useEffect, useState } from 'react'
import { apiGet } from '../api/client'
import type { TradeContext } from '../types'

/**
 * Fetch decision context for a single trade (one-shot, no polling).
 */
export function useTradeContext(tradeId: string | undefined) {
  const [data, setData] = useState<TradeContext | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!tradeId) {
      setData(null)
      setError(null)
      setLoading(false)
      return
    }

    let mounted = true
    setLoading(true)

    apiGet<TradeContext>(`/trade-log/${tradeId}/context`)
      .then((result) => {
        if (mounted) {
          setData(result)
          setError(null)
        }
      })
      .catch((e) => {
        if (mounted) {
          setError(e instanceof Error ? e.message : 'Unknown error')
          setData(null)
        }
      })
      .finally(() => {
        if (mounted) setLoading(false)
      })

    return () => { mounted = false }
  }, [tradeId])

  return { data, error, loading }
}
