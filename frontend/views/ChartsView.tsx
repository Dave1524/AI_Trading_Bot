import { useState } from 'react'
import { TradingViewChart } from '../components/TradingViewChart'
import { Card } from '../components/ui/card'
import { PanelHeader } from '../components/ui/panel-header'
import { PillTabs } from '../components/ui/pill-tabs'
import { useMarketData } from '../hooks/useMarketData'

type Asset = 'BTC' | 'ETH'
type Timeframe = '1m' | '5m'

const ASSET_OPTIONS: ReadonlyArray<{ value: Asset; label: string }> = [
  { value: 'BTC', label: 'BTC/USD' },
  { value: 'ETH', label: 'ETH/USD' },
]

const TIMEFRAME_OPTIONS: ReadonlyArray<{ value: Timeframe; label: string }> = [
  { value: '1m', label: '1m' },
  { value: '5m', label: '5m' },
]

export function ChartsView() {
  const [selectedTimeframe, setSelectedTimeframe] = useState<Timeframe>('1m')
  const [selectedAsset, setSelectedAsset] = useState<Asset>('BTC')

  const btcMarketData = useMarketData('BTC', selectedTimeframe)
  const ethMarketData = useMarketData('ETH', selectedTimeframe)

  const chartData = selectedAsset === 'BTC' ? btcMarketData.data?.candles ?? [] : ethMarketData.data?.candles ?? []
  const lastPrice = chartData.at(-1)?.close

  return (
    <div
      data-testid="charts-page"
      className="flex h-[calc(100vh-62px)] min-h-[calc(100vh-62px)] flex-col"
    >
      <Card className="flex flex-1 flex-col rounded-none border-0">
        <PanelHeader
          title={`${selectedAsset}/USD`}
          right={
            <div className="flex items-center gap-4">
              <ChartControls
                asset={selectedAsset}
                timeframe={selectedTimeframe}
                onAssetChange={setSelectedAsset}
                onTimeframeChange={setSelectedTimeframe}
              />
              <LivePrice price={lastPrice} />
            </div>
          }
        />
        <div className="flex flex-1 bg-[var(--color-bg)] p-1">
          <div className="h-full w-full">
            <TradingViewChart
              symbol={selectedAsset === 'BTC' ? 'BTCUSD' : 'ETHUSD'}
              interval={selectedTimeframe === '1m' ? '1' : '5'}
              theme="dark"
              height="100%"
            />
          </div>
        </div>
      </Card>
    </div>
  )
}

type ChartControlsProps = {
  asset: Asset
  timeframe: Timeframe
  onAssetChange: (asset: Asset) => void
  onTimeframeChange: (tf: Timeframe) => void
}

function ChartControls({ asset, timeframe, onAssetChange, onTimeframeChange }: ChartControlsProps) {
  return (
    <div className="flex items-center gap-3">
      <PillTabs<Asset> value={asset} onChange={onAssetChange} options={ASSET_OPTIONS} />
      <PillTabs<Timeframe>
        value={timeframe}
        onChange={onTimeframeChange}
        options={TIMEFRAME_OPTIONS}
        size="sm"
      />
    </div>
  )
}

function LivePrice({ price }: { price: number | undefined }) {
  if (price === undefined) {
    return <span className="text-xs text-[var(--color-text-faint)]">Loading...</span>
  }
  return (
    <div className="flex items-center gap-2">
      <span className="text-lg font-bold tabular-nums text-[var(--color-text)]">
        ${price.toLocaleString()}
      </span>
      <span className="text-[var(--color-success)]">●</span>
    </div>
  )
}
