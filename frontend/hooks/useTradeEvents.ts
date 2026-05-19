import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useTradeEvents(limit = 20, refreshMs = 5000) {
  const fetcher = useCallback(() => API.tradeEvents(limit), [limit])
  return useFetch(fetcher, refreshMs)
}
