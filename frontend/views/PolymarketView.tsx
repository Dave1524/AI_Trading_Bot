import { useState } from 'react'
import { Sparkline } from '../components/Sparkline'
import { usePolymarketMarkets } from '../hooks/usePolymarketMarkets'
import { useCurrentSignal } from '../hooks/useCurrentSignal'
import { useTrades } from '../hooks/useTrades'
import type { BotState } from '../types'

interface PolymarketViewProps {
  botState: BotState
  paperMode?: boolean
}

type Filter = 'All' | 'BTC' | 'ETH' | 'SOL'

export function PolymarketView({ botState, paperMode = true }: PolymarketViewProps) {
  const markets = usePolymarketMarkets()
  const signal = useCurrentSignal()
  const trades = useTrades()
  const [filter, setFilter] = useState<Filter>('All')
  const [search, setSearch] = useState('')

  const allMarkets = markets.data?.markets || []
  const sig = signal.data
  const ta = sig?.ta_signal
  const narr = sig?.narrative_signal
  const risk = sig?.risk_state
  const lifecycle = sig?.lifecycle
  const regime = sig?.regime

  const hasSignal = ta !== null && ta !== undefined

  const visibleMarkets = allMarkets.filter((m) => {
    const text = m.market.toUpperCase()
    const slug = ((m as any).slug || '').toUpperCase()
    if (filter === 'BTC' && !text.includes('BITCOIN') && !text.includes('BTC') && !slug.includes('BTC')) return false
    if (filter === 'ETH' && !text.includes('ETHEREUM') && !text.includes('ETH') && !slug.includes('ETH')) return false
    if (filter === 'SOL' && !text.includes('SOLANA') && !text.includes('SOL') && !slug.includes('SOL')) return false
    if (search.trim()) {
      const q = search.trim().toUpperCase()
      if (!text.includes(q) && !slug.includes(q)) return false
    }
    return true
  })

  // Performance by market — group by stable key (market_slug when present, else market_id)
  const allTrades = trades.data?.trades || []
  const perfByMarket: Record<string, { trades: number; wins: number; pnl: number }> = {}
  for (const t of allTrades) {
    const key = (t.market_slug as string) || t.market_id || 'unknown'
    if (!perfByMarket[key]) perfByMarket[key] = { trades: 0, wins: 0, pnl: 0 }
    perfByMarket[key].trades++
    if (t.outcome === 'win') perfByMarket[key].wins++
    perfByMarket[key].pnl += t.pnl_pct || 0
  }
  const perfEntries = Object.entries(perfByMarket).sort((a, b) => b[1].trades - a[1].trades)

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 360px', gap: 1, height: '100%', background: '#1b2332' }}>
      {/* Markets Table */}
      <div style={{ background: '#0d1117', display: 'flex', flexDirection: 'column' }}>
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520', gap: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>
              Polymarket — Active Binary Markets
            </span>
            {paperMode && (
              <span style={{ padding: '2px 8px', borderRadius: 3, background: '#f59e0b18', border: '1px solid #f59e0b40', color: '#f59e0b', fontSize: 9, fontWeight: 700, letterSpacing: 1, textTransform: 'uppercase' }}>
                PAPER
              </span>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search markets…"
              style={{
                background: '#161b22',
                border: '1px solid #1b2332',
                borderRadius: 4,
                padding: '3px 8px',
                fontSize: 10,
                color: '#c9d1d9',
                outline: 'none',
                width: 160,
              }}
            />
            {(['All', 'BTC', 'ETH', 'SOL'] as Filter[]).map((f) => (
              <button
                key={f}
                onClick={() => setFilter(f)}
                style={{
                  padding: '2px 10px',
                  borderRadius: 3,
                  fontSize: 10,
                  fontWeight: 600,
                  cursor: 'pointer',
                  background: filter === f ? '#1f6feb30' : 'transparent',
                  color: filter === f ? '#58a6ff' : '#4a5568',
                  border: filter === f ? '1px solid #1f6feb60' : '1px solid transparent',
                }}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        {/* Table */}
        <div style={{ overflowY: 'auto', flex: 1 }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid #1b2332' }}>
                {['Market', 'YES', 'NO', 'Δ', 'Liquidity', 'Expiry', ''].map((h) => (
                  <th key={h} style={{ padding: '8px 12px', textAlign: h === 'Market' ? 'left' : 'center', fontSize: 9, color: '#4a5568', fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {markets.loading && allMarkets.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ padding: '16px', textAlign: 'center', color: '#6b7280' }}>
                    Loading markets…
                  </td>
                </tr>
              ) : visibleMarkets.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ padding: '16px', textAlign: 'center', color: '#6b7280' }}>
                    {allMarkets.length === 0 ? 'No markets tracked by pipeline' : 'No markets match filter'}
                  </td>
                </tr>
              ) : (
                visibleMarkets.map((m, idx) => {
                  const marketUrl = m.slug ? `https://polymarket.com/market/${m.slug}` : undefined
                  return (
                  <tr
                    key={m.id || idx}
                    style={{ borderBottom: '1px solid #1b233230', cursor: 'pointer', transition: 'background 0.15s' }}
                    onMouseEnter={(e) => (e.currentTarget.style.background = '#161b22')}
                    onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                    onClick={() => {
                      if (marketUrl) {
                        window.open(marketUrl, '_blank', 'noopener,noreferrer')
                      }
                    }}
                  >
                    <td style={{ padding: '10px 12px', fontSize: 12, color: '#e6edf3', maxWidth: 280 }}>
                      {m.market}
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'center' }}>
                      <span style={{ display: 'inline-block', padding: '3px 12px', borderRadius: 4, background: '#10b98118', color: '#10b981', fontWeight: 700, fontSize: 13, minWidth: 50, fontVariantNumeric: 'tabular-nums' }}>
                        {(m.yes * 100).toFixed(0)}¢
                      </span>
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'center' }}>
                      <span style={{ display: 'inline-block', padding: '3px 12px', borderRadius: 4, background: '#ef444418', color: '#ef4444', fontWeight: 700, fontSize: 13, minWidth: 50, fontVariantNumeric: 'tabular-nums' }}>
                        {(m.no * 100).toFixed(0)}¢
                      </span>
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'center', fontSize: 11, fontWeight: 600, color: m.change >= 0 ? '#10b981' : '#ef4444' }}>
                      {m.change >= 0 ? '+' : ''}{(m.change * 100).toFixed(0)}¢
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'center', fontSize: 11, color: '#6b7280' }}>{m.volume}</td>
                    <td style={{ padding: '10px 12px', textAlign: 'center' }}>
                      <span style={{ padding: '2px 8px', borderRadius: 3, background: '#f59e0b15', color: '#f59e0b', fontSize: 10, fontWeight: 600 }}>
                        {m.expiry}
                      </span>
                    </td>
                    <td style={{ padding: '10px 12px', textAlign: 'center' }}>
                      <Sparkline
                        data={Array.from({ length: 12 }, () => m.yes + (Math.random() - 0.5) * 0.1)}
                        color={m.trend === 'up' ? '#10b981' : m.trend === 'down' ? '#ef4444' : '#6b7280'}
                      />
                    </td>
                  </tr>
                )})
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Right panel: Signal + Performance */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 1, background: '#1b2332' }}>
        {/* Bot Signal */}
        <div style={{ background: '#0d1117' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>Bot Signal Analysis</span>
          </div>
          <div style={{ padding: 16 }}>
            {/* Current Signal header */}
            <div style={{ textAlign: 'center', marginBottom: 16 }}>
              <div style={{ fontSize: 9, color: '#4a5568', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 4 }}>Current Signal</div>
              <div style={{ fontSize: 28, fontWeight: 700, color: hasSignal ? '#10b981' : '#374151' }}>
                {hasSignal ? `${ta!.direction === 'YES' ? 'BUY YES' : ta!.direction === 'NO' ? 'BUY NO' : ta!.direction}` : '—'}
              </div>
              <div style={{ fontSize: 11, color: '#6b7280', marginTop: 4 }}>
                {sig?.market_id ? sig.market_id : (botState === 'running' ? 'No active signal' : 'Bot offline')}
              </div>
            </div>

            {hasSignal ? (
              <>
                {/* Stat boxes */}
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 16 }}>
                  {[
                    { label: 'Confidence', value: ta!.confidence != null ? `${(ta!.confidence * 100).toFixed(0)}%` : '—', color: '#10b981' },
                    { label: 'EV After Costs', value: ta!.ev_after_costs_bps != null ? `${ta!.ev_after_costs_bps.toFixed(1)} bps` : '—', color: (ta!.ev_after_costs_bps ?? 0) >= 0 ? '#10b981' : '#ef4444' },
                    { label: 'Probability', value: ta!.probability != null ? `${(ta!.probability * 100).toFixed(0)}%` : '—', color: '#c9d1d9' },
                    { label: 'Max Position', value: risk?.max_size_pct != null ? `${(risk.max_size_pct * 100).toFixed(2)}%` : '—', color: '#c9d1d9' },
                  ].map((item) => (
                    <div key={item.label} style={{ background: '#161b22', borderRadius: 4, padding: '8px 10px' }}>
                      <div style={{ fontSize: 9, color: '#4a5568', textTransform: 'uppercase', letterSpacing: 0.5, marginBottom: 2 }}>{item.label}</div>
                      <div style={{ fontSize: 14, fontWeight: 700, color: item.color }}>{item.value}</div>
                    </div>
                  ))}
                </div>

                {/* Agent Reasoning */}
                <div style={{ fontSize: 9, color: '#4a5568', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 6, fontWeight: 700 }}>Agent Reasoning</div>
                <div style={{ background: '#080c14', borderRadius: 4, padding: 10, fontSize: 10, lineHeight: 1.6, color: '#8b949e' }}>
                  <div style={{ marginBottom: 4 }}>
                    <span style={{ color: '#10b981' }}>◈ TA:</span>{' '}
                    {ta!.setup_id || 'unknown'} detected, {ta!.confidence != null ? `${(ta!.confidence * 100).toFixed(0)}%` : '—'} confidence, {ta!.expected_edge_bps != null ? `${ta!.expected_edge_bps.toFixed(1)} bps edge` : '—'}
                  </div>
                  {regime && (
                    <div style={{ marginBottom: 4 }}>
                      <span style={{ color: '#58a6ff' }}>◉ Regime:</span>{' '}
                      {regime.regime} ({regime.volatility_bucket} vol){regime.atr_pct != null ? `, ATR ${regime.atr_pct.toFixed(2)}%` : ''}
                    </div>
                  )}
                  {narr && (
                    <div style={{ marginBottom: 4 }}>
                      <span style={{ color: '#f59e0b' }}>◎ Narrative:</span>{' '}
                      {narr.bias} bias, {narr.confidence != null ? `${(narr.confidence * 100).toFixed(0)}%` : '—'} confidence{narr.summary ? ` — ${narr.summary}` : ''}
                    </div>
                  )}
                  {risk && (
                    <div style={{ marginBottom: 4 }}>
                      <span style={{ color: risk.status === 'approved' ? '#10b981' : '#ef4444' }}>◆ Risk:</span>{' '}
                      {risk.status === 'approved' ? 'Approved' : 'VETO'} — {risk.reason}
                    </div>
                  )}
                  {lifecycle && (
                    <div>
                      <span style={{ color: '#c9d1d9' }}>▣ Lifecycle:</span>{' '}
                      {lifecycle.state}{lifecycle.next_market_id ? ` → ${lifecycle.next_market_id}` : ''}
                      {lifecycle.resolution_time ? ` (resolves ${new Date(lifecycle.resolution_time * 1000).toLocaleTimeString('nl-NL', { hour12: false, timeZone: 'Europe/Amsterdam' })})` : ''}
                    </div>
                  )}
                </div>
              </>
            ) : botState === 'running' ? (
              <div style={{ textAlign: 'center', padding: '20px 0', color: '#374151', fontSize: 11 }}>
                No active signal — waiting for next market window
              </div>
            ) : null}
          </div>
        </div>

        {/* Performance by Market */}
        <div style={{ background: '#0d1117', flex: 1 }}>
          <div style={{ padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>Performance by Market</span>
          </div>
          <div style={{ padding: 12 }}>
            {perfEntries.length > 0 ? (
              perfEntries.map(([marketKey, perf]) => {
                const winRate = perf.trades > 0 ? (perf.wins / perf.trades) * 100 : 0
                const displayName = marketKey.length > 40 ? `${marketKey.slice(0, 37)}…` : marketKey
                return (
                  <div key={marketKey} style={{ padding: '10px 0', borderBottom: '1px solid #1b233240' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                      <span style={{ fontSize: 11, color: '#e6edf3' }} title={marketKey}>{displayName}</span>
                      <span style={{ fontSize: 11, fontWeight: 700, color: perf.pnl >= 0 ? '#10b981' : '#ef4444' }}>
                        {perf.pnl >= 0 ? '+' : ''}{(perf.pnl * 100).toFixed(2)}%
                      </span>
                    </div>
                    <div style={{ display: 'flex', gap: 16, fontSize: 10, color: '#6b7280' }}>
                      <span>{perf.trades} trades</span>
                      <span>Win: {winRate.toFixed(0)}%</span>
                      {paperMode && <span style={{ color: '#f59e0b' }}>paper mode</span>}
                    </div>
                  </div>
                )
              })
            ) : (
              <div style={{ padding: '10px 0', borderBottom: '1px solid #1b233240' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <span style={{ fontSize: 11, color: '#6b7280' }}>No trades yet</span>
                  <span style={{ fontSize: 11, fontWeight: 700, color: '#6b7280' }}>—</span>
                </div>
                <div style={{ display: 'flex', gap: 16, fontSize: 10, color: '#6b7280' }}>
                  <span>0 trades</span>
                  <span>Win: —</span>
                  {paperMode && <span style={{ color: '#f59e0b' }}>paper mode</span>}
                </div>
              </div>
            )}
            {perfEntries.length === 0 && (
              <div style={{ marginTop: 12, fontSize: 10, color: '#374151', textAlign: 'center' }}>
                Live stats available after first trades
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
