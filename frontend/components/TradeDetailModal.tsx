import { useTradeContext } from '../hooks/useTradeContext'
import type { Trade, TradeEvent } from '../types'

type TradeDetailData = Trade | TradeEvent

interface TradeDetailModalProps {
  trade: TradeDetailData
  onClose: () => void
}

function get(trade: TradeDetailData, key: string): any {
  return (trade as any)[key]
}

export function TradeDetailModal({ trade, onClose }: TradeDetailModalProps) {
  const tradeId = get(trade, 'trade_id') as string | undefined
  const ctx = useTradeContext(tradeId)
  const marketId = get(trade, 'market_id') || '—'
  const direction = get(trade, 'direction') || '—'
  const outcome = get(trade, 'outcome') || '—'
  const pnlPct = Number(get(trade, 'pnl_pct') || 0)
  const size = Number(get(trade, 'size') || 0)
  const setupId = get(trade, 'setup_id') || 'unknown'
  const exitReason = get(trade, 'exit_reason_code') || '—'
  const expectedBps = Number(get(trade, 'expected_cost_bps') || 0)
  const realizedBps = Number(get(trade, 'realized_cost_bps') || 0)
  const gasUsd = Number(get(trade, 'gas_usd') || 0)
  const llmUsd = Number(get(trade, 'llm_usd') || 0)
  const tsPlaced = get(trade, 'timestamp_placed')
  const tsFill = get(trade, 'timestamp_fill')

  const placedTime = tsPlaced ? new Date(tsPlaced * 1000).toLocaleTimeString('nl-NL', { hour12: false, timeZone: 'Europe/Amsterdam' }) : '—'
  const fillTime = tsFill ? new Date(tsFill * 1000).toLocaleTimeString('nl-NL', { hour12: false, timeZone: 'Europe/Amsterdam' }) : '—'
  const latency = tsPlaced && tsFill ? `${((tsFill - tsPlaced) * 1000).toFixed(0)}ms` : '—'

  const isWin = outcome === 'win'
  const outcomeColor = isWin ? '#10b981' : '#ef4444'

  return (
    <div
      onClick={onClose}
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        background: 'rgba(0,0,0,0.7)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          background: '#0d1117',
          border: '1px solid #1b2332',
          borderRadius: 8,
          width: 420,
          maxHeight: '80vh',
          overflowY: 'auto',
          boxShadow: '0 20px 60px rgba(0,0,0,0.5)',
        }}
      >
        {/* Header */}
        <div style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '12px 16px',
          borderBottom: '1px solid #1b2332',
          background: '#0f1520',
        }}>
          <span style={{ fontSize: 11, fontWeight: 700, color: '#6b7280', textTransform: 'uppercase', letterSpacing: 1.5 }}>
            Trade Detail
          </span>
          <button
            onClick={onClose}
            style={{
              background: 'none',
              border: 'none',
              color: '#6b7280',
              fontSize: 16,
              cursor: 'pointer',
              padding: '0 4px',
            }}
          >
            ×
          </button>
        </div>

        <div style={{ padding: 16 }}>
          {/* Market + outcome */}
          <div style={{ marginBottom: 16, textAlign: 'center' }}>
            <div style={{ fontSize: 13, color: '#c9d1d9', fontWeight: 600, marginBottom: 6 }}>{marketId}</div>
            <div style={{ display: 'flex', justifyContent: 'center', gap: 12, alignItems: 'center' }}>
              <span style={{
                padding: '3px 10px',
                borderRadius: 4,
                fontSize: 11,
                fontWeight: 700,
                background: direction.includes('YES') ? '#10b98118' : '#ef444418',
                color: direction.includes('YES') ? '#10b981' : '#ef4444',
              }}>
                {direction}
              </span>
              <span style={{ color: '#4a5568' }}>&rarr;</span>
              <span style={{
                padding: '3px 10px',
                borderRadius: 4,
                fontSize: 11,
                fontWeight: 700,
                background: `${outcomeColor}18`,
                color: outcomeColor,
              }}>
                {isWin ? 'WIN' : 'LOSS'} {pnlPct >= 0 ? '+' : ''}{(pnlPct * 100).toFixed(2)}%
              </span>
            </div>
          </div>

          {/* Timing */}
          <Section title="TIMING">
            <Row label="Placed" value={placedTime} />
            <Row label="Filled" value={fillTime} />
            <Row label="Latency" value={latency} />
            <Row label="Exit" value={exitReason} />
          </Section>

          {/* Position */}
          <Section title="POSITION">
            <Row label="Size" value={`$${size.toFixed(2)}`} />
          </Section>

          {/* Edge & Costs */}
          <Section title="EDGE & COSTS">
            <Row label="Setup" value={setupId} />
            <Row label="Expected" value={`${expectedBps.toFixed(1)} bps`} />
            <Row label="Realized" value={`${realizedBps.toFixed(1)} bps`} />
            <Row label="Gas" value={`$${gasUsd.toFixed(4)}`} />
            <Row label="LLM" value={`$${llmUsd.toFixed(4)}`} />
          </Section>

          {/* Decision Context (PR J) */}
          <Section title="DECISION CONTEXT">
            {ctx.loading ? (
              <div style={{ color: '#6b7280', fontSize: 11, padding: '3px 0' }}>Loading context...</div>
            ) : ctx.error || !ctx.data ? (
              <div style={{ color: '#6b7280', fontSize: 11, padding: '3px 0' }}>Context not available for this trade.</div>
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
          </Section>
        </div>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ fontSize: 9, fontWeight: 700, color: '#4a5568', textTransform: 'uppercase', letterSpacing: 1, marginBottom: 6 }}>
        {title}
      </div>
      <div style={{ background: '#080c14', borderRadius: 4, padding: '8px 12px' }}>
        {children}
      </div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '3px 0', fontSize: 11 }}>
      <span style={{ color: '#6b7280' }}>{label}</span>
      <span style={{ color: '#c9d1d9', fontVariantNumeric: 'tabular-nums' }}>{value}</span>
    </div>
  )
}
