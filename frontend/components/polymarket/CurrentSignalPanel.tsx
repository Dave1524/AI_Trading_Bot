import { Card, CardContent } from '../ui/card'
import { PanelHeader } from '../ui/panel-header'
import { StatTile } from '../hyperliquid/StatTile'
import { formatDisplayTimeFromSec } from '../../lib/displayTimezone'
import { pnlTone } from '../../lib/pnlTone'
import type {
  LifecycleState,
  NarrativeSignalData,
  RegimeState,
  RiskState,
  TASignal,
} from '../../schemas/signal'
import type { BotState } from '../../types'

type CurrentSignalPanelProps = {
  hasSignal: boolean
  taSignal: TASignal | null | undefined
  regime: RegimeState | null | undefined
  narrativeSignal: NarrativeSignalData | null | undefined
  riskState: RiskState | null | undefined
  lifecycle: LifecycleState | null | undefined
  marketId: string | null | undefined
  botState: BotState
}

export function CurrentSignalPanel({
  hasSignal,
  taSignal,
  regime,
  narrativeSignal,
  riskState,
  lifecycle,
  marketId,
  botState,
}: CurrentSignalPanelProps) {
  return (
    <Card className="rounded-none border-0">
      <PanelHeader title="Bot Signal Analysis" />
      <CardContent>
        <CurrentSignalHeader
          hasSignal={hasSignal}
          direction={taSignal?.direction ?? null}
          marketId={marketId}
          botState={botState}
        />
        {hasSignal && taSignal && (
          <>
            <div className="mb-4 grid grid-cols-2 gap-2">
              <StatTile
                label="Confidence"
                value={taSignal.confidence != null ? `${(taSignal.confidence * 100).toFixed(0)}%` : '—'}
                tone="success"
              />
              <StatTile
                label="EV After Costs"
                value={taSignal.ev_after_costs_bps != null ? `${taSignal.ev_after_costs_bps.toFixed(1)} bps` : '—'}
                tone={pnlTone(taSignal.ev_after_costs_bps)}
              />
              <StatTile
                label="Probability"
                value={taSignal.probability != null ? `${(taSignal.probability * 100).toFixed(0)}%` : '—'}
              />
              <StatTile
                label="Max Position"
                value={riskState?.max_size_pct != null ? `${(riskState.max_size_pct * 100).toFixed(2)}%` : '—'}
              />
            </div>
            <ReasoningPanel
              taSignal={taSignal}
              regime={regime}
              narrativeSignal={narrativeSignal}
              riskState={riskState}
              lifecycle={lifecycle}
            />
          </>
        )}
        {!hasSignal && botState === 'running' && (
          <div className="py-5 text-center text-[11px] text-[var(--color-text-faint)]">
            No active signal — waiting for next market window
          </div>
        )}
      </CardContent>
    </Card>
  )
}

type CurrentSignalHeaderProps = {
  hasSignal: boolean
  direction: string | null | undefined
  marketId: string | null | undefined
  botState: BotState
}

function CurrentSignalHeader({ hasSignal, direction, marketId, botState }: CurrentSignalHeaderProps) {
  const label =
    !hasSignal ? '—'
      : direction === 'YES' ? 'BUY YES'
      : direction === 'NO' ? 'BUY NO'
      : direction ?? '—'
  return (
    <div className="mb-4 text-center">
      <div className="mb-1 text-[9px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">Current Signal</div>
      <div className={`text-[28px] font-bold ${hasSignal ? 'text-[var(--color-success)]' : 'text-[var(--color-text-faint)]'}`}>
        {label}
      </div>
      <div className="mt-1 text-[11px] text-[var(--color-text-faint)]">
        {marketId ? marketId : botState === 'running' ? 'No active signal' : 'Bot offline'}
      </div>
    </div>
  )
}

type ReasoningPanelProps = {
  taSignal: TASignal
  regime: RegimeState | null | undefined
  narrativeSignal: NarrativeSignalData | null | undefined
  riskState: RiskState | null | undefined
  lifecycle: LifecycleState | null | undefined
}

function ReasoningPanel({ taSignal, regime, narrativeSignal, riskState, lifecycle }: ReasoningPanelProps) {
  return (
    <>
      <div className="mb-1.5 text-[9px] font-bold uppercase tracking-[0.16em] text-[var(--color-text-faint)]">Agent Reasoning</div>
      <div className="rounded bg-[var(--color-bg)]/50 p-2.5 text-[10px] leading-relaxed text-[var(--color-text-muted)]">
        <div className="mb-1">
          <span className="text-[var(--color-success)]">◈ TA:</span>{' '}
          {taSignal.setup_id || 'unknown'} detected, {taSignal.confidence != null ? `${(taSignal.confidence * 100).toFixed(0)}%` : '—'} confidence, {taSignal.expected_edge_bps != null ? `${taSignal.expected_edge_bps.toFixed(1)} bps edge` : '—'}
        </div>
        {regime && (
          <div className="mb-1">
            <span className="text-[var(--color-accent)]">◉ Regime:</span>{' '}
            {regime.regime} ({regime.volatility_bucket} vol){regime.atr_pct != null ? `, ATR ${regime.atr_pct.toFixed(2)}%` : ''}
          </div>
        )}
        {narrativeSignal && (
          <div className="mb-1">
            <span className="text-[var(--color-warning)]">◎ Narrative:</span>{' '}
            {narrativeSignal.bias} bias, {narrativeSignal.confidence != null ? `${(narrativeSignal.confidence * 100).toFixed(0)}%` : '—'} confidence{narrativeSignal.summary ? ` — ${narrativeSignal.summary}` : ''}
          </div>
        )}
        {riskState && (
          <div className="mb-1">
            <span style={{ color: riskState.status === 'approved' ? 'var(--color-success)' : 'var(--color-danger)' }}>
              ◆ Risk:
            </span>{' '}
            {riskState.status === 'approved' ? 'Approved' : 'VETO'} — {riskState.reason}
          </div>
        )}
        {lifecycle && (
          <div>
            <span className="text-[var(--color-text)]">▣ Lifecycle:</span>{' '}
            {lifecycle.state}{lifecycle.next_market_id ? ` → ${lifecycle.next_market_id}` : ''}
            {lifecycle.resolution_time ? ` (resolves ${formatDisplayTimeFromSec(lifecycle.resolution_time)})` : ''}
          </div>
        )}
      </div>
    </>
  )
}
