import { useState } from 'react'
import { TradingViewChart } from '../components/TradingViewChart'
import { EquityCurve } from '../components/EquityCurve'
import { TradeDetailModal } from '../components/TradeDetailModal'
import { PerformanceByMarketTab } from '../components/PerformanceByMarketTab'
import { SetupPerformanceTab } from '../components/SetupPerformanceTab'
import { Card, CardContent } from '../components/ui/card'
import { PanelHeader } from '../components/ui/panel-header'
import { PillTabs } from '../components/ui/pill-tabs'
import { StatTile } from '../components/hyperliquid/StatTile'
import { formatDisplayTimeFromMs, formatDisplayTimeFromSec } from '../lib/displayTimezone'
import { pnlTone } from '../lib/pnlTone'
import { formatSignedPct, formatSignedUsd } from '../lib/signedFormatters'
import { useHealth } from '../hooks/useHealth'
import { useMetrics } from '../hooks/useMetrics'
import { useTrades } from '../hooks/useTrades'
import { useTradeLogDiagnostics } from '../hooks/useTradeLogDiagnostics'
import { useMarketData } from '../hooks/useMarketData'
import { useSystemLogs } from '../hooks/useSystemLogs'
import { useTradeEvents } from '../hooks/useTradeEvents'
import type { BotState, AgentStatus, Trade, TradeEvent } from '../types'

type TradeSubTab = 'log' | 'byMarket' | 'bySetup'
type Timeframe = '1m' | '5m'

interface CommandCenterProps {
  botState: BotState
  dockerStatus: string
  onBotToggle: () => void
}

const AGENT_DISPLAY: Record<string, { name: string; icon: string }> = {
  data_pipeline: { name: 'Data Ingestion', icon: '◉' },
  ta: { name: 'Technical Analysis', icon: '◈' },
  risk: { name: 'Risk Manager', icon: '◆' },
  executor: { name: 'Execution Engine', icon: '▣' },
  learner: { name: 'Learning Agent', icon: '◎' },
  narrative: { name: 'Narrative Detection', icon: '◎' },
}

const TIMEFRAME_OPTIONS: ReadonlyArray<{ value: Timeframe; label: string }> = [
  { value: '1m', label: '1m' },
  { value: '5m', label: '5m' },
]

const TRADE_TAB_OPTIONS: ReadonlyArray<{ value: TradeSubTab; label: string }> = [
  { value: 'log', label: 'Trade Log' },
  { value: 'byMarket', label: 'By Market' },
  { value: 'bySetup', label: 'By Setup' },
]

const STATUS_COLOR_VAR: Record<BotState, string> = {
  stopped: 'var(--color-text-faint)',
  starting: 'var(--color-warning)',
  running: 'var(--color-success)',
  stopping: 'var(--color-warning)',
}

