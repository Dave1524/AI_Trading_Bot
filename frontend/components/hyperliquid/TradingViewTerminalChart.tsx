import { useCallback, useEffect, useRef, useState } from 'react'
import {
  createChart,
  createSeriesMarkers,
  createTextWatermark,
  CandlestickSeries,
  HistogramSeries,
  ColorType,
  CrosshairMode,
  TickMarkType,
  type IChartApi,
  type ISeriesApi,
  type SeriesMarker,
  type ISeriesMarkersPluginApi,
  type Time,
  type CandlestickData,
} from 'lightweight-charts'

import { DISPLAY_LOCALE, DISPLAY_TIME_ZONE } from '../../lib/displayTimezone'
import { Badge } from '../ui/badge'
import type { HLCandle, HLChartMarker, HLTimeframe } from '../../schemas/hyperliquid'

type TradingViewTerminalChartProps = {
  symbol: string
  timeframe: HLTimeframe
  candles: HLCandle[]
  markers: HLChartMarker[]
  loading?: boolean
  error?: string | null
}

function candlesToLW(candles: HLCandle[]): CandlestickData<Time>[] {
  return candles.map((c) => ({
    time: (c.time / 1000) as Time,
    open: c.open,
    high: c.high,
    low: c.low,
    close: c.close,
  }))
}

function candlesToVolume(candles: HLCandle[]) {
  return candles.map((c) => ({
    time: (c.time / 1000) as Time,
    value: c.volume,
    color: c.close >= c.open ? 'rgba(16, 185, 129, 0.25)' : 'rgba(239, 68, 68, 0.25)',
  }))
}

/** Time-scale ticks + crosshair: interpret UTCTimestamp as UTC instant, label in Amsterdam. */
function formatHlChartTick(time: Time, tickMarkType: TickMarkType): string | null {
  if (typeof time !== 'number') return null
  const d = new Date(time * 1000)
  const tz = { timeZone: DISPLAY_TIME_ZONE, hour12: false } as const
  switch (tickMarkType) {
    case TickMarkType.Year:
      return d.toLocaleString(DISPLAY_LOCALE, { ...tz, year: 'numeric' })
    case TickMarkType.Month:
      return d.toLocaleString(DISPLAY_LOCALE, { ...tz, month: 'short', year: '2-digit' })
    case TickMarkType.DayOfMonth:
      return d.toLocaleString(DISPLAY_LOCALE, { ...tz, day: 'numeric', month: 'short' })
    case TickMarkType.Time:
      return d.toLocaleTimeString(DISPLAY_LOCALE, { ...tz, hour: '2-digit', minute: '2-digit' })
    case TickMarkType.TimeWithSeconds:
      return d.toLocaleTimeString(DISPLAY_LOCALE, { ...tz, hour: '2-digit', minute: '2-digit', second: '2-digit' })
    default:
      return null
  }
}

