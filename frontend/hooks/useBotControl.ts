import { useState, useCallback, useEffect } from 'react'
import { API } from '../api/client'
import type { BotStatusResponse } from '../types'

/**
 * Hook for bot control actions (start/stop)
 * Does NOT poll automatically - use useBotStatus for polling
 */
export function useBotControl() {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const startBot = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await API.botStart()
      return result
    } catch (e) {
      const errMsg = e instanceof Error ? e.message : 'Failed to start bot'
      setError(errMsg)
      throw e
    } finally {
      setLoading(false)
    }
  }, [])

  const stopBot = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const result = await API.botStop()
      return result
    } catch (e) {
      const errMsg = e instanceof Error ? e.message : 'Failed to stop bot'
      setError(errMsg)
      throw e
    } finally {
      setLoading(false)
    }
  }, [])

  return {
    startBot,
    stopBot,
    loading,
    error,
  }
}

/**
 * Hook for bot status polling
 */
export function useBotStatus(refreshMs = 5000) {
  const [data, setData] = useState<BotStatusResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const fetcher = useCallback(() => API.botStatus() as Promise<BotStatusResponse>, [])

  // Use a simple polling effect
  useEffect(() => {
    let mounted = true

    const fetch_ = async () => {
      try {
        const result = await fetcher()
        if (mounted) {
          setData(result)
          setError(null)
        }
      } catch (e) {
        if (mounted) {
          setError(e instanceof Error ? e.message : 'Unknown error')
          setData(null)
        }
      } finally {
        if (mounted) {
          setLoading(false)
        }
      }
    }

    fetch_()
    const id = setInterval(fetch_, refreshMs)

    return () => {
      mounted = false
      clearInterval(id)
    }
  }, [fetcher, refreshMs])

  return { data, error, loading }
}
