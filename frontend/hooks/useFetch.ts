import { useEffect, useState } from 'react'

/**
 * Generic polling hook for API endpoints
 *
 * @param fetcher - Async function that fetches data
 * @param refreshMs - Polling interval in milliseconds (default 5000)
 * @returns Object with data, error, and loading state
 */
export function useFetch<T>(
  fetcher: () => Promise<T>,
  refreshMs = 5000
): { data: T | null; error: string | null; loading: boolean } {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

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
