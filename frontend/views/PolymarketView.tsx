import { useState } from 'react'
import { Sparkline } from '../components/Sparkline'
import { Badge } from '../components/ui/badge'
import { Card, CardContent } from '../components/ui/card'
import { Input } from '../components/ui/input'
import { PanelHeader } from '../components/ui/panel-header'
import { PillTabs } from '../components/ui/pill-tabs'
import { StatTile } from '../components/hyperliquid/StatTile'
import { formatDisplayTimeFromSec } from '../lib/displayTimezone'
import { pnlTone } from '../lib/pnlTone'
import { formatSignedPct } from '../lib/signedFormatters'
import { usePolymarketMarkets } from '../hooks/usePolymarketMarkets'
import { useCurrentSignal } from '../hooks/useCurrentSignal'
import { useTrades } from '../hooks/useTrades'
import type { PolymarketMarket } from '../schemas/polymarket'
import type { LifecycleState, NarrativeSignalData, RegimeState, RiskState, TASignal } from '../schemas/signal'
import type { BotState } from '../types'

interface PolymarketViewProps {
  botState: BotState
  paperMode?: boolean
}

type Filter = 'All' | 'BTC' | 'ETH' | 'SOL'

const FILTER_OPTIONS: ReadonlyArray<{ value: Filter; label: string }> = [
  { value: 'All', label: 'All' },
  { value: 'BTC', label: 'BTC' },
  { value: 'ETH', label: 'ETH' },
  { value: 'SOL', label: 'SOL' },
]

const ASSET_KEYWORDS: Record<Filter, readonly string[]> = {
  All: [],
  BTC: ['BITCOIN', 'BTC'],
  ETH: ['ETHEREUM', 'ETH'],
  SOL: ['SOLANA', 'SOL'],
}

const SPARK_OFFSETS = [0.03, -0.02, 0.04, -0.01, 0.02, -0.04, 0.01, 0.03, -0.02, 0.04, -0.03, 0.02] as const

