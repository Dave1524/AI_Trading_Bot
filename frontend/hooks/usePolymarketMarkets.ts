import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function usePolymarketMarkets(refreshMs = 10000) {
  const fetcher = useCallback(() => API.polymarketMarkets(), [])
  return useFetch(fetcher, refreshMs)
}
