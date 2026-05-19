import { useState, useCallback } from 'react'
import { API } from '../api/client'
import { useFetch } from './useFetch'

export function useBotControl() {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const startBot = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      return await API.botStart()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to start bot')
      throw e
    } finally {
      setLoading(false)
    }
  }, [])

  const stopBot = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      return await API.botStop()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to stop bot')
      throw e
    } finally {
      setLoading(false)
    }
  }, [])

  return { startBot, stopBot, loading, error }
}

export function useBotStatus(refreshMs = 5000) {
  const fetcher = useCallback(() => API.botStatus(), [])
  return useFetch(fetcher, refreshMs)
}
