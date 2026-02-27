import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { PolymarketMarketsResponse } from '../types'

/**
 * Hook for Polymarket binary markets
 * Polls /api/polymarket/markets every 10 seconds
 */
export function usePolymarketMarkets(refreshMs = 10000) {
  const fetcher = useCallback(
    () => API.polymarketMarkets() as Promise<PolymarketMarketsResponse>,
    []
  )
  return useFetch(fetcher, refreshMs)
}
