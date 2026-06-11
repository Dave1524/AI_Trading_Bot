import { useEffect, useState } from 'react'

import { getHLCandles } from '../api/hyperliquid'
import type { HLCandle, HLTimeframe } from '../schemas/hyperliquid'

type UseHLCandlesResult = {
  candles: HLCandle[]
  candlesLoading: boolean
  candlesError: string | null
}

export function useHLCandles(
  selectedSymbol: string,
  selectedTimeframe: HLTimeframe,
  pollIntervalMs = 5000,
): UseHLCandlesResult {
  const [candles, setCandles] = useState<HLCandle[]>([])
  const [candlesLoading, setCandlesLoading] = useState(true)
  const [candlesError, setCandlesError] = useState<string | null>(null)

  const key = `${selectedSymbol}|${selectedTimeframe}`
  const [prevKey, setPrevKey] = useState(key)
  if (key !== prevKey) {
    setPrevKey(key)
    setCandlesLoading(true)
    setCandlesError(null)
  }

  useEffect(() => {
    let cancelled = false

    const fetch_ = async () => {
      try {
        const response = await getHLCandles(selectedSymbol, selectedTimeframe)
        if (cancelled) return
        setCandles(response.candles)
        setCandlesError(null)
      } catch (err) {
        if (cancelled) return
        setCandles([])
        setCandlesError(err instanceof Error ? err.message : 'Failed to load candles')
      } finally {
        if (!cancelled) setCandlesLoading(false)
      }
    }

    fetch_()
    const pollId = setInterval(fetch_, pollIntervalMs)

    return () => {
      cancelled = true
      clearInterval(pollId)
    }
  }, [selectedSymbol, selectedTimeframe, pollIntervalMs])

  return { candles, candlesLoading, candlesError }
}
