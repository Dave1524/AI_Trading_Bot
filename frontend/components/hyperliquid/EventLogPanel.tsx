import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { formatTime } from './formatters'
import { humanizeEnum } from '../../lib/humanizeEnum'
import type { HLEventLogEntry } from '../../schemas/hyperliquid'

type EventLogPanelProps = {
  events: HLEventLogEntry[]
  className?: string
}

type BadgeVariant = 'danger' | 'success' | 'warning' | 'neutral'

export function EventLogPanel({ events, className }: EventLogPanelProps) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Event Log</CardTitle>
        <Badge variant="neutral">{events.length} events</Badge>
      </CardHeader>
      <CardContent className="max-h-[280px] space-y-2 overflow-auto">
        {events.map((event) => (
          <_EventRow key={event.id} event={event} />
        ))}
      </CardContent>
    </Card>
  )
}

function _EventRow({ event }: { event: HLEventLogEntry }) {
  return (
    <div className="grid grid-cols-[auto_1fr] gap-3 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-2">
      <div className="font-mono text-[11px] text-[var(--color-text-faint)]">
        {formatTime(event.timestamp)}
      </div>
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={_levelVariant(event.level)} title={event.reasonCode ?? undefined}>
            {humanizeEnum(event.kind)}
          </Badge>
          <span className="text-sm font-semibold">{event.title}</span>
          {event.status && (
            <Badge variant={_statusVariant(event)} title={event.status}>
              {humanizeEnum(event.status)}
            </Badge>
          )}
        </div>
        <div
          className="text-sm break-words whitespace-normal text-[var(--color-text-muted)]"
          title={event.detail ?? undefined}
        >
          {event.detail}
        </div>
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

function _statusVariant(event: HLEventLogEntry): BadgeVariant {
  if (event.status === 'halted') return 'danger'
  if (event.level === 'error') return 'danger'
  if (event.level === 'success') return 'success'
  return 'neutral'
}
