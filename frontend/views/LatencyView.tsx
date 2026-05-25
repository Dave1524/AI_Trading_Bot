import { useState } from 'react'
import { Card, CardContent } from '../components/ui/card'
import { PanelHeader } from '../components/ui/panel-header'
import { PillTabs } from '../components/ui/pill-tabs'
import { StatTile } from '../components/hyperliquid/StatTile'
import { useLatencySummary, useLatencyEvents, useHLLatencySummary } from '../hooks/useLatency'
import type { HLLatencyStage, LatencyStageStats } from '../types'

const AGENTS = ['all', 'pipeline_agent', 'ta_agent', 'risk_agent', 'executor_agent', 'narrative_agent', 'learner_agent']
const SLA_MS = 500

type LatencyTab = 'poly' | 'hl'

const TAB_OPTIONS: ReadonlyArray<{ value: LatencyTab; label: string }> = [
  { value: 'poly', label: 'Polymarket' },
  { value: 'hl', label: 'HL Pipeline' },
]

function slaColor(ms: number): string {
  if (ms >= SLA_MS) return 'var(--color-danger)'
  if (ms >= SLA_MS * 0.8) return 'var(--color-warning)'
  return 'var(--color-success)'
}

function hlBudgetColor(value: number, budget: number): string {
  if (value >= budget) return 'var(--color-danger)'
  if (value >= budget * 0.8) return 'var(--color-warning)'
  return 'var(--color-success)'
}

function slaTone(ms: number): 'success' | 'danger' | 'accent' {
  if (ms >= SLA_MS) return 'danger'
  if (ms >= SLA_MS * 0.8) return 'accent'
  return 'success'
}

function BarCell({ value, max }: { value: number; max: number }) {
  const pct = max > 0 ? Math.min((value / max) * 100, 100) : 0
  return (
    <div className="flex items-center gap-2">
      <div className="h-1 flex-1 overflow-hidden rounded bg-[var(--color-surface-2)]">
        <div style={{ width: `${pct}%`, background: slaColor(value) }} className="h-full rounded" />
      </div>
      <span style={{ color: slaColor(value), minWidth: 40 }} className="text-right">{Math.round(value)}ms</span>
    </div>
  )
}

