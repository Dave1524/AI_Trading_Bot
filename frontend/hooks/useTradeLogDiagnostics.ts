import { useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'
import type { TradeLogDiagnostics } from '../types'

/**
 * Polls /api/trade-log/diagnostics every 30s for pipeline monitoring.
 * Use in Command Center to show Redis key count, SQLite total, and last API response.
 */
export function useTradeLogDiagnostics(refreshMs = 30_000) {
  const fetcher = useCallback(
    () => API.tradeLogDiagnostics() as Promise<TradeLogDiagnostics>,
    []
  )
  return useFetch(fetcher, refreshMs)
}
