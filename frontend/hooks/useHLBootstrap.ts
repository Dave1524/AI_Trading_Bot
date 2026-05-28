import { useCallback, useEffect, useState } from 'react'

import { getHLBootstrap } from '../api/hyperliquid'
import { applyHyperliquidSnapshot, useSessionStore } from '../stores/hyperliquid'

type UseHLBootstrapResult = {
  bootstrapping: boolean
  refreshSnapshot: () => Promise<void>
}

export function useHLBootstrap(selectedSymbol: string): UseHLBootstrapResult {
  const [bootstrapping, setBootstrapping] = useState(true)
  const [prevSymbol, setPrevSymbol] = useState(selectedSymbol)
  if (selectedSymbol !== prevSymbol) {
    setPrevSymbol(selectedSymbol)
    setBootstrapping(true)
  }

  const refreshSnapshot = useCallback(async () => {
    const snapshot = await getHLBootstrap(selectedSymbol)
    applyHyperliquidSnapshot(snapshot)
  }, [selectedSymbol])

  useEffect(() => {
    let cancelled = false
    useSessionStore.getState().setConnection('connecting')

    getHLBootstrap(selectedSymbol)
      .then((snapshot) => {
        if (cancelled) return
        applyHyperliquidSnapshot(snapshot)
        useSessionStore.getState().setConnection('live')
      })
      .catch(() => {
        if (cancelled) return
        useSessionStore.getState().setConnection('error')
      })
      .finally(() => {
        if (!cancelled) setBootstrapping(false)
      })

    return () => {
      cancelled = true
    }
  }, [selectedSymbol])

  return { bootstrapping, refreshSnapshot }
}
