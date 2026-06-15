import { useCallback } from 'react'

import { getHLRiskContribution } from '../api/hyperliquid'
import { useFetch } from './useFetch'

/**
 * Hook for the M3.3 per-strategy risk-contribution view (GET /hl/risk-contribution).
 *
 * Polls every 30s. Pass ``sinceTs`` to scope journal metrics to the current paper
 * session and avoid R-unit cutover distortion (pre-2026-06-12 rows understated).
 * Fail-safe: backend error → empty rows (no terminal white-screen).
 */
export function useHLRiskContribution(sinceTs?: number) {
  const fetcher = useCallback(() => getHLRiskContribution(sinceTs), [sinceTs])
  return useFetch(fetcher, 30_000)
}
