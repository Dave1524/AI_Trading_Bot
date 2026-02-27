import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { TradeEventsResponse } from '../types'

export function useTradeEvents(limit = 20, refreshMs = 5000) {
  const fetcher = useCallback(
    () => API.tradeEvents(limit) as Promise<TradeEventsResponse>,
    [limit]
  )
  return useFetch(fetcher, refreshMs)
}
