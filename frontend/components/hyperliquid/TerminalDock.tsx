import { useState } from 'react'

import { PillTabs } from '../ui/pill-tabs'
import { DecisionRow } from './DecisionRow'
import { EventRow } from './EventRow'
import { PositionsRow } from './PositionsRow'
import type { HLEventLogEntry, HLPositionState } from '../../schemas/hyperliquid'

type DockTab = 'positions' | 'events' | 'decisions'

const _TABS = [
  { value: 'positions' as const, label: 'Positions' },
  { value: 'events' as const, label: 'Events' },
  { value: 'decisions' as const, label: 'Decisions' },
]

const _POSITIONS_COLS = ['SYM', 'SIDE', 'SIZE', 'ENTRY', 'MARK', 'uPnL', 'STOP→', 'TP→', 'STATE', 'AGE']

type TerminalDockProps = {
  positionsBySymbol: Record<string, HLPositionState>
  eventLog: HLEventLogEntry[]
  selectedSymbol: string
  onSymbolSelect: (symbol: string) => void
  nowMs: number
  className?: string
}

export function TerminalDock({
  positionsBySymbol,
  eventLog,
  selectedSymbol,
  onSymbolSelect,
  nowMs,
  className,
}: TerminalDockProps) {
  const [tab, setTab] = useState<DockTab>('positions')
  const positions = Object.values(positionsBySymbol)
  const decisions = eventLog.filter((e) => e.kind === 'exit')

  return (
    <div
      className={`rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)]/50 ${className ?? ''}`}
    >
      <div className="flex items-center gap-2 border-b border-[var(--color-border)] px-4 py-2">
        <PillTabs value={tab} onChange={setTab} options={_TABS} size="sm" />
      </div>
      <div className="max-h-48 overflow-auto">
        {tab === 'positions' && <_PositionsPanel positions={positions} selectedSymbol={selectedSymbol} onSymbolSelect={onSymbolSelect} nowMs={nowMs} />}
        {tab === 'events' && <_EventsPanel events={eventLog} />}
        {tab === 'decisions' && <_DecisionsPanel decisions={decisions} />}
      </div>
    </div>
  )
}

function _PositionsPanel({
  positions,
  selectedSymbol,
  onSymbolSelect,
  nowMs,
}: {
  positions: HLPositionState[]
  selectedSymbol: string
  onSymbolSelect: (s: string) => void
  nowMs: number
}) {
  if (!positions.length) {
    return (
      <div className="px-4 py-6 text-center text-xs text-[var(--color-text-faint)]">
        No open positions
      </div>
    )
  }
  return (
    <table className="w-full border-collapse">
      <thead>
        <tr>
          {_POSITIONS_COLS.map((col) => (
            <th
              key={col}
              className="px-2 py-1 text-left text-[10px] uppercase tracking-[0.12em] text-[var(--color-text-faint)]"
            >
              {col}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {positions.map((pos) => (
          <PositionsRow
            key={pos.symbol}
            position={pos}
            isSelected={pos.symbol === selectedSymbol}
            onSelect={onSymbolSelect}
            nowMs={nowMs}
          />
        ))}
      </tbody>
    </table>
  )
}

function _EventsPanel({ events }: { events: HLEventLogEntry[] }) {
  if (!events.length) {
    return (
      <div className="px-4 py-6 text-center text-xs text-[var(--color-text-faint)]">
        No events yet
      </div>
    )
  }
  return (
    <div className="space-y-1 p-2">
      {events.map((e) => (
        <EventRow key={e.id} event={e} />
      ))}
    </div>
  )
}

function _DecisionsPanel({ decisions }: { decisions: HLEventLogEntry[] }) {
  if (!decisions.length) {
    return (
      <div className="px-4 py-6 text-center text-xs text-[var(--color-text-faint)]">
        No decisions yet — exits will appear here as trades close
      </div>
    )
  }
  return (
    <div className="space-y-1 p-2">
      {decisions.map((d) => (
        <DecisionRow key={d.id} event={d} />
      ))}
    </div>
  )
}
