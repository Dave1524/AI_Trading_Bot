import { useState } from 'react'
import { TradingViewChart } from '../components/TradingViewChart'
import { useMarketData } from '../hooks/useMarketData'

export function ChartsView() {
  const [selectedTimeframe, setSelectedTimeframe] = useState<'1m' | '5m'>('1m')
  const [selectedAsset, setSelectedAsset] = useState<'BTC' | 'ETH'>('BTC')

  // Fetch real market data
  const btcMarketData = useMarketData('BTC', selectedTimeframe)
  const ethMarketData = useMarketData('ETH', selectedTimeframe)

  const btcData = btcMarketData.data?.candles || []
  const ethData = ethMarketData.data?.candles || []
  const chartData = selectedAsset === 'BTC' ? btcData : ethData

  return (
    <div
      data-testid="charts-page"
      style={{ display: 'flex', flexDirection: 'column', minHeight: 'calc(100vh - 62px)', height: 'calc(100vh - 62px)', background: '#1b2332' }}
    >
      {/* Full-screen TradingView chart */}
      <div style={{ background: '#0d1117', border: 'none', flex: 1, display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', borderBottom: '1px solid #1b2332', background: '#0f1520' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div style={{ display: 'flex', gap: 2 }}>
              {(['BTC', 'ETH'] as const).map((a) => (
                <button
                  key={a}
                  onClick={() => setSelectedAsset(a)}
                  style={{
                    padding: '3px 12px',
                    borderRadius: 4,
                    fontSize: 11,
                    fontWeight: 700,
                    background: selectedAsset === a ? (a === 'BTC' ? '#f59e0b20' : '#627eea20') : 'transparent',
                    color: selectedAsset === a ? (a === 'BTC' ? '#f59e0b' : '#627eea') : '#4a5568',
                  }}
                >
                  {a}/USD
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 2 }}>
              {(['1m', '5m'] as const).map((tf) => (
                <button
                  key={tf}
                  onClick={() => setSelectedTimeframe(tf)}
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
            {chartData.length > 0 ? (
              <>
                <span style={{ fontSize: 18, fontWeight: 700, color: '#e6edf3' }}>
                  ${chartData[chartData.length - 1]?.close.toLocaleString()}
                </span>
                <span style={{ fontSize: 11, color: '#10b981' }}>●</span>
              </>
            ) : (
              <span style={{ fontSize: 12, color: '#6b7280' }}>Loading...</span>
            )}
          </div>
        </div>
        <div style={{ padding: '8px 4px', background: '#0a0e17', flex: 1, display: 'flex' }}>
          <div style={{ width: '100%', height: '100%' }}>
            <TradingViewChart
              symbol={selectedAsset === 'BTC' ? 'BTCUSD' : 'ETHUSD'}
              interval={selectedTimeframe === '1m' ? '1' : '5'}
              theme="dark"
              height="100%"
            />
          </div>
        </div>
      </div>
    </div>
  )
}
