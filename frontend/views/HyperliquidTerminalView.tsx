import { useEffect, useMemo, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  Clock3,
  Info,
  Layers3,
  Radio,
  ShieldAlert,
  Waves,
} from 'lucide-react'

import { createHLOrder, createHLStream, getHLBootstrap, getHLCandles } from '../api/hyperliquid'
import { formatDisplayTimeFromMs } from '../lib/displayTimezone'
import { TradingViewTerminalChart } from '../components/hyperliquid/TradingViewTerminalChart'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card'
import { Input } from '../components/ui/input'
import {
  applyHyperliquidSnapshot,
  useAccountStore,
  useMarketStore,
  useOrderBookStore,
  useSessionStore,
  useSignalStore,
  useTradesStore,
} from '../stores/hyperliquid'
import type { HLCandle, HLOrderBookLevel, HLOpenOrder, HLTimeframe } from '../schemas/hyperliquid'

const timeframeOptions: HLTimeframe[] = ['1m', '5m', '15m', '1h']
const mobilePanels = [
  { id: 'chart', label: 'Chart' },
  { id: 'orderBook', label: 'Order Book' },
  { id: 'position', label: 'Position' },
  { id: 'signals', label: 'Signals' },
  { id: 'orders', label: 'Orders' },
  { id: 'logs', label: 'Logs' },
] as const

