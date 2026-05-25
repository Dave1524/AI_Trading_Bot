import type { ReactNode } from 'react'
import { useMemo, useState } from 'react'

import { useFetch } from '../hooks/useFetch'
import type { PnlTone } from '../lib/pnlTone'

const TONE_CLASS: Record<PnlTone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
}

export type PerformanceColumn<Row> = {
  key: keyof Row
  label: string
  align: 'left' | 'right'
  format?: (row: Row) => ReactNode
  tone?: (row: Row) => PnlTone
}

type PerformanceTabProps<Row extends Record<string, unknown>> = {
  columns: ReadonlyArray<PerformanceColumn<Row>>
  fetcher: () => Promise<Row[]>
  rowKey: (row: Row) => string
  loadingLabel: string
  refreshIntervalMs?: number
}

function compareValues(a: unknown, b: unknown): number {
  if (typeof a === 'string' && typeof b === 'string') return a.localeCompare(b)
  if (typeof a === 'number' && typeof b === 'number') return a - b
  return String(a).localeCompare(String(b))
}

export function PerformanceTab<Row extends Record<string, unknown>>({
  columns,
  fetcher,
  rowKey,
  loadingLabel,
  refreshIntervalMs = 30000,
}: PerformanceTabProps<Row>) {
  const { data, error, loading } = useFetch(fetcher, refreshIntervalMs)
  const [sortKey, setSortKey] = useState<keyof Row>(() => columns[1]?.key ?? columns[0].key)
  const [sortAsc, setSortAsc] = useState(false)

  const sortedRows = useMemo(() => {
    if (!data) return []
    return [...data].sort((a, b) => {
      const cmp = compareValues(a[sortKey], b[sortKey])
      return sortAsc ? cmp : -cmp
    })
  }, [data, sortKey, sortAsc])

  if (loading && !data) return <Message text={loadingLabel} />
  if (error) return <Message text={error} tone="danger" />
  if (!sortedRows.length) return <Message text="No trades recorded yet." />

  const handleSort = (key: keyof Row) => {
    if (key === sortKey) {
      setSortAsc((prev) => !prev)
      return
    }
    setSortKey(key)
    setSortAsc(false)
  }

  return (
    <div className="max-h-[220px] overflow-y-auto">
      <table className="w-full border-collapse text-[11px]">
        <thead>
          <tr className="border-b border-[var(--color-border)]">
            {columns.map((col) => (
              <SortableHeader
                key={String(col.key)}
                column={col}
                active={col.key === sortKey}
                ascending={sortAsc}
                onClick={() => handleSort(col.key)}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {sortedRows.map((row) => (
            <tr key={rowKey(row)} className="border-b border-[var(--color-border)]/30">
              {columns.map((col) => (
                <DataCell key={String(col.key)} column={col} row={row} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

type HeaderProps<Row> = {
  column: PerformanceColumn<Row>
  active: boolean
  ascending: boolean
  onClick: () => void
}

function SortableHeader<Row>({ column, active, ascending, onClick }: HeaderProps<Row>) {
  const arrow = active ? (ascending ? '▲' : '▼') : ''
  return (
    <th
      onClick={onClick}
      className={`cursor-pointer select-none px-2 py-1.5 text-[9px] font-semibold uppercase tracking-[0.06em] ${
        column.align === 'right' ? 'text-right' : 'text-left'
      } ${active ? 'text-[var(--color-accent)]' : 'text-[var(--color-text-faint)]'}`}
    >
      {column.label} {arrow}
    </th>
  )
}

type DataCellProps<Row> = {
  column: PerformanceColumn<Row>
  row: Row
}

function DataCell<Row>({ column, row }: DataCellProps<Row>) {
  const tone = column.tone ? column.tone(row) : 'neutral'
  const displayed = column.format ? column.format(row) : String(row[column.key])
  return (
    <td
      className={`px-2 py-1 tabular-nums ${
        column.align === 'right' ? 'text-right' : 'text-left'
      } ${TONE_CLASS[tone]}`}
    >
      {displayed}
    </td>
  )
}

function Message({ text, tone = 'neutral' }: { text: string; tone?: 'neutral' | 'danger' }) {
  const color =
    tone === 'danger' ? 'text-[var(--color-danger)]' : 'text-[var(--color-text-faint)]'
  return <div className={`px-4 py-6 text-center text-[11px] ${color}`}>{text}</div>
}