export function CommandCenter({ botState, dockerStatus, onBotToggle }: CommandCenterProps) {
  const [selectedTimeframe, setSelectedTimeframe] = useState<Timeframe>('1m')
  const [selectedTrade, setSelectedTrade] = useState<Trade | TradeEvent | null>(null)
  const [tradeTab, setTradeTab] = useState<TradeSubTab>('log')

  const health = useHealth()
  const metrics = useMetrics()
  const trades = useTrades()
  const tradeLogDiagnostics = useTradeLogDiagnostics(30_000)
  const marketData = useMarketData('BTC', selectedTimeframe)
  const systemLogs = useSystemLogs(100, 'info')
  const tradeEvents = useTradeEvents(20)

  const btcData = marketData.data?.candles || []
  const logs = systemLogs.data?.logs || []
  const events = tradeEvents.data?.events || []
  const tradeHistory = trades.data?.trades?.slice(-8).reverse() || []

  const mergedLog = buildMergedLog(logs, events)
  const agentStatuses = buildAgentStatuses(health.data?.agents)

  const winRate = metrics.data?.metrics?.win_rate?.win_rate_pct ?? 0
  const pnl = metrics.data?.metrics?.profitability?.net_pnl_usd ?? 0
  const tradesCount = trades.data?.count ?? 0
  const tradeSource = trades.data?._meta?.source ?? null
  const diag = tradeLogDiagnostics.data

  const [lastFetchTime, setLastFetchTime] = useState<string>('—')
  const [prevTradesData, setPrevTradesData] = useState(trades.data)
  const [prevDiagData, setPrevDiagData] = useState(tradeLogDiagnostics.data)
  if (trades.data !== prevTradesData || tradeLogDiagnostics.data !== prevDiagData) {
    setPrevTradesData(trades.data)
    setPrevDiagData(tradeLogDiagnostics.data)
    if (trades.data != null || tradeLogDiagnostics.data != null) {
      setLastFetchTime(formatDisplayTimeFromMs(new Date().getTime()))
    }
  }

  return (
    <div
      className="grid h-full gap-px bg-[var(--color-border)]"
      style={{ gridTemplateColumns: '320px 1fr 300px' }}
    >
      {import.meta.env.DEV && (
        <DebugStrip
          trades={trades}
          diagnostics={tradeLogDiagnostics.data}
          lastFetchTime={lastFetchTime}
        />
      )}

      <div className="flex flex-col gap-px bg-[var(--color-border)]">
        <Card className="rounded-none border-0">
          <PanelHeader
            title="Master Control"
            right={<span className="text-[9px] text-[var(--color-text-faint)]">DOCKER: {dockerStatus.toUpperCase()}</span>}
          />
          <CardContent className="flex flex-col items-center gap-4">
            <PowerButton botState={botState} onToggle={onBotToggle} />
            <div className="grid w-full grid-cols-2 gap-2">
              <StatTile label="Win Rate" value={`${winRate.toFixed(1)}%`} tone={winRate >= 50 ? 'success' : 'danger'} />
              <StatTile label="Today P&L" value={formatSignedUsd(pnl)} tone={pnlTone(pnl)} />
              <StatTile label="Trades" value={String(tradesCount)} />
              <StatTile label="Status" value={botState.toUpperCase()} tone={botState === 'running' ? 'success' : 'neutral'} />
            </div>
            <TradeLogSource loading={trades.loading} count={tradesCount} source={tradeSource} />
            <PipelineDiagnostics loading={tradeLogDiagnostics.loading} data={diag} />
            <div className="w-full">
              <div className="mb-1 text-[9px] uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Equity Curve (24h)</div>
              <EquityCurve width={288} height={60} />
            </div>
          </CardContent>
        </Card>

        <Card className="flex-1 rounded-none border-0">
          <PanelHeader
            title="Agent Swarm"
            right={
              <span
                className="text-[9px]"
                style={{ color: botState === 'running' ? 'var(--color-success)' : 'var(--color-text-faint)' }}
              >
                {botState === 'running' ? '5/5 ONLINE' : '0/5 ONLINE'}
              </span>
            }
          />
          <CardContent className="p-2">
            {agentStatuses.map((agent) => (
              <AgentRow key={agent.name} agent={agent} botState={botState} />
            ))}
          </CardContent>
        </Card>
      </div>

      <div className="flex flex-col gap-px bg-[var(--color-border)]">
        <Card className="flex flex-1 flex-col rounded-none border-0" style={{ flexBasis: 0, flexGrow: 1.2 }}>
          <PanelHeader
            title="BTC/USD"
            right={
              <div className="flex items-center gap-3">
                <PillTabs<Timeframe>
                  value={selectedTimeframe}
                  onChange={setSelectedTimeframe}
                  options={TIMEFRAME_OPTIONS}
                  size="sm"
                />
                {btcData.length > 0 ? (
                  <div className="flex items-center gap-2">
                    <span className="text-[15px] font-bold text-[var(--color-text)]">
                      ${btcData[btcData.length - 1]?.close.toLocaleString()}
                    </span>
                    <span className="text-[var(--color-success)]">●</span>
                  </div>
                ) : (
                  <span className="text-xs text-[var(--color-text-faint)]">Loading...</span>
                )}
              </div>
            }
          />
          <div className="flex flex-1 bg-[var(--color-bg)] p-1">
            <TradingViewChart
              symbol="BTCUSD"
              interval={selectedTimeframe === '1m' ? '1' : '5'}
              theme="dark"
              height="100%"
            />
          </div>
        </Card>

        <Card className="rounded-none border-0" style={{ flexBasis: 0, flexGrow: 0.8 }}>
          <PanelHeader
            title="Trade History"
            right={
              <div className="flex items-center gap-3">
                <PillTabs<TradeSubTab>
                  value={tradeTab}
                  onChange={setTradeTab}
                  options={TRADE_TAB_OPTIONS}
                  size="sm"
                />
                {tradeTab === 'log' && (
                  <span className="text-[9px] text-[var(--color-text-faint)]">
                    {tradeHistory.length} TRADES TODAY
                  </span>
                )}
              </div>
            }
          />
          {tradeTab === 'log' && (
            <TradeLogTable
              loading={trades.loading}
              trades={tradeHistory}
              onSelectTrade={setSelectedTrade}
            />
          )}
          {tradeTab === 'byMarket' && <PerformanceByMarketTab />}
          {tradeTab === 'bySetup' && <SetupPerformanceTab />}
        </Card>
      </div>

      <Card className="flex flex-col rounded-none border-0">
        <PanelHeader
          title="System Log"
          right={<span className="text-[9px] text-[var(--color-text-faint)]">LIVE</span>}
        />
        <div className="flex-1 overflow-y-auto bg-[var(--color-bg)]/70 p-2">
          {mergedLog.map((entry, i) => (
            <LogEntryRow key={i} entry={entry} onSelectTrade={setSelectedTrade} />
          ))}
        </div>
        <RiskLimitsPanel trades={trades.data?.trades || []} />
      </Card>

      {selectedTrade && (
        <TradeDetailModal trade={selectedTrade} onClose={() => setSelectedTrade(null)} />
      )}
    </div>
  )
}

