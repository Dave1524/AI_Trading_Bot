import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { formatNumber } from './formatters'
import {
  READINESS_SPEC,
  badgeVariantForTone,
  type ReadinessRow,
} from './readinessState'
import type {
  HLConditionCheck,
  HLReadinessState,
  HLSignalSummary,
} from '../../schemas/hyperliquid'

type EntryReadinessCardProps = {
  signals: HLSignalSummary | null
  className?: string
}

export function EntryReadinessCard({ signals, className }: EntryReadinessCardProps) {
  const state: HLReadinessState = signals?.readinessState ?? 'watching'
  const spec = READINESS_SPEC[state]

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Entry Readiness</CardTitle>
        <Badge variant={badgeVariantForTone(spec.tone)}>{spec.label}</Badge>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="text-[var(--color-text-muted)]">{spec.headline}</p>
        {spec.visibleRows.map((row) => (
          <_StateRow key={row} row={row} signals={signals} />
        ))}
      </CardContent>
    </Card>
  )
}

/** Renders one spec row, pulling its value from the signal summary. */
function _StateRow({ row, signals }: { row: ReadinessRow; signals: HLSignalSummary | null }) {
  switch (row) {
    case 'regime':
      return <_Row label="Regime" value={signals?.regime ?? '—'} />
    case 'activeSetups':
      return <_Row label="Active now" value={_activeSetupsText(signals)} />
    case 'setup':
      return <_Row label="Setup" value={signals?.setupId ?? '—'} />
    case 'side':
      return <_Row label="Side" value={signals?.side ?? '—'} />
    case 'signalAge':
      return <_Row label="Signal age" value={_ageText(signals?.signalAgeSec)} />
    case 'lastFired':
      return <_Row label="Last fired" value={_ageText(signals?.signalAgeSec)} />
    case 'confidence':
      return <_ConfidenceRow signals={signals} />
    case 'conditions':
      return <_ConditionsBlock conditions={signals?.entryConditions} />
    case 'lastReject':
      return <_LastRejectBox reason={signals?.lastRejectReason ?? null} />
    case 'heldNote':
      return (
        <p className="text-xs text-[var(--color-text-faint)]">Held, not retraded.</p>
      )
    case 'deferToPosition':
      return (
        <p className="text-xs text-[var(--color-text-muted)]">
          Manage the open trade in the position panel above.
        </p>
      )
    default:
      return null
  }
}

function _activeSetupsText(signals: HLSignalSummary | null): string {
  const active = signals?.activeSetups
  return active && active.length > 0 ? active.join(', ') : '—'
}

function _ageText(ageSec: number | null | undefined): string {
  return ageSec != null ? `${ageSec.toFixed(0)}s` : '—'
}

function _Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between">
      <span className="text-[var(--color-text-muted)]">{label}</span>
      <span className="font-mono font-semibold text-[var(--color-text)]">{value}</span>
    </div>
  )
}

/** Confidence is never shown as a trustworthy number — the 0.65 stub is marked "(stub)". */
function _ConfidenceRow({ signals }: { signals: HLSignalSummary | null }) {
  const confidence = signals?.confidence
  if (confidence == null) {
    return <_Row label="Confidence" value="—" />
  }
  const pct = `${(confidence * 100).toFixed(0)}%`
  const value = signals?.confidenceIsStub ? `${pct} (stub)` : pct
  return <_Row label="Confidence" value={value} />
}

function _LastRejectBox({ reason }: { reason: string | null }) {
  if (!reason) {
    return null
  }
  return (
    <div className="rounded-lg border border-[var(--color-warning)]/30 bg-[var(--color-warning)]/8 px-3 py-2 text-xs">
      <div className="font-semibold text-[var(--color-warning)]">Last reject</div>
      <div className="mt-0.5 text-[var(--color-text-muted)]">{reason}</div>
    </div>
  )
}

function _ConditionsBlock({
  conditions,
}: {
  conditions: HLConditionCheck[] | null | undefined
}) {
  if (!Array.isArray(conditions) || conditions.length === 0) {
    return null
  }
  return (
    <div className="space-y-1">
      <div className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-muted)]">
        Entry Conditions
      </div>
      {conditions.map((c) => (
        <_ConditionRow key={c.name} condition={c} />
      ))}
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