function StageTable({ stages }: { stages: LatencyStageStats[] }) {
  const maxP95 = Math.max(...stages.map((s) => s.p95), 1)
  return (
    <table className="w-full border-collapse text-[11px]">
      <thead>
        <tr className="border-b border-[var(--color-border)] text-[var(--color-text-faint)]">
          <th className="px-2 py-1.5 text-left font-medium">Agent</th>
          <th className="px-2 py-1.5 text-left font-medium">Stage</th>
          <th className="px-2 py-1.5 text-right font-medium">p50</th>
          <th className="min-w-[160px] px-2 py-1.5 text-left font-medium">p95</th>
          <th className="px-2 py-1.5 text-right font-medium">p99</th>
          <th className="px-2 py-1.5 text-right font-medium">Samples</th>
          <th className="px-2 py-1.5 text-right font-medium">SLA Breach%</th>
        </tr>
      </thead>
      <tbody>
        {stages.map((s) => (
          <tr key={`${s.agent_name}-${s.stage_name}`} className="border-b border-[var(--color-border)]">
            <td className="px-2 py-1.5 text-[var(--color-text-muted)]">{s.agent_name}</td>
            <td className="px-2 py-1.5 text-[var(--color-text)]">{s.stage_name}</td>
            <td className="px-2 py-1.5 text-right" style={{ color: slaColor(s.p50) }}>{Math.round(s.p50)}ms</td>
            <td className="px-2 py-1.5"><BarCell value={s.p95} max={maxP95} /></td>
            <td className="px-2 py-1.5 text-right" style={{ color: slaColor(s.p99) }}>{Math.round(s.p99)}ms</td>
            <td className="px-2 py-1.5 text-right text-[var(--color-text-faint)]">{s.count}</td>
            <td
              className="px-2 py-1.5 text-right"
              style={{ color: s.sla_breach_pct > 0 ? 'var(--color-danger)' : 'var(--color-text-faint)' }}
            >
              {s.sla_breach_pct}%
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function HLStageTable({ stages }: { stages: HLLatencyStage[] }) {
  const maxP95 = Math.max(...stages.map((s) => s.p95_ms), 1)
  return (
    <table className="w-full border-collapse text-[11px]">
      <thead>
        <tr className="border-b border-[var(--color-border)] text-[var(--color-text-faint)]">
          <th className="px-2 py-1.5 text-left font-medium">Stage</th>
          <th className="px-2 py-1.5 text-right font-medium">p50</th>
          <th className="min-w-[160px] px-2 py-1.5 text-left font-medium">p95</th>
          <th className="px-2 py-1.5 text-right font-medium">p99</th>
          <th className="px-2 py-1.5 text-right font-medium">Samples</th>
          <th className="px-2 py-1.5 text-right font-medium">Budget</th>
          <th className="px-2 py-1.5 text-right font-medium">Status</th>
        </tr>
      </thead>
      <tbody>
        {stages.map((s) => (
          <tr key={s.stage_name} className="border-b border-[var(--color-border)]">
            <td className="px-2 py-1.5 text-[var(--color-text)]">{s.stage_name}</td>
            <td className="px-2 py-1.5 text-right" style={{ color: hlBudgetColor(s.p50_ms, s.budget_ms) }}>
              {Math.round(s.p50_ms)}ms
            </td>
            <td className="px-2 py-1.5"><BarCell value={s.p95_ms} max={maxP95} /></td>
            <td className="px-2 py-1.5 text-right" style={{ color: hlBudgetColor(s.p99_ms, s.budget_ms) }}>
              {Math.round(s.p99_ms)}ms
            </td>
            <td className="px-2 py-1.5 text-right text-[var(--color-text-faint)]">{s.count}</td>
            <td className="px-2 py-1.5 text-right text-[var(--color-text-faint)]">{s.budget_ms}ms</td>
            <td
              className="px-2 py-1.5 text-right font-semibold"
              style={{ color: s.breached ? 'var(--color-danger)' : 'var(--color-success)' }}
            >
              {s.breached ? 'BREACH' : 'OK'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function LatencyView() {
  const [selectedAgent, setSelectedAgent] = useState('all')
  const [activeTab, setActiveTab] = useState<LatencyTab>('poly')
  const { data: summary, loading: sumLoading, error: sumError } = useLatencySummary(10000)
  const { data: events, loading: evLoading } = useLatencyEvents(
    selectedAgent === 'all' ? undefined : selectedAgent,
    10000,
  )
  const { data: hlSummary, loading: hlLoading, error: hlError } = useHLLatencySummary(10000)

  const cp = summary?.critical_path

  return (
    <div className="h-[calc(100vh-42px)] overflow-auto p-4 font-mono">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <div className="text-[13px] font-bold tracking-wider text-[var(--color-text)]">LATENCY OBSERVABILITY</div>
          <div className="mt-0.5 text-[10px] text-[var(--color-text-faint)]">SLA: critical path &lt; {SLA_MS}ms</div>
        </div>
      </div>

      <div className="mb-4 border-b border-[var(--color-border)] pb-2">
        <PillTabs<LatencyTab> value={activeTab} onChange={setActiveTab} options={TAB_OPTIONS} />
      </div>

      {activeTab === 'poly' && (
        <>
          <div className="mb-4 flex items-center gap-2">
            <span className="text-[10px] text-[var(--color-text-faint)]">Agent filter:</span>
            <select
              value={selectedAgent}
              onChange={(e) => setSelectedAgent(e.target.value)}
              className="rounded border border-[var(--color-border)] bg-[var(--color-surface-2)] px-2 py-1 text-[11px] text-[var(--color-text)]"
            >
              {AGENTS.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </div>

          {cp && (
            <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <StatTile label="Critical Path p50" value={`${Math.round(cp.p50)}ms`} tone={slaTone(cp.p50)} />
              <StatTile label="Critical Path p95" value={`${Math.round(cp.p95)}ms`} tone={slaTone(cp.p95)} />
              <StatTile label="Critical Path p99" value={`${Math.round(cp.p99)}ms`} tone={slaTone(cp.p99)} />
              <StatTile label="Total Samples" value={String(summary?.total_events ?? 0)} />
            </div>
          )}

          <Card className="mb-4">
            <PanelHeader title="Stage Breakdown" />
            <CardContent className="p-2">
              {sumLoading && <CenteredMessage text="Loading..." />}
              {sumError && <CenteredMessage text={sumError} tone="danger" />}
              {summary && summary.stages.length > 0 && <StageTable stages={summary.stages} />}
              {summary && summary.stages.length === 0 && (
                <CenteredMessage text="No latency data yet. Start the bot to collect events." />
              )}
            </CardContent>
          </Card>

          <Card>
            <PanelHeader
              title="Recent Events"
              right={
                <span className="text-[10px] text-[var(--color-text-faint)]">
                  {evLoading ? '(loading…)' : `${events?.count ?? 0} events`}
                </span>
              }
            />
            <CardContent className="max-h-[300px] overflow-auto p-2">
              {events && events.events.slice(-50).reverse().map((e, i) => (
                <div
                  key={i}
                  className="grid gap-2 border-b border-[var(--color-border)] px-2 py-1 text-[10px]"
                  style={{ gridTemplateColumns: '1fr 1fr 1fr 80px 70px' }}
                >
                  <span className="overflow-hidden text-ellipsis whitespace-nowrap text-[var(--color-text-faint)]">{e.cycle_id}</span>
                  <span className="text-[var(--color-text-muted)]">{e.agent_name}</span>
                  <span className="text-[var(--color-text)]">{e.stage_name}</span>
                  <span className="text-right" style={{ color: slaColor(e.duration_ms) }}>{e.duration_ms}ms</span>
                  <span
                    className="text-right"
                    style={{ color: e.status === 'success' ? 'var(--color-success)' : 'var(--color-danger)' }}
                  >
                    {e.status}
                  </span>
                </div>
              ))}
            </CardContent>
          </Card>
        </>
      )}

      {activeTab === 'hl' && (
        <Card>
          <PanelHeader title="HL Pipeline Stage Latency" />
          <CardContent className="p-2">
            {hlLoading && <CenteredMessage text="Loading..." />}
            {hlError && <CenteredMessage text={hlError} tone="danger" />}
            {hlSummary && hlSummary.stages.length > 0 && <HLStageTable stages={hlSummary.stages} />}
            {hlSummary && hlSummary.stages.length === 0 && (
              <CenteredMessage text="No HL latency data yet." />
            )}
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function CenteredMessage({ text, tone = 'neutral' }: { text: string; tone?: 'neutral' | 'danger' }) {
  const color = tone === 'danger' ? 'text-[var(--color-danger)]' : 'text-[var(--color-text-faint)]'
  return <div className={`p-4 text-center text-[11px] ${color}`}>{text}</div>
}