function PowerButton({ botState, onToggle }: { botState: BotState; onToggle: () => void }) {
  const color = STATUS_COLOR_VAR[botState]
  const inFlight = botState === 'starting' || botState === 'stopping'
  return (
    <button
      onClick={onToggle}
      disabled={inFlight}
      className="flex flex-col items-center justify-center transition"
      style={{
        width: 120,
        height: 120,
        borderRadius: '50%',
        border: `3px solid ${color}`,
        background:
          botState === 'running'
            ? `radial-gradient(circle, color-mix(in srgb, ${color} 12%, transparent) 0%, transparent 70%)`
            : inFlight
            ? `radial-gradient(circle, color-mix(in srgb, ${color} 10%, transparent) 0%, transparent 70%)`
            : 'transparent',
        cursor: inFlight ? 'wait' : 'pointer',
        boxShadow: botState === 'running' ? `0 0 40px color-mix(in srgb, ${color} 25%, transparent)` : 'none',
      }}
    >
      <span style={{ fontSize: 28, color }}>
        {botState === 'running' ? '⏸' : inFlight ? '⟳' : '▶'}
      </span>
      <span style={{ fontSize: 9, fontWeight: 700, color, letterSpacing: 1 }} className="uppercase">
        {botState === 'running' ? 'STOP' : botState === 'starting' ? 'STARTING' : botState === 'stopping' ? 'STOPPING' : 'START'}
      </span>
    </button>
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

type Diagnostics = {
  redis_key_count?: number | null
  sqlite_total?: number | null
  redis_error?: string | null
  sqlite_error?: string | null
  last_response?: { count?: number | null; source?: string | null } | null
} | null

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

function AgentRow({ agent, botState }: { agent: AgentStatus; botState: BotState }) {
  const running = botState === 'running'
  const iconColor = running
    ? agent.status === 'active'
      ? 'var(--color-success)'
      : 'var(--color-warning)'
    : 'var(--color-text-faint)'
  const textColor = running ? 'var(--color-text)' : 'var(--color-text-faint)'
  return (
    <div className="flex items-center justify-between border-b border-[var(--color-border)]/30 px-2 py-2">
      <div className="flex items-center gap-2">
        <span className="text-xs" style={{ color: iconColor }}>{agent.icon}</span>
        <span className="text-[11px]" style={{ color: textColor }}>{agent.name}</span>
      </div>
      <span className="text-[10px] tabular-nums text-[var(--color-text-faint)]">
        {running ? agent.latency : '—'}
      </span>
    </div>
  )
}

type TradeLogTableProps = {
  loading: boolean
  trades: (Trade | TradeEvent)[]
  onSelectTrade: (trade: Trade | TradeEvent) => void
}

function TradeLogTable({ loading, trades, onSelectTrade }: TradeLogTableProps) {
  return (
    <div className="max-h-[220px] overflow-y-auto">
      <table className="w-full border-collapse text-[11px]">
        <thead>
          <tr className="border-b border-[var(--color-border)]">
            {['Time', 'Market', 'Side', 'Setup', 'Size', 'P&L'].map((h) => (
              <th key={h} className="px-2 py-1.5 text-left text-[9px] font-semibold uppercase tracking-[0.06em] text-[var(--color-text-faint)]">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {trades.length > 0 ? (
            trades.map((trade, idx) => <TradeLogRow key={idx} trade={trade} onSelect={onSelectTrade} />)
          ) : (
            <tr>
              <td colSpan={6} className="p-4 text-center text-[var(--color-text-faint)]">
                {loading ? 'Loading trades...' : 'No trades yet'}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}

function TradeLogRow({ trade, onSelect }: { trade: Trade | TradeEvent; onSelect: (t: Trade | TradeEvent) => void }) {
  const direction = String(trade.direction || '—')
  const pnlPct = Number(trade.pnl_pct || 0)
  const timestamp = formatDisplayTimeFromSec(trade.timestamp_placed)
  const isUpDirection = direction.includes('YES') || direction.includes('LONG')
  const tone = pnlTone(pnlPct)
  return (
    <tr
      onClick={() => onSelect(trade)}
      className="cursor-pointer border-b border-[var(--color-border)]/20 transition hover:bg-[var(--color-surface-2)]/40"
    >
      <td className="px-2 py-1 tabular-nums text-[var(--color-text-faint)]">{timestamp}</td>
      <td className="px-2 py-1 text-[var(--color-text)]">{String(trade.market_id || '—').slice(0, 15)}</td>
      <td className="px-2 py-1">
        <span
          className="rounded px-1.5 py-0.5 text-[9px] font-bold"
          style={{
            background: `color-mix(in srgb, ${isUpDirection ? 'var(--color-success)' : 'var(--color-danger)'} 15%, transparent)`,
            color: isUpDirection ? 'var(--color-success)' : 'var(--color-danger)',
          }}
        >
          {direction}
        </span>
      </td>
      <td className="px-2 py-1 tabular-nums">{trade.setup_id || '—'}</td>
      <td className="px-2 py-1 tabular-nums">${(trade.size || 0).toFixed(2)}</td>
      <td
        className="px-2 py-1 font-semibold tabular-nums"
        style={{ color: tone === 'success' ? 'var(--color-success)' : 'var(--color-danger)' }}
      >
        {formatSignedPct(pnlPct * 100)}
      </td>
    </tr>
  )
}

type LogEntry = { kind: 'log'; log: { time: string; level: string; msg: string } } | { kind: 'trade'; event: TradeEvent }

function buildMergedLog(
  logs: { time: string; level: string; msg: string }[],
  events: TradeEvent[],
): LogEntry[] {
  return [
    ...logs.map((log) => ({ kind: 'log' as const, log })),
    ...events.map((event) => ({ kind: 'trade' as const, event })),
  ].sort((a, b) => {
    const tA = a.kind === 'log' ? a.log.time : a.event.time
    const tB = b.kind === 'log' ? b.log.time : b.event.time
    return tB.localeCompare(tA)
  })
}

function buildAgentStatuses(
  agents: Record<string, { connected: boolean }> | undefined,
): AgentStatus[] {
  if (!agents) return []
  return Object.entries(agents).map(([key, info]) => {
    const display = AGENT_DISPLAY[key] || { name: key, icon: '○' }
    return {
      name: display.name,
      status: info.connected ? ('active' as const) : ('idle' as const),
      latency: '—',
      icon: display.icon,
    }
  })
}

function LogEntryRow({
  entry,
  onSelectTrade,
}: {
  entry: LogEntry
  onSelectTrade: (trade: TradeEvent) => void
}) {
  if (entry.kind === 'trade') {
    const ev = entry.event
    const isWin = ev.outcome === 'win'
    const colorVar = isWin ? 'var(--color-success)' : 'var(--color-danger)'
    return (
      <div
        onClick={() => onSelectTrade(ev)}
        className="mb-0.5 flex cursor-pointer gap-1.5 rounded py-1 pl-2 text-[10px] transition hover:bg-[var(--color-surface-2)]/40"
        style={{ borderLeft: `3px solid ${colorVar}` }}
      >
        <span className="shrink-0 tabular-nums text-[var(--color-text-faint)]">{ev.time}</span>
        <span className="font-bold" style={{ color: colorVar }}>{isWin ? 'WIN' : 'LOSS'}</span>
        <span className="font-bold" style={{ color: colorVar }}>{formatSignedPct(ev.pnl_pct * 100)}</span>
        <span className="break-words text-[var(--color-text-muted)]">
          {ev.direction} {ev.setup_id} | ${ev.size.toFixed(2)}
        </span>
      </div>
    )
  }
  const log = entry.log
  const levelColor =
    log.level === 'warn'
      ? 'var(--color-warning)'
      : log.level === 'error'
      ? 'var(--color-danger)'
      : 'var(--color-text-faint)'
  return (
    <div className="flex gap-1.5 py-0.5 text-[10px]">
      <span className="shrink-0 tabular-nums text-[var(--color-text-faint)]">{log.time}</span>
      <span className="shrink-0 font-semibold" style={{ color: levelColor }}>
        [{log.level.toUpperCase()}]
      </span>
      <span className="break-words text-[var(--color-text-muted)]">{log.msg}</span>
    </div>
  )
}

function RiskLimitsPanel({ trades }: { trades: Trade[] }) {
  const dailyPnlSum = trades.reduce((sum, t) => sum + ((t.pnl_pct || 0) * 100), 0)
  const openCount = trades.filter((t) => t.filled === false).length
  const limits = [
    { label: 'Per Trade', used: 0.3, max: 0.5, isCount: false },
    { label: 'Daily Loss', used: Math.abs(Math.min(dailyPnlSum, 0)), max: 3.0, isCount: false },
    { label: 'Open Positions', used: openCount, max: 3, isCount: true },
  ] as const
  return (
    <div className="border-t border-[var(--color-border)] p-2.5">
      <div className="mb-2 text-[9px] font-bold uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Risk Limits</div>
      {limits.map((limit) => {
        const ratio = limit.used / limit.max
        const barColor = ratio > 0.8 ? 'var(--color-danger)' : ratio > 0.5 ? 'var(--color-warning)' : 'var(--color-success)'
        return (
          <div key={limit.label} className="mb-1.5">
            <div className="mb-0.5 flex justify-between text-[10px]">
              <span className="text-[var(--color-text-faint)]">{limit.label}</span>
              <span className="text-[var(--color-text)]">
                {limit.isCount ? `${limit.used} / ${limit.max}` : `${limit.used.toFixed(1)}% / ${limit.max}%`}
              </span>
            </div>
            <div className="h-[3px] rounded bg-[var(--color-surface-2)]">
              <div
                className="h-full rounded transition-all"
                style={{ width: `${Math.min(ratio * 100, 100)}%`, background: barColor }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}

type TradesHookResult = {
  data: { count?: number; _meta?: { source?: string | null } | null; trades?: unknown[] } | null
  loading: boolean
  error?: string | null
}

function DebugStrip({
  trades,
  diagnostics,
  lastFetchTime,
}: {
  trades: TradesHookResult
  diagnostics: { redis_key_count?: number | null; sqlite_total?: number | null } | null
  lastFetchTime: string
}) {
  return (
    <div className="debug-strip" style={{ gridColumn: '1 / -1' }}>
      <span>API /api → :8000</span>
      <span>Trades: {trades.data?.count ?? '—'} (source: {trades.data?._meta?.source ?? '—'})</span>
      <span>Diagnostics: Redis={diagnostics?.redis_key_count ?? '—'} SQLite={diagnostics?.sqlite_total ?? '—'}</span>
      <span>Last fetch: {lastFetchTime}</span>
      {trades.error != null && <span className="debug-strip-error">{String(trades.error)}</span>}
    </div>
  )
}
