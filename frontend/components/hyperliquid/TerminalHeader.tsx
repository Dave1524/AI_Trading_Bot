import { Layers3 } from 'lucide-react'

import { Badge } from '../ui/badge'
import { Card, CardContent } from '../ui/card'
import { StatTile } from './StatTile'
import { formatCompact, formatNumber } from './formatters'
import type { HLTopBarState } from '../../schemas/hyperliquid'
import type { ConnectionState } from '../../stores/hyperliquid'

type TerminalHeaderProps = {
  topBar: HLTopBarState | null
  selectedSymbol: string
  symbols: string[]
  onSymbolChange: (symbol: string) => void
  liveMode: boolean
  automationStatus: 'active' | 'halted' | 'loading'
  connection: ConnectionState
  fundingCountdown: string
}

export function TerminalHeader({
  topBar,
  selectedSymbol,
  symbols,
  onSymbolChange,
  liveMode,
  automationStatus,
  connection,
  fundingCountdown,
}: TerminalHeaderProps) {
  return (
    <Card className="overflow-hidden">
      <CardContent className="space-y-4 px-4 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <_Identity
            displaySymbol={topBar?.symbol ?? selectedSymbol}
            liveMode={liveMode}
            automationStatus={automationStatus}
            connection={connection}
          />
          <_SymbolSelect
            selectedSymbol={selectedSymbol}
            symbols={symbols}
            onSymbolChange={onSymbolChange}
          />
        </div>
        <_StatsRow topBar={topBar} fundingCountdown={fundingCountdown} />
      </CardContent>
    </Card>
  )
}

function _Identity({
  displaySymbol,
  liveMode,
  automationStatus,
  connection,
}: {
  displaySymbol: string
  liveMode: boolean
  automationStatus: 'active' | 'halted' | 'loading'
  connection: ConnectionState
}) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[linear-gradient(135deg,var(--color-accent),var(--color-accent-2))] text-white shadow-lg shadow-[var(--color-accent)]/30">
        <Layers3 size={20} />
      </div>
      <div>
        <div className="text-xs uppercase tracking-[0.28em] text-[var(--color-text-faint)]">
          Hyperliquid Terminal
        </div>
        <div className="font-mono text-2xl font-semibold">{displaySymbol}</div>
      </div>
      <Badge variant={liveMode ? 'live' : 'accent'}>{liveMode ? 'Live' : 'Paper'}</Badge>
      <Badge variant={automationStatus === 'active' ? 'success' : 'danger'}>
        {automationStatus}
      </Badge>
      <Badge variant={connection === 'live' ? 'success' : 'warning'}>
        {connection === 'live' ? 'Realtime' : connection}
      </Badge>
    </div>
  )
}

function _SymbolSelect({
  selectedSymbol,
  symbols,
  onSymbolChange,
}: {
  selectedSymbol: string
  symbols: string[]
  onSymbolChange: (symbol: string) => void
}) {
  return (
    <label className="text-xs uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
      Symbol
      <select
        aria-label="Symbol"
        className="ml-2 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-text)] outline-none"
        value={selectedSymbol}
        onChange={(event) => onSymbolChange(event.target.value)}
      >
        {symbols.map((symbol) => (
          <option key={symbol} value={symbol}>
            {symbol}
          </option>
        ))}
      </select>
    </label>
  )
}

function _StatsRow({
  topBar,
  fundingCountdown,
}: {
  topBar: HLTopBarState | null
  fundingCountdown: string
}) {
  const change24hValue =
    topBar?.change24hPct != null
      ? `${topBar.change24hPct >= 0 ? '+' : ''}${formatNumber(topBar.change24hUsd ?? 0, 0)} / ${
          topBar.change24hPct >= 0 ? '+' : ''
        }${formatNumber(topBar.change24hPct)}%`
      : '—'
  const fundingValue =
    topBar?.fundingRate == null ? '—' : `${(topBar.fundingRate * 100).toFixed(4)}%`

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
      <StatTile label="Mark" value={`$${formatNumber(topBar?.price)}`} tone="accent" />
      <StatTile
        label="Oracle"
        value={topBar?.oraclePrice != null ? `$${formatNumber(topBar.oraclePrice)}` : '—'}
      />
      <StatTile
        label="24h Change"
        value={change24hValue}
        tone={(topBar?.change24hPct ?? 0) >= 0 ? 'success' : 'danger'}
      />
      <StatTile
        label="24h Volume"
        value={topBar?.volume24h != null ? `$${formatCompact(topBar.volume24h)}` : '—'}
      />
      <StatTile
        label="Open Interest"
        value={topBar?.openInterest != null ? `$${formatCompact(topBar.openInterest)}` : '—'}
      />
      <StatTile
        label="Funding"
        value={fundingValue}
        sublabel={`Next ${fundingCountdown}`}
        tone={topBar?.fundingRate != null && topBar.fundingRate < 0 ? 'success' : 'neutral'}
      />
    </div>
  )
}
