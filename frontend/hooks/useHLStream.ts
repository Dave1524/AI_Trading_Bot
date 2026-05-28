import { useEffect } from 'react'

import { createHLStream } from '../api/hyperliquid'
import { applyHyperliquidSnapshot, useSessionStore } from '../stores/hyperliquid'

export function useHLStream(selectedSymbol: string): void {
  useEffect(() => {
    const source = createHLStream(selectedSymbol, (snapshot) => {
      applyHyperliquidSnapshot(snapshot)
      useSessionStore.getState().setConnection('live')
    })
    source.onopen = () => useSessionStore.getState().setConnection('live')
    source.onerror = () => {
      const current = useSessionStore.getState().connection
      useSessionStore.getState().setConnection(current === 'live' ? 'reconnecting' : 'error')
    }
    return () => source.close()
  }, [selectedSymbol])
}
