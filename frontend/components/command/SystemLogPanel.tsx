import { Card } from '../ui/card'
import { PanelHeader } from '../ui/panel-header'
import { formatSignedPct } from '../../lib/signedFormatters'
import type { Trade, TradeEvent } from '../../types'

export type LogEntry =
  | { kind: 'log'; log: { time: string; level: string; msg: string } }
  | { kind: 'trade'; event: TradeEvent }

export function buildMergedLog(
  logs: { time: string; level: string; msg: string }[],
  events: TradeEvent[],
): LogEntry[] {
  return [
    ...logs.map((log) => ({ kind: 'log' as const, log })),
    ...events.map((event) => ({ kind: 'trade' as const, event })),
  ].sort((a, b) => {
    const tA = a.kind === 'log' ? a.log.time : a.event.time
    const tB = b.kind === 'log' ? b.log.time : b.event.time
    return tB.localeCompare(tA)
  })
}

type SystemLogPanelProps = {
  mergedLog: LogEntry[]
  trades: Trade[]
  onSelectTrade: (trade: TradeEvent) => void
}

export function SystemLogPanel({ mergedLog, trades, onSelectTrade }: SystemLogPanelProps) {
  return (
    <Card className="flex flex-col rounded-none border-0">
      <PanelHeader
        title="System Log"
        right={<span className="text-[9px] text-[var(--color-text-faint)]">LIVE</span>}
      />
      <div className="flex-1 overflow-y-auto bg-[var(--color-bg)]/70 p-2">
        {mergedLog.map((entry, i) => (
          <LogEntryRow key={i} entry={entry} onSelectTrade={onSelectTrade} />
        ))}
      </div>
      <RiskLimitsPanel trades={trades} />
    </Card>
  )
}

function LogEntryRow({
  entry,
  onSelectTrade,
}: {
  entry: LogEntry
  onSelectTrade: (trade: TradeEvent) => void
}) {
  if (entry.kind === 'trade') {
    const ev = entry.event
    const isWin = ev.outcome === 'win'
    const colorVar = isWin ? 'var(--color-success)' : 'var(--color-danger)'
    return (
      <div
        onClick={() => onSelectTrade(ev)}
        className="mb-0.5 flex cursor-pointer gap-1.5 rounded py-1 pl-2 text-[10px] transition hover:bg-[var(--color-surface-2)]/40"
        style={{ borderLeft: `3px solid ${colorVar}` }}
      >
        <span className="shrink-0 tabular-nums text-[var(--color-text-faint)]">{ev.time}</span>
        <span className="font-bold" style={{ color: colorVar }}>{isWin ? 'WIN' : 'LOSS'}</span>
        <span className="font-bold" style={{ color: colorVar }}>{formatSignedPct(ev.pnl_pct * 100)}</span>
        <span className="break-words text-[var(--color-text-muted)]">
          {ev.direction} {ev.setup_id} | ${ev.size.toFixed(2)}
        </span>
      </div>
    )
  }
  const log = entry.log
  const levelColor =
    log.level === 'warn'
      ? 'var(--color-warning)'
      : log.level === 'error'
      ? 'var(--color-danger)'
      : 'var(--color-text-faint)'
  return (
    <div className="flex gap-1.5 py-0.5 text-[10px]">
      <span className="shrink-0 tabular-nums text-[var(--color-text-faint)]">{log.time}</span>
      <span className="shrink-0 font-semibold" style={{ color: levelColor }}>
        [{log.level.toUpperCase()}]
      </span>
      <span className="break-words text-[var(--color-text-muted)]">{log.msg}</span>
    </div>
  )
}

function RiskLimitsPanel({ trades }: { trades: Trade[] }) {
  const dailyPnlSum = trades.reduce((sum, t) => sum + ((t.pnl_pct || 0) * 100), 0)
  const openCount = trades.filter((t) => t.filled === false).length
  const limits = [
    { label: 'Per Trade', used: 0.3, max: 0.5, isCount: false },
    { label: 'Daily Loss', used: Math.abs(Math.min(dailyPnlSum, 0)), max: 3.0, isCount: false },
    { label: 'Open Positions', used: openCount, max: 3, isCount: true },
  ] as const
  return (
    <div className="border-t border-[var(--color-border)] p-2.5">
      <div className="mb-2 text-[9px] font-bold uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Risk Limits</div>
      {limits.map((limit) => {
        const ratio = limit.used / limit.max
        const barColor = ratio > 0.8 ? 'var(--color-danger)' : ratio > 0.5 ? 'var(--color-warning)' : 'var(--color-success)'
        return (
          <div key={limit.label} className="mb-1.5">
            <div className="mb-0.5 flex justify-between text-[10px]">
              <span className="text-[var(--color-text-faint)]">{limit.label}</span>
              <span className="text-[var(--color-text)]">
                {limit.isCount ? `${limit.used} / ${limit.max}` : `${limit.used.toFixed(1)}% / ${limit.max}%`}
              </span>
            </div>
            <div className="h-[3px] rounded bg-[var(--color-surface-2)]">
              <div
                className="h-full rounded transition-all"
                style={{ width: `${Math.min(ratio * 100, 100)}%`, background: barColor }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}
