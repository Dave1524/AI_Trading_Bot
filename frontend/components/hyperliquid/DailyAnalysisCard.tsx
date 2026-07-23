import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import type { HLDailyAnalysisResponse } from '../../schemas/hyperliquid'

type Tone = 'neutral' | 'success' | 'danger'

const _TONE: Record<Tone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
}

function _tone(value: number, invert = false): Tone {
  if (value === 0) return 'neutral'
  return value > 0 !== invert ? 'success' : 'danger'
}

function _usd(value: number): string {
  return `${value >= 0 ? '+' : '-'}$${Math.abs(value).toFixed(2)}`
}

function _r(value: number): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(3)}R`
}

function _hold(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(0)}s`
  return `${Math.round(seconds / 60)}m`
}

function _Stat({ label, value, tone = 'neutral' }: { label: string; value: string; tone?: Tone }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-[10px] uppercase tracking-[0.16em] text-[var(--color-text-faint)]">{label}</span>
      <span className={`font-mono text-sm font-semibold ${_TONE[tone]}`}>{value}</span>
    </div>
  )
}

function _Shell({ subtitle, className, children }: {
  subtitle?: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Daily Analysis</CardTitle>
        {subtitle && <span className="text-[10px] text-[var(--color-text-faint)]">{subtitle}</span>}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

type DailyAnalysisCardProps = {
  data: HLDailyAnalysisResponse | null
  loading: boolean
  error: string | null
  className?: string
}

export function DailyAnalysisCard({ data, loading, error, className }: DailyAnalysisCardProps) {
  if (loading) {
    return (
      <_Shell className={className}>
        <p className="text-xs text-[var(--color-text-faint)]">Loading…</p>
      </_Shell>
    )
  }
  if (error) {
    return (
      <_Shell className={className}>
        <p className="text-xs text-[var(--color-danger)]">{error}</p>
      </_Shell>
    )
  }
  if (!data) {
    return (
      <_Shell className={className}>
        <p className="text-xs text-[var(--color-text-faint)]">No analysis yet.</p>
      </_Shell>
    )
  }

  const { summary: s, rMultiple: r, rMultipleNet: rNet } = data
  const hasR = r.count > 0
  // Net leads the read; a pre-backfill day (no net rows) shows "net n/a", never a
  // silent gross-as-net. Gross stays visible below, explicitly labeled.
  const hasNet = !!rNet && rNet.count > 0
  const netSharpe = data.sharpeNet != null ? data.sharpeNet.toFixed(2) : '—'
  return (
    <_Shell className={className} subtitle={`${data.date} · ${s.trades} trades · ${s.source}`}>
      <div className="grid grid-cols-3 gap-3">
        <_Stat label="Net PnL" value={_usd(s.netPnlUsd)} tone={_tone(s.netPnlUsd)} />
        <_Stat label="Win Rate" value={`${(s.winRate * 100).toFixed(0)}%`} />
        <_Stat
          label="Net Avg R"
          value={hasNet ? _r(rNet.avg) : 'net n/a'}
          tone={hasNet ? _tone(rNet.avg) : 'neutral'}
        />
        <_Stat label="Net Sharpe" value={netSharpe} />
        <_Stat label="Fees" value={`$${s.totalFeesUsd.toFixed(2)}`} tone={s.totalFeesUsd > 0 ? 'danger' : 'neutral'} />
        <_Stat label="Avg Hold" value={hasR ? _hold(data.avgHoldSec) : '—'} />
      </div>

      {hasR && (
        <div className="mt-2 flex flex-wrap gap-x-3 gap-y-0.5 text-[10px] text-[var(--color-text-faint)]">
          <span>
            gross avg R{' '}
            <span className="font-mono text-[var(--color-text-muted)]">{_r(r.avg)}</span>
          </span>
          <span>
            gross sharpe{' '}
            <span className="font-mono text-[var(--color-text-muted)]">
              {r.count >= 2 ? data.sharpe.toFixed(2) : '—'}
            </span>
          </span>
          {data.feeDragR != null && (
            <span>
              fee drag{' '}
              <span className="font-mono text-[var(--color-danger)]">
                {`−${Math.abs(data.feeDragR).toFixed(3)}R`}
              </span>
            </span>
          )}
        </div>
      )}

      {data.bySymbol.length > 0 && (
        <div className="mt-3 border-t border-[var(--color-border)]/40 pt-2">
          <span className="text-[10px] uppercase tracking-[0.16em] text-[var(--color-text-faint)]">By symbol</span>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
            {data.bySymbol.map((g) => (
              <span key={g.key} className="font-mono text-xs">
                <span className="text-[var(--color-text-muted)]">{g.key}</span>{' '}
                <span className={_TONE[_tone(g.netPnlUsd)]}>{_usd(g.netPnlUsd)}</span>
              </span>
            ))}
          </div>
        </div>
      )}
    </_Shell>
  )
}
