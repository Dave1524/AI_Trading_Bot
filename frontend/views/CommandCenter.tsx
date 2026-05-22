import { useState } from 'react'
import { TradingViewChart } from '../components/TradingViewChart'
import { EquityCurve } from '../components/EquityCurve'
import { TradeDetailModal } from '../components/TradeDetailModal'
import { PerformanceByMarketTab } from '../components/PerformanceByMarketTab'
import { SetupPerformanceTab } from '../components/SetupPerformanceTab'
import { useHealth } from '../hooks/useHealth'
import { useMetrics } from '../hooks/useMetrics'
import { useTrades } from '../hooks/useTrades'
import { useTradeLogDiagnostics } from '../hooks/useTradeLogDiagnostics'
import { useMarketData } from '../hooks/useMarketData'
import { useSystemLogs } from '../hooks/useSystemLogs'
import { useTradeEvents } from '../hooks/useTradeEvents'
import type { BotState, AgentStatus, Trade, TradeEvent } from '../types'

type TradeSubTab = 'log' | 'byMarket' | 'bySetup'

interface CommandCenterProps {
  botState: BotState
  dockerStatus: string
  onBotToggle: () => void
}

// Agent name mapping for health data
const AGENT_DISPLAY: Record<string, { name: string; icon: string }> = {
  data_pipeline: { name: 'Data Ingestion', icon: '◉' },
  ta: { name: 'Technical Analysis', icon: '◈' },
  risk: { name: 'Risk Manager', icon: '◆' },
  executor: { name: 'Execution Engine', icon: '▣' },
  learner: { name: 'Learning Agent', icon: '◎' },
  narrative: { name: 'Narrative Detection', icon: '◎' },
}

