import {
  Activity,
  AlertTriangle,
  BarChart3,
  Clock3,
  Radio,
  Waves,
} from 'lucide-react'

import { Badge } from '../ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { StatTile } from './StatTile'
import type { HLSignalSummary, HLSystemStatus } from '../../schemas/hyperliquid'

type SignalsMetricsPanelProps = {
  signals: HLSignalSummary | null
  systemStatus: HLSystemStatus | null
  className?: string
}

type BadgeVariant = 'success' | 'danger' | 'neutral'

export function SignalsMetricsPanel({ signals, systemStatus, className }: SignalsMetricsPanelProps) {
  return (
    <Card className={`min-h-[520px] ${className ?? ''}`}>
      <CardHeader>
        <CardTitle>Signals & Metrics</CardTitle>
        <Badge variant={_sideVariant(signals?.side ?? null)}>{signals?.side ?? 'neutral'}</Badge>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3">
          <_MetricRow icon={Activity} label="Setup" value={signals?.setupId ?? '—'} />
          <_MetricRow
            icon={BarChart3}
            label="Confidence"
            value={signals?.confidence != null ? `${(signals.confidence * 100).toFixed(1)}%` : '—'}
          />
          <_MetricRow
            icon={Clock3}
            label="Signal Age"
            value={signals?.signalAgeSec != null ? `${signals.signalAgeSec.toFixed(1)}s` : '—'}
          />
          <_MetricRow
            icon={Radio}
            label="Feed Latency"
            value={signals?.feedLatencyMs != null ? `${signals.feedLatencyMs} ms` : '—'}
          />
          <_MetricRow
            icon={Waves}
            label="Risk Utilization"
            value={
              signals?.metrics.riskUtilizationPct != null
                ? `${signals.metrics.riskUtilizationPct.toFixed(1)}%`
                : '—'
            }
          />
          <_MetricRow
            icon={AlertTriangle}
            label="Circuit Breaker"
            value={systemStatus?.circuitBreaker.active ? 'Active' : 'Ready'}
          />
        </div>
        <div className="grid gap-3">
          <StatTile label="Signals" value={String(systemStatus?.metrics.signalsTotal ?? 0)} />
          <StatTile
            label="Fills"
            value={String(systemStatus?.metrics.fillsTotal ?? 0)}
            tone="success"
          />
          <StatTile
            label="Rejects"
            value={String(systemStatus?.metrics.rejectsTotal ?? 0)}
            tone="danger"
          />
          <StatTile label="Queue" value={String(signals?.metrics.executionQueue ?? 0)} />
        </div>
      </CardContent>
    </Card>
  )
}

function _MetricRow({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof Activity
  label: string
  value: string
}) {
  return (
    <div className="flex items-center justify-between rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-3 py-3">
      <div className="flex items-center gap-2 text-sm text-[var(--color-text-muted)]">
        <Icon className="h-4 w-4 text-[var(--color-accent)]" />
        {label}
      </div>
      <div className="font-mono text-sm font-semibold text-[var(--color-text)]">{value}</div>
    </div>
  )
}

function _sideVariant(side: string | null): BadgeVariant {
  if (side === 'buy') return 'success'
  if (side === 'sell') return 'danger'
  return 'neutral'
}
