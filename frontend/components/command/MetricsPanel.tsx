import { StatTile } from '../hyperliquid/StatTile'
import { pnlTone } from '../../lib/pnlTone'
import { formatSignedUsd } from '../../lib/signedFormatters'
import type { BotState } from '../../types'

export type Diagnostics = {
  redis_key_count?: number | null
  sqlite_total?: number | null
  redis_error?: string | null
  sqlite_error?: string | null
  last_response?: { count?: number | null; source?: string | null } | null
} | null

type MetricsPanelProps = {
  botState: BotState
  winRate: number
  pnl: number
  tradesCount: number
  tradeSource: string | null
  tradesLoading: boolean
  diagnostics: Diagnostics
  diagnosticsLoading: boolean
}

export function MetricsPanel({
  botState,
  winRate,
  pnl,
  tradesCount,
  tradeSource,
  tradesLoading,
  diagnostics,
  diagnosticsLoading,
}: MetricsPanelProps) {
  return (
    <>
      <div className="grid w-full grid-cols-2 gap-2">
        <StatTile label="Win Rate" value={`${winRate.toFixed(1)}%`} tone={winRate >= 50 ? 'success' : 'danger'} />
        <StatTile label="Today P&L" value={formatSignedUsd(pnl)} tone={pnlTone(pnl)} />
        <StatTile label="Trades" value={String(tradesCount)} />
        <StatTile label="Status" value={botState.toUpperCase()} tone={botState === 'running' ? 'success' : 'neutral'} />
      </div>
      <TradeLogSource loading={tradesLoading} count={tradesCount} source={tradeSource} />
      <PipelineDiagnostics loading={diagnosticsLoading} data={diagnostics} />
    </>
  )
}

function TradeLogSource({ loading, count, source }: { loading: boolean; count: number; source: string | null }) {
  return (
    <div className="w-full rounded bg-[var(--color-surface-2)]/40 px-2.5 py-1.5">
      <div className="mb-0.5 text-[9px] uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Trade log</div>
      <div className={`text-[11px] ${count > 0 ? 'text-[var(--color-text)]' : 'text-[var(--color-text-faint)]'}`}>
        {loading
          ? 'Loading…'
          : source
            ? `${count} trades from ${source}`
            : count > 0
              ? `${count} trades`
              : 'No trades yet'}
      </div>
    </div>
  )
}

function PipelineDiagnostics({ loading, data }: { loading: boolean; data: Diagnostics }) {
  return (
    <div className="w-full rounded border border-[var(--color-border)] bg-[var(--color-bg)]/50 px-2.5 py-1.5">
      <div className="mb-1 text-[9px] uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Pipeline</div>
      {loading && !data ? (
        <div className="text-[10px] text-[var(--color-text-faint)]">Checking…</div>
      ) : data ? (
        <div className="font-mono text-[10px] text-[var(--color-text-muted)]">
          <div>Redis: {data.redis_key_count ?? (data.redis_error ? 'err' : '—')} keys</div>
          <div>SQLite: {data.sqlite_total ?? (data.sqlite_error ? 'err' : '—')} rows</div>
          <div>API last: {data.last_response?.count ?? '—'} from {data.last_response?.source ?? '—'}</div>
        </div>
      ) : (
        <div className="text-[10px] text-[var(--color-text-faint)]">—</div>
      )}
    </div>
  )
}