export function CommandCenter({ botState, dockerStatus, onBotToggle }: CommandCenterProps) {
  const [selectedTimeframe, setSelectedTimeframe] = useState<'1m' | '5m'>('1m')
  const [selectedTrade, setSelectedTrade] = useState<Trade | TradeEvent | null>(null)
  const [tradeTab, setTradeTab] = useState<TradeSubTab>('log')

  // Fetch real data via hooks
  const health = useHealth()
  const metrics = useMetrics()
  const trades = useTrades()
  const tradeLogDiagnostics = useTradeLogDiagnostics(30_000)
  const marketData = useMarketData('BTC', selectedTimeframe)
  const systemLogs = useSystemLogs(100, 'info')
  const tradeEvents = useTradeEvents(20)

  // Extract data with fallbacks
  const btcData = marketData.data?.candles || []
  const logs = systemLogs.data?.logs || []
  const events = tradeEvents.data?.events || []
  const tradeHistory = trades.data?.trades?.slice(-8).reverse() || []

  // Merge system logs and trade events, sorted by time descending
  type LogEntry = { kind: 'log'; log: typeof logs[0] } | { kind: 'trade'; event: TradeEvent }
  const mergedLog: LogEntry[] = [
    ...logs.map((log) => ({ kind: 'log' as const, log })),
    ...events.map((event) => ({ kind: 'trade' as const, event })),
  ].sort((a, b) => {
    const tA = a.kind === 'log' ? a.log.time : a.event.time
    const tB = b.kind === 'log' ? b.log.time : b.event.time
    return tB.localeCompare(tA)
  })

  // Build agent status list from health data
  const agentStatuses: AgentStatus[] = health.data?.agents
    ? Object.entries(health.data.agents).map(([key, info]) => {
        const display = AGENT_DISPLAY[key] || { name: key, icon: '○' }
        return {
          name: display.name,
          status: info.connected ? ('active' as const) : ('idle' as const),
          latency: info.connected ? '—' : '—', // Latency would need separate tracking
          icon: display.icon,
        }
      })
    : []

  // Extract metrics for quick stats
  const winRate = metrics.data?.metrics?.win_rate?.win_rate_pct ?? 0
  const pnl = metrics.data?.metrics?.profitability?.net_pnl_usd ?? 0
  const tradesCount = trades.data?.count ?? 0
  const tradeSource = trades.data?._meta?.source ?? null
  const diag = tradeLogDiagnostics.data

  const statusColor = {
    stopped: '#6b7280',
    starting: '#f59e0b',
    running: '#10b981',
    stopping: '#f59e0b',
  }

  const [lastFetchTime, setLastFetchTime] = useState<string>('—')
  const [prevTradesData, setPrevTradesData] = useState(trades.data)
  const [prevDiagData, setPrevDiagData] = useState(tradeLogDiagnostics.data)
  if (trades.data !== prevTradesData || tradeLogDiagnostics.data !== prevDiagData) {
    setPrevTradesData(trades.data)
    setPrevDiagData(tradeLogDiagnostics.data)
    if (trades.data != null || tradeLogDiagnostics.data != null) {
      setLastFetchTime(new Date().toLocaleTimeString())
    }
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '320px 1fr 300px', gap: 1, height: '100%', background: '#1b2332' }}>
      {/* Debug info strip — DEV only */}
      {import.meta.env.DEV && (
        <div className="debug-strip" style={{ gridColumn: '1 / -1' }}>
          <span>API /api → :8000</span>
          <span>Trades: {trades.data?.count ?? '—'} (source: {trades.data?._meta?.source ?? '—'})</span>
          <span>Diagnostics: Redis={tradeLogDiagnostics.data?.redis_key_count ?? '—'} SQLite={tradeLogDiagnostics.data?.sqlite_total ?? '—'}</span>
          <span>Last fetch: {lastFetchTime}</span>
          {trades.error != null && <span className="debug-strip-error">{String(trades.error)}</span>}
        </div>
      )}
      {/* LEFT: Bot Control + Agents */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 1, background: '#1b2332' }}>
        {/* Master Control */}
        <div style={{ background: '#0d1117', border: 'none' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>Master Control</span>
            <span style={{ fontSize: 9, color: '#4a5568' }}>DOCKER: {dockerStatus.toUpperCase()}</span>
          </div>
          <div style={{ padding: 16, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16 }}>
            {/* Big Power Button */}
            <button
              onClick={onBotToggle}
              disabled={botState === 'starting' || botState === 'stopping'}
              style={{
                width: 120,
                height: 120,
                borderRadius: '50%',
                border: `3px solid ${statusColor[botState]}`,
                background: botState === 'running'
                  ? 'radial-gradient(circle, #10b98120 0%, #0d111700 70%)'
                  : botState === 'starting' || botState === 'stopping'
                  ? 'radial-gradient(circle, #f59e0b10 0%, #0d111700 70%)'
                  : 'radial-gradient(circle, #1f293720 0%, #0d111700 70%)',
                cursor: botState === 'starting' || botState === 'stopping' ? 'wait' : 'pointer',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 4,
                transition: 'all 0.3s ease',
                boxShadow: botState === 'running' ? `0 0 40px ${statusColor[botState]}20` : 'none',
              }}
            >
              <span style={{ fontSize: 28, color: statusColor[botState] }}>
                {botState === 'running' ? '⏸' : botState === 'starting' ? '⟳' : botState === 'stopping' ? '⟳' : '▶'}
              </span>
              <span style={{ fontSize: 9, fontWeight: 700, color: statusColor[botState], letterSpacing: 1, fontFamily: 'inherit', textTransform: 'uppercase' }}>
                {botState === 'running' ? 'STOP' : botState === 'starting' ? 'STARTING' : botState === 'stopping' ? 'STOPPING' : 'START'}
              </span>
            </button>

            {/* Quick Stats */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, width: '100%' }}>
              {[
                { label: 'Win Rate', value: `${winRate.toFixed(1)}%`, color: winRate >= 50 ? '#10b981' : '#ef4444' },
                { label: 'Today P&L', value: `${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)}`, color: pnl >= 0 ? '#10b981' : '#ef4444' },
                { label: 'Trades', value: String(tradesCount), color: '#c9d1d9' },
                { label: 'Status', value: botState.toUpperCase(), color: botState === 'running' ? '#10b981' : '#6b7280' },
              ].map((stat) => (
                <div key={stat.label} style={{ background: '#161b22', borderRadius: 4, padding: '8px 10px', textAlign: 'center' }}>
                  <div style={{ fontSize: 9, color: '#4a5568', marginBottom: 2, textTransform: 'uppercase', letterSpacing: 0.5 }}>{stat.label}</div>
                  <div style={{ fontSize: 16, fontWeight: 700, color: stat.color }}>{stat.value}</div>
                </div>
              ))}
            </div>

            {/* Trade log source: so we can see if data is from Redis or SQLite */}
            <div style={{ width: '100%', padding: '6px 10px', background: '#161b22', borderRadius: 4 }}>
              <div style={{ fontSize: 9, color: '#4a5568', marginBottom: 2, textTransform: 'uppercase', letterSpacing: 0.5 }}>Trade log</div>
              <div style={{ fontSize: 11, color: tradesCount > 0 ? '#c9d1d9' : '#6b7280' }}>
                {trades.loading ? 'Loading…' : tradeSource
                  ? `${tradesCount} trades from ${tradeSource}`
                  : tradesCount > 0
                    ? `${tradesCount} trades`
                    : 'No trades yet'}
              </div>
            </div>

            {/* Trade pipeline diagnostics: Redis keys, SQLite rows, last API response */}
            <div style={{ width: '100%', padding: '6px 10px', background: '#0d1117', borderRadius: 4, border: '1px solid #1b2332' }}>
              <div style={{ fontSize: 9, color: '#4a5568', marginBottom: 4, textTransform: 'uppercase', letterSpacing: 0.5 }}>Pipeline</div>
              {tradeLogDiagnostics.loading && !diag ? (
                <div style={{ fontSize: 10, color: '#6b7280' }}>Checking…</div>
              ) : diag ? (
                <div style={{ fontSize: 10, color: '#8b949e', fontFamily: 'monospace' }}>
                  <div>Redis: {diag.redis_key_count ?? (diag.redis_error ? `err` : '—')} keys</div>
                  <div>SQLite: {diag.sqlite_total ?? (diag.sqlite_error ? `err` : '—')} rows</div>
                  <div>API last: {diag.last_response?.count ?? '—'} from {diag.last_response?.source ?? '—'}</div>
                </div>
              ) : (
                <div style={{ fontSize: 10, color: '#6b7280' }}>—</div>
              )}
            </div>

            {/* Equity Curve */}
            <div style={{ width: '100%' }}>
              <div style={{ fontSize: 9, color: '#4a5568', marginBottom: 4, textTransform: 'uppercase', letterSpacing: 0.5 }}>Equity Curve (24h)</div>
              <EquityCurve width={288} height={60} />
            </div>
          </div>
        </div>

        {/* Agent Status */}
        <div style={{ background: '#0d1117', border: 'none', flex: 1 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>Agent Swarm</span>
            <span style={{ fontSize: 9, color: botState === 'running' ? '#10b981' : '#6b7280' }}>
              {botState === 'running' ? '5/5 ONLINE' : '0/5 ONLINE'}
            </span>
          </div>
          <div style={{ padding: 8 }}>
            {agentStatuses.map((agent) => (
              <div
                key={agent.name}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '8px 8px',
                  borderBottom: '1px solid #1b233240',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ color: botState === 'running' ? (agent.status === 'active' ? '#10b981' : '#f59e0b') : '#374151', fontSize: 12 }}>
                    {agent.icon}
                  </span>
                  <span style={{ fontSize: 11, color: botState === 'running' ? '#c9d1d9' : '#4a5568' }}>{agent.name}</span>
                </div>
                <span style={{ fontSize: 10, color: botState === 'running' ? '#4a5568' : '#2d3748', fontVariantNumeric: 'tabular-nums' }}>
                  {botState === 'running' ? agent.latency : '—'}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* CENTER: Live Chart + Trade Log */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 1, background: '#1b2332' }}>
        {/* Chart */}
        <div style={{ background: '#0d1117', border: 'none', flex: 1.2, display: 'flex', flexDirection: 'column' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>BTC/USD</span>
              <div style={{ display: 'flex', gap: 2 }}>
                {['1m', '5m'].map((tf) => (
                  <button
                    key={tf}
                    onClick={() => setSelectedTimeframe(tf as '1m' | '5m')}
                    style={{
                      padding: '2px 8px',
                      borderRadius: 3,
                      fontSize: 10,
                      fontWeight: 600,
                      background: selectedTimeframe === tf ? '#1f6feb30' : 'transparent',
                      color: selectedTimeframe === tf ? '#58a6ff' : '#4a5568',
                    }}
                  >
                    {tf}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              {btcData.length > 0 ? (
                <>
                  <span style={{ fontSize: 15, fontWeight: 700, color: '#e6edf3' }}>
                    ${btcData[btcData.length - 1]?.close.toLocaleString()}
                  </span>
                  <span style={{ fontSize: 10, color: '#10b981' }}>●</span>
                </>
              ) : (
                <span style={{ fontSize: 12, color: '#6b7280' }}>Loading...</span>
              )}
            </div>
          </div>
          <div style={{ padding: '8px 4px', background: '#0a0e17', flex: 1, display: 'flex' }}>
            <TradingViewChart
              symbol="BTCUSD"
              interval={selectedTimeframe === '1m' ? '1' : '5'}
              theme="dark"
              height="100%"
            />
          </div>
        </div>

        {/* Trade Log (tabbed: Log / By Market / By Setup) */}
        <div style={{ background: '#0d1117', border: 'none', flex: 0.8 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
              {([
                { id: 'log' as TradeSubTab, label: 'Trade Log' },
                { id: 'byMarket' as TradeSubTab, label: 'By Market' },
                { id: 'bySetup' as TradeSubTab, label: 'By Setup' },
              ]).map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setTradeTab(tab.id)}
                  style={{
                    padding: '3px 10px',
                    borderRadius: 3,
                    fontSize: 10,
                    fontWeight: 600,
                    background: tradeTab === tab.id ? '#1f6feb30' : 'transparent',
                    color: tradeTab === tab.id ? '#58a6ff' : '#4a5568',
                    border: 'none',
                    cursor: 'pointer',
                    fontFamily: 'inherit',
                    textTransform: 'uppercase',
                    letterSpacing: 0.5,
                  }}
                >
                  {tab.label}
                </button>
              ))}
            </div>
            {tradeTab === 'log' && (
              <span style={{ fontSize: 9, color: '#4a5568' }}>{tradeHistory.length} TRADES TODAY</span>
            )}
          </div>

          {tradeTab === 'log' && (
            <div style={{ overflowY: 'auto', maxHeight: 220 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid #1b2332' }}>
                    {['Time', 'Market', 'Side', 'Setup', 'Size', 'P&L'].map((h) => (
                      <th key={h} style={{ padding: '6px 8px', textAlign: 'left', fontSize: 9, color: '#4a5568', fontWeight: 600, textTransform: 'uppercase', letterSpacing: 0.5 }}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tradeHistory.length > 0 ? (
                    tradeHistory.map((trade, idx) => {
                      const direction = String(trade.direction || '—')
                      const pnlPct = Number(trade.pnl_pct || 0)
                      const timestamp = trade.timestamp_placed ? new Date(trade.timestamp_placed * 1000).toLocaleTimeString('nl-NL', { hour12: false, timeZone: 'Europe/Amsterdam' }) : '—'

                      return (
                        <tr
                          key={idx}
                          onClick={() => setSelectedTrade(trade)}
                          style={{ borderBottom: '1px solid #1b233230', cursor: 'pointer', transition: 'background 0.15s' }}
                          onMouseEnter={(e) => (e.currentTarget.style.background = '#161b22')}
                          onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                        >
                          <td style={{ padding: '5px 8px', color: '#6b7280', fontVariantNumeric: 'tabular-nums' }}>{timestamp}</td>
                          <td style={{ padding: '5px 8px', color: '#c9d1d9' }}>{String(trade.market_id || '—').slice(0, 15)}</td>
                          <td style={{ padding: '5px 8px' }}>
                            <span style={{
                              padding: '1px 6px',
                              borderRadius: 3,
                              fontSize: 9,
                              fontWeight: 700,
                              background: direction.includes('YES') || direction.includes('LONG') ? '#10b98115' : '#ef444415',
                              color: direction.includes('YES') || direction.includes('LONG') ? '#10b981' : '#ef4444',
                            }}>
                              {direction}
                            </span>
                          </td>
                          <td style={{ padding: '5px 8px', fontVariantNumeric: 'tabular-nums' }}>{trade.setup_id || '—'}</td>
                          <td style={{ padding: '5px 8px', fontVariantNumeric: 'tabular-nums' }}>${(trade.size || 0).toFixed(2)}</td>
                          <td style={{
                            padding: '5px 8px',
                            fontWeight: 600,
                            fontVariantNumeric: 'tabular-nums',
                            color: pnlPct >= 0 ? '#10b981' : '#ef4444',
                          }}>
                            {pnlPct >= 0 ? '+' : ''}{(pnlPct * 100).toFixed(2)}%
                          </td>
                        </tr>
                      )
                    })
                  ) : (
                    <tr>
                      <td colSpan={6} style={{ padding: '16px', textAlign: 'center', color: '#6b7280' }}>
                        {trades.loading ? 'Loading trades...' : 'No trades yet'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}

          {tradeTab === 'byMarket' && <PerformanceByMarketTab />}
          {tradeTab === 'bySetup' && <SetupPerformanceTab />}
        </div>
      </div>

      {/* RIGHT: System Log + Risk Limits */}
      <div style={{ background: '#0d1117', border: 'none', display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
          <span style={{ fontSize: 10, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>System Log</span>
          <span style={{ fontSize: 9, color: '#4a5568' }}>LIVE</span>
        </div>
        <div style={{ flex: 1, overflowY: 'auto', padding: 8, background: '#080c14' }}>
          {mergedLog.map((entry, i) => {
            if (entry.kind === 'trade') {
              const ev = entry.event
              const isWin = ev.outcome === 'win'
              const borderColor = isWin ? '#10b981' : '#ef4444'
              return (
                <div
                  key={`trade-${i}`}
                  onClick={() => setSelectedTrade(ev)}
                  style={{
                    display: 'flex',
                    gap: 6,
                    padding: '4px 0 4px 8px',
                    fontSize: 10,
                    lineHeight: 1.4,
                    borderLeft: `3px solid ${borderColor}`,
                    marginBottom: 2,
                    cursor: 'pointer',
                    borderRadius: 2,
                    transition: 'background 0.15s',
                  }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = '#161b2240')}
                  onMouseLeave={(e) => (e.currentTarget.style.background = 'transparent')}
                >
                  <span style={{ color: '#374151', flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>{ev.time}</span>
                  <span style={{ color: borderColor, fontWeight: 700 }}>
                    {isWin ? 'WIN' : 'LOSS'}
                  </span>
                  <span style={{ color: borderColor, fontWeight: 700 }}>
                    {ev.pnl_pct >= 0 ? '+' : ''}{(ev.pnl_pct * 100).toFixed(2)}%
                  </span>
                  <span style={{ color: '#8b949e', wordBreak: 'break-word' }}>
                    {ev.direction} {ev.setup_id} | ${ev.size.toFixed(2)}
                  </span>
                </div>
              )
            }
            const log = entry.log
            return (
              <div key={`log-${i}`} style={{ display: 'flex', gap: 6, padding: '3px 0', fontSize: 10, lineHeight: 1.4 }}>
                <span style={{ color: '#374151', flexShrink: 0, fontVariantNumeric: 'tabular-nums' }}>{log.time}</span>
                <span style={{
                  color: log.level === 'warn' ? '#f59e0b' : log.level === 'error' ? '#ef4444' : '#4a5568',
                  flexShrink: 0,
                  fontWeight: 600,
                }}>
                  [{log.level.toUpperCase()}]
                </span>
                <span style={{ color: '#8b949e', wordBreak: 'break-word' }}>{log.msg}</span>
              </div>
            )
          })}
        </div>

        {/* Risk Limits */}
        <div style={{ borderTop: '1px solid #1b2332', padding: 10 }}>
          <div style={{ fontSize: 9, color: '#4a5568', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 8, fontWeight: 700 }}>Risk Limits</div>
          {(() => {
            const allTrades = trades.data?.trades || []
            const dailyPnlSum = allTrades.reduce((sum, t) => sum + ((t.pnl_pct || 0) * 100), 0)
            const openCount = allTrades.filter((t) => t.filled === false).length
            const riskLimits = [
              { label: 'Per Trade', used: 0.3, max: 0.5 },
              { label: 'Daily Loss', used: Math.abs(Math.min(dailyPnlSum, 0)), max: 3.0 },
              { label: 'Open Positions', used: openCount, max: 3 },
            ]
            return riskLimits.map((limit) => (
              <div key={limit.label} style={{ marginBottom: 6 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, marginBottom: 2 }}>
                  <span style={{ color: '#6b7280' }}>{limit.label}</span>
                  <span style={{ color: '#c9d1d9' }}>
                    {limit.label === 'Open Positions' ? `${limit.used} / ${limit.max}` : `${limit.used.toFixed(1)}% / ${limit.max}%`}
                  </span>
                </div>
                <div style={{ height: 3, background: '#1b2332', borderRadius: 2 }}>
                  <div style={{
                    height: '100%',
                    width: `${Math.min((limit.used / limit.max) * 100, 100)}%`,
                    background: (limit.used / limit.max) > 0.8 ? '#ef4444' : (limit.used / limit.max) > 0.5 ? '#f59e0b' : '#10b981',
                    borderRadius: 2,
                    transition: 'width 0.3s ease',
                  }} />
                </div>
              </div>
            ))
          })()}
        </div>
      </div>

      {/* Trade Detail Modal */}
      {selectedTrade && (
        <TradeDetailModal trade={selectedTrade} onClose={() => setSelectedTrade(null)} />
      )}
    </div>
  )
}
