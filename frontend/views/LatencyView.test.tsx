import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as latencyHooks from '../hooks/useLatency'
import type {
  HLLatencySummaryResponse,
  LatencyEventsResponse,
  LatencySummaryResponse,
} from '../types'
import { LatencyView } from './LatencyView'

vi.mock('../hooks/useLatency', () => ({
  useLatencySummary: vi.fn(),
  useLatencyEvents: vi.fn(),
  useHLLatencySummary: vi.fn(),
}))

type FetchState<T> = { data: T | null; error: string | null; loading: boolean }

function _ok<T>(data: T): FetchState<T> {
  return { data, error: null, loading: false }
}

const _summary: LatencySummaryResponse = {
  critical_path: { p50: 120, p95: 480, p99: 640, min: 40, max: 700, count: 42, sla_ms: 500 },
  total_events: 42,
  stages: [
    {
      agent_name: 'ta_agent',
      stage_name: 'compute',
      p50: 90,
      p95: 410, // 0.8 * 500 = 400 → warning band
      p99: 520, // ≥ 500 → danger band
      min: 30,
      max: 600,
      count: 20,
      sla_breach_pct: 12,
    },
    {
      agent_name: 'risk_agent',
      stage_name: 'approve',
      p50: 20,
      p95: 60,
      p99: 90,
      min: 5,
      max: 120,
      count: 22,
      sla_breach_pct: 0,
    },
  ],
}

const _events: LatencyEventsResponse = {
  count: 1,
  events: [
    {
      cycle_id: 'cycle-7',
      agent_name: 'executor_agent',
      stage_name: 'submit',
      start_ms: 0,
      end_ms: 530,
      duration_ms: 530,
      status: 'failure',
      error_msg: 'timeout',
      metadata: {},
    },
  ],
}

const _hlSummary: HLLatencySummaryResponse = {
  breached_stages: ['ingest'],
  stages: [
    {
      stage_name: 'ingest',
      p50_ms: 12,
      p95_ms: 60,
      p99_ms: 110,
      max_ms: 140,
      count: 99,
      budget_ms: 50,
      breached: true,
    },
  ],
}

function _stubHooks(opts: {
  summary?: FetchState<LatencySummaryResponse>
  events?: FetchState<LatencyEventsResponse>
  hl?: FetchState<HLLatencySummaryResponse>
} = {}) {
  vi.mocked(latencyHooks.useLatencySummary).mockReturnValue(opts.summary ?? _ok(_summary))
  vi.mocked(latencyHooks.useLatencyEvents).mockReturnValue(opts.events ?? _ok(_events))
  vi.mocked(latencyHooks.useHLLatencySummary).mockReturnValue(opts.hl ?? _ok(_hlSummary))
}

describe('LatencyView', () => {
  beforeEach(() => {
    vi.mocked(latencyHooks.useLatencySummary).mockReset()
    vi.mocked(latencyHooks.useLatencyEvents).mockReset()
    vi.mocked(latencyHooks.useHLLatencySummary).mockReset()
  })

  it('renders the Polymarket tab by default with critical-path tiles', () => {
    _stubHooks()
    render(<LatencyView />)

    expect(screen.getByText('LATENCY OBSERVABILITY')).toBeInTheDocument()
    expect(screen.getByText('Critical Path p50')).toBeInTheDocument()
    expect(screen.getByText('120ms')).toBeInTheDocument() // p50 rounded
    expect(screen.getByText('480ms')).toBeInTheDocument() // p95
    expect(screen.getByText('640ms')).toBeInTheDocument() // p99
    expect(screen.getByText('Total Samples')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
  })

  it('renders a stage row per summary stage with rounded percentiles and breach %', () => {
    _stubHooks()
    render(<LatencyView />)

    expect(screen.getByText('compute')).toBeInTheDocument()
    expect(screen.getByText('approve')).toBeInTheDocument()
    // p95 of the compute stage rendered inside the bar cell
    expect(screen.getByText('410ms')).toBeInTheDocument()
    // SLA breach percentages
    expect(screen.getByText('12%')).toBeInTheDocument()
    expect(screen.getByText('0%')).toBeInTheDocument()
  })

  it('renders recent events newest-first with status and duration', () => {
    _stubHooks()
    render(<LatencyView />)

    expect(screen.getByText('cycle-7')).toBeInTheDocument()
    expect(screen.getAllByText('executor_agent').length).toBeGreaterThan(0)
    expect(screen.getByText('submit')).toBeInTheDocument()
    expect(screen.getByText('530ms')).toBeInTheDocument()
    expect(screen.getByText('failure')).toBeInTheDocument()
    expect(screen.getByText('1 events')).toBeInTheDocument()
  })

  it('passes the chosen agent filter to useLatencyEvents (undefined for "all")', () => {
    _stubHooks()
    render(<LatencyView />)

    // Initial render: "all" maps to undefined.
    expect(latencyHooks.useLatencyEvents).toHaveBeenLastCalledWith(undefined, 10000)

    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'risk_agent' } })

    expect(latencyHooks.useLatencyEvents).toHaveBeenLastCalledWith('risk_agent', 10000)
  })

  it('shows a loading indicator while the summary is loading', () => {
    _stubHooks({ summary: { data: null, error: null, loading: true } })
    render(<LatencyView />)

    expect(screen.getByText('Loading...')).toBeInTheDocument()
  })

  it('shows the summary error message when the summary fetch fails', () => {
    _stubHooks({ summary: { data: null, error: 'summary boom', loading: false } })
    render(<LatencyView />)

    expect(screen.getByText('summary boom')).toBeInTheDocument()
  })

  it('shows an empty-state message when there are no stages', () => {
    _stubHooks({
      summary: _ok({ ..._summary, stages: [] }),
    })
    render(<LatencyView />)

    expect(screen.getByText(/No latency data yet/i)).toBeInTheDocument()
  })

  it('switches to the HL tab and renders HL stage rows with budget + breach status', () => {
    _stubHooks()
    render(<LatencyView />)

    fireEvent.click(screen.getByRole('button', { name: /hl pipeline/i }))

    expect(screen.getByText('HL Pipeline Stage Latency')).toBeInTheDocument()
    expect(screen.getByText('ingest')).toBeInTheDocument()
    expect(screen.getByText('50ms')).toBeInTheDocument() // budget
    expect(screen.getByText('BREACH')).toBeInTheDocument()
    // Polymarket-only content is hidden once we leave that tab.
    expect(screen.queryByText('Critical Path p50')).not.toBeInTheDocument()
  })

  it('shows the HL empty state when there are no HL stages', () => {
    _stubHooks({ hl: _ok({ breached_stages: [], stages: [] }) })
    render(<LatencyView />)

    fireEvent.click(screen.getByRole('button', { name: /hl pipeline/i }))

    expect(screen.getByText(/No HL latency data yet/i)).toBeInTheDocument()
  })

  it('renders an OK status for HL stages within budget', () => {
    _stubHooks({
      hl: _ok({
        breached_stages: [],
        stages: [{ ..._hlSummary.stages[0], stage_name: 'route', breached: false }],
      }),
    })
    render(<LatencyView />)

    fireEvent.click(screen.getByRole('button', { name: /hl pipeline/i }))

    const row = screen.getByText('route').closest('tr')
    expect(row).not.toBeNull()
    expect(within(row as HTMLElement).getByText('OK')).toBeInTheDocument()
  })
})
