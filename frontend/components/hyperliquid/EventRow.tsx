import { Badge } from '../ui/badge'
import { formatTime } from './formatters'
import { humanizeEnum } from '../../lib/humanizeEnum'
import type { HLEventLogEntry } from '../../schemas/hyperliquid'

type BadgeVariant = 'danger' | 'success' | 'warning' | 'neutral'

type EventRowProps = {
  event: HLEventLogEntry
}

export function EventRow({ event }: EventRowProps) {
  return (
    <div className="grid grid-cols-[5rem_1fr] gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-2">
      <div className="font-mono text-[10px] text-[var(--color-text-faint)] pt-0.5">
        {formatTime(event.timestamp)}
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={_levelVariant(event.level)} title={event.reasonCode ?? undefined}>
            {humanizeEnum(event.kind)}
          </Badge>
          <span className="text-xs font-semibold text-[var(--color-text)]">{event.title}</span>
          <span className="text-xs font-mono text-[var(--color-text-muted)]">{event.symbol}</span>
          {event.status && (
            <span className="text-[10px] text-[var(--color-text-faint)]">{event.status}</span>
          )}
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
  if (level === 'warn') return 'warning'
  if (level === 'success') return 'success'
  return 'neutral'
}
