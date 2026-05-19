import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useHealth(refreshMs = 5000) {
  const fetcher = useCallback(() => API.health(), [])
  return useFetch(fetcher, refreshMs)
}
