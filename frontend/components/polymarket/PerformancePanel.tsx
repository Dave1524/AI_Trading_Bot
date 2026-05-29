import { Card, CardContent } from '../ui/card'
import { PanelHeader } from '../ui/panel-header'
import { pnlTone } from '../../lib/pnlTone'
import { formatSignedPct } from '../../lib/signedFormatters'

export type PerfEntry = { key: string; trades: number; wins: number; pnl: number }

export function aggregatePerformance(
  allTrades: { market_slug?: unknown; market_id?: string; outcome?: string; pnl_pct?: number }[],
): PerfEntry[] {
  const grouped: Record<string, PerfEntry> = {}
  for (const t of allTrades) {
    const key = (typeof t.market_slug === 'string' ? t.market_slug : '') || t.market_id || 'unknown'
    if (!grouped[key]) grouped[key] = { key, trades: 0, wins: 0, pnl: 0 }
    grouped[key].trades++
    if (t.outcome === 'win') grouped[key].wins++
    grouped[key].pnl += t.pnl_pct || 0
  }
  return Object.values(grouped).sort((a, b) => b.trades - a.trades)
}

type PerformancePanelProps = {
  entries: PerfEntry[]
  paperMode: boolean
}

export function PerformancePanel({ entries, paperMode }: PerformancePanelProps) {
  return (
    <Card className="flex-1 rounded-none border-0">
      <PanelHeader title="Performance by Market" />
      <CardContent>
        <PerformanceList entries={entries} paperMode={paperMode} />
      </CardContent>
    </Card>
  )
}

function PerformanceList({ entries, paperMode }: { entries: PerfEntry[]; paperMode: boolean }) {
  if (entries.length === 0) {
    return (
      <div className="py-2.5">
        <div className="mb-1 flex justify-between">
          <span className="text-[11px] text-[var(--color-text-faint)]">No trades yet</span>
          <span className="text-[11px] font-bold text-[var(--color-text-faint)]">—</span>
        </div>
        <div className="flex gap-4 text-[10px] text-[var(--color-text-faint)]">
          <span>0 trades</span>
          <span>Win: —</span>
          {paperMode && <span className="text-[var(--color-warning)]">paper mode</span>}
        </div>
        <div className="mt-3 text-center text-[10px] text-[var(--color-text-faint)]">
          Live stats available after first trades
        </div>
      </div>
    )
  }

  return (
    <>
      {entries.map((entry) => {
        const winRate = entry.trades > 0 ? (entry.wins / entry.trades) * 100 : 0
        const displayName = entry.key.length > 40 ? `${entry.key.slice(0, 37)}…` : entry.key
        const tone = pnlTone(entry.pnl)
        return (
          <div key={entry.key} className="border-b border-[var(--color-border)]/30 py-2.5">
            <div className="mb-1 flex justify-between">
              <span className="text-[11px] text-[var(--color-text)]" title={entry.key}>{displayName}</span>
              <span
                className="text-[11px] font-bold"
                style={{ color: tone === 'success' ? 'var(--color-success)' : tone === 'danger' ? 'var(--color-danger)' : 'var(--color-text)' }}
              >
                {formatSignedPct(entry.pnl * 100)}
              </span>
            </div>
            <div className="flex gap-4 text-[10px] text-[var(--color-text-faint)]">
              <span>{entry.trades} trades</span>
              <span>Win: {winRate.toFixed(0)}%</span>
              {paperMode && <span className="text-[var(--color-warning)]">paper mode</span>}
            </div>
          </div>
        )
      })}
    </>
  )
}
