import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useTrades(refreshMs = 5000) {
  const fetcher = useCallback(() => API.tradeLog(), [])
  return useFetch(fetcher, refreshMs)
}
