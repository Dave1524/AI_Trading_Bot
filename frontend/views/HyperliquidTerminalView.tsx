import { AccountStatePanel } from '../components/hyperliquid/AccountStatePanel'
import { ChartPanel } from '../components/hyperliquid/ChartPanel'
import { EventLogPanel } from '../components/hyperliquid/EventLogPanel'
import { MobilePanelNav } from '../components/hyperliquid/MobilePanelNav'
import { OpenOrdersPanel } from '../components/hyperliquid/OpenOrdersPanel'
import { OrderBookPanel } from '../components/hyperliquid/OrderBookPanel'
import { OrderTicketPanel } from '../components/hyperliquid/OrderTicketPanel'
import { PositionCommandCenter } from '../components/hyperliquid/PositionCommandCenter'
import { RecentTradesPane } from '../components/hyperliquid/RecentTradesPane'
import { SafetyBanner } from '../components/hyperliquid/SafetyBanner'
import { SignalsMetricsPanel } from '../components/hyperliquid/SignalsMetricsPanel'
import { TerminalHeader } from '../components/hyperliquid/TerminalHeader'
import { TerminalHints } from '../components/hyperliquid/TerminalHints'
import { useFundingCountdown } from '../hooks/useFundingCountdown'
import { useHLBootstrap } from '../hooks/useHLBootstrap'
import { useHLCandles } from '../hooks/useHLCandles'
import { useHLStream } from '../hooks/useHLStream'
import { useHaltReset } from '../hooks/useHaltReset'
import { useManualIntents } from '../hooks/useManualIntents'
import { useOrderCancel } from '../hooks/useOrderCancel'
import { useOrderTicket } from '../hooks/useOrderTicket'
import {
  useAccountStore,
  useMarketStore,
  useOrderBookStore,
  useSessionStore,
  useSignalStore,
  useTradesStore,
} from '../stores/hyperliquid'

type MobilePanelId = 'chart' | 'orderBook' | 'position' | 'signals' | 'orders' | 'logs'
const _MOBILE_PANELS = [
  { id: 'chart', label: 'Chart' },
  { id: 'orderBook', label: 'Order Book' },
  { id: 'position', label: 'Position' },
  { id: 'signals', label: 'Signals' },
  { id: 'orders', label: 'Orders' },
  { id: 'logs', label: 'Logs' },
] as const satisfies ReadonlyArray<{ id: MobilePanelId; label: string }>

export function HyperliquidTerminalView() {
  const session = useSessionStore()
  const { topBar, market, chartMarkers } = useMarketStore()
  const orderBook = useOrderBookStore((s) => s.orderBook)
  const { recentTrades, openOrders, eventLog } = useTradesStore()
  const { account } = useAccountStore()
  const { signals, systemStatus, terminalHints } = useSignalStore()

  const { bootstrapping, refreshSnapshot } = useHLBootstrap(session.selectedSymbol)
  const { candles, candlesLoading, candlesError } = useHLCandles(
    session.selectedSymbol,
    session.selectedTimeframe,
  )
  useHLStream(session.selectedSymbol)
  const fundingCountdown = useFundingCountdown()

  const liveMode = topBar?.mode === 'live'
  const halted = !!systemStatus?.halted
  const ticket = useOrderTicket({ selectedSymbol: session.selectedSymbol, liveMode, refreshSnapshot })
  const manualIntents = useManualIntents(session.selectedSymbol, refreshSnapshot)
  const haltReset = useHaltReset(refreshSnapshot)
  const orderCancel = useOrderCancel(refreshSnapshot)
  const disableOrders = !account || halted || ticket.ticketStatus.kind === 'pending'
  const mobileVis = (p: MobilePanelId) =>
    session.mobilePanel === p ? 'block lg:block' : 'hidden lg:block'

  return (
    <div className="flex h-full min-h-screen flex-col gap-4 px-4 py-4 md:px-6">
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
      />
      <SafetyBanner
        systemStatus={systemStatus}
        connection={session.connection}
        resetState={haltReset.resetState}
        onResetHalt={() => void haltReset.resetHalt()}
      />
      <TerminalHints hints={terminalHints} />
      <MobilePanelNav
        panels={_MOBILE_PANELS}
        current={session.mobilePanel}
        onChange={session.setMobilePanel}
        className="lg:hidden"
      />
      {/* Manage actions stay ENABLED while halted — close-during-halt is the point;
          the executor's gate enforces risk-reducing-only. */}
      <PositionCommandCenter
        intents={manualIntents.handlers}
        intentPending={manualIntents.pending}
        toast={manualIntents.toast}
        onDismissToast={manualIntents.dismissToast}
        className={mobileVis('position')}
      />
      <div className="grid flex-1 gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(260px,3fr)_minmax(260px,2fr)]">
        <div className={`space-y-4 ${mobileVis('chart')}`}>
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
          <div className="grid gap-4 xl:grid-cols-2">
            <OrderTicketPanel
              ticketState={ticket.ticketState}
              onTicketChange={ticket.setTicketState}
              ticketStatus={ticket.ticketStatus}
              liveMode={liveMode}
              disabled={disableOrders}
              onSubmit={() => void ticket.submitOrder()}
              className={mobileVis('orders')}
            />
            <EventLogPanel events={eventLog} className={mobileVis('logs')} />
          </div>
        </div>
        <div className={`space-y-4 ${mobileVis('orderBook')}`}>
          <OrderBookPanel orderBook={orderBook} />
          <RecentTradesPane symbol={session.selectedSymbol} trades={recentTrades} loading={bootstrapping} />
        </div>
        <div className={`space-y-4 ${mobileVis('signals')}`}>
          <SignalsMetricsPanel signals={signals} systemStatus={systemStatus} />
          <OpenOrdersPanel
            openOrders={openOrders}
            cancellingOrderId={orderCancel.cancellingOrderId}
            onCancel={(orderId) => void orderCancel.cancelOrder(orderId)}
            symbol={session.selectedSymbol}
          />
          <AccountStatePanel account={account} />
        </div>
      </div>
    </div>
  )
}
