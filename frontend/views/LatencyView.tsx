import { useState } from 'react'
import { useLatencySummary, useLatencyEvents, useHLLatencySummary } from '../hooks/useLatency'
import type { HLLatencyStage, LatencyStageStats } from '../types'

const AGENTS = ['all', 'pipeline_agent', 'ta_agent', 'risk_agent', 'executor_agent', 'narrative_agent', 'learner_agent']
const SLA_MS = 500

function slaColor(ms: number): string {
  if (ms >= SLA_MS) return 'var(--accent-red)'
  if (ms >= SLA_MS * 0.8) return '#f59e0b'  // yellow
  return 'var(--accent-green)'
}

function BarCell({ value, max }: { value: number; max: number }) {
  const pct = max > 0 ? Math.min((value / max) * 100, 100) : 0
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <div style={{ flex: 1, height: 4, background: 'var(--bg-tertiary)', borderRadius: 2, overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', background: slaColor(value), borderRadius: 2 }} />
      </div>
      <span style={{ color: slaColor(value), minWidth: 40, textAlign: 'right' }}>{Math.round(value)}ms</span>
    </div>
  )
}

function StageTable({ stages }: { stages: LatencyStageStats[] }) {
  const maxP95 = Math.max(...stages.map((s) => s.p95), 1)
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
      <thead>
        <tr style={{ borderBottom: '1px solid var(--border-color)', color: 'var(--text-tertiary)' }}>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500 }}>Agent</th>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500 }}>Stage</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p50</th>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500, minWidth: 160 }}>p95</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p99</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>Samples</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>SLA Breach%</th>
        </tr>
      </thead>
      <tbody>
        {stages.map((s) => (
          <tr key={`${s.agent_name}-${s.stage_name}`} style={{ borderBottom: '1px solid var(--border-color)' }}>
            <td style={{ padding: '6px 8px', color: 'var(--text-secondary)' }}>{s.agent_name}</td>
            <td style={{ padding: '6px 8px', color: 'var(--text-primary)' }}>{s.stage_name}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: slaColor(s.p50) }}>{Math.round(s.p50)}ms</td>
            <td style={{ padding: '6px 8px' }}><BarCell value={s.p95} max={maxP95} /></td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: slaColor(s.p99) }}>{Math.round(s.p99)}ms</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: 'var(--text-tertiary)' }}>{s.count}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: s.sla_breach_pct > 0 ? 'var(--accent-red)' : 'var(--text-tertiary)' }}>{s.sla_breach_pct}%</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function hlBudgetColor(value: number, budget: number): string {
  if (value >= budget) return 'var(--accent-red)'
  if (value >= budget * 0.8) return '#f59e0b'
  return 'var(--accent-green)'
}

