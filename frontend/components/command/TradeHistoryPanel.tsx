import { PerformanceByMarketTab } from '../PerformanceByMarketTab'
import { SetupPerformanceTab } from '../SetupPerformanceTab'
import { TradingViewChart } from '../TradingViewChart'
import { Card } from '../ui/card'
import { PanelHeader } from '../ui/panel-header'
import { PillTabs } from '../ui/pill-tabs'
import { formatDisplayTimeFromSec } from '../../lib/displayTimezone'
import { pnlTone } from '../../lib/pnlTone'
import { formatSignedPct } from '../../lib/signedFormatters'
import type { Candle, Trade, TradeEvent } from '../../types'

export type Timeframe = '1m' | '5m'
export type TradeSubTab = 'log' | 'byMarket' | 'bySetup'

const TIMEFRAME_OPTIONS: ReadonlyArray<{ value: Timeframe; label: string }> = [
  { value: '1m', label: '1m' },
  { value: '5m', label: '5m' },
]

const TRADE_TAB_OPTIONS: ReadonlyArray<{ value: TradeSubTab; label: string }> = [
  { value: 'log', label: 'Trade Log' },
  { value: 'byMarket', label: 'By Market' },
  { value: 'bySetup', label: 'By Setup' },
]

type TradeHistoryPanelProps = {
  selectedTimeframe: Timeframe
  onSelectTimeframe: (next: Timeframe) => void
  btcData: Candle[]
  tradeTab: TradeSubTab
  onTradeTab: (next: TradeSubTab) => void
  tradeHistory: (Trade | TradeEvent)[]
  tradesLoading: boolean
  onSelectTrade: (trade: Trade | TradeEvent) => void
}

export function TradeHistoryPanel({
  selectedTimeframe,
  onSelectTimeframe,
  btcData,
  tradeTab,
  onTradeTab,
  tradeHistory,
  tradesLoading,
  onSelectTrade,
}: TradeHistoryPanelProps) {
  return (
    <div className="flex flex-col gap-px bg-[var(--color-border)]">
      <Card className="flex flex-1 flex-col rounded-none border-0" style={{ flexBasis: 0, flexGrow: 1.2 }}>
        <PanelHeader
          title="BTC/USD"
          right={
            <div className="flex items-center gap-3">
              <PillTabs<Timeframe>
                value={selectedTimeframe}
                onChange={onSelectTimeframe}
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
                onChange={onTradeTab}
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
            loading={tradesLoading}
            trades={tradeHistory}
            onSelectTrade={onSelectTrade}
          />
        )}
        {tradeTab === 'byMarket' && <PerformanceByMarketTab />}
        {tradeTab === 'bySetup' && <SetupPerformanceTab />}
      </Card>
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