function formatNumber(value: number | null | undefined, digits = 2) {
  if (value == null || Number.isNaN(value)) {
    return '—'
  }
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

function formatCompact(value: number | null | undefined) {
  if (value == null || Number.isNaN(value)) {
    return '—'
  }
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
}

function formatTime(timestamp: number | null | undefined) {
  return formatDisplayTimeFromMs(timestamp)
}

function StatTile({
  label,
  value,
  tone = 'neutral',
}: {
  label: string
  value: string
  tone?: 'neutral' | 'success' | 'danger' | 'accent'
}) {
  const colorClass = {
    neutral: 'text-[var(--color-text)]',
    success: 'text-[var(--color-success)]',
    danger: 'text-[var(--color-danger)]',
    accent: 'text-[var(--color-accent)]',
  }[tone]

  return (
    <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-3">
      <div className="mb-1 text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">{label}</div>
      <div className={`font-mono text-lg font-semibold ${colorClass}`}>{value}</div>
    </div>
  )
}

function OrderBookRows({ levels, side }: { levels: HLOrderBookLevel[]; side: 'bids' | 'asks' }) {
  return (
    <div className="space-y-1.5">
      {levels.map((level) => (
        <div
          key={`${side}-${level.price}-${level.size}`}
          className="grid grid-cols-[1fr_1fr] rounded-xl border border-transparent px-3 py-2 text-xs hover:border-[var(--color-border)] hover:bg-[var(--color-surface)]/75"
        >
          <span className={`font-mono ${side === 'bids' ? 'text-[var(--color-success)]' : 'text-[var(--color-danger)]'}`}>
            {formatNumber(level.price)}
          </span>
          <span className="font-mono text-right text-[var(--color-text-muted)]">{formatNumber(level.size, 4)}</span>
        </div>
      ))}
    </div>
  )
}

function useFundingCountdown() {
  const [countdown, setCountdown] = useState('')
  useEffect(() => {
    function tick() {
      const now = new Date()
      const secsLeft = (59 - now.getMinutes()) * 60 + (59 - now.getSeconds())
      const mm = String(Math.floor(secsLeft / 60)).padStart(2, '0')
      const ss = String(secsLeft % 60).padStart(2, '0')
      setCountdown(`${mm}:${ss}`)
    }
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [])
  return countdown
}

export function HyperliquidTerminalView() {
  const selectedSymbol = useSessionStore((state) => state.selectedSymbol)
  const selectedTimeframe = useSessionStore((state) => state.selectedTimeframe)
  const mobilePanel = useSessionStore((state) => state.mobilePanel)
  const connection = useSessionStore((state) => state.connection)
  const setSelectedSymbol = useSessionStore((state) => state.setSelectedSymbol)
  const setSelectedTimeframe = useSessionStore((state) => state.setSelectedTimeframe)
  const setMobilePanel = useSessionStore((state) => state.setMobilePanel)
  const setConnection = useSessionStore((state) => state.setConnection)
  const fundingCountdown = useFundingCountdown()
  const topBar = useMarketStore((state) => state.topBar)
  const market = useMarketStore((state) => state.market)
  const chartMarkers = useMarketStore((state) => state.chartMarkers)
  const orderBook = useOrderBookStore((state) => state.orderBook)
  const recentTrades = useTradesStore((state) => state.recentTrades)
  const openOrders = useTradesStore((state) => state.openOrders)
  const eventLog = useTradesStore((state) => state.eventLog)
  const account = useAccountStore((state) => state.account)
  const position = useAccountStore((state) => state.position)
  const signals = useSignalStore((state) => state.signals)
  const systemStatus = useSignalStore((state) => state.systemStatus)
  const terminalHints = useSignalStore((state) => state.terminalHints)

  const [symbols, setSymbols] = useState<string[]>(['BTC', 'ETH'])
  const [candles, setCandles] = useState<HLCandle[]>([])
  const [candlesLoading, setCandlesLoading] = useState(true)
  const [candlesError, setCandlesError] = useState<string | null>(null)
  const [ticketState, setTicketState] = useState({
    side: 'buy' as 'buy' | 'sell',
    orderType: 'market' as 'market' | 'limit',
    size: '0.05',
    leverage: '3',
    limitPrice: '',
  })
  const [ticketStatus, setTicketStatus] = useState<{ kind: 'idle' | 'pending' | 'filled' | 'rejected'; message: string }>({
    kind: 'idle',
    message: 'Paper mode is active.',
  })

  const hydrateSnapshot = (snapshot: Awaited<ReturnType<typeof getHLBootstrap>>) => {
    applyHyperliquidSnapshot(snapshot)
    setSymbols(snapshot.symbols)
  }

  useEffect(() => {
    let cancelled = false
    setConnection('connecting')

    getHLBootstrap(selectedSymbol)
      .then((snapshot) => {
        if (cancelled) return
        hydrateSnapshot(snapshot)
        setConnection('live')
      })
      .catch((error) => {
        if (cancelled) return
        setConnection('error')
        setTicketStatus({
          kind: 'rejected',
          message: error instanceof Error ? error.message : 'Failed to load Hyperliquid bootstrap',
        })
      })

    return () => {
      cancelled = true
    }
  }, [selectedSymbol, setConnection])

  const candlesKey = `${selectedSymbol}|${selectedTimeframe}`
  const [prevCandlesKey, setPrevCandlesKey] = useState(candlesKey)
  if (candlesKey !== prevCandlesKey) {
    setPrevCandlesKey(candlesKey)
    setCandlesLoading(true)
    setCandlesError(null)
  }

  useEffect(() => {
    let cancelled = false
    getHLCandles(selectedSymbol, selectedTimeframe)
      .then((response) => {
        if (!cancelled) {
          setCandles(response.candles)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setCandles([])
          setCandlesError(err instanceof Error ? err.message : 'Failed to load candles')
        }
      })
      .finally(() => {
        if (!cancelled) {
          setCandlesLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [selectedSymbol, selectedTimeframe])

  useEffect(() => {
    const source = createHLStream(selectedSymbol, (snapshot) => {
      hydrateSnapshot(snapshot)
      setConnection('live')
    })
    source.onopen = () => setConnection('live')
    source.onerror = () => {
      const current = useSessionStore.getState().connection
      setConnection(current === 'live' ? 'reconnecting' : 'error')
    }
    return () => source.close()
  }, [selectedSymbol, setConnection])

  const liveMode = topBar?.mode === 'live'
  const disableOrders = !account || !!systemStatus?.halted || ticketStatus.kind === 'pending'

  async function handleOrderSubmit() {
    setTicketStatus({ kind: 'pending', message: 'Submitting order…' })
    try {
      const result = await createHLOrder({
        symbol: selectedSymbol,
        side: ticketState.side,
        orderType: ticketState.orderType,
        size: Number(ticketState.size),
        leverage: Number(ticketState.leverage),
        mode: liveMode ? 'live' : 'paper',
        limitPrice: ticketState.limitPrice ? Number(ticketState.limitPrice) : undefined,
      })
      const snapshot = await getHLBootstrap(selectedSymbol)
      hydrateSnapshot(snapshot)
      setTicketStatus({
        kind: result.status === 'filled' ? 'filled' : 'pending',
        message: result.status === 'filled'
          ? `Filled ${result.side.toUpperCase()} @ ${formatNumber(result.executedPrice)}`
          : `${result.orderType.toUpperCase()} order accepted as ${result.status}`,
      })
    } catch (error) {
      setTicketStatus({
        kind: 'rejected',
        message: error instanceof Error ? error.message : 'Order submission failed',
      })
    }
  }

  const safetyBanner = useMemo(() => {
    if (!systemStatus) return null
    if (systemStatus.halted) {
      return {
        icon: ShieldAlert,
        title: 'System halted',
        description: systemStatus.warning ?? 'Trading actions are blocked until the feed is healthy again.',
        tone: 'border-[var(--color-danger)]/30 bg-[var(--color-danger)]/10 text-[var(--color-danger)]',
      }
    }
    if (connection !== 'live') {
      return {
        icon: Radio,
        title: connection === 'reconnecting' ? 'Realtime reconnecting' : 'Realtime degraded',
        description: 'The terminal is running, but SSE snapshots are not fully live yet.',
        tone: 'border-[var(--color-warning)]/30 bg-[var(--color-warning)]/10 text-[var(--color-warning)]',
      }
    }
    return null
  }, [connection, systemStatus])

  const mobileVisibility = (panel: typeof mobilePanels[number]['id']) =>
    mobilePanel === panel ? 'block lg:block' : 'hidden lg:block'

  return (
    <div className="flex h-full min-h-screen flex-col gap-4 px-4 py-4 md:px-6">
      <Card className="overflow-hidden">
        <CardContent className="space-y-4 px-4 py-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[linear-gradient(135deg,var(--color-accent),var(--color-accent-2))] text-white shadow-lg shadow-[var(--color-accent)]/30">
                <Layers3 size={20} />
              </div>
              <div>
                <div className="text-xs uppercase tracking-[0.28em] text-[var(--color-text-faint)]">Hyperliquid Terminal</div>
                <div className="font-mono text-2xl font-semibold">{topBar?.symbol ?? selectedSymbol}</div>
              </div>
              <Badge variant={liveMode ? 'live' : 'accent'}>{liveMode ? 'Live' : 'Paper'}</Badge>
              <Badge variant={systemStatus?.automationStatus === 'active' ? 'success' : 'danger'}>
                {systemStatus?.automationStatus ?? 'loading'}
              </Badge>
              <Badge variant={connection === 'live' ? 'success' : 'warning'}>
                {connection === 'live' ? 'Realtime' : connection}
              </Badge>
            </div>
            <label className="text-xs uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
              Symbol
              <select
                className="ml-2 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-text)] outline-none"
                value={selectedSymbol}
                onChange={(event) => setSelectedSymbol(event.target.value)}
              >
                {symbols.map((symbol) => (
                  <option key={symbol} value={symbol}>
                    {symbol}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <StatTile label="Mark" value={`$${formatNumber(topBar?.price)}`} tone="accent" />
            <StatTile label="Oracle" value={topBar?.oraclePrice != null ? `$${formatNumber(topBar.oraclePrice)}` : '—'} />
            <StatTile
              label="24h Change"
              value={
                topBar?.change24hPct != null
                  ? `${topBar.change24hPct >= 0 ? '+' : ''}${formatNumber(topBar.change24hUsd ?? 0, 0)} / ${topBar.change24hPct >= 0 ? '+' : ''}${formatNumber(topBar.change24hPct)}%`
                  : '—'
              }
              tone={(topBar?.change24hPct ?? 0) >= 0 ? 'success' : 'danger'}
            />
            <StatTile label="24h Volume" value={topBar?.volume24h != null ? `$${formatCompact(topBar.volume24h)}` : '—'} />
            <StatTile label="Open Interest" value={topBar?.openInterest != null ? `$${formatCompact(topBar.openInterest)}` : '—'} />
            <StatTile
              label={`Funding / ${fundingCountdown}`}
              value={topBar?.fundingRate != null ? `${topBar.fundingRate >= 0 ? '' : ''}${(topBar.fundingRate * 100).toFixed(4)}%` : '—'}
              tone={topBar?.fundingRate != null && topBar.fundingRate < 0 ? 'success' : 'neutral'}
            />
          </div>
        </CardContent>
      </Card>

      {safetyBanner && (
        <div className={`flex items-start gap-3 rounded-2xl border px-4 py-3 ${safetyBanner.tone}`}>
          <safetyBanner.icon className="mt-0.5 h-5 w-5 shrink-0" />
          <div>
            <div className="text-sm font-semibold">{safetyBanner.title}</div>
            <div className="text-sm opacity-90">{safetyBanner.description}</div>
          </div>
        </div>
      )}

      {terminalHints.map((hint, idx) => {
        const isWarning = hint.kind === 'stale_signal' || hint.kind === 'stale_features'
        const Icon = isWarning ? AlertTriangle : Info
        const tone = isWarning
          ? 'border-[var(--color-warning)]/35 bg-[var(--color-warning)]/10 text-[var(--color-warning)]'
          : 'border-[var(--color-accent)]/30 bg-[var(--color-accent)]/10 text-[var(--color-text)]'
        const title =
          hint.kind === 'stale_features'
            ? 'Stale feature feed'
            : hint.kind === 'stale_signal'
              ? 'Stale strategy signal'
              : 'Activity on other symbols'
        return (
          <div
            key={`${hint.kind}-${idx}`}
            className={`flex items-start gap-3 rounded-2xl border px-4 py-3 ${tone}`}
          >
            <Icon className="mt-0.5 h-5 w-5 shrink-0 opacity-90" />
            <div>
              <div className="text-sm font-semibold">{title}</div>
              <div className="text-sm opacity-90">{hint.message}</div>
            </div>
          </div>
        )
      })}

      <div className="flex gap-2 overflow-x-auto lg:hidden">
        {mobilePanels.map((panel) => (
          <Button
            key={panel.id}
            variant={mobilePanel === panel.id ? 'default' : 'secondary'}
            size="sm"
            onClick={() => setMobilePanel(panel.id)}
          >
            {panel.label}
          </Button>
        ))}
      </div>

      <div className="grid flex-1 gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(260px,3fr)_minmax(260px,2fr)]">
        <div className={`space-y-4 ${mobileVisibility('chart')}`}>
          <Card className="min-h-[520px]">
            <CardHeader>
              <CardTitle>Chart Context</CardTitle>
              <div className="flex flex-wrap gap-2">
                {timeframeOptions.map((timeframe) => (
                  <Button
                    key={timeframe}
                    size="sm"
                    variant={selectedTimeframe === timeframe ? 'default' : 'secondary'}
                    onClick={() => setSelectedTimeframe(timeframe)}
                  >
                    {timeframe}
                  </Button>
                ))}
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              <TradingViewTerminalChart
                symbol={selectedSymbol}
                timeframe={selectedTimeframe}
                candles={candles}
                markers={chartMarkers}
                loading={candlesLoading}
                error={candlesError}
              />
              <div className="grid gap-3 md:grid-cols-4">
                <StatTile label="Spread" value={market?.spreadBps != null ? `${formatNumber(market.spreadBps)} bps` : '—'} />
                <StatTile label="VWAP" value={market?.vwap1m != null ? `$${formatNumber(market.vwap1m)}` : '—'} />
                <StatTile label="EMA 20" value={market?.ema20 != null ? `$${formatNumber(market.ema20)}` : '—'} />
                <StatTile label="Imbalance" value={market?.l2Imbalance != null ? formatNumber(market.l2Imbalance, 3) : '—'} />
              </div>
            </CardContent>
          </Card>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(260px,3fr)_minmax(260px,2fr)]">
            <Card className={mobileVisibility('position')}>
              <CardHeader>
                <CardTitle>Position</CardTitle>
                <Badge variant={position ? (position.unrealizedPnlUsd >= 0 ? 'success' : 'danger') : 'neutral'}>
                  {position ? position.side : 'flat'}
                </Badge>
              </CardHeader>
              <CardContent className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                <StatTile label="Size" value={position ? formatNumber(position.size, 4) : '—'} />
                <StatTile label="Entry" value={position ? `$${formatNumber(position.entryPrice)}` : '—'} />
                <StatTile label="Mark" value={position ? `$${formatNumber(position.markPrice)}` : '—'} />
                <StatTile
                  label="Unrealized"
                  value={position ? `${position.unrealizedPnlUsd >= 0 ? '+' : ''}$${formatNumber(position.unrealizedPnlUsd)}` : '—'}
                  tone={position && position.unrealizedPnlUsd >= 0 ? 'success' : 'danger'}
                />
                <StatTile label="PnL %" value={position ? `${position.unrealizedPnlPct >= 0 ? '+' : ''}${formatNumber(position.unrealizedPnlPct)}%` : '—'} tone={position && position.unrealizedPnlPct >= 0 ? 'success' : 'danger'} />
                <StatTile label="Margin" value={position ? `$${formatNumber(position.marginUsedUsd)}` : '—'} />
              </CardContent>
            </Card>

            <Card className={mobileVisibility('orders')}>
              <CardHeader>
                <CardTitle>Order Ticket</CardTitle>
                <Badge variant={liveMode ? 'live' : 'accent'}>{liveMode ? 'Live guarded' : 'Paper execution'}</Badge>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-2 gap-2">
                  <Button variant={ticketState.side === 'buy' ? 'default' : 'secondary'} onClick={() => setTicketState((state) => ({ ...state, side: 'buy' }))}>
                    <ArrowUpRight size={16} />
                    Buy
                  </Button>
                  <Button variant={ticketState.side === 'sell' ? 'danger' : 'secondary'} onClick={() => setTicketState((state) => ({ ...state, side: 'sell' }))}>
                    <ArrowDownRight size={16} />
                    Sell
                  </Button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <Button variant={ticketState.orderType === 'market' ? 'default' : 'secondary'} onClick={() => setTicketState((state) => ({ ...state, orderType: 'market' }))}>
                    Market
                  </Button>
                  <Button variant={ticketState.orderType === 'limit' ? 'default' : 'secondary'} onClick={() => setTicketState((state) => ({ ...state, orderType: 'limit' }))}>
                    Limit
                  </Button>
                </div>
                <div className="space-y-3">
                  <label className="block space-y-1">
                    <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Size</span>
                    <Input value={ticketState.size} onChange={(event) => setTicketState((state) => ({ ...state, size: event.target.value }))} />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Leverage</span>
                    <Input value={ticketState.leverage} onChange={(event) => setTicketState((state) => ({ ...state, leverage: event.target.value }))} />
                  </label>
                  {ticketState.orderType === 'limit' && (
                    <label className="block space-y-1">
                      <span className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Limit Price</span>
                      <Input value={ticketState.limitPrice} onChange={(event) => setTicketState((state) => ({ ...state, limitPrice: event.target.value }))} />
                    </label>
                  )}
                </div>
                <Button
                  className="w-full"
                  variant={liveMode ? 'live' : ticketState.side === 'buy' ? 'default' : 'danger'}
                  disabled={disableOrders}
                  onClick={() => void handleOrderSubmit()}
                >
                  {ticketStatus.kind === 'pending' ? 'Submitting…' : liveMode ? 'Confirm Live Order' : 'Submit Paper Order'}
                </Button>
                <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-2 text-sm text-[var(--color-text-muted)]">
                  <div className="font-semibold text-[var(--color-text)]">
                    {ticketStatus.kind === 'filled' ? 'Filled' : ticketStatus.kind === 'rejected' ? 'Rejected' : 'Status'}
                  </div>
                  <div>{ticketStatus.message}</div>
                </div>
              </CardContent>
            </Card>

            <Card className={mobileVisibility('logs')}>
              <CardHeader>
                <CardTitle>Event Log</CardTitle>
                <Badge variant="neutral">{eventLog.length} events</Badge>
              </CardHeader>
              <CardContent className="max-h-[280px] space-y-2 overflow-auto">
                {eventLog.map((event) => (
                  <div key={event.id} className="grid grid-cols-[auto_1fr] gap-3 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-2">
                    <div className="font-mono text-[11px] text-[var(--color-text-faint)]">{formatTime(event.timestamp)}</div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold">{event.title}</span>
                        {event.status && <Badge variant={event.level === 'error' ? 'danger' : event.level === 'success' ? 'success' : 'neutral'}>{event.status}</Badge>}
                      </div>
                      <div className="text-sm text-[var(--color-text-muted)]">{event.detail}</div>
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>
        </div>

        <div className={`space-y-4 ${mobileVisibility('orderBook')}`}>
          <Card className="min-h-[520px]">
            <CardHeader>
              <CardTitle>Order Book</CardTitle>
              <Badge variant="neutral">{orderBook?.spreadBps != null ? `${formatNumber(orderBook.spreadBps)} bps` : 'No book'}</Badge>
            </CardHeader>
            <CardContent className="grid h-full grid-rows-[1fr_auto_1fr] gap-3">
              <div className="overflow-auto">
                <OrderBookRows levels={orderBook?.asks ?? []} side="asks" />
              </div>
              <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/60 px-3 py-3 text-center">
                <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Spread</div>
                <div className="font-mono text-xl font-semibold">
                  {orderBook?.spread != null ? `$${formatNumber(orderBook.spread, 2)}` : '—'}
                </div>
              </div>
              <div className="overflow-auto">
                <OrderBookRows levels={orderBook?.bids ?? []} side="bids" />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Recent Trades</CardTitle>
              <Badge variant="accent">{recentTrades.length} prints</Badge>
            </CardHeader>
            <CardContent className="max-h-[320px] space-y-2 overflow-auto">
              {recentTrades.map((trade) => (
                <div key={trade.id} className="grid grid-cols-[1fr_auto_auto] gap-3 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-2 text-sm">
                  <span className={`font-mono ${trade.side === 'buy' ? 'text-[var(--color-success)]' : 'text-[var(--color-danger)]'}`}>
                    ${formatNumber(trade.price)}
                  </span>
                  <span className="font-mono text-[var(--color-text-muted)]">{formatNumber(trade.size, 4)}</span>
                  <span className="text-[var(--color-text-faint)]">{formatTime(trade.timestamp)}</span>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>

        <div className={`space-y-4 ${mobileVisibility('signals')}`}>
          <Card className="min-h-[520px]">
            <CardHeader>
              <CardTitle>Signals & Metrics</CardTitle>
              <Badge variant={signals?.side === 'buy' ? 'success' : signals?.side === 'sell' ? 'danger' : 'neutral'}>
                {signals?.side ?? 'neutral'}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="grid gap-3">
                <MetricRow icon={Activity} label="Setup" value={signals?.setupId ?? '—'} />
                <MetricRow icon={BarChart3} label="Confidence" value={signals?.confidence != null ? `${(signals.confidence * 100).toFixed(1)}%` : '—'} />
                <MetricRow icon={Clock3} label="Signal Age" value={signals?.signalAgeSec != null ? `${signals.signalAgeSec.toFixed(1)}s` : '—'} />
                <MetricRow icon={Radio} label="Feed Latency" value={signals?.feedLatencyMs != null ? `${signals.feedLatencyMs} ms` : '—'} />
                <MetricRow icon={Waves} label="Risk Utilization" value={signals?.metrics.riskUtilizationPct != null ? `${signals.metrics.riskUtilizationPct.toFixed(1)}%` : '—'} />
                <MetricRow icon={AlertTriangle} label="Circuit Breaker" value={systemStatus?.circuitBreaker.active ? 'Active' : 'Ready'} />
              </div>

              <div className="grid gap-3">
                <StatTile label="Signals" value={String(systemStatus?.metrics.signalsTotal ?? 0)} />
                <StatTile label="Fills" value={String(systemStatus?.metrics.fillsTotal ?? 0)} tone="success" />
                <StatTile label="Rejects" value={String(systemStatus?.metrics.rejectsTotal ?? 0)} tone="danger" />
                <StatTile label="Queue" value={String(signals?.metrics.executionQueue ?? 0)} />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Open Orders</CardTitle>
              <Badge variant="neutral">{openOrders.length}</Badge>
            </CardHeader>
            <CardContent className="max-h-[280px] space-y-2 overflow-auto">
              {openOrders.length === 0 ? (
                <div className="rounded-2xl border border-dashed border-[var(--color-border)] px-3 py-6 text-center text-sm text-[var(--color-text-muted)]">
                  No open orders for {selectedSymbol}.
                </div>
              ) : (
                openOrders.map((order) => <OrderRow key={order.orderId} order={order} />)
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Account State</CardTitle>
              <Badge variant={account?.paperMode ? 'accent' : 'live'}>{account?.paperMode ? 'Paper capital' : 'Live capital'}</Badge>
            </CardHeader>
            <CardContent className="grid gap-3">
              <StatTile label="Equity" value={account ? `$${formatNumber(account.equityUsd)}` : '—'} />
              <StatTile label="Available" value={account ? `$${formatNumber(account.availableUsd)}` : '—'} />
              <StatTile label="Margin Used" value={account ? `$${formatNumber(account.marginUsedUsd)}` : '—'} />
              <StatTile label="Open Positions" value={account ? String(account.openPositionCount) : '0'} />
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  )
}

function MetricRow({
  icon: Icon,
  label,
  value,
}: {
  icon: typeof Activity
  label: string
  value: string
}) {
  return (
    <div className="flex items-center justify-between rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-3 py-3">
      <div className="flex items-center gap-2 text-sm text-[var(--color-text-muted)]">
        <Icon className="h-4 w-4 text-[var(--color-accent)]" />
        {label}
      </div>
      <div className="font-mono text-sm font-semibold text-[var(--color-text)]">{value}</div>
    </div>
  )
}

function OrderRow({ order }: { order: HLOpenOrder }) {
  return (
    <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/65 px-3 py-3">
      <div className="mb-1 flex items-center justify-between gap-2">
        <span className="font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">
          {order.side} {order.orderType}
        </span>
        <Badge variant={order.status === 'filled' ? 'success' : order.status === 'cancelled' ? 'danger' : 'accent'}>
          {order.status}
        </Badge>
      </div>
      <div className="grid grid-cols-2 gap-2 text-sm text-[var(--color-text-muted)]">
        <span>{order.symbol}</span>
        <span className="text-right font-mono">{formatNumber(order.size, 4)}</span>
        <span>Lev {formatNumber(order.leverage, 1)}x</span>
        <span className="text-right font-mono">{order.limitPrice != null ? `$${formatNumber(order.limitPrice)}` : 'Market'}</span>
      </div>
    </div>
  )
}
