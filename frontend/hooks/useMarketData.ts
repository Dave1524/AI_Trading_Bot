import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useMarketData(
  asset: 'BTC' | 'ETH',
  timeframe: '1m' | '5m' = '1m',
  refreshMs = 5000,
) {
  const fetcher = useCallback(() => API.marketData(asset, timeframe), [asset, timeframe])
  return useFetch(fetcher, refreshMs)
}
