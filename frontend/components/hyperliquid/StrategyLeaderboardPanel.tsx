import { useState } from 'react'

import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import type { HLScorecardResponse, HLScorecardRow } from '../../schemas/hyperliquid'

// ---------------------------------------------------------------------------
// Strategy colour — pure hash(setup_id) → HSL hue.
// Deterministic: same setup_id → same colour across renders and re-sorts.
// 60% saturation + 65% lightness reads well on the dark terminal background.
// ---------------------------------------------------------------------------

/** Hash a string to a 0–359 hue integer (djb2 variant). */
function _hashHue(id: string): number {
  let h = 5381
  for (let i = 0; i < id.length; i++) {
    h = (h * 33) ^ id.charCodeAt(i)
    h = h >>> 0 // keep unsigned 32-bit
  }
  return h % 360
}

/** Returns a CSS `hsl(...)` string stable for the given setup_id. */
export function colorForStrategy(setupId: string): string {
  return `hsl(${_hashHue(setupId)}, 60%, 65%)`
}

// ---------------------------------------------------------------------------
// Regime filter — the distinct regimes present in the data, sorted + stable.
// "All" rolls strategies up across regimes; selecting a regime shows each
// strategy's edge WITHIN that regime (success criterion: edge BY REGIME).
// ---------------------------------------------------------------------------

const _ALL = 'ALL'

function _regimesInData(rows: HLScorecardRow[]): string[] {
  return Array.from(new Set(rows.map((r) => r.regime))).sort()
}

// ---------------------------------------------------------------------------
// Per-strategy aggregation (count-weighted across the visible regimes).
// The API returns one row per (setup_id, regime). Within a single-regime view
// each setup appears once (weighting is identity); under "All" we sum equity
// and count-weight the rate pillars so the row stays per-strategy. The four
// pillars (win-rate, risk:reward, risk/trade, sample) ride alongside the Alpha
// Arena columns (equity / return% / sharpe / maxdd).
// RETURN% = equity_R × 100 (1 R = 100% of the per-trade risk unit).
// ---------------------------------------------------------------------------

type StrategyRow = {
  setup_id: string
  win_rate: number
  rr_ratio: number
  avg_risk_pct: number
  count: number
  equity_R: number
  return_pct: number
  sharpe: number
  maxdd: number
  // A4 — per-strategy fee-in-R drag = gross avg R − net avg R, over the cells that
  // carry a net value (count-weighted). null when no net rows yet (pre-backfill) →
  // the cell renders "n/a", never a false 0.0.
  fee_R: number | null
}

type _Acc = {
  win_w: number
  win_R_w: number
  loss_R_w: number
  risk_w: number
  sharpe_w: number
  weight: number
  equity_R: number
  maxdd: number
  count: number
  // net-of-fee accumulators, weighted over cells that HAVE a net value only
  net_w: number
  net_R_w: number
  gross_over_net_R_w: number
}

function _emptyAcc(): _Acc {
  return {
    win_w: 0, win_R_w: 0, loss_R_w: 0, risk_w: 0, sharpe_w: 0, weight: 0,
    equity_R: 0, maxdd: 0, count: 0, net_w: 0, net_R_w: 0, gross_over_net_R_w: 0,
  }
}

