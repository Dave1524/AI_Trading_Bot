import { X } from 'lucide-react'
import type { ReactNode } from 'react'

import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { formatNumber, formatTime, formatSignedR } from './formatters'
import type {
  HLAccountingSource,
  HLDailyPerformanceResponse,
  HLPerformanceTrade,
} from '../../schemas/hyperliquid'

type DailyPerformanceModalProps = {
  open: boolean
  loading: boolean
  error: string | null
  data: HLDailyPerformanceResponse | null
  onClose: () => void
}

export function DailyPerformanceModal({
  open,
  loading,
  error,
  data,
  onClose,
}: DailyPerformanceModalProps) {
  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-[1000] flex items-end justify-center bg-black/65 p-0 backdrop-blur-sm md:items-center md:p-6"
      onClick={onClose}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label="Daily Performance"
        className="max-h-[92vh] w-full overflow-hidden rounded-t-2xl border border-[var(--color-border)] bg-[var(--color-bg)] shadow-2xl md:max-w-3xl md:rounded-xl"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-start justify-between border-b border-[var(--color-border)] px-4 py-3 md:px-5">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">
              Hyperliquid
            </div>
            <h2 className="text-sm font-semibold text-[var(--color-text)]">Daily Performance</h2>
            <div className="mt-1 text-xs text-[var(--color-text-muted)]">
              {data ? `${data.date} · ${data.timezone}` : 'Today'}
            </div>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-label="Close daily performance"
            onClick={onClose}
            className="h-8 w-8 p-0"
          >
            <X className="h-4 w-4" />
          </Button>
        </header>

        <div className="max-h-[calc(92vh-72px)] overflow-y-auto px-4 py-4 md:px-5">
          {loading && !data ? (
            <StateText>Loading performance...</StateText>
          ) : error ? (
            <StateText tone="danger">{error}</StateText>
          ) : data ? (
            <PerformanceBody data={data} />
          ) : (
            <StateText>No closed trades for this Amsterdam day.</StateText>
          )}
        </div>
      </section>
    </div>
  )
}

function PerformanceBody({ data }: { data: HLDailyPerformanceResponse }) {
  const tone = data.summary.netPnlUsd > 0 ? 'success' : data.summary.netPnlUsd < 0 ? 'danger' : 'neutral'
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-[1.2fr_2fr]">
        <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">
              Net Day PnL
            </span>
            <SourceBadge source={data.summary.source} />
          </div>
          <div className={`mt-3 font-mono text-3xl font-semibold ${toneClass(tone)}`}>
            {formatSignedUsd(data.summary.netPnlUsd)}
          </div>
          <div className="mt-2 text-xs text-[var(--color-text-muted)]">
            {data.summary.trades} trades · {data.summary.wins}W / {data.summary.losses}L
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <Metric label="Gross" value={formatSignedUsd(data.summary.grossPnlUsd)} />
          <Metric label="Fees" value={`$${formatNumber(data.summary.totalFeesUsd, 2)}`} />
          <Metric label="Builder" value={`$${formatNumber(data.summary.builderFeesUsd, 2)}`} />
          <Metric label="Funding" value={formatSignedUsd(data.summary.fundingUsd)} />
        </div>
      </div>

      {data.trades.length === 0 ? (
        <StateText>No closed trades for this Amsterdam day.</StateText>
      ) : (
        <div className="max-h-[44vh] overflow-auto rounded-lg border border-[var(--color-border)]">
          <table className="min-w-full border-separate border-spacing-0 text-left text-xs">
            <thead className="sticky top-0 z-10 bg-[var(--color-surface-2)] text-[var(--color-text-faint)]">
              <tr>
                <Th>Trade</Th>
                <Th>Leg</Th>
                <Th>Time</Th>
                <Th>Price</Th>
                <Th>Size</Th>
                <Th>Net</Th>
                <Th>Fees</Th>
                <Th>R</Th>
                <Th>Source</Th>
              </tr>
            </thead>
            <tbody>
              {data.trades.flatMap((trade) => renderTradeRows(trade))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function renderTradeRows(trade: HLPerformanceTrade) {
  return trade.legs.map((leg, index) => (
    <tr key={`${trade.tradeId}-${leg.kind}-${leg.ts}`} className="border-b border-[var(--color-border)]">
      <Td>{index === 0 ? <TradeCell trade={trade} /> : null}</Td>
      <Td>
        <span className="font-semibold text-[var(--color-text)]">{leg.label}</span>
      </Td>
      <Td>{formatTime(leg.ts)}</Td>
      <Td>{leg.px == null ? '—' : `$${formatNumber(leg.px, 2)}`}</Td>
      <Td>{leg.size == null ? '—' : formatNumber(leg.size, 4)}</Td>
      <Td>
        <span className={`font-mono font-semibold ${toneClass(leg.netPnlUsd > 0 ? 'success' : leg.netPnlUsd < 0 ? 'danger' : 'neutral')}`}>
          {formatSignedUsd(leg.netPnlUsd)}
        </span>
      </Td>
      <Td>${formatNumber(leg.feeUsd, 2)}</Td>
      <Td>{index === trade.legs.length - 1 ? formatSignedR(trade.realizedR) : '—'}</Td>
      <Td><SourceBadge source={leg.source} /></Td>
    </tr>
  ))
}

function TradeCell({ trade }: { trade: HLPerformanceTrade }) {
  return (
    <div>
      <div className="font-mono font-semibold text-[var(--color-text)]">{trade.tradeId}</div>
      <div className="mt-0.5 text-[10px] uppercase tracking-[0.12em] text-[var(--color-text-faint)]">
        {trade.symbol} · {trade.side} · {trade.exitReason ?? trade.status}
      </div>
    </div>
  )
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/55 px-3 py-2">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">{label}</div>
      <div className="mt-2 font-mono text-sm font-semibold text-[var(--color-text)]">{value}</div>
    </div>
  )
}

function SourceBadge({ source }: { source: HLAccountingSource }) {
  const label = source === 'exchange' ? 'Exchange' : source === 'mixed' ? 'Mixed' : 'Estimated'
  const variant = source === 'exchange' ? 'live' : source === 'mixed' ? 'warning' : 'neutral'
  return <Badge variant={variant}>{label}</Badge>
}

function StateText({ children, tone = 'neutral' }: { children: string; tone?: 'neutral' | 'danger' }) {
  return (
    <div className={`rounded-lg border border-dashed border-[var(--color-border)] px-4 py-8 text-center text-sm ${tone === 'danger' ? 'text-[var(--color-danger)]' : 'text-[var(--color-text-muted)]'}`}>
      {children}
    </div>
  )
}

function Th({ children }: { children: string }) {
  return <th className="border-b border-[var(--color-border)] px-3 py-2 font-semibold uppercase tracking-[0.12em]">{children}</th>
}

function Td({ children }: { children: ReactNode }) {
  return <td className="border-b border-[var(--color-border)] px-3 py-2 align-top text-[var(--color-text-muted)]">{children}</td>
}

function formatSignedUsd(value: number) {
  return `${value >= 0 ? '+' : '-'}$${formatNumber(Math.abs(value), 2)}`
}

function toneClass(tone: 'success' | 'danger' | 'neutral') {
  if (tone === 'success') return 'text-[var(--color-success)]'
  if (tone === 'danger') return 'text-[var(--color-danger)]'
  return 'text-[var(--color-text)]'
}
