import { AlertTriangle, PauseCircle, Radio } from 'lucide-react'

import { Button } from '../ui/button'
import type { HLSystemStatus } from '../../schemas/hyperliquid'
import type { ConnectionState } from '../../stores/hyperliquid'

type ResetState = 'idle' | 'pending' | 'ok' | 'error'

type SystemRibbonProps = {
  systemStatus: HLSystemStatus | null
  connection: ConnectionState
  resetState: ResetState
  onResetHalt: () => void
}

type RibbonSpec = {
  icon: typeof AlertTriangle
  message: string
  tone: string
  showReset: boolean
  badge?: string
}

export function SystemRibbon({ systemStatus, connection, resetState, onResetHalt }: SystemRibbonProps) {
  const spec = _resolveSpec(systemStatus, connection)
  if (!spec) return null

  return (
    <div
      data-testid="system-ribbon"
      className={`flex items-center gap-3 rounded-xl border px-4 py-2 text-sm ${spec.tone}`}
    >
      <spec.icon className="h-4 w-4 shrink-0" />
      <span className="flex-1 font-semibold">{spec.message}</span>
      {spec.badge && (
        <span className="rounded-md bg-[var(--color-danger)]/20 px-2 py-0.5 font-mono text-xs">
          {spec.badge}
        </span>
      )}
      {spec.showReset && (
        <div className="flex items-center gap-2">
          <Button size="sm" variant="danger" disabled={resetState === 'pending'} onClick={onResetHalt}>
            {resetState === 'pending' ? 'Resetting…' : 'Reset'}
          </Button>
          {resetState === 'ok' && (
            <span className="text-xs text-[var(--color-success)]">Done</span>
          )}
          {resetState === 'error' && (
            <span className="text-xs text-[var(--color-danger)]">Failed</span>
          )}
        </div>
      )}
    </div>
  )
}

function _resolveSpec(
  status: HLSystemStatus | null,
  connection: ConnectionState,
): RibbonSpec | null {
  if (!status) return null

  if (status.halted) {
    const rejects = status.circuitBreaker.consecutiveRejects
    return {
      icon: AlertTriangle,
      message: 'Trading halted',
      tone: 'border-[var(--color-danger)]/30 bg-[var(--color-danger)]/8 text-[var(--color-danger)]',
      showReset: true,
      badge: rejects > 0 ? `${rejects} rejects` : undefined,
    }
  }

  if (status.paused) {
    return {
      icon: PauseCircle,
      message: 'Session paused (drawdown limit)',
      tone: 'border-[var(--color-warning)]/30 bg-[var(--color-warning)]/8 text-[var(--color-warning)]',
      showReset: false,
    }
  }

  if (connection !== 'live') {
    return {
      icon: Radio,
      message: connection === 'reconnecting' ? 'Realtime reconnecting' : 'Realtime degraded',
      tone: 'border-[var(--color-warning)]/30 bg-[var(--color-warning)]/8 text-[var(--color-warning)]',
      showReset: false,
    }
  }

  return null
}
