import { useEffect, useState } from 'react'
import { API } from '../api/client'
import type { TradeContext } from '../types'

export function useTradeContext(tradeId: string | undefined) {
  const [data, setData] = useState<TradeContext | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [prevTradeId, setPrevTradeId] = useState<string | undefined>(tradeId)

  if (tradeId !== prevTradeId) {
    setPrevTradeId(tradeId)
    setData(null)
    setError(null)
    setLoading(Boolean(tradeId))
  }

  useEffect(() => {
    if (!tradeId) return

    let mounted = true

    API.tradeContext(tradeId)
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

    return () => {
      mounted = false
    }
  }, [tradeId])

  return { data, error, loading }
}
