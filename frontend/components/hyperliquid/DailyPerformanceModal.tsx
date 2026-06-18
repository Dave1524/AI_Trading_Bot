import { X } from 'lucide-react'
import type { ReactNode } from 'react'

import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { formatNumber, formatSignedR, formatTime } from './formatters'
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
        className="max-h-[92vh] w-full overflow-hidden rounded-t-2xl border border-[var(--color-border-strong)] bg-[var(--color-bg)] shadow-2xl md:w-[calc(100vw-3rem)] md:rounded-xl lg:max-w-[1180px]"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-start justify-between border-b border-[var(--color-border)] bg-[var(--color-surface)]/45 px-4 py-4 md:px-7">
          <div>
            <h2 className="text-lg font-bold text-[var(--color-text)]">Daily Performance</h2>
            <div className="mt-1 text-xs text-[var(--color-text-muted)]">
              {data ? `Amsterdam day · ${data.date}` : 'Amsterdam day'}
            </div>
          </div>
          <div className="flex items-center gap-3">
            {data ? <SourceBadge source={data.summary.source} /> : null}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-label="Close daily performance"
              onClick={onClose}
              className="h-8 w-8 rounded-lg p-0"
            >
              <X className="h-4 w-4" />
            </Button>
          </div>
        </header>

        <div className="max-h-[calc(92vh-82px)] overflow-y-auto px-4 py-4 md:px-6">
          {loading && !data ? (
            <LoadingState />
          ) : error ? (
            <ErrorState message={error} />
          ) : data ? (
            <PerformanceBody data={data} />
          ) : (
            <EmptyState />
          )}
        </div>
      </section>
    </div>
  )
}

function PerformanceBody({ data }: { data: HLDailyPerformanceResponse }) {
  const tone =
    data.summary.netPnlUsd > 0 ? 'success' : data.summary.netPnlUsd < 0 ? 'danger' : 'neutral'

  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-4">
        <SummaryMetric
          label="Net PnL"
          value={formatSignedUsd(data.summary.netPnlUsd)}
          detail={`gross ${formatSignedUsd(data.summary.grossPnlUsd)} after costs`}
          tone={tone}
        />
        <SummaryMetric
          label="Fees"
          value={formatFeeUsd(data.summary.totalFeesUsd)}
          detail={`trade ${formatFeeUsd(data.summary.totalFeesUsd)} · builder ${formatFeeUsd(data.summary.builderFeesUsd)}`}
        />
        <SummaryMetric
          label="Funding"
          value={formatSignedUsd(data.summary.fundingUsd)}
          detail={data.summary.fundingUsd === 0 ? 'no funding events yet' : 'included in net PnL'}
        />
        <SummaryMetric
          label="Trades"
          value={`${data.summary.wins} / ${data.summary.trades}`}
          detail={tradesDetail(data.summary)}
        />
      </div>

      {data.trades.length === 0 ? (
        <EmptyState />
      ) : (
        <div
          data-testid="daily-performance-table-wrap"
          className="max-h-[46vh] overflow-y-auto overflow-x-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-2)]/65"
        >
          <div className="sticky top-0 z-20 border-b border-[var(--color-border)] bg-[var(--color-surface-2)] px-3 py-3 text-[10px] font-bold uppercase tracking-[0.16em] text-[var(--color-accent)]">
            Trade legs
          </div>
          <table className="w-full table-fixed border-separate border-spacing-0 text-left text-[11px]">
            <colgroup>
              <col className="w-[8.5%]" />
              <col className="w-[20%]" />
              <col className="w-[8%]" />
              <col className="w-[8%]" />
              <col className="w-[11.5%]" />
              <col className="w-[9%]" />
              <col className="w-[8%]" />
              <col className="w-[9%]" />
              <col className="w-[6%]" />
              <col className="w-[12%]" />
            </colgroup>
            <thead className="sticky top-[41px] z-10 bg-[var(--color-surface-2)] text-[var(--color-text-faint)]">
              <tr>
                <Th>Time</Th>
                <Th>Symbol</Th>
                <Th>Leg</Th>
                <Th>Size</Th>
                <Th>Price</Th>
                <Th>Gross</Th>
                <Th>Fee</Th>
                <Th>Net</Th>
                <Th>R</Th>
                <Th>Source</Th>
              </tr>
            </thead>
            <tbody>
              {[...data.trades]
                .sort((a, b) => (b.entryTs ?? 0) - (a.entryTs ?? 0))
                .flatMap((trade) => renderTradeRows(trade))}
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
      <Td>{formatTime(leg.ts)}</Td>
      <Td>{index === 0 ? <TradeCell trade={trade} /> : <span className="text-[var(--color-text-faint)]">{trade.symbol}</span>}</Td>
      <Td>
        <span className="font-semibold text-[var(--color-text)]">{leg.label}</span>
      </Td>
      <Td>{leg.size == null ? '—' : formatNumber(leg.size, 4)}</Td>
      <Td>{leg.px == null ? '—' : `$${formatNumber(leg.px, 2)}`}</Td>
      <Td>
        <span className={`font-mono ${toneClass(leg.grossPnlUsd > 0 ? 'success' : leg.grossPnlUsd < 0 ? 'danger' : 'neutral')}`}>
          {leg.grossPnlUsd === 0 ? '—' : formatSignedUsd(leg.grossPnlUsd)}
        </span>
      </Td>
      <Td>
        <span className="font-mono text-[var(--color-text-muted)]">{formatFeeUsd(leg.feeUsd)}</span>
      </Td>
      <Td>
        <span className={`font-mono font-semibold ${toneClass(leg.netPnlUsd > 0 ? 'success' : leg.netPnlUsd < 0 ? 'danger' : 'neutral')}`}>
          {formatSignedUsd(leg.netPnlUsd)}
        </span>
      </Td>
      <Td>
        {leg.kind === 'exit' ? (
          <span className="font-mono">{formatSignedR(trade.realizedR)}</span>
        ) : (
          '—'
        )}
      </Td>
      <Td><SourceBadge source={leg.source} /></Td>
    </tr>
  ))
}

