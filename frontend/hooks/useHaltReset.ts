import { useCallback, useState } from 'react'

import { resetHLHalt } from '../api/hyperliquid'

export type ResetState = 'idle' | 'pending' | 'ok' | 'error'

type UseHaltResetResult = {
  resetState: ResetState
  resetHalt: () => Promise<void>
}

export function useHaltReset(refreshSnapshot: () => Promise<void>): UseHaltResetResult {
  const [resetState, setResetState] = useState<ResetState>('idle')

  const resetHalt = useCallback(async () => {
    setResetState('pending')
    try {
      const result = await resetHLHalt()
      if (!result.ok) throw new Error(result.reason ?? 'Reset failed')
      await refreshSnapshot()
      setResetState('ok')
    } catch {
      setResetState('error')
    }
  }, [refreshSnapshot])

  return { resetState, resetHalt }
}
