import { useState } from 'react'

import { ChartPanel } from '../components/hyperliquid/ChartPanel'
import { DailyAnalysisCard } from '../components/hyperliquid/DailyAnalysisCard'
import { DailyPerformanceModal } from '../components/hyperliquid/DailyPerformanceModal'
import { EntryReadinessCard } from '../components/hyperliquid/EntryReadinessCard'
import { FooterStatusBar } from '../components/hyperliquid/FooterStatusBar'
import { MobilePanelNav } from '../components/hyperliquid/MobilePanelNav'
import { OrderTicketPanel } from '../components/hyperliquid/OrderTicketPanel'
import { PositionCommandCenter } from '../components/hyperliquid/PositionCommandCenter'
import { RiskContributionPanel } from '../components/hyperliquid/RiskContributionPanel'
import { deriveSessionHealth } from '../components/hyperliquid/sessionRisk'
import { StrategyLeaderboardPanel } from '../components/hyperliquid/StrategyLeaderboardPanel'
import { SystemRibbon } from '../components/hyperliquid/SystemRibbon'
import { TerminalDock } from '../components/hyperliquid/TerminalDock'
import { TerminalHeader } from '../components/hyperliquid/TerminalHeader'
import { useFundingCountdown } from '../hooks/useFundingCountdown'
import { useHLDailyAnalysis } from '../hooks/useHLDailyAnalysis'
import { useHLDailyPerformance } from '../hooks/useHLDailyPerformance'
import { useHLBootstrap } from '../hooks/useHLBootstrap'
import { useHLCandles } from '../hooks/useHLCandles'
import { useHLRiskContribution } from '../hooks/useHLRiskContribution'
import { useHLScorecard } from '../hooks/useHLScorecard'
import { useHLStream } from '../hooks/useHLStream'
import { useHaltReset } from '../hooks/useHaltReset'
import { useManualIntents } from '../hooks/useManualIntents'
import { useOrderTicket } from '../hooks/useOrderTicket'
import {
  useAccountStore,
  useMarketStore,
  useSessionStore,
  useSignalStore,
  useTradesStore,
} from '../stores/hyperliquid'

const _MOBILE_PANELS = [
  { id: 'chart' as const, label: 'Chart' },
  { id: 'position' as const, label: 'Position' },
  { id: 'activity' as const, label: 'Activity' },
]

