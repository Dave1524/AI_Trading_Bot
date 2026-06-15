import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import type { HLRiskContributionResponse, HLRiskContributionRow } from '../../schemas/hyperliquid'

// ---------------------------------------------------------------------------
// LIQ DIST gauge — a small horizontal bar (0..100%) where:
//   closer to stop (low liq_dist_pct) = danger colour
//   far from stop  (high liq_dist_pct) = success colour
// Threshold: < 5% = danger, 5–15% = warning, ≥ 15% = success.
// ---------------------------------------------------------------------------

const _LIQ_DIST_DANGER_PCT = 5
const _LIQ_DIST_WARN_PCT = 15

function _liqDistTone(pct: number): string {
  if (pct === 0) return 'bg-[var(--color-text-faint)]'
  if (pct < _LIQ_DIST_DANGER_PCT) return 'bg-[var(--color-danger)]'
  if (pct < _LIQ_DIST_WARN_PCT) return 'bg-yellow-500'
  return 'bg-[var(--color-success)]'
}

type LiqDistGaugeProps = { pct: number }

function LiqDistGauge({ pct }: LiqDistGaugeProps) {
  // Cap at 100 for the bar width; values > 100 just show a full green bar.
  const barWidth = Math.min(pct, 100)
  const tone = _liqDistTone(pct)
  const label = pct === 0 ? '—' : `${pct.toFixed(1)}%`
  return (
    <div className="flex items-center gap-1.5 justify-end" aria-label={`LIQ DIST ${label}`}>
      <div className="w-12 h-1.5 rounded-full bg-[var(--color-border)] overflow-hidden">
        <div
          className={`h-full rounded-full transition-all ${tone}`}
          style={{ width: `${barWidth}%` }}
          data-liq-dist-pct={pct}
        />
      </div>
      <span className="font-mono text-[10px] w-10 text-right text-[var(--color-text-muted)]">
        {label}
      </span>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Tone helpers
// ---------------------------------------------------------------------------

type Tone = 'neutral' | 'success' | 'danger'

const _TONE_CLASS: Record<Tone, string> = {
  neutral: 'text-[var(--color-text-muted)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
}

function _varTone(varUsd: number): Tone {
  if (varUsd === 0) return 'neutral'
  return varUsd < 50 ? 'success' : 'danger'
}

function _concentrationTone(pct: number): Tone {
  if (pct >= 80) return 'danger'
  if (pct >= 50) return 'neutral'
  return 'success'
}

// ---------------------------------------------------------------------------
// Row renderer (pure, no hooks)
// ---------------------------------------------------------------------------

function _RiskRow({ row }: { row: HLRiskContributionRow }) {
  const varTone = _varTone(row.var_usd)
  const concTone = _concentrationTone(row.concentration_pct)
  return (
    <tr className="border-b border-[var(--color-border)]/40 hover:bg-[var(--color-surface)]/50">
      <td className="px-3 py-2 font-mono text-xs text-[var(--color-text)]">
        {row.setup_id}
        {row.family !== 'unknown' && (
          <span className="ml-1.5 text-[10px] text-[var(--color-text-faint)]">
            [{row.family}]
          </span>
        )}
      </td>
      <td className="px-2 py-2 text-right font-mono text-xs text-[var(--color-text-muted)]">
        {row.weight.toFixed(2)}
      </td>
      <td className="px-2 py-2 text-right font-mono text-xs text-[var(--color-text-muted)]">
        {row.volatility_R === 0 ? '—' : row.volatility_R.toFixed(3)}
      </td>
      <td className="px-2 py-2 text-right font-mono text-xs text-[var(--color-text-muted)]">
        {row.risk_pct === 0 ? '—' : `${(row.risk_pct * 100).toFixed(2)}%`}
      </td>
      <td className={`px-2 py-2 text-right font-mono text-xs ${_TONE_CLASS[varTone]}`}>
        {row.var_usd === 0 ? '—' : `$${row.var_usd.toFixed(2)}`}
      </td>
      <td className={`px-2 py-2 text-right font-mono text-xs ${_TONE_CLASS[concTone]}`}>
        {row.concentration_pct.toFixed(1)}%
      </td>
      <td className="px-2 py-2">
        <LiqDistGauge pct={row.liq_dist_pct} />
      </td>
    </tr>
  )
}

// ---------------------------------------------------------------------------
// Public component — smart/dumb split: panel takes {data, loading, error} props.
// No fetching inside; the parent (HyperliquidTerminalView) owns the hook.
// ---------------------------------------------------------------------------

type RiskContributionPanelProps = {
  data: HLRiskContributionResponse | null
  loading: boolean
  error: string | null
  className?: string
}

export function RiskContributionPanel({
  data,
  loading,
  error,
  className,
}: RiskContributionPanelProps) {
  if (loading) {
    return (
      <Card className={className}>
        <CardHeader>
          <CardTitle>Risk Contribution</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--color-text-faint)]">Loading…</p>
        </CardContent>
      </Card>
    )
  }

  if (error) {
    return (
      <Card className={className}>
        <CardHeader>
          <CardTitle>Risk Contribution</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--color-danger)]">{error}</p>
        </CardContent>
      </Card>
    )
  }

  const rows = data?.rows ?? []

  if (rows.length === 0) {
    return (
      <Card className={className}>
        <CardHeader>
          <CardTitle>Risk Contribution</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--color-text-faint)]">No open positions.</p>
        </CardContent>
      </Card>
    )
  }

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Risk Contribution</CardTitle>
        {data && (
          <span className="text-[10px] text-[var(--color-text-faint)]">
            Notional ${data.total_open_notional_usd.toFixed(0)} · VaR est.
            ${data.portfolio_var_usd.toFixed(2)} · {data.variant}
          </span>
        )}
      </CardHeader>
      <CardContent className="p-0">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-[var(--color-border)]">
              <th className="px-3 py-2 text-left text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                Strategy
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                Weight
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                Vol R
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                Risk%
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                VaR$
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                Conc%
              </th>
              <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                LIQ DIST
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <_RiskRow key={row.setup_id} row={row} />
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  )
}
