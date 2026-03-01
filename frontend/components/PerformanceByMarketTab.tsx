import { useCallback, useState } from 'react'
import { useFetch } from '../hooks/useFetch'
import { apiGet } from '../api/client'
import type { MarketSummary } from '../types'

type SortKey = 'market_slug' | 'trade_count' | 'win_rate' | 'total_pnl_usdc' | 'avg_pnl_usdc'

export function PerformanceByMarketTab() {
  const fetcher = useCallback(() => apiGet<MarketSummary[]>('/trade-log/markets'), [])
  const { data, error, loading } = useFetch(fetcher, 30000)
  const [sortKey, setSortKey] = useState<SortKey>('trade_count')
  const [sortAsc, setSortAsc] = useState(false)

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortAsc(!sortAsc)
    } else {
      setSortKey(key)
      setSortAsc(false)
    }
  }

  const rows = data ? [...data].sort((a, b) => {
    const av = a[sortKey]
    const bv = b[sortKey]
    const cmp = typeof av === 'string' ? av.localeCompare(bv as string) : (av as number) - (bv as number)
    return sortAsc ? cmp : -cmp
  }) : []

  const columns: { key: SortKey; label: string; align: 'left' | 'right' }[] = [
    { key: 'market_slug', label: 'Market', align: 'left' },
    { key: 'trade_count', label: 'Trades', align: 'right' },
    { key: 'win_rate', label: 'Win Rate', align: 'right' },
    { key: 'total_pnl_usdc', label: 'Total P&L', align: 'right' },
    { key: 'avg_pnl_usdc', label: 'Avg P&L', align: 'right' },
  ]

  if (loading && !data) {
    return <div style={{ padding: 24, textAlign: 'center', color: '#6b7280', fontSize: 11 }}>Loading market data...</div>
  }

  if (error) {
    return <div style={{ padding: 24, textAlign: 'center', color: '#ef4444', fontSize: 11 }}>{error}</div>
  }

  if (!rows.length) {
    return <div style={{ padding: 24, textAlign: 'center', color: '#6b7280', fontSize: 11 }}>No trades recorded yet.</div>
  }

  return (
    <div style={{ overflowY: 'auto', maxHeight: 220 }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid #1b2332' }}>
            {columns.map((col) => (
              <th
                key={col.key}
                onClick={() => handleSort(col.key)}
                style={{
                  padding: '6px 8px',
                  textAlign: col.align,
                  fontSize: 9,
                  color: sortKey === col.key ? '#58a6ff' : '#4a5568',
                  fontWeight: 600,
                  textTransform: 'uppercase',
                  letterSpacing: 0.5,
                  cursor: 'pointer',
                  userSelect: 'none',
                }}
              >
                {col.label} {sortKey === col.key ? (sortAsc ? '\u25B2' : '\u25BC') : ''}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.market_slug} style={{ borderBottom: '1px solid #1b233230' }}>
              <td style={{ padding: '5px 8px', color: '#c9d1d9' }}>{row.market_slug}</td>
              <td style={{ padding: '5px 8px', textAlign: 'right', color: '#c9d1d9', fontVariantNumeric: 'tabular-nums' }}>{row.trade_count}</td>
              <td style={{ padding: '5px 8px', textAlign: 'right', fontVariantNumeric: 'tabular-nums', color: row.win_rate >= 0.5 ? '#10b981' : '#ef4444' }}>
                {(row.win_rate * 100).toFixed(1)}%
              </td>
              <td style={{
                padding: '5px 8px', textAlign: 'right', fontWeight: 600, fontVariantNumeric: 'tabular-nums',
                color: row.total_pnl_usdc >= 0 ? '#10b981' : '#ef4444',
              }}>
                {row.total_pnl_usdc >= 0 ? '+' : ''}{(row.total_pnl_usdc * 100).toFixed(2)}%
              </td>
              <td style={{
                padding: '5px 8px', textAlign: 'right', fontVariantNumeric: 'tabular-nums',
                color: row.avg_pnl_usdc >= 0 ? '#10b981' : '#ef4444',
              }}>
                {row.avg_pnl_usdc >= 0 ? '+' : ''}{(row.avg_pnl_usdc * 100).toFixed(2)}%
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
