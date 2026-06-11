import { Badge } from '../ui/badge'
import { formatTime } from './formatters'
import type { HLEventLogEntry } from '../../schemas/hyperliquid'

type BadgeVariant = 'danger' | 'success' | 'warning' | 'neutral'

type DecisionRowProps = {
  event: HLEventLogEntry
}

export function DecisionRow({ event }: DecisionRowProps) {
  return (
    <div className="grid grid-cols-[5rem_1fr] gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-2">
      <div className="font-mono text-[10px] text-[var(--color-text-faint)] pt-0.5">
        {formatTime(event.timestamp)}
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          {event.reasonCode && (
            <Badge
              variant={_levelVariant(event.level)}
              title={event.reasonCode}
            >
              {_shortLabel(event.reasonCode)}
            </Badge>
          )}
          <span className="text-xs font-semibold text-[var(--color-text)]">{event.title}</span>
        </div>
        {event.detail && (
          <div className="mt-0.5 font-mono text-[10px] text-[var(--color-text-muted)]">
            {event.detail}
          </div>
        )}
      </div>
    </div>
  )
}

function _levelVariant(level: HLEventLogEntry['level']): BadgeVariant {
  if (level === 'error') return 'danger'
  if (level === 'success') return 'success'
  if (level === 'warn') return 'warning'
  return 'neutral'
}

function _shortLabel(reasonCode: string): string {
  const last = reasonCode.split('_').pop() ?? reasonCode
  return last.charAt(0).toUpperCase() + last.slice(1)
}
