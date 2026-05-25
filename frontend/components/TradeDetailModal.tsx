import type { ReactNode } from 'react'
import { useTradeContext } from '../hooks/useTradeContext'
import { Badge } from './ui/badge'
import { Card } from './ui/card'
import { PanelHeader } from './ui/panel-header'
import { SectionLabel } from './ui/section-label'
import { formatDisplayTimeFromSec } from '../lib/displayTimezone'
import { pnlTone } from '../lib/pnlTone'
import { formatSignedPct } from '../lib/signedFormatters'
import type { Trade, TradeEvent } from '../types'

type TradeDetailData = Trade | TradeEvent

interface TradeDetailModalProps {
  trade: TradeDetailData
  onClose: () => void
}

export function TradeDetailModal({ trade, onClose }: TradeDetailModalProps) {
  const ctx = useTradeContext(trade.trade_id)
  const marketId = trade.market_id || '—'
  const direction = trade.direction || '—'
  const outcome = trade.outcome || '—'
  const pnlPct = Number(trade.pnl_pct || 0)
  const size = Number(trade.size || 0)
  const setupId = trade.setup_id || 'unknown'
  const exitReason = trade.exit_reason_code || '—'
  const expectedBps = Number(trade.expected_cost_bps || 0)
  const realizedBps = Number(trade.realized_cost_bps || 0)
  const gasUsd = Number(trade.gas_usd || 0)
  const llmUsd = Number(trade.llm_usd || 0)
  const tsPlaced = trade.timestamp_placed
  const tsFill = trade.timestamp_fill

  const placedTime = formatDisplayTimeFromSec(tsPlaced)
  const fillTime = formatDisplayTimeFromSec(tsFill)
  const latency = tsPlaced && tsFill ? `${((tsFill - tsPlaced) * 1000).toFixed(0)}ms` : '—'

  const isWin = outcome === 'win'
  const isYes = direction.includes('YES')
  const outcomeTone = pnlTone(pnlPct)

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/70"
    >
      <Card
        onClick={(e) => e.stopPropagation()}
        className="max-h-[80vh] w-[420px] overflow-y-auto shadow-2xl"
      >
        <PanelHeader
          title="Trade Detail"
          right={
            <button
              type="button"
              onClick={onClose}
              aria-label="Close trade detail"
              className="cursor-pointer border-none bg-transparent px-1 text-base text-[var(--color-text-faint)]"
            >
              ×
            </button>
          }
        />

        <div className="p-4">
          <div className="mb-4 text-center">
            <div className="mb-1.5 text-[13px] font-semibold text-[var(--color-text)]">{marketId}</div>
            <div className="flex items-center justify-center gap-3">
              <Badge variant={isYes ? 'success' : 'danger'}>{direction}</Badge>
              <span className="text-[var(--color-text-faint)]">→</span>
              <Badge variant={outcomeTone}>
                {isWin ? 'WIN' : 'LOSS'} {formatSignedPct(pnlPct * 100)}
              </Badge>
            </div>
          </div>

          <DetailSection title="Timing">
            <Row label="Placed" value={placedTime} />
            <Row label="Filled" value={fillTime} />
            <Row label="Latency" value={latency} />
            <Row label="Exit" value={exitReason} />
          </DetailSection>

          <DetailSection title="Position">
            <Row label="Size" value={`$${size.toFixed(2)}`} />
          </DetailSection>

          <DetailSection title="Edge & Costs">
            <Row label="Setup" value={setupId} />
            <Row label="Expected" value={`${expectedBps.toFixed(1)} bps`} />
            <Row label="Realized" value={`${realizedBps.toFixed(1)} bps`} />
            <Row label="Gas" value={`$${gasUsd.toFixed(4)}`} />
            <Row label="LLM" value={`$${llmUsd.toFixed(4)}`} />
          </DetailSection>

          <DetailSection title="Decision Context">
            {ctx.loading ? (
              <Row label="" value="Loading context..." />
            ) : ctx.error || !ctx.data ? (
              <Row label="" value="Context not available for this trade." />
            ) : (
              <>
                <Row
                  label="Hypotheses"
                  value={ctx.data.hypothesis_ids.length > 0 ? ctx.data.hypothesis_ids.join(', ') : 'none'}
                />
                <Row
                  label="Narrative bias"
                  value={ctx.data.narrative_bias !== null ? ctx.data.narrative_bias.toFixed(2) : 'n/a'}
                />
                {ctx.data.learner_weights ? (
                  Object.entries(ctx.data.learner_weights).map(([key, val]) => (
                    <Row key={key} label={`Weight: ${key}`} value={val.toFixed(3)} />
                  ))
                ) : (
                  <Row label="Learner weights" value="n/a" />
                )}
              </>
            )}
          </DetailSection>
        </div>
      </Card>
    </div>
  )
}

function DetailSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mb-3.5">
      <SectionLabel className="mb-1.5 block">{title}</SectionLabel>
      <div className="rounded bg-[var(--color-surface-2)]/40 px-3 py-2">{children}</div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between py-0.5 text-[11px]">
      <span className="text-[var(--color-text-faint)]">{label}</span>
      <span className="tabular-nums text-[var(--color-text)]">{value}</span>
    </div>
  )
}
