import { ChevronDown } from 'lucide-react'

import { Badge } from '../ui/badge'
import { formatCompact, formatNumber } from './formatters'
import { bandTone, formatPnl, pnlTone, type SessionHealth } from './sessionRisk'
import type { HLTopBarState } from '../../schemas/hyperliquid'
import type { ConnectionState } from '../../stores/hyperliquid'

type Tone = 'neutral' | 'success' | 'danger' | 'accent'

const _TONE_CLASS: Record<Tone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
  accent: 'text-[var(--color-accent)]',
}

type TerminalHeaderProps = {
  topBar: HLTopBarState | null
  selectedSymbol: string
  symbols: string[]
  onSymbolChange: (symbol: string) => void
  liveMode: boolean
  automationStatus: 'active' | 'halted' | 'loading'
  connection: ConnectionState
  fundingCountdown: string
  dayPnlUsd: number | null
  sessionHealth: SessionHealth | null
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
  dayPnlUsd,
  sessionHealth,
}: TerminalHeaderProps) {
  return (
    <div className="flex h-14 items-center gap-4 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] px-4">
      <_SymbolSelect
        selectedSymbol={selectedSymbol}
        symbols={symbols}
        onSymbolChange={onSymbolChange}
      />
      <div className="h-5 w-px shrink-0 bg-[var(--color-border)]" />
      <_Stats topBar={topBar} fundingCountdown={fundingCountdown} />
      <div className="h-5 w-px shrink-0 bg-[var(--color-border)]" />
      <_SessionStats dayPnlUsd={dayPnlUsd} sessionHealth={sessionHealth} />
      <div className="flex-1" />
      <_Badges liveMode={liveMode} automationStatus={automationStatus} connection={connection} />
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
    <div className="relative inline-flex items-center">
      <select
        aria-label="Symbol"
        className="appearance-none cursor-pointer bg-transparent pr-5 font-mono text-xl font-semibold text-[var(--color-text)] outline-none"
        value={selectedSymbol}
        onChange={(event) => onSymbolChange(event.target.value)}
      >
        {symbols.map((symbol) => (
          <option key={symbol} value={symbol}>
            {symbol}
          </option>
        ))}
      </select>
      <ChevronDown
        size={12}
        className="pointer-events-none absolute right-0 text-[var(--color-text-faint)]"
      />
    </div>
  )
}

function _Stats({
  topBar,
  fundingCountdown,
}: {
  topBar: HLTopBarState | null
  fundingCountdown: string
}) {
  const change24hPct = topBar?.change24hPct
  const change24hValue =
    change24hPct != null
      ? `${change24hPct >= 0 ? '+' : ''}${formatNumber(change24hPct)}%`
      : '—'
  const fundingValue =
    topBar?.fundingRate == null ? '—' : `${(topBar.fundingRate * 100).toFixed(4)}%`

  return (
    <div className="flex items-center gap-6">
      <_InlineStat label="Mark" value={`$${formatNumber(topBar?.price)}`} tone="accent" />
      <_InlineStat
        label="Oracle"
        value={topBar?.oraclePrice != null ? `$${formatNumber(topBar.oraclePrice)}` : '—'}
      />
      <_InlineStat
        label="24h"
        value={change24hValue}
        tone={(change24hPct ?? 0) >= 0 ? 'success' : 'danger'}
      />
      <_InlineStat
        label="Vol"
        value={topBar?.volume24h != null ? `$${formatCompact(topBar.volume24h)}` : '—'}
      />
      <_InlineStat
        label={`Funding ${fundingCountdown}`}
        value={fundingValue}
        tone={topBar?.fundingRate != null && topBar.fundingRate < 0 ? 'success' : 'neutral'}
      />
    </div>
  )
}

function _SessionStats({
  dayPnlUsd,
  sessionHealth,
}: {
  dayPnlUsd: number | null
  sessionHealth: SessionHealth | null
}) {
  return (
    <div className="flex items-center gap-6">
      <_InlineStat label="Day P&L" value={formatPnl(dayPnlUsd)} tone={pnlTone(dayPnlUsd)} />
      <_InlineStat
        label="Session Risk"
        value={sessionHealth ? `${sessionHealth.score}` : '—'}
        tone={sessionHealth ? bandTone(sessionHealth.band) : 'neutral'}
        sublabel={sessionHealth?.band}
      />
    </div>
  )
}

function _InlineStat({
  label,
  value,
  tone = 'neutral',
  sublabel,
}: {
  label: string
  value: string
  tone?: Tone
  sublabel?: string
}) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">
        {label}
      </div>
      <div className={`font-mono text-sm font-semibold ${_TONE_CLASS[tone]}`}>{value}</div>
      {sublabel && (
        <div className="text-[10px] uppercase tracking-[0.14em] text-[var(--color-text-faint)]">
          {sublabel}
        </div>
      )}
    </div>
  )
}

function _Badges({
  liveMode,
  automationStatus,
  connection,
}: {
  liveMode: boolean
  automationStatus: 'active' | 'halted' | 'loading'
  connection: ConnectionState
}) {
  return (
    <div className="flex items-center gap-1.5">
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