function _aggregateBySetup(rows: HLScorecardRow[]): StrategyRow[] {
  const map = new Map<string, _Acc>()
  for (const row of rows) {
    const acc = map.get(row.setup_id) ?? _emptyAcc()
    acc.equity_R += row.equity_R
    acc.maxdd = Math.max(acc.maxdd, row.maxdd)
    acc.count += row.count
    if (row.count > 0) {
      acc.win_w += row.win_rate * row.count
      acc.win_R_w += row.avg_win_R * row.count
      acc.loss_R_w += row.avg_loss_R * row.count
      acc.risk_w += row.avg_risk_pct * row.count
      acc.sharpe_w += row.sharpe * row.count
      acc.weight += row.count
      // pair gross vs net only where net exists, so fee_R compares the same rows
      if (row.avg_net_realized_R != null) {
        acc.net_w += row.count
        acc.net_R_w += row.avg_net_realized_R * row.count
        acc.gross_over_net_R_w += row.avg_realized_R * row.count
      }
    }
    map.set(row.setup_id, acc)
  }

  return Array.from(map.entries()).map(([setup_id, a]) => {
    const avgWin = a.weight > 0 ? a.win_R_w / a.weight : 0
    const avgLoss = a.weight > 0 ? a.loss_R_w / a.weight : 0
    return {
      setup_id,
      win_rate: a.weight > 0 ? a.win_w / a.weight : 0,
      rr_ratio: avgLoss < 0 ? avgWin / Math.abs(avgLoss) : 0,
      avg_risk_pct: a.weight > 0 ? a.risk_w / a.weight : 0,
      count: a.count,
      equity_R: a.equity_R,
      return_pct: a.equity_R * 100,
      sharpe: a.weight > 0 ? a.sharpe_w / a.weight : 0,
      maxdd: a.maxdd,
      fee_R: a.net_w > 0 ? (a.gross_over_net_R_w - a.net_R_w) / a.net_w : null,
    }
  })
}

// ---------------------------------------------------------------------------
// Sort — EQUITY fallback when SHARPE is 0 (N<2); MAXDD ascending (lower better)
// ---------------------------------------------------------------------------

type SortKey = 'equity_R' | 'sharpe' | 'maxdd'

function _sort(rows: StrategyRow[], key: SortKey): StrategyRow[] {
  return [...rows].sort((a, b) => {
    if (key === 'maxdd') return a.maxdd - b.maxdd
    if (key === 'sharpe' && a.sharpe === 0 && b.sharpe === 0) return b.equity_R - a.equity_R
    return (b[key] as number) - (a[key] as number)
  })
}

// ---------------------------------------------------------------------------
// Tone
// ---------------------------------------------------------------------------

type Tone = 'neutral' | 'success' | 'danger'

const _TONE_CLASS: Record<Tone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
}