export function HyperliquidTerminalView() {
  const [performanceOpen, setPerformanceOpen] = useState(false)
  const session = useSessionStore()
  const { topBar, market, chartMarkers } = useMarketStore()
  const { eventLog } = useTradesStore()
  const { account, position, positionsBySymbol } = useAccountStore()
  const { signals, systemStatus } = useSignalStore()

  const { refreshSnapshot } = useHLBootstrap(session.selectedSymbol)
  const { candles, candlesLoading, candlesError } = useHLCandles(
    session.selectedSymbol,
    session.selectedTimeframe,
  )
  useHLStream(session.selectedSymbol)
  const fundingCountdown = useFundingCountdown()
  const dailyPerformance = useHLDailyPerformance()
  const dailyAnalysis = useHLDailyAnalysis()
  const scorecard = useHLScorecard()
  const riskContribution = useHLRiskContribution()

  const liveMode = topBar?.mode === 'live'
  const halted = !!systemStatus?.halted
  const manualIntents = useManualIntents(session.selectedSymbol, refreshSnapshot)
  const haltReset = useHaltReset(refreshSnapshot)
  const ticket = useOrderTicket({ selectedSymbol: session.selectedSymbol, liveMode, refreshSnapshot })
  const disableOrders = !account || halted || ticket.ticketStatus.kind === 'pending'
  const nowMs = session.lastSyncAt ?? Date.now()
  const dayPnlUsd = dailyPerformance.data?.summary.netPnlUsd ?? null
  const sessionHealth = deriveSessionHealth(systemStatus, dayPnlUsd)

  const mobileVis = (p: 'chart' | 'position' | 'activity') =>
    session.mobilePanel === p ? 'block' : 'hidden lg:block'

  return (
    // D1: force dark for the terminal route — comps are dark-only, trading terminal context
    <div data-theme="dark" className="flex min-h-screen flex-col gap-3 bg-[var(--color-bg)] px-4 py-3 md:px-5">
      <h1 className="sr-only">Hyperliquid Terminal — {session.selectedSymbol}</h1>

      <TerminalHeader
        topBar={topBar}
        selectedSymbol={session.selectedSymbol}
        symbols={session.symbols}
        onSymbolChange={session.setSelectedSymbol}
        liveMode={liveMode}
        automationStatus={systemStatus?.automationStatus ?? 'loading'}
        connection={session.connection}
        fundingCountdown={fundingCountdown}
        dayPnlUsd={dayPnlUsd}
        sessionHealth={sessionHealth}
      />

      <SystemRibbon
        systemStatus={systemStatus}
        connection={session.connection}
        resetState={haltReset.resetState}
        onResetHalt={() => void haltReset.resetHalt()}
      />

      <MobilePanelNav
        panels={_MOBILE_PANELS}
        current={session.mobilePanel}
        onChange={session.setMobilePanel}
        className="lg:hidden"
      />

      {/* Main area: chart (dominant) + right rail state machine */}
      <div className={`grid min-h-0 flex-1 gap-3 ${mobileVis('chart')} lg:grid-cols-[minmax(0,7fr)_minmax(280px,3fr)]`}>
        <ChartPanel
          selectedSymbol={session.selectedSymbol}
          selectedTimeframe={session.selectedTimeframe}
          onSelectTimeframe={session.setSelectedTimeframe}
          candles={candles}
          candlesLoading={candlesLoading}
          candlesError={candlesError}
          market={market}
          chartMarkers={chartMarkers}
        />

        {/* Right rail: in-position → PositionCommandCenter; flat → EntryReadiness + Ticket */}
        <div className={`min-h-0 overflow-y-auto space-y-3 ${mobileVis('position')}`}>
          {position ? (
            /* Manage actions stay ENABLED while halted — the executor gate enforces risk-reducing-only */
            <PositionCommandCenter
              intents={manualIntents.handlers}
              intentPending={manualIntents.pending}
              toast={manualIntents.toast}
              onDismissToast={manualIntents.dismissToast}
            />
          ) : (
            <>
              <EntryReadinessCard signals={signals} />
              <OrderTicketPanel
                ticketState={ticket.ticketState}
                onTicketChange={ticket.setTicketState}
                ticketStatus={ticket.ticketStatus}
                liveMode={liveMode}
                disabled={disableOrders}
                onSubmit={() => void ticket.submitOrder()}
              />
              <StrategyLeaderboardPanel
                data={scorecard.data}
                loading={scorecard.loading}
                error={scorecard.error}
              />
              <RiskContributionPanel
                data={riskContribution.data}
                loading={riskContribution.loading}
                error={riskContribution.error}
              />
            </>
          )}

          <DailyAnalysisCard
            data={dailyAnalysis.data}
            loading={dailyAnalysis.loading}
            error={dailyAnalysis.error}
          />
        </div>
      </div>

      {/* Bottom dock: Positions · Events · Decisions */}
      <TerminalDock
        positionsBySymbol={positionsBySymbol}
        eventLog={eventLog}
        selectedSymbol={session.selectedSymbol}
        onSymbolSelect={session.setSelectedSymbol}
        nowMs={nowMs}
        className={mobileVis('activity')}
      />

      <FooterStatusBar
        account={account}
        market={market}
        positionsBySymbol={positionsBySymbol}
        selectedSymbol={session.selectedSymbol}
        connection={session.connection}
        onSymbolSelect={session.setSelectedSymbol}
        dayPnlUsd={dayPnlUsd}
        onDayPnlClick={() => setPerformanceOpen(true)}
      />

      <DailyPerformanceModal
        open={performanceOpen}
        loading={dailyPerformance.loading}
        error={dailyPerformance.error}
        data={dailyPerformance.data}
        onClose={() => setPerformanceOpen(false)}
      />
    </div>
  )
}
