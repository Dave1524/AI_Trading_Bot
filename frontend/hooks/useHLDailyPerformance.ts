import { useCallback, useEffect, useState } from 'react'

import { getHLDailyPerformance } from '../api/hyperliquid'
import type { HLDailyPerformanceResponse } from '../schemas/hyperliquid'

type UseHLDailyPerformanceResult = {
  data: HLDailyPerformanceResponse | null
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useHLDailyPerformance(refreshMs = 5000): UseHLDailyPerformanceResult {
  const [data, setData] = useState<HLDailyPerformanceResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    try {
      const result = await getHLDailyPerformance()
      setData(result)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load daily performance')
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
