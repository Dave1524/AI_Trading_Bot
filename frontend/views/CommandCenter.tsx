import { useState } from 'react'
import { TradeDetailModal } from '../components/TradeDetailModal'
import { HealthPanel, buildAgentStatuses } from '../components/command/HealthPanel'
import { SystemLogPanel, buildMergedLog } from '../components/command/SystemLogPanel'
import { TradeHistoryPanel, type Timeframe, type TradeSubTab } from '../components/command/TradeHistoryPanel'
import { formatDisplayTimeFromMs } from '../lib/displayTimezone'
import { useHealth } from '../hooks/useHealth'
import { useMetrics } from '../hooks/useMetrics'
import { useTrades } from '../hooks/useTrades'
import { useTradeLogDiagnostics } from '../hooks/useTradeLogDiagnostics'
import { useMarketData } from '../hooks/useMarketData'
import { useSystemLogs } from '../hooks/useSystemLogs'
import { useTradeEvents } from '../hooks/useTradeEvents'
import type { BotState, Trade, TradeEvent } from '../types'

interface CommandCenterProps {
  botState: BotState
  dockerStatus: string
  onBotToggle: () => void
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

      <HealthPanel
        botState={botState}
        dockerStatus={dockerStatus}
        onBotToggle={onBotToggle}
        winRate={winRate}
        pnl={pnl}
        tradesCount={tradesCount}
        tradeSource={tradeSource}
        tradesLoading={trades.loading}
        diagnostics={diag}
        diagnosticsLoading={tradeLogDiagnostics.loading}
        agentStatuses={agentStatuses}
      />

      <TradeHistoryPanel
        selectedTimeframe={selectedTimeframe}
        onSelectTimeframe={setSelectedTimeframe}
        btcData={btcData}
        tradeTab={tradeTab}
        onTradeTab={setTradeTab}
        tradeHistory={tradeHistory}
        tradesLoading={trades.loading}
        onSelectTrade={setSelectedTrade}
      />

      <SystemLogPanel
        mergedLog={mergedLog}
        trades={trades.data?.trades || []}
        onSelectTrade={setSelectedTrade}
      />

      {selectedTrade && (
        <TradeDetailModal trade={selectedTrade} onClose={() => setSelectedTrade(null)} />
      )}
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
