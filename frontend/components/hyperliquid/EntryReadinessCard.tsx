import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { formatNumber } from './formatters'
import type { HLConditionCheck, HLSignalSummary } from '../../schemas/hyperliquid'

type EntryReadinessCardProps = {
  signals: HLSignalSummary | null
  className?: string
}

export function EntryReadinessCard({ signals, className }: EntryReadinessCardProps) {
  const conditions = signals?.entryConditions
  const hasConditions = Array.isArray(conditions) && conditions.length > 0

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Entry Readiness</CardTitle>
        <Badge variant={_riskBadgeVariant(signals?.riskState ?? null)}>
          {signals?.riskState ?? 'unknown'}
        </Badge>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <_Row label="Regime" value={signals?.regime ?? '—'} />
        <_Row
          label="Setup"
          value={signals?.setupId ?? '—'}
        />
        <_Row
          label="Confidence"
          value={signals?.confidence != null ? `${(signals.confidence * 100).toFixed(0)}%` : '—'}
        />
        <_Row
          label="Signal age"
          value={signals?.signalAgeSec != null ? `${signals.signalAgeSec.toFixed(0)}s` : '—'}
        />
        <_Row
          label="Spread"
          value={signals?.metrics.spreadBps != null ? `${formatNumber(signals.metrics.spreadBps, 1)} bps` : '—'}
        />
        {signals?.lastRejectReason && (
          <div className="mt-2 rounded-lg border border-[var(--color-warning)]/30 bg-[var(--color-warning)]/8 px-3 py-2 text-xs">
            <div className="font-semibold text-[var(--color-warning)]">Last reject</div>
            <div className="mt-0.5 text-[var(--color-text-muted)]">{signals.lastRejectReason}</div>
          </div>
        )}
        {hasConditions && (
          <div className="mt-2 space-y-1">
            <div className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
              Entry Conditions
            </div>
            {conditions.map((c) => (
              <_ConditionRow key={c.name} condition={c} />
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function _Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-[var(--color-text-muted)]">{label}</span>
      <span className="font-mono font-semibold text-[var(--color-text)]">{value}</span>
    </div>
  )
}

/** Renders one condition leaf: met-state icon, name, computed value, target threshold. */
function _ConditionRow({ condition }: { condition: HLConditionCheck }) {
  const { name, computed, target, met } = condition
  const color = met ? 'var(--color-success)' : 'var(--color-danger)'
  const icon = met ? '✓' : '✗'

  return (
    <div className="flex items-center justify-between rounded px-1 py-0.5 text-xs">
      <div className="flex items-center gap-1.5">
        <span
          aria-label={met ? 'met' : 'unmet'}
          data-met={String(met)}
          style={{ color }}
          className="font-bold"
        >
          {icon}
        </span>
        <span className="text-[var(--color-text-muted)]">{name}</span>
      </div>
      <div className="flex items-center gap-2 font-mono text-[var(--color-text)]">
        <span>{computed != null ? formatNumber(computed, 2) : '—'}</span>
        {target != null && (
          <span className="text-[var(--color-text-muted)]">/ {formatNumber(target, 2)}</span>
        )}
      </div>
    </div>
  )
}

function _riskBadgeVariant(state: string | null): 'success' | 'danger' | 'neutral' {
  if (state === 'ready') return 'success'
  if (state === 'halted') return 'danger'
  return 'neutral'
}
