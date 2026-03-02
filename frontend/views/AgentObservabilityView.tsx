import { useState, useEffect } from 'react'
import type { ExecutorMetrics } from '../types'
import { API } from '../api/client'
import { ExitReasonPieChart } from '../components/ExitReasonPieChart'
import { WeightHistoryChart } from '../components/WeightHistoryChart'

function MetricCard({ label, value, unit = '' }: { label: string; value: string | number; unit?: string }) {
  return (
    <div style={{
      background: 'var(--bg-secondary)',
      border: '1px solid var(--border-color)',
      borderRadius: 6,
      padding: '10px 14px',
      minWidth: 100,
    }}>
      <div style={{ fontSize: 9, color: 'var(--text-tertiary)', letterSpacing: 1, textTransform: 'uppercase', marginBottom: 4 }}>
        {label}
      </div>
      <div style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-primary)', fontVariantNumeric: 'tabular-nums' }}>
        {value}<span style={{ fontSize: 10, color: 'var(--text-tertiary)', marginLeft: 2 }}>{unit}</span>
      </div>
    </div>
  )
}

function SectionHeader({ title }: { title: string }) {
  return (
    <div style={{ fontSize: 10, fontWeight: 600, color: 'var(--text-tertiary)', letterSpacing: 1.5, textTransform: 'uppercase', marginBottom: 10 }}>
      {title}
    </div>
  )
}

export function AgentObservabilityView() {
  const [metrics, setMetrics] = useState<ExecutorMetrics | null>(null)
  const [metricsError, setMetricsError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false

    async function fetchMetrics() {
      try {
        const data = await API.executorMetrics() as ExecutorMetrics
        if (!cancelled) {
          setMetrics(data)
          setMetricsError(null)
        }
      } catch {
        if (!cancelled) setMetricsError('Executor metrics unavailable')
      }
    }

    fetchMetrics()
    const interval = setInterval(fetchMetrics, 10_000)
    return () => { cancelled = true; clearInterval(interval) }
  }, [])

  const fillRatePct = metrics ? (metrics.fill_rate * 100).toFixed(1) : '—'
  const slippageAvg = metrics ? metrics.slippage_avg_bps.toFixed(2) : '—'

  return (
    <div style={{
      height: '100%',
      overflow: 'auto',
      padding: 16,
      fontFamily: "'JetBrains Mono', 'Fira Code', 'SF Mono', monospace",
      fontSize: 11,
    }}>
      {/* Executor Metrics Row */}
      <div style={{ marginBottom: 20 }}>
        <SectionHeader title="Executor Metrics" />
        {metricsError ? (
          <div style={{ color: 'var(--text-tertiary)', fontSize: 11 }}>{metricsError}</div>
        ) : (
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <MetricCard label="Fills" value={metrics?.fill_count ?? '—'} />
            <MetricCard label="Rejects" value={metrics?.reject_count ?? '—'} />
            <MetricCard label="Fill Rate" value={fillRatePct} unit="%" />
            <MetricCard label="Slippage Avg" value={slippageAvg} unit="bps" />
            <MetricCard label="Retries" value={metrics?.retry_count ?? '—'} />
          </div>
        )}
      </div>

      {/* Charts Row */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        {/* Exit Reason Pie */}
        <div style={{
          background: 'var(--bg-secondary)',
          border: '1px solid var(--border-color)',
          borderRadius: 6,
          padding: 14,
        }}>
          <SectionHeader title="Exit Reasons" />
          <ExitReasonPieChart />
        </div>

        {/* Weight History Chart */}
        <div style={{
          background: 'var(--bg-secondary)',
          border: '1px solid var(--border-color)',
          borderRadius: 6,
          padding: 14,
        }}>
          <SectionHeader title="Learner Weight History" />
          <WeightHistoryChart />
        </div>
      </div>
    </div>
  )
}
