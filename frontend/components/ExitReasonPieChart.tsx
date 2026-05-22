import { useState, useEffect } from 'react'
import type { ExitReasonsResponse, ExitReasonRow } from '../types'
import { API } from '../api/client'

const COLORS = [
  '#10b981', '#f59e0b', '#58a6ff', '#ef4444', '#a78bfa',
  '#34d399', '#fbbf24', '#60a5fa', '#f87171', '#c4b5fd',
]

function polarToXY(cx: number, cy: number, r: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
}

function donutPath(cx: number, cy: number, r: number, innerR: number, startDeg: number, endDeg: number): string {
  const largeArc = endDeg - startDeg > 180 ? 1 : 0
  const outer1 = polarToXY(cx, cy, r, startDeg)
  const outer2 = polarToXY(cx, cy, r, endDeg)
  const inner1 = polarToXY(cx, cy, innerR, endDeg)
  const inner2 = polarToXY(cx, cy, innerR, startDeg)
  return [
    `M ${outer1.x} ${outer1.y}`,
    `A ${r} ${r} 0 ${largeArc} 1 ${outer2.x} ${outer2.y}`,
    `L ${inner1.x} ${inner1.y}`,
    `A ${innerR} ${innerR} 0 ${largeArc} 0 ${inner2.x} ${inner2.y}`,
    'Z',
  ].join(' ')
}

export function ExitReasonPieChart() {
  const [data, setData] = useState<ExitReasonRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false

    async function fetchData() {
      try {
        const resp = await API.exitReasons() as ExitReasonsResponse
        if (!cancelled) setData(resp.exit_reasons ?? [])
      } catch {
        if (!cancelled) setError('Failed to load exit reasons')
      }
    }

    fetchData()
    const interval = setInterval(fetchData, 30_000)
    return () => { cancelled = true; clearInterval(interval) }
  }, [])

  if (error) {
    return <div style={{ color: 'var(--text-tertiary)', fontSize: 11 }}>{error}</div>
  }

  if (!data || data.length === 0) {
    return (
      <div style={{ color: 'var(--text-tertiary)', fontSize: 11, padding: '16px 0' }}>
        No exit data recorded yet.
      </div>
    )
  }

  const total = data.reduce((s, r) => s + r.count, 0)
  const CX = 120, CY = 120, R = 80, IR = 50

  const slices = data.map((row, i) => {
    const sweep = (row.count / total) * 360
    const startDeg = data.slice(0, i).reduce((a, r) => a + (r.count / total) * 360, 0)
    const path = donutPath(CX, CY, R, IR, startDeg, startDeg + sweep)
    return { path, color: COLORS[i % COLORS.length], label: row.exit_reason_code, count: row.count }
  })

  return (
    <div>
      <svg width={240} height={240} aria-label="Exit reason distribution">
        {slices.map((s) => (
          <path key={s.label} d={s.path} fill={s.color} stroke="var(--bg-primary)" strokeWidth={1} />
        ))}
        <text x={CX} y={CY - 6} textAnchor="middle" fill="var(--text-secondary)" fontSize={10}>Total</text>
        <text x={CX} y={CY + 10} textAnchor="middle" fill="var(--text-primary)" fontSize={14} fontWeight={700}>{total}</text>
      </svg>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 8 }}>
        {slices.map((s) => (
          <div key={s.label} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 10 }}>
            <div style={{ width: 10, height: 10, borderRadius: 2, background: s.color, flexShrink: 0 }} />
            <span style={{ color: 'var(--text-secondary)', flex: 1 }}>{s.label}</span>
            <span style={{ color: 'var(--text-primary)', fontVariantNumeric: 'tabular-nums' }}>{s.count}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
