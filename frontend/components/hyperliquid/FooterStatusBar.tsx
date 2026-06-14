import { PositionPill } from './PositionPill'
import { formatNumber } from './formatters'
import type { HLAccountState, HLMarketSnapshot, HLPositionState } from '../../schemas/hyperliquid'
import type { ConnectionState } from '../../stores/hyperliquid'

const MAX_PORTFOLIO_HEAT_R = 2.0
const LOSS_CAP_PCT = 0.03

type FooterStatusBarProps = {
  account: HLAccountState | null
  market: HLMarketSnapshot | null
  positionsBySymbol: Record<string, HLPositionState>
  selectedSymbol: string
  connection: ConnectionState
  onSymbolSelect: (symbol: string) => void
  dayPnlUsd?: number | null
  onDayPnlClick?: () => void
}

export function FooterStatusBar({
  account,
  market,
  positionsBySymbol,
  selectedSymbol,
  connection,
  onSymbolSelect,
  dayPnlUsd,
  onDayPnlClick,
}: FooterStatusBarProps) {
  const positions = Object.values(positionsBySymbol)
  const heatR = _portfolioHeatR(positions)
  const dayPnl = dayPnlUsd ?? account?.realizedPnlUsd ?? null
  // Sum unrealized across ALL open symbols, not just the selected one.
  // account.equityUsd only includes the selected symbol's unrealized PnL, so we
  // subtract it and replace with the full portfolio total from positionsBySymbol.
  const totalUnrealized = positions.reduce((sum, p) => sum + p.unrealizedPnlUsd, 0)
  const equity =
    account != null
      ? account.equityUsd - account.unrealizedPnlUsd + totalUnrealized
      : null
  const lossCap = equity != null ? -(equity * LOSS_CAP_PCT) : null
  const spreadBps = market?.spreadBps ?? null

  return (
    <div className="flex flex-wrap items-center gap-4 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-2 text-xs">
      <_ConnectionDot connection={connection} />
      {equity != null && (
        <_Stat label="Equity" value={`$${formatNumber(equity, 0)}`} />
      )}
      {dayPnl != null && (
        <button
          type="button"
          aria-label="Open daily performance"
          onClick={onDayPnlClick}
          className="cursor-pointer rounded-full border border-[var(--color-border)] bg-[var(--color-surface-2)]/60 px-2.5 py-1 transition hover:border-[var(--color-border-strong)] hover:bg-[var(--color-surface-2)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-accent)]/70"
        >
          <span className="flex items-baseline gap-1.5">
            <span className="text-[10px] font-bold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">DAY PNL</span>
            <span className={`font-mono font-semibold ${_toneClass(_pnlTone(dayPnl, lossCap))}`}>
              {`${dayPnl >= 0 ? '+' : ''}$${formatNumber(dayPnl, 0)}`}
            </span>
          </span>
        </button>
      )}
      {account && (
        <_Stat label="Loss cap" value={`$${formatNumber(lossCap ?? 0, 0)}`} tone="faint" />
      )}
      <_HeatChip heatR={heatR} maxR={MAX_PORTFOLIO_HEAT_R} />
      {spreadBps != null && (
        <_Stat label="Spread" value={`${spreadBps.toFixed(1)} bps`} />
      )}
      {positions.length > 0 && (
        <div className="ml-auto flex items-center gap-2">
          {positions.map((pos) => (
            <PositionPill
              key={pos.symbol}
              position={pos}
              isSelected={pos.symbol === selectedSymbol}
              onClick={() => onSymbolSelect(pos.symbol)}
            />
          ))}
        </div>
      )}
    </div>
  )
}

function _ConnectionDot({ connection }: { connection: ConnectionState }) {
  const color =
    connection === 'live'
      ? 'var(--color-success)'
      : connection === 'error'
        ? 'var(--color-danger)'
        : 'var(--color-warning)'
  return (
    <div className="flex items-center gap-1.5">
      <div
        className="h-2 w-2 rounded-full"
        style={{ background: color, boxShadow: connection === 'live' ? `0 0 6px ${color}` : 'none' }}
      />
      <span className="text-[var(--color-text-faint)]">{connection}</span>
    </div>
  )
}

function _Stat({
  label,
  value,
  tone = 'neutral',
}: {
  label: string
  value: string
  tone?: 'neutral' | 'success' | 'danger' | 'warning' | 'faint'
}) {
  return (
    <div className="flex items-baseline gap-1">
      <span className="text-[var(--color-text-faint)] uppercase tracking-[0.1em]">{label}</span>
      <span className={`font-mono font-semibold ${_toneClass(tone)}`}>{value}</span>
    </div>
  )
}

function _toneClass(tone: 'neutral' | 'success' | 'danger' | 'warning' | 'faint') {
  return {
    neutral: 'text-[var(--color-text)]',
    success: 'text-[var(--color-success)]',
    danger: 'text-[var(--color-danger)]',
    warning: 'text-[var(--color-warning)]',
    faint: 'text-[var(--color-text-faint)]',
  }[tone]
}

function _HeatChip({ heatR, maxR }: { heatR: number; maxR: number }) {
  const pct = Math.min(100, (heatR / maxR) * 100)
  const tone = pct > 80 ? 'text-[var(--color-danger)]' : pct > 50 ? 'text-[var(--color-warning)]' : 'text-[var(--color-text-muted)]'
  return (
    <div className="flex items-baseline gap-1">
      <span className="text-[var(--color-text-faint)] uppercase tracking-[0.1em]">Heat</span>
      <span className={`font-mono font-semibold ${tone}`}>
        {heatR.toFixed(1)}R / {maxR}R
      </span>
    </div>
  )
}

function _portfolioHeatR(positions: HLPositionState[]): number {
  return positions.reduce((sum, p) => {
    const r = p.rDistance != null && p.rDistance > 0 ? 1.0 : 0
    return sum + r
  }, 0)
}

function _pnlTone(pnl: number, lossCap: number | null): 'success' | 'danger' | 'neutral' {
  if (pnl > 0) return 'success'
  if (lossCap != null && pnl <= lossCap) return 'danger'
  return 'neutral'
}
