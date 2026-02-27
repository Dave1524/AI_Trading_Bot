import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { CurrentSignalResponse } from '../types'

export function useCurrentSignal(refreshMs = 3000) {
  const fetcher = useCallback(() => API.currentSignal() as Promise<CurrentSignalResponse>, [])
  return useFetch(fetcher, refreshMs)
}
