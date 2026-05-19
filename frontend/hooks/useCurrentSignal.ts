import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useCurrentSignal(refreshMs = 3000) {
  const fetcher = useCallback(() => API.currentSignal(), [])
  return useFetch(fetcher, refreshMs)
}
