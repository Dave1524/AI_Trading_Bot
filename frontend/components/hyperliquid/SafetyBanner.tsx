import { Radio, ShieldAlert } from 'lucide-react'

import { Button } from '../ui/button'
import { humanizeEnum } from '../../lib/humanizeEnum'
import type { HLSystemStatus } from '../../schemas/hyperliquid'

type ConnectionState = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'error'
type ResetState = 'idle' | 'pending' | 'ok' | 'error'

type SafetyBannerProps = {
  systemStatus: HLSystemStatus | null
  connection: ConnectionState
  resetState: ResetState
  onResetHalt: () => void
}

type BannerVariant = {
  icon: typeof ShieldAlert
  title: string
  description: string
  rawDescription: string
  tone: string
  showResetAction: boolean
}

export function SafetyBanner({ systemStatus, connection, resetState, onResetHalt }: SafetyBannerProps) {
  const banner = resolveBanner(systemStatus, connection)
  if (!banner) return null
  return (
    <div className={`flex items-start gap-3 rounded-2xl border px-4 py-3 ${banner.tone}`}>
      <banner.icon className="mt-0.5 h-5 w-5 shrink-0" />
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold">{banner.title}</div>
        <div
          data-testid="safety-banner-description"
          className="text-sm break-words whitespace-normal opacity-90"
          title={banner.rawDescription}
        >
          {banner.description}
        </div>
        {banner.showResetAction && (
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <Button
              size="sm"
              variant="danger"
              disabled={resetState === 'pending'}
              onClick={onResetHalt}
            >
              {resetState === 'pending' ? 'Resetting…' : 'Reset circuit breaker'}
            </Button>
            {resetState === 'ok' && (
              <span className="text-xs text-[var(--color-success)]">Reset succeeded.</span>
            )}
            {resetState === 'error' && (
              <span className="text-xs text-[var(--color-danger)]">Reset failed — try the CLI fallback.</span>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

function resolveBanner(systemStatus: HLSystemStatus | null, connection: ConnectionState): BannerVariant | null {
  if (!systemStatus) return null
  if (systemStatus.halted) {
    const raw = systemStatus.warning ?? 'Trading actions are blocked until the feed is healthy again.'
    return {
      icon: ShieldAlert,
      title: 'System halted',
      description: humanizeMessage(raw),
      rawDescription: raw,
      tone: 'border-[var(--color-danger)]/30 bg-[var(--color-danger)]/10 text-[var(--color-danger)]',
      showResetAction: true,
    }
  }
  if (connection !== 'live') {
    const description = 'The terminal is running, but SSE snapshots are not fully live yet.'
    return {
      icon: Radio,
      title: connection === 'reconnecting' ? 'Realtime reconnecting' : 'Realtime degraded',
      description,
      rawDescription: description,
      tone: 'border-[var(--color-warning)]/30 bg-[var(--color-warning)]/10 text-[var(--color-warning)]',
      showResetAction: false,
    }
  }
  return null
}

function humanizeMessage(message: string): string {
  return message.replace(/[A-Z_][A-Z0-9_]+/gi, (match) => {
    if (!/_/.test(match)) return match
    return humanizeEnum(match)
  })
}