function hlCrosshairTimeFormatter(time: Time): string {
  if (typeof time !== 'number') return ''
  return new Date(time * 1000).toLocaleString(DISPLAY_LOCALE, {
    timeZone: DISPLAY_TIME_ZONE,
    hour12: false,
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function markersToLW(markers: HLChartMarker[]): SeriesMarker<Time>[] {
  return markers
    .filter((m) => m.time > 0)
    .sort((a, b) => a.time - b.time)
    .map((m) => {
      const isLong = m.label === 'LONG'
      const isShort = m.label === 'SHORT'
      const direction = isLong ? 'L' : isShort ? 'S' : null
      return {
        time: (m.time / 1000) as Time,
        position: isLong ? ('belowBar' as const) : ('aboveBar' as const),
        color: m.color || '#f59e0b',
        shape: isLong ? ('arrowUp' as const) : ('arrowDown' as const),
        text: direction != null ? `${direction} ${m.text}` : m.text,
      }
    })
}

export function TradingViewTerminalChart({
  symbol,
  timeframe,
  candles,
  markers,
  loading = false,
  error = null,
}: TradingViewTerminalChartProps) {
  const chartRef = useRef<IChartApi | null>(null)
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null)
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null)
  const [chartReady, setChartReady] = useState(false)

  // Use callback ref so we know the exact moment the div is in the DOM
  const containerRef = useCallback((node: HTMLDivElement | null) => {
    // Teardown previous chart if container changes
    if (chartRef.current) {
      chartRef.current.remove()
      chartRef.current = null
      candleSeriesRef.current = null
      volumeSeriesRef.current = null
      markersRef.current = null
      setChartReady(false)
    }

    if (!node) return

    const chart = createChart(node, {
      layout: {
        background: { type: ColorType.Solid, color: '#08111e' },
        textColor: '#94a3b8',
        fontFamily: "'JetBrains Mono', monospace",
      },
      localization: {
        locale: DISPLAY_LOCALE,
        timeFormatter: hlCrosshairTimeFormatter,
      },
      grid: {
        vertLines: { color: '#122034' },
        horzLines: { color: '#122034' },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: '#334155', width: 1, labelBackgroundColor: '#1e293b' },
        horzLine: { color: '#334155', width: 1, labelBackgroundColor: '#1e293b' },
      },
      timeScale: {
        borderColor: '#1e293b',
        timeVisible: true,
        secondsVisible: false,
        tickMarkFormatter: (time: Time, tickMarkType: TickMarkType, _locale: string) =>
          formatHlChartTick(time, tickMarkType),
      },
      rightPriceScale: {
        borderColor: '#1e293b',
      },
      autoSize: true,
    })

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: '#10b981',
      downColor: '#ef4444',
      borderUpColor: '#10b981',
      borderDownColor: '#ef4444',
      wickUpColor: '#10b981',
      wickDownColor: '#ef4444',
    })

    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    })
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.85, bottom: 0 },
    })

    const seriesMarkers = createSeriesMarkers(candleSeries, [])

    chartRef.current = chart
    candleSeriesRef.current = candleSeries
    volumeSeriesRef.current = volumeSeries
    markersRef.current = seriesMarkers
    setChartReady(true)
  }, [])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (chartRef.current) {
        chartRef.current.remove()
        chartRef.current = null
      }
    }
  }, [])

  // Update data when candles change
  useEffect(() => {
    if (!chartReady || !candleSeriesRef.current || !volumeSeriesRef.current) return
    if (candles.length === 0) return

    candleSeriesRef.current.setData(candlesToLW(candles))
    volumeSeriesRef.current.setData(candlesToVolume(candles))
  }, [candles, chartReady])

  // Fit content only on initial load
  useEffect(() => {
    if (!chartReady || !candleSeriesRef.current) return
    if (candles.length === 0) return

    chartRef.current?.timeScale().fitContent()
  }, [chartReady])

  // Update markers
  useEffect(() => {
    if (!chartReady || !markersRef.current) return
    markersRef.current.setMarkers(markersToLW(markers))
  }, [markers, chartReady])

  // Re-enable price-axis auto-scale when switching symbols so Y axis fits the new asset's price range
  useEffect(() => {
    if (!chartReady || !candleSeriesRef.current) return
    candleSeriesRef.current.priceScale().applyOptions({ autoScale: true })
  }, [symbol, chartReady])

  // Update watermark with symbol/timeframe
  useEffect(() => {
    if (!chartReady || !chartRef.current) return

    const pane = chartRef.current.panes()[0]
    if (!pane) return

    const watermark = createTextWatermark(pane, {
      horzAlign: 'center',
      vertAlign: 'center',
      lines: [
        {
          text: `${symbol} ${timeframe}`,
          color: 'rgba(148, 163, 184, 0.08)',
          fontSize: 48,
        },
      ],
    })

    return () => {
      watermark.detach()
    }
  }, [symbol, timeframe, chartReady])

  // Determine overlay message
  const showChart = !loading && !error && candles.length > 0
  let overlayContent: React.ReactNode = null
  let overlayTestId = ''

  if (loading) {
    overlayTestId = 'chart-loading'
    overlayContent = <div className="text-sm text-[var(--color-text-muted)]">Loading candles...</div>
  } else if (error) {
    overlayTestId = 'chart-error'
    overlayContent = (
      <div className="max-w-md space-y-2 text-center">
        <p className="text-sm font-semibold text-[var(--color-danger)]">Failed to load chart</p>
        <p className="text-xs text-[var(--color-text-muted)]">{error}</p>
      </div>
    )
  } else if (candles.length === 0) {
    overlayTestId = 'chart-empty'
    overlayContent = (
      <div className="max-w-md space-y-2 text-center">
        <p className="text-sm font-semibold text-[var(--color-text)]">No candle data available</p>
        <p className="text-xs text-[var(--color-text-muted)]">
          No candles returned from /api/hl/market/{symbol}/candles?timeframe={timeframe}
        </p>
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-[200px] flex-col gap-3">
      <div className="flex items-center justify-between">
        <Badge variant={error ? 'danger' : 'accent'}>
          {error ? 'Error' : `${symbol} Perp`}
        </Badge>
        {showChart && (
          <span className="text-xs text-[var(--color-text-muted)]">
            {candles.length} candles &middot; {timeframe}
          </span>
        )}
      </div>
      <div className="relative flex-1 min-h-[200px] w-full overflow-hidden rounded-2xl border border-[var(--color-border)] bg-[#08111e]">
        {/* Always-mounted chart container */}
        <div
          ref={containerRef}
          data-testid="chart-container"
          className="absolute inset-0"
          style={{ visibility: showChart ? 'visible' : 'hidden' }}
        />
        {/* Overlay for loading/error/empty */}
        {overlayContent && (
          <div
            data-testid={overlayTestId}
            className="absolute inset-0 z-10 flex items-center justify-center bg-[#08111e] px-6"
          >
            {overlayContent}
          </div>
        )}
      </div>
      {markers.length > 0 && showChart && (
        <div className="flex flex-wrap gap-2 text-[11px] text-[var(--color-text-muted)]">
          {markers.slice(-4).map((marker) => (
            <span key={marker.id} className="rounded-full border border-[var(--color-border)] px-3 py-1">
              {marker.label}: {marker.text}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
