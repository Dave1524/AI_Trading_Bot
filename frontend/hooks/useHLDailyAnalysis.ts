import { useCallback, useEffect, useState } from 'react'

import { getHLDailyAnalysis } from '../api/hyperliquid'
import type { HLDailyAnalysisResponse } from '../schemas/hyperliquid'

type UseHLDailyAnalysisResult = {
  data: HLDailyAnalysisResponse | null
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useHLDailyAnalysis(refreshMs = 15000): UseHLDailyAnalysisResult {
  const [data, setData] = useState<HLDailyAnalysisResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const result = await getHLDailyAnalysis()
      setData(result)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load daily analysis')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const run = async () => {
      if (!cancelled) await refresh()
    }
    void run()
    const id = window.setInterval(() => void run(), refreshMs)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [refresh, refreshMs])

  return { data, loading, error, refresh }
}
