import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { MarketDataResponse } from '../types'

/**
 * Hook for live market data (BTC/ETH candles)
 * Polls /api/market-data/{asset} every 5 seconds
 */
export function useMarketData(
  asset: 'BTC' | 'ETH',
  timeframe: '1m' | '5m' = '1m',
  refreshMs = 5000
) {
  const fetcher = useCallback(
    () => API.marketData(asset, timeframe) as Promise<MarketDataResponse>,
    [asset, timeframe]
  )
  return useFetch(fetcher, refreshMs)
}
