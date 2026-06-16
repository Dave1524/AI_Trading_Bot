import { Button } from '../ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../ui/card'
import { StatTile } from './StatTile'
import { TradingViewTerminalChart } from './TradingViewTerminalChart'
import { formatNumber } from './formatters'
import type {
  HLCandle,
  HLChartMarker,
  HLMarketSnapshot,
  HLTimeframe,
} from '../../schemas/hyperliquid'

const _TIMEFRAMES: readonly HLTimeframe[] = ['1m', '5m', '15m', '1h']

type ChartPanelProps = {
  selectedSymbol: string
  selectedTimeframe: HLTimeframe
  onSelectTimeframe: (timeframe: HLTimeframe) => void
  candles: HLCandle[]
  candlesLoading: boolean
  candlesError: string | null
  market: HLMarketSnapshot | null
  chartMarkers: HLChartMarker[]
  className?: string
}

export function ChartPanel({
  selectedSymbol,
  selectedTimeframe,
  onSelectTimeframe,
  candles,
  candlesLoading,
  candlesError,
  market,
  chartMarkers,
  className,
}: ChartPanelProps) {
  return (
    <Card className={`flex min-h-0 flex-col ${className ?? ''}`}>
      <CardHeader>
        <CardTitle>Chart Context</CardTitle>
        <div className="flex flex-wrap gap-2">
          {_TIMEFRAMES.map((timeframe) => (
            <Button
              key={timeframe}
              size="sm"
              variant={selectedTimeframe === timeframe ? 'default' : 'secondary'}
              onClick={() => onSelectTimeframe(timeframe)}
            >
              {timeframe}
            </Button>
          ))}
        </div>
      </CardHeader>
      <CardContent className="flex min-h-0 flex-1 flex-col gap-4">
        {/* min-h keeps a usable chart even when compressed; overflow-hidden clips the
            marker/annotation overlay so labels can never spill onto the StatTile grid below */}
        <div className="min-h-[240px] flex-1 overflow-hidden">
          <TradingViewTerminalChart
            symbol={selectedSymbol}
            timeframe={selectedTimeframe}
            candles={candles}
            markers={chartMarkers}
            loading={candlesLoading}
            error={candlesError}
          />
        </div>
        <div className="grid gap-3 md:grid-cols-4">
          <StatTile
            label="Spread"
            value={market?.spreadBps != null ? `${formatNumber(market.spreadBps)} bps` : '—'}
          />
          <StatTile
            label="VWAP"
            value={market?.vwap1m != null ? `$${formatNumber(market.vwap1m)}` : '—'}
          />
          <StatTile
            label="EMA 20"
            value={market?.ema20 != null ? `$${formatNumber(market.ema20)}` : '—'}
          />
          <StatTile
            label="Imbalance"
            value={market?.l2Imbalance != null ? formatNumber(market.l2Imbalance, 3) : '—'}
          />
        </div>
      </CardContent>
    </Card>
  )
}
