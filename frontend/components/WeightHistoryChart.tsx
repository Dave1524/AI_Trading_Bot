import { useState, useEffect } from 'react'
import type { WeightHistoryResponse, WeightSnapshot } from '../types'
import { API } from '../api/client'

const WEIGHT_LINES = [
  { key: 'ta', color: '#10b981', label: 'TA' },
  { key: 'narrative', color: '#f59e0b', label: 'Narrative' },
  { key: 'learner', color: '#58a6ff', label: 'Learner' },
] as const

const W = 300, H = 140, PAD = { top: 8, right: 8, bottom: 24, left: 32 }
const CHART_W = W - PAD.left - PAD.right
const CHART_H = H - PAD.top - PAD.bottom
const Y_MIN = 0, Y_MAX = 2

function scaleX(i: number, total: number): number {
  if (total <= 1) return PAD.left + CHART_W / 2
  return PAD.left + (i / (total - 1)) * CHART_W
}

function scaleY(v: number): number {
  return PAD.top + CHART_H - ((v - Y_MIN) / (Y_MAX - Y_MIN)) * CHART_H
}

function toPoints(snapshots: WeightSnapshot[], key: string): string {
  return snapshots
    .map((s, i) => `${scaleX(i, snapshots.length)},${scaleY(s.weights[key] ?? 0)}`)
    .join(' ')
}

function formatRelativeTime(ts: number): string {
  const diff = Math.round((Date.now() / 1000 - ts) / 60)
  if (diff < 1) return 'now'
  if (diff < 60) return `${diff}m ago`
  return `${Math.round(diff / 60)}h ago`
}

export function WeightHistoryChart() {
  const [snapshots, setSnapshots] = useState<WeightSnapshot[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false

    async function fetchData() {
      try {
        const resp = await API.learnerWeightsHistory() as WeightHistoryResponse
        const history = [...(resp.history ?? [])].reverse() // oldest first for chart
        if (!cancelled) setSnapshots(history)
      } catch {
        if (!cancelled) setError('Failed to load weight history')
      }
    }

    fetchData()
    const interval = setInterval(fetchData, 30_000)
    return () => { cancelled = true; clearInterval(interval) }
  }, [])

  if (error) {
    return <div style={{ color: 'var(--text-tertiary)', fontSize: 11 }}>{error}</div>
  }

  if (!snapshots || snapshots.length === 0) {
    return (
      <div style={{ color: 'var(--text-tertiary)', fontSize: 11, padding: '16px 0' }}>
        No weight updates recorded yet.
      </div>
    )
  }

  const yTicks = [0, 0.5, 1.0, 1.5, 2.0]

  return (
    <div>
      <svg width={W} height={H} aria-label="Learner weight history">
        {/* Y grid lines */}
        {yTicks.map((v) => (
          <g key={v}>
            <line
              x1={PAD.left} y1={scaleY(v)} x2={PAD.left + CHART_W} y2={scaleY(v)}
              stroke="var(--border-color)" strokeWidth={0.5}
            />
            <text x={PAD.left - 4} y={scaleY(v) + 3} textAnchor="end" fontSize={8} fill="var(--text-tertiary)">
              {v}
            </text>
          </g>
        ))}

        {/* Weight lines */}
        {WEIGHT_LINES.map(({ key, color }) => {
          const pts = toPoints(snapshots, key)
          return pts ? (
            <polyline key={key} points={pts} fill="none" stroke={color} strokeWidth={1.5} />
          ) : null
        })}

        {/* X axis label: first and last timestamp */}
        {snapshots.length > 0 && (
          <>
            <text x={PAD.left} y={H - 4} textAnchor="start" fontSize={8} fill="var(--text-tertiary)">
              {formatRelativeTime(snapshots[0].ts)}
            </text>
            <text x={PAD.left + CHART_W} y={H - 4} textAnchor="end" fontSize={8} fill="var(--text-tertiary)">
              {formatRelativeTime(snapshots[snapshots.length - 1].ts)}
            </text>
          </>
        )}
      </svg>

      {/* Legend */}
      <div style={{ display: 'flex', gap: 12, marginTop: 4 }}>
        {WEIGHT_LINES.map(({ key, color, label }) => (
          <div key={key} style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10 }}>
            <div style={{ width: 16, height: 2, background: color, borderRadius: 1 }} />
            <span style={{ color: 'var(--text-secondary)' }}>{label}</span>
            <span style={{ color: 'var(--text-primary)', fontVariantNumeric: 'tabular-nums' }}>
              {(snapshots[snapshots.length - 1]?.weights[key] ?? 0).toFixed(3)}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}
