import { useCallback, useState } from 'react'

import {
  adjustHLStop,
  adjustHLTarget,
  closeHLPosition,
  closeHLPositionPartial,
  getHLIntentAck,
  setHLStopBreakeven,
} from '../api/hyperliquid'
import type { HLIntentAck, HLIntentHandle } from '../schemas/hyperliquid'

export type IntentToast = {
  status: 'pending' | 'applied' | 'rejected'
  action: string
  reason?: string
}

export type ManualIntentHandlers = {
  close: () => void
  closePartial: (pct: number) => void
  stopBreakeven: () => void
  adjustStop: (px: number) => void
  adjustTarget: (px: number) => void
}

type UseManualIntentsResult = {
  handlers: ManualIntentHandlers
  toast: IntentToast | null
  pending: boolean
  dismissToast: () => void
}

const _ACK_ATTEMPTS = 8
const _ACK_INTERVAL_MS = 500

const _sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function _awaitAck(symbol: string, intentId: string): Promise<HLIntentAck | null> {
  for (let attempt = 0; attempt < _ACK_ATTEMPTS; attempt += 1) {
    await _sleep(_ACK_INTERVAL_MS)
    const ack = await getHLIntentAck(symbol)
    if (ack.intentId === intentId && (ack.status === 'applied' || ack.status === 'rejected')) {
      return ack
    }
  }
  return null
}

function _toastFor(action: string, ack: HLIntentAck | null): IntentToast {
  if (!ack) {
    return { status: 'rejected', action, reason: 'no acknowledgement — is the executor running?' }
  }
  return {
    status: ack.status === 'applied' ? 'applied' : 'rejected',
    action,
    reason: ack.reason ?? undefined,
  }
}

/** Smart hook: dispatches manual position intents and resolves the executor ack
 *  into a ToastAck. The engine stays the single writer — every action is a request. */
export function useManualIntents(
  symbol: string,
  refreshSnapshot: () => Promise<void>,
): UseManualIntentsResult {
  const [toast, setToast] = useState<IntentToast | null>(null)
  const [pending, setPending] = useState(false)

  const dispatch = useCallback(
    async (action: string, submit: () => Promise<HLIntentHandle>) => {
      setPending(true)
      setToast({ status: 'pending', action })
      try {
        const handle = await submit()
        const ack = await _awaitAck(symbol, handle.intentId)
        setToast(_toastFor(handle.action, ack))
        await refreshSnapshot()
      } catch (error) {
        setToast({
          status: 'rejected',
          action,
          reason: error instanceof Error ? error.message : 'request failed',
        })
      } finally {
        setPending(false)
      }
    },
    [symbol, refreshSnapshot],
  )

  const handlers: ManualIntentHandlers = {
    close: () => void dispatch('close', () => closeHLPosition(symbol)),
    closePartial: (pct) =>
      void dispatch('partial_close', () => closeHLPositionPartial(symbol, pct)),
    stopBreakeven: () => void dispatch('stop_breakeven', () => setHLStopBreakeven(symbol)),
    adjustStop: (px) => void dispatch('adjust_stop', () => adjustHLStop(symbol, px)),
    adjustTarget: (px) => void dispatch('adjust_target', () => adjustHLTarget(symbol, px)),
  }

  return { handlers, toast, pending, dismissToast: () => setToast(null) }
}