export function PolymarketView({ botState, paperMode = true }: PolymarketViewProps) {
  const markets = usePolymarketMarkets()
  const signal = useCurrentSignal()
  const trades = useTrades()
  const [filter, setFilter] = useState<Filter>('All')
  const [search, setSearch] = useState('')

  const allMarkets = markets.data?.markets ?? []
  const sig = signal.data
  const ta = sig?.ta_signal
  const narr = sig?.narrative_signal
  const risk = sig?.risk_state
  const lifecycle = sig?.lifecycle
  const regime = sig?.regime
  const hasSignal = ta != null

  const visibleMarkets = allMarkets.filter((m) => matchesFilter(m.market, m.slug, filter, search))
  const perfEntries = aggregatePerformance(trades.data?.trades ?? [])

  return (
    <div className="grid h-full gap-px bg-[var(--color-border)]" style={{ gridTemplateColumns: '1fr 360px' }}>
      <Card className="flex flex-col rounded-none border-0">
        <PanelHeader
          title="Polymarket — Active Binary Markets"
          right={
            <div className="flex items-center gap-2">
              {paperMode && <Badge variant="warning">PAPER</Badge>}
              <Input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search markets…"
                className="h-8 w-40 text-xs"
              />
              <PillTabs<Filter> value={filter} onChange={setFilter} options={FILTER_OPTIONS} size="sm" />
            </div>
          }
        />
        <div className="flex-1 overflow-y-auto">
          <MarketsTable
            loading={markets.loading && allMarkets.length === 0}
            allCount={allMarkets.length}
            rows={visibleMarkets}
          />
        </div>
      </Card>

      <div className="flex flex-col gap-px bg-[var(--color-border)]">
        <Card className="rounded-none border-0">
          <PanelHeader title="Bot Signal Analysis" />
          <CardContent>
            <CurrentSignalHeader hasSignal={hasSignal} direction={ta?.direction ?? null} marketId={sig?.market_id} botState={botState} />
            {hasSignal && ta && (
              <>
                <div className="mb-4 grid grid-cols-2 gap-2">
                  <StatTile
                    label="Confidence"
                    value={ta.confidence != null ? `${(ta.confidence * 100).toFixed(0)}%` : '—'}
                    tone="success"
                  />
                  <StatTile
                    label="EV After Costs"
                    value={ta.ev_after_costs_bps != null ? `${ta.ev_after_costs_bps.toFixed(1)} bps` : '—'}
                    tone={pnlTone(ta.ev_after_costs_bps)}
                  />
                  <StatTile
                    label="Probability"
                    value={ta.probability != null ? `${(ta.probability * 100).toFixed(0)}%` : '—'}
                  />
                  <StatTile
                    label="Max Position"
                    value={risk?.max_size_pct != null ? `${(risk.max_size_pct * 100).toFixed(2)}%` : '—'}
                  />
                </div>
                <ReasoningPanel ta={ta} regime={regime} narr={narr} risk={risk} lifecycle={lifecycle} />
              </>
            )}
            {!hasSignal && botState === 'running' && (
              <div className="py-5 text-center text-[11px] text-[var(--color-text-faint)]">
                No active signal — waiting for next market window
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="flex-1 rounded-none border-0">
          <PanelHeader title="Performance by Market" />
          <CardContent>
            <PerformanceList entries={perfEntries} paperMode={paperMode} />
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function matchesFilter(market: string, slug: string | undefined, filter: Filter, search: string): boolean {
  const text = market.toUpperCase()
  const slugUpper = (slug ?? '').toUpperCase()
  const keywords = ASSET_KEYWORDS[filter]
  if (keywords.length > 0 && !keywords.some((k) => text.includes(k) || slugUpper.includes(k))) {
    return false
  }
  const q = search.trim().toUpperCase()
  if (q && !text.includes(q) && !slugUpper.includes(q)) return false
  return true
}

type PerfEntry = { key: string; trades: number; wins: number; pnl: number }

function aggregatePerformance(allTrades: { market_slug?: unknown; market_id?: string; outcome?: string; pnl_pct?: number }[]): PerfEntry[] {
  const grouped: Record<string, PerfEntry> = {}
  for (const t of allTrades) {
    const key = (typeof t.market_slug === 'string' ? t.market_slug : '') || t.market_id || 'unknown'
    if (!grouped[key]) grouped[key] = { key, trades: 0, wins: 0, pnl: 0 }
    grouped[key].trades++
    if (t.outcome === 'win') grouped[key].wins++
    grouped[key].pnl += t.pnl_pct || 0
  }
  return Object.values(grouped).sort((a, b) => b.trades - a.trades)
}

function MarketsTable({ loading, allCount, rows }: { loading: boolean; allCount: number; rows: PolymarketMarket[] }) {
  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="border-b border-[var(--color-border)] text-[9px] font-semibold uppercase tracking-[0.06em] text-[var(--color-text-faint)]">
          <th className="px-3 py-2 text-left">Market</th>
          <th className="px-3 py-2 text-center">YES</th>
          <th className="px-3 py-2 text-center">NO</th>
          <th className="px-3 py-2 text-center">Δ</th>
          <th className="px-3 py-2 text-center">Liquidity</th>
          <th className="px-3 py-2 text-center">Expiry</th>
          <th className="px-3 py-2 text-center" />
        </tr>
      </thead>
      <tbody>
        {loading ? (
          <EmptyRow message="Loading markets…" />
        ) : rows.length === 0 ? (
          <EmptyRow message={allCount === 0 ? 'No markets tracked by pipeline' : 'No markets match filter'} />
        ) : (
          rows.map((m, idx) => <MarketTableRow key={m.id || idx} row={m} />)
        )}
      </tbody>
    </table>
  )
}

function EmptyRow({ message }: { message: string }) {
  return (
    <tr>
      <td colSpan={7} className="p-4 text-center text-[var(--color-text-faint)]">{message}</td>
    </tr>
  )
}

function MarketTableRow({ row }: { row: PolymarketMarket }) {
  const marketUrl = row.slug ? `https://polymarket.com/market/${row.slug}` : undefined
  const open = () => {
    if (marketUrl) window.open(marketUrl, '_blank', 'noopener,noreferrer')
  }
  return (
    <tr
      onClick={open}
      className="cursor-pointer border-b border-[var(--color-border)]/30 transition hover:bg-[var(--color-surface-2)]/40"
    >
      <td className="max-w-[280px] px-3 py-2.5 text-xs text-[var(--color-text)]">{row.market}</td>
      <td className="px-3 py-2.5 text-center">
        <span className="inline-block min-w-[50px] rounded bg-[var(--color-success)]/15 px-3 py-0.5 text-[13px] font-bold tabular-nums text-[var(--color-success)]">
          {(row.yes * 100).toFixed(0)}¢
        </span>
      </td>
      <td className="px-3 py-2.5 text-center">
        <span className="inline-block min-w-[50px] rounded bg-[var(--color-danger)]/15 px-3 py-0.5 text-[13px] font-bold tabular-nums text-[var(--color-danger)]">
          {(row.no * 100).toFixed(0)}¢
        </span>
      </td>
      <td
        className="px-3 py-2.5 text-center text-[11px] font-semibold"
        style={{ color: row.change >= 0 ? 'var(--color-success)' : 'var(--color-danger)' }}
      >
        {row.change >= 0 ? '+' : ''}{(row.change * 100).toFixed(0)}¢
      </td>
      <td className="px-3 py-2.5 text-center text-[11px] text-[var(--color-text-faint)]">{row.volume}</td>
      <td className="px-3 py-2.5 text-center">
        <Badge variant="warning">{row.expiry}</Badge>
      </td>
      <td className="px-3 py-2.5 text-center">
        <Sparkline
          data={SPARK_OFFSETS.map((o) => row.yes + o)}
          color={
            row.trend === 'up' ? 'var(--color-success)'
              : row.trend === 'down' ? 'var(--color-danger)'
              : 'var(--color-text-faint)'
          }
        />
      </td>
    </tr>
  )
}

type CurrentSignalHeaderProps = {
  hasSignal: boolean
  direction: string | null | undefined
  marketId: string | null | undefined
  botState: BotState
}

function CurrentSignalHeader({ hasSignal, direction, marketId, botState }: CurrentSignalHeaderProps) {
  const label =
    !hasSignal ? '—'
      : direction === 'YES' ? 'BUY YES'
      : direction === 'NO' ? 'BUY NO'
      : direction ?? '—'
  return (
    <div className="mb-4 text-center">
      <div className="mb-1 text-[9px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Current Signal</div>
      <div className={`text-[28px] font-bold ${hasSignal ? 'text-[var(--color-success)]' : 'text-[var(--color-text-faint)]'}`}>
        {label}
      </div>
      <div className="mt-1 text-[11px] text-[var(--color-text-faint)]">
        {marketId ? marketId : botState === 'running' ? 'No active signal' : 'Bot offline'}
      </div>
    </div>
  )
}

type Reasoning = {
  ta: TASignal
  regime: RegimeState | null | undefined
  narr: NarrativeSignalData | null | undefined
  risk: RiskState | null | undefined
  lifecycle: LifecycleState | null | undefined
}

function ReasoningPanel({ ta, regime, narr, risk, lifecycle }: Reasoning) {
  return (
    <>
      <div className="mb-1.5 text-[9px] font-bold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">Agent Reasoning</div>
      <div className="rounded bg-[var(--color-bg)]/50 p-2.5 text-[10px] leading-relaxed text-[var(--color-text-muted)]">
        <div className="mb-1">
          <span className="text-[var(--color-success)]">◈ TA:</span>{' '}
          {ta.setup_id || 'unknown'} detected, {ta.confidence != null ? `${(ta.confidence * 100).toFixed(0)}%` : '—'} confidence, {ta.expected_edge_bps != null ? `${ta.expected_edge_bps.toFixed(1)} bps edge` : '—'}
        </div>
        {regime && (
          <div className="mb-1">
            <span className="text-[var(--color-accent)]">◉ Regime:</span>{' '}
            {regime.regime} ({regime.volatility_bucket} vol){regime.atr_pct != null ? `, ATR ${regime.atr_pct.toFixed(2)}%` : ''}
          </div>
        )}
        {narr && (
          <div className="mb-1">
            <span className="text-[var(--color-warning)]">◎ Narrative:</span>{' '}
            {narr.bias} bias, {narr.confidence != null ? `${(narr.confidence * 100).toFixed(0)}%` : '—'} confidence{narr.summary ? ` — ${narr.summary}` : ''}
          </div>
        )}
        {risk && (
          <div className="mb-1">
            <span style={{ color: risk.status === 'approved' ? 'var(--color-success)' : 'var(--color-danger)' }}>
              ◆ Risk:
            </span>{' '}
            {risk.status === 'approved' ? 'Approved' : 'VETO'} — {risk.reason}
          </div>
        )}
        {lifecycle && (
          <div>
            <span className="text-[var(--color-text)]">▣ Lifecycle:</span>{' '}
            {lifecycle.state}{lifecycle.next_market_id ? ` → ${lifecycle.next_market_id}` : ''}
            {lifecycle.resolution_time ? ` (resolves ${formatDisplayTimeFromSec(lifecycle.resolution_time)})` : ''}
          </div>
        )}
      </div>
    </>
  )
}

function PerformanceList({ entries, paperMode }: { entries: PerfEntry[]; paperMode: boolean }) {
  if (entries.length === 0) {
    return (
      <div className="py-2.5">
        <div className="mb-1 flex justify-between">
          <span className="text-[11px] text-[var(--color-text-faint)]">No trades yet</span>
          <span className="text-[11px] font-bold text-[var(--color-text-faint)]">—</span>
        </div>
        <div className="flex gap-4 text-[10px] text-[var(--color-text-faint)]">
          <span>0 trades</span>
          <span>Win: —</span>
          {paperMode && <span className="text-[var(--color-warning)]">paper mode</span>}
        </div>
        <div className="mt-3 text-center text-[10px] text-[var(--color-text-faint)]">
          Live stats available after first trades
        </div>
      </div>
    )
  }

  return (
    <>
      {entries.map((entry) => {
        const winRate = entry.trades > 0 ? (entry.wins / entry.trades) * 100 : 0
        const displayName = entry.key.length > 40 ? `${entry.key.slice(0, 37)}…` : entry.key
        const tone = pnlTone(entry.pnl)
        return (
          <div key={entry.key} className="border-b border-[var(--color-border)]/30 py-2.5">
            <div className="mb-1 flex justify-between">
              <span className="text-[11px] text-[var(--color-text)]" title={entry.key}>{displayName}</span>
              <span
                className="text-[11px] font-bold"
                style={{ color: tone === 'success' ? 'var(--color-success)' : tone === 'danger' ? 'var(--color-danger)' : 'var(--color-text)' }}
              >
                {formatSignedPct(entry.pnl * 100)}
              </span>
            </div>
            <div className="flex gap-4 text-[10px] text-[var(--color-text-faint)]">
              <span>{entry.trades} trades</span>
              <span>Win: {winRate.toFixed(0)}%</span>
              {paperMode && <span className="text-[var(--color-warning)]">paper mode</span>}
            </div>
          </div>
        )
      })}
    </>
  )
}