function HLStageTable({ stages }: { stages: HLLatencyStage[] }) {
  const maxP95 = Math.max(...stages.map((s) => s.p95_ms), 1)
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 11 }}>
      <thead>
        <tr style={{ borderBottom: '1px solid var(--border-color)', color: 'var(--text-tertiary)' }}>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500 }}>Stage</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p50</th>
          <th style={{ textAlign: 'left', padding: '6px 8px', fontWeight: 500, minWidth: 160 }}>p95</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>p99</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>Samples</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>Budget</th>
          <th style={{ textAlign: 'right', padding: '6px 8px', fontWeight: 500 }}>Status</th>
        </tr>
      </thead>
      <tbody>
        {stages.map((s) => (
          <tr key={s.stage_name} style={{ borderBottom: '1px solid var(--border-color)' }}>
            <td style={{ padding: '6px 8px', color: 'var(--text-primary)' }}>{s.stage_name}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: hlBudgetColor(s.p50_ms, s.budget_ms) }}>{Math.round(s.p50_ms)}ms</td>
            <td style={{ padding: '6px 8px' }}><BarCell value={s.p95_ms} max={maxP95} /></td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: hlBudgetColor(s.p99_ms, s.budget_ms) }}>{Math.round(s.p99_ms)}ms</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: 'var(--text-tertiary)' }}>{s.count}</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: 'var(--text-tertiary)' }}>{s.budget_ms}ms</td>
            <td style={{ padding: '6px 8px', textAlign: 'right', color: s.breached ? 'var(--accent-red)' : 'var(--accent-green)', fontWeight: 600 }}>{s.breached ? 'BREACH' : 'OK'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function LatencyView() {
  const [selectedAgent, setSelectedAgent] = useState('all')
  const [activeTab, setActiveTab] = useState<'poly' | 'hl'>('poly')
  const { data: summary, loading: sumLoading, error: sumError } = useLatencySummary(10000)
  const { data: events, loading: evLoading } = useLatencyEvents(
    selectedAgent === 'all' ? undefined : selectedAgent,
    10000,
  )
  const { data: hlSummary, loading: hlLoading, error: hlError } = useHLLatencySummary(10000)

  const cp = summary?.critical_path
  const cpColor = cp ? slaColor(cp.p95) : 'var(--text-tertiary)'

  const tabStyle = (tab: 'poly' | 'hl') => ({
    padding: '6px 16px',
    fontSize: 11,
    fontWeight: 600,
    cursor: 'pointer',
    letterSpacing: 0.5,
    borderBottom: activeTab === tab ? '2px solid var(--accent-green)' : '2px solid transparent',
    color: activeTab === tab ? 'var(--text-primary)' : 'var(--text-tertiary)',
    background: 'none',
    border: 'none',
    borderBottom: activeTab === tab ? '2px solid var(--accent-green)' : '2px solid transparent',
  } as React.CSSProperties)

  return (
    <div style={{ padding: 16, height: 'calc(100vh - 42px)', overflow: 'auto', fontFamily: "'JetBrains Mono', monospace" }}>
      {/* Header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
        <div>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)', letterSpacing: 1 }}>LATENCY OBSERVABILITY</div>
          <div style={{ fontSize: 10, color: 'var(--text-tertiary)', marginTop: 2 }}>SLA: critical path &lt; {SLA_MS}ms</div>
        </div>
      </div>

      {/* Tab bar */}
      <div style={{ display: 'flex', borderBottom: '1px solid var(--border-color)', marginBottom: 16 }}>
        <button style={tabStyle('poly')} onClick={() => setActiveTab('poly')}>POLYMARKET</button>
        <button style={tabStyle('hl')} onClick={() => setActiveTab('hl')}>HL PIPELINE</button>
      </div>

      {activeTab === 'poly' && (
        <>
          {/* Agent filter */}
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginBottom: 16 }}>
            <span style={{ fontSize: 10, color: 'var(--text-tertiary)' }}>Agent filter:</span>
            <select
              value={selectedAgent}
              onChange={(e) => setSelectedAgent(e.target.value)}
              style={{ background: 'var(--bg-tertiary)', color: 'var(--text-primary)', border: '1px solid var(--border-color)', borderRadius: 4, padding: '4px 8px', fontSize: 11 }}
            >
              {AGENTS.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </div>

          {/* Critical Path Summary Card */}
          {cp && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 8, marginBottom: 16 }}>
              {[
                { label: 'CRITICAL PATH p50', value: `${Math.round(cp.p50)}ms`, color: slaColor(cp.p50) },
                { label: 'CRITICAL PATH p95', value: `${Math.round(cp.p95)}ms`, color: cpColor },
                { label: 'CRITICAL PATH p99', value: `${Math.round(cp.p99)}ms`, color: slaColor(cp.p99) },
                { label: 'TOTAL SAMPLES', value: String(summary?.total_events ?? 0), color: 'var(--text-secondary)' },
              ].map(({ label, value, color }) => (
                <div key={label} style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6, padding: '10px 14px' }}>
                  <div style={{ fontSize: 9, color: 'var(--text-tertiary)', letterSpacing: 1, marginBottom: 4 }}>{label}</div>
                  <div style={{ fontSize: 18, fontWeight: 700, color }}>{value}</div>
                </div>
              ))}
            </div>
          )}

          {/* Stage breakdown */}
          <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6, marginBottom: 16 }}>
            <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)', fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: 0.5 }}>
              STAGE BREAKDOWN
            </div>
            <div style={{ padding: 8 }}>
              {sumLoading && <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>Loading...</div>}
              {sumError && <div style={{ color: 'var(--accent-red)', padding: 16, fontSize: 11 }}>{sumError}</div>}
              {summary && summary.stages.length > 0 && <StageTable stages={summary.stages} />}
              {summary && summary.stages.length === 0 && (
                <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>No latency data yet. Start the bot to collect events.</div>
              )}
            </div>
          </div>

          {/* Recent events */}
          <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6 }}>
            <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)', fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: 0.5 }}>
              RECENT EVENTS {evLoading ? '(loading...)' : `(${events?.count ?? 0})`}
            </div>
            <div style={{ padding: 8, maxHeight: 300, overflow: 'auto' }}>
              {events && events.events.slice(-50).reverse().map((e, i) => (
                <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 80px 70px', gap: 8, padding: '4px 8px', borderBottom: '1px solid var(--border-color)', fontSize: 10 }}>
                  <span style={{ color: 'var(--text-tertiary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.cycle_id}</span>
                  <span style={{ color: 'var(--text-secondary)' }}>{e.agent_name}</span>
                  <span style={{ color: 'var(--text-primary)' }}>{e.stage_name}</span>
                  <span style={{ color: slaColor(e.duration_ms), textAlign: 'right' }}>{e.duration_ms}ms</span>
                  <span style={{ color: e.status === 'success' ? 'var(--accent-green)' : 'var(--accent-red)', textAlign: 'right' }}>{e.status}</span>
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      {activeTab === 'hl' && (
        <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 6 }}>
          <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--border-color)', fontSize: 11, fontWeight: 600, color: 'var(--text-secondary)', letterSpacing: 0.5 }}>
            HL PIPELINE STAGE LATENCY
          </div>
          <div style={{ padding: 8 }}>
            {hlLoading && <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>Loading...</div>}
            {hlError && <div style={{ color: 'var(--accent-red)', padding: 16, fontSize: 11 }}>{hlError}</div>}
            {hlSummary && hlSummary.stages.length > 0 && <HLStageTable stages={hlSummary.stages} />}
            {hlSummary && hlSummary.stages.length === 0 && (
              <div style={{ color: 'var(--text-tertiary)', padding: 16, textAlign: 'center', fontSize: 11 }}>No HL latency data yet.</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