function _numTone(value: number, invert = false): Tone {
  if (value === 0) return 'neutral'
  const positive = value > 0
  return positive !== invert ? 'success' : 'danger'
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

type StrategyLeaderboardPanelProps = {
  data: HLScorecardResponse | null
  loading: boolean
  error: string | null
  className?: string
}

export function StrategyLeaderboardPanel({
  data,
  loading,
  error,
  className,
}: StrategyLeaderboardPanelProps) {
  const [sortKey, setSortKey] = useState<SortKey>('equity_R')
  const [regime, setRegime] = useState<string>(_ALL)

  if (loading) {
    return (
      <Card className={className}>
        <CardHeader>
          <CardTitle>Strategy Leaderboard</CardTitle>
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
          <CardTitle>Strategy Leaderboard</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--color-danger)]">{error}</p>
        </CardContent>
      </Card>
    )
  }

  const allRows = data?.rows ?? []
  const regimes = _regimesInData(allRows)
  const visibleRows = regime === _ALL ? allRows : allRows.filter((r) => r.regime === regime)
  const sorted = _sort(_aggregateBySetup(visibleRows), sortKey)

  const _SortBtn = ({ label, col }: { label: string; col: SortKey }) => (
    <button
      type="button"
      className={`text-right text-[10px] uppercase tracking-[0.18em] transition-colors ${
        sortKey === col
          ? 'text-[var(--color-accent)] font-semibold'
          : 'text-[var(--color-text-faint)] hover:text-[var(--color-text-muted)]'
      }`}
      onClick={() => setSortKey(col)}
      aria-label={label}
    >
      {label}
    </button>
  )

  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Strategy Leaderboard</CardTitle>
        {data && (
          <span className="text-[10px] text-[var(--color-text-faint)]">
            {data.total_trades} trades · {data.variant}
          </span>
        )}
        {/* A4 — the Equity/Return/Sharpe columns are a gross-R series; label it so no
            number reads as net when it isn't. Fee R is the net-of-fee drag column. */}
        <span className="block text-[10px] text-[var(--color-text-faint)]">
          R columns are gross · net-of-fee drag →
        </span>
        <div className="mt-1 flex flex-wrap gap-1" role="group" aria-label="Regime filter">
          {[_ALL, ...regimes].map((rg) => (
            <button
              key={rg}
              type="button"
              onClick={() => setRegime(rg)}
              aria-pressed={regime === rg}
              className={`rounded px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] transition-colors ${
                regime === rg
                  ? 'bg-[var(--color-accent)]/20 text-[var(--color-accent)] font-semibold'
                  : 'text-[var(--color-text-faint)] hover:text-[var(--color-text-muted)]'
              }`}
            >
              {rg === _ALL ? 'All' : rg}
            </button>
          ))}
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {sorted.length === 0 ? (
          <p className="px-4 py-3 text-xs text-[var(--color-text-faint)]">
            No strategies recorded yet.
          </p>
        ) : (
          // The 9-column table out-measures the narrow right rail (~280–430px);
          // scroll it horizontally INSIDE the card instead of overflowing the layout.
          <div className="overflow-x-auto" data-testid="leaderboard-scroll">
          <table className="w-full min-w-[34rem] text-xs">
            <thead>
              <tr className="border-b border-[var(--color-border)]">
                <th className="px-3 py-2 text-left text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)] w-8">
                  Rank
                </th>
                <th className="px-3 py-2 text-left text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                  Strategy
                </th>
                <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                  Win%
                </th>
                <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                  R:R
                </th>
                <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                  Risk%
                </th>
                <th className="px-2 py-2 text-right">
                  <_SortBtn label="Equity" col="equity_R" />
                </th>
                <th className="px-2 py-2 text-right">
                  {/* RETURN% shares the EQUITY sort — it is equity_R × 100 */}
                  <_SortBtn label="Return%" col="equity_R" />
                </th>
                <th className="px-2 py-2 text-right">
                  <_SortBtn label="Sharpe" col="sharpe" />
                </th>
                <th className="px-2 py-2 text-right">
                  <_SortBtn label="MaxDD" col="maxdd" />
                </th>
                <th className="px-2 py-2 text-right text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
                  Fee R
                </th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((row, idx) => {
                const equityTone = _numTone(row.equity_R)
                const sharpeTone = _numTone(row.sharpe)
                const maxddTone = _numTone(row.maxdd, /*invert=*/ true) // high maxdd = danger
                return (
                  <tr
                    key={row.setup_id}
                    className="border-b border-[var(--color-border)]/40 hover:bg-[var(--color-surface)]/50"
                  >
                    <td className="px-3 py-2 font-mono text-[var(--color-text-faint)]">{idx + 1}</td>
                    <td className="px-3 py-2">
                      <span className="font-mono text-xs font-semibold" style={{ color: colorForStrategy(row.setup_id) }}>
                        {row.setup_id}
                      </span>
                      <span className="ml-2 text-[10px] text-[var(--color-text-faint)]">n={row.count}</span>
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-[var(--color-text-muted)]">
                      {(row.win_rate * 100).toFixed(0)}%
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-[var(--color-text-muted)]">
                      {row.rr_ratio.toFixed(2)}
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-[var(--color-text-muted)]">
                      {(row.avg_risk_pct * 100).toFixed(2)}%
                    </td>
                    <td className={`px-2 py-2 text-right font-mono font-semibold ${_TONE_CLASS[equityTone]}`}>
                      {row.equity_R >= 0 ? '+' : ''}{row.equity_R.toFixed(2)}R
                    </td>
                    <td className={`px-2 py-2 text-right font-mono ${_TONE_CLASS[equityTone]}`}>
                      {row.return_pct >= 0 ? '+' : ''}{row.return_pct.toFixed(0)}%
                    </td>
                    <td className={`px-2 py-2 text-right font-mono ${_TONE_CLASS[sharpeTone]}`}>
                      {row.sharpe === 0 ? '—' : row.sharpe.toFixed(2)}
                    </td>
                    <td className={`px-2 py-2 text-right font-mono ${_TONE_CLASS[maxddTone]}`}>
                      {row.maxdd.toFixed(2)}R
                    </td>
                    <td className="px-2 py-2 text-right font-mono text-[var(--color-text-faint)]">
                      {row.fee_R == null ? 'n/a' : `−${Math.abs(row.fee_R).toFixed(3)}R`}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
