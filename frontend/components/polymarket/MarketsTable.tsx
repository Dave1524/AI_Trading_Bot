import { Sparkline } from '../Sparkline'
import { Badge } from '../ui/badge'
import type { PolymarketMarket } from '../../schemas/polymarket'

const SPARK_OFFSETS = [0.03, -0.02, 0.04, -0.01, 0.02, -0.04, 0.01, 0.03, -0.02, 0.04, -0.03, 0.02] as const

type MarketsTableProps = {
  loading: boolean
  allCount: number
  rows: PolymarketMarket[]
}

export function MarketsTable({ loading, allCount, rows }: MarketsTableProps) {
  return (
    <table className="w-full border-collapse">
      <thead>
        <tr className="border-b border-[var(--color-border)] text-[9px] font-semibold uppercase tracking-[0.06em] text-[var(--color-text-faint)]">
          <th className="px-3 py-2 text-left">Market</th>
          <th className="px-3 py-2 text-center">YES</th>
          <th className="px-3 py-2 text-center">NO</th>
          <th className="px-3 py-2 text-center">Δ</th>
          <th className="px-3 py-2 text-center">Liquidity</th>
          <th className="px-3 py-2 text-center">Expiry</th>
          <th className="px-3 py-2 text-center" />
        </tr>
      </thead>
      <tbody>
        {loading ? (
          <EmptyRow message="Loading markets…" />
        ) : rows.length === 0 ? (
          <EmptyRow message={allCount === 0 ? 'No markets tracked by pipeline' : 'No markets match filter'} />
        ) : (
          rows.map((m, idx) => <MarketTableRow key={m.id || idx} row={m} />)
        )}
      </tbody>
    </table>
  )
}

function EmptyRow({ message }: { message: string }) {
  return (
    <tr>
      <td colSpan={7} className="p-4 text-center text-[var(--color-text-faint)]">{message}</td>
    </tr>
  )
}

function MarketTableRow({ row }: { row: PolymarketMarket }) {
  const marketUrl = row.slug ? `https://polymarket.com/market/${row.slug}` : undefined
  const open = () => {
    if (marketUrl) window.open(marketUrl, '_blank', 'noopener,noreferrer')
  }
  return (
    <tr
      onClick={open}
      className="cursor-pointer border-b border-[var(--color-border)]/30 transition hover:bg-[var(--color-surface-2)]/40"
    >
      <td className="max-w-[280px] px-3 py-2.5 text-xs text-[var(--color-text)]">{row.market}</td>
      <td className="px-3 py-2.5 text-center">
        <span className="inline-block min-w-[50px] rounded bg-[var(--color-success)]/15 px-3 py-0.5 text-[13px] font-bold tabular-nums text-[var(--color-success)]">
          {(row.yes * 100).toFixed(0)}¢
        </span>
      </td>
      <td className="px-3 py-2.5 text-center">
        <span className="inline-block min-w-[50px] rounded bg-[var(--color-danger)]/15 px-3 py-0.5 text-[13px] font-bold tabular-nums text-[var(--color-danger)]">
          {(row.no * 100).toFixed(0)}¢
        </span>
      </td>
      <td
        className="px-3 py-2.5 text-center text-[11px] font-semibold"
        style={{ color: row.change >= 0 ? 'var(--color-success)' : 'var(--color-danger)' }}
      >
        {row.change >= 0 ? '+' : ''}{(row.change * 100).toFixed(0)}¢
      </td>
      <td className="px-3 py-2.5 text-center text-[11px] text-[var(--color-text-faint)]">{row.volume}</td>
      <td className="px-3 py-2.5 text-center">
        <Badge variant="warning">{row.expiry}</Badge>
      </td>
      <td className="px-3 py-2.5 text-center">
        <Sparkline
          data={SPARK_OFFSETS.map((o) => row.yes + o)}
          color={
            row.trend === 'up' ? 'var(--color-success)'
              : row.trend === 'down' ? 'var(--color-danger)'
              : 'var(--color-text-faint)'
          }
        />
      </td>
    </tr>
  )
}