function TradeCell({ trade }: { trade: HLPerformanceTrade }) {
  return (
    <div className="min-w-0">
      <div className="truncate font-mono font-semibold text-[var(--color-text)]" title={trade.tradeId}>
        {trade.tradeId}
      </div>
      <div className="mt-0.5 truncate text-[10px] uppercase tracking-[0.12em] text-[var(--color-text-faint)]">
        {trade.symbol} · {trade.side} · {trade.exitReason ?? trade.status}
      </div>
    </div>
  )
}

function SummaryMetric({
  label,
  value,
  detail,
  tone = 'neutral',
}: {
  label: string
  value: string
  detail: string
  tone?: 'success' | 'danger' | 'neutral'
}) {
  return (
    <div className="min-h-20 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-3.5 py-3">
      <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">{label}</div>
      <div className={`mt-2 font-mono text-lg font-semibold ${toneClass(tone)}`}>{value}</div>
      <div className="mt-1 text-[10px] leading-4 text-[var(--color-text-muted)]">{detail}</div>
    </div>
  )
}

function SourceBadge({ source }: { source: HLAccountingSource }) {
  const label = source === 'exchange' ? 'Exchange' : source === 'mixed' ? 'Mixed' : 'Estimated'
  const variant = source === 'exchange' ? 'live' : source === 'mixed' ? 'warning' : 'neutral'
  return <Badge variant={variant}>{label}</Badge>
}

function LoadingState() {
  return (
    <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-4 py-5">
      <div className="text-sm font-semibold text-[var(--color-text)]">Loading performance...</div>
      <div className="mt-5 space-y-3">
        <div className="h-3 w-40 animate-pulse rounded-full bg-[var(--color-surface-2)]" />
        <div className="h-3 w-full animate-pulse rounded-full bg-[var(--color-surface-2)]" />
        <div className="h-3 w-4/5 animate-pulse rounded-full bg-[var(--color-surface-2)]" />
      </div>
    </div>
  )
}

function EmptyState() {
  return (
    <div className="rounded-lg border border-dashed border-[var(--color-border)] bg-[var(--color-surface)]/45 px-4 py-10 text-center">
      <div className="text-sm font-semibold text-[var(--color-text)]">No day trades yet</div>
      <div className="mt-2 text-xs text-[var(--color-text-muted)]">
        No closed trades for this Amsterdam day. Entry, TP, stop, fee, and funding rows appear here after events arrive.
      </div>
    </div>
  )
}

function ErrorState({ message }: { message: string }) {
  return (
    <div className="rounded-lg border border-[var(--color-danger)]/25 bg-[var(--color-danger)]/10 px-4 py-6 text-sm text-[var(--color-danger)]">
      <div className="font-semibold">Daily performance unavailable</div>
      <div className="mt-2 text-xs">{message}</div>
    </div>
  )
}

function Th({ children }: { children: string }) {
  return <th className="truncate border-b border-[var(--color-border)] px-2.5 py-2 font-semibold uppercase tracking-[0.12em]">{children}</th>
}

function Td({ children }: { children: ReactNode }) {
  return <td className="max-w-0 truncate border-b border-[var(--color-border)] px-2.5 py-2 align-top text-[var(--color-text-muted)]">{children}</td>
}

function tradesDetail(summary: HLDailyPerformanceResponse['summary']) {
  const parts = [
    `${summary.wins}W / ${summary.losses}L net`,
    `${summary.grossWins}W / ${summary.grossLosses}L gross`,
  ]
  if (summary.openTrades > 0) parts.push(`${summary.openTrades} open`)
  if (summary.incompleteTrades > 0) parts.push(`${summary.incompleteTrades} no exit data`)
  return parts.join(' · ')
}

function formatSignedUsd(value: number) {
  return `${value >= 0 ? '+' : '-'}$${formatNumber(Math.abs(value), 2)}`
}

function formatFeeUsd(value: number) {
  if (value === 0) return '$0.00'
  return `${value > 0 ? '-' : '+'}$${formatNumber(Math.abs(value), 2)}`
}

function toneClass(tone: 'success' | 'danger' | 'neutral') {
  if (tone === 'success') return 'text-[var(--color-success)]'
  if (tone === 'danger') return 'text-[var(--color-danger)]'
  return 'text-[var(--color-text)]'
}
