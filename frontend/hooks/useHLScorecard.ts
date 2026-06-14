import { useCallback } from 'react'

import { getHLScorecard } from '../api/hyperliquid'
import { useFetch } from './useFetch'

/**
 * Hook for the M2.1 strategy scorecard (GET /hl/scorecard).
 *
 * Polls every 30s. Pass ``sinceTs`` to scope to the current paper session and
 * avoid R-unit cutover distortion (pre-2026-06-12 rows have ~10x understated
 * realized_R). Defaults to ``variant='live'`` (server default).
 */
export function useHLScorecard(sinceTs?: number) {
  const fetcher = useCallback(() => getHLScorecard(sinceTs), [sinceTs])
  return useFetch(fetcher, 30_000)
}
