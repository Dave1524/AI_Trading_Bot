import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type {
  LifecycleState,
  NarrativeSignalData,
  RegimeState,
  RiskState,
  TASignal,
} from '../../schemas/signal'
import { CurrentSignalPanel } from './CurrentSignalPanel'

const _taSignal: TASignal = {
  direction: 'YES',
  confidence: 0.72,
  probability: 0.65,
  ev_after_costs_bps: 12.3,
  setup_id: 'spring',
  expected_edge_bps: 18.5,
  expected_cost_bps: 6.2,
}

const _regime: RegimeState = { regime: 'trending', volatility_bucket: 'high', atr_pct: 1.42 }
const _narrative: NarrativeSignalData = { bias: 'bullish', confidence: 0.6, summary: 'ETF inflows', source: 'news' }
const _risk: RiskState = { status: 'approved', max_size_pct: 0.003, reason: 'within limits' }
const _lifecycle: LifecycleState = { state: 'active', next_market_id: 'm2' }

describe('CurrentSignalPanel', () => {
  it('renders BUY YES when the signal direction is YES', () => {
    render(
      <CurrentSignalPanel
        hasSignal
        taSignal={_taSignal}
        regime={_regime}
        narrativeSignal={_narrative}
        riskState={_risk}
        lifecycle={_lifecycle}
        marketId="market-1"
        botState="running"
      />,
    )
    expect(screen.getByText('BUY YES')).toBeInTheDocument()
  })

  it('renders BUY NO when the signal direction is NO', () => {
    render(
      <CurrentSignalPanel
        hasSignal
        taSignal={{ ..._taSignal, direction: 'NO' }}
        regime={_regime}
        narrativeSignal={_narrative}
        riskState={_risk}
        lifecycle={_lifecycle}
        marketId="market-1"
        botState="running"
      />,
    )
    expect(screen.getByText('BUY NO')).toBeInTheDocument()
  })

  it('renders the percentage-formatted confidence and bps stat values', () => {
    render(
      <CurrentSignalPanel
        hasSignal
        taSignal={_taSignal}
        regime={_regime}
        narrativeSignal={_narrative}
        riskState={_risk}
        lifecycle={_lifecycle}
        marketId="market-1"
        botState="running"
      />,
    )
    expect(screen.getByText('72%')).toBeInTheDocument()
    expect(screen.getByText('12.3 bps')).toBeInTheDocument()
    expect(screen.getByText('0.30%')).toBeInTheDocument()
  })

  it('shows the no-active-signal placeholder when running without a signal', () => {
    render(
      <CurrentSignalPanel
        hasSignal={false}
        taSignal={null}
        regime={null}
        narrativeSignal={null}
        riskState={null}
        lifecycle={null}
        marketId={null}
        botState="running"
      />,
    )
    expect(screen.getByText(/waiting for next market window/i)).toBeInTheDocument()
    expect(screen.queryByText('Bot offline')).not.toBeInTheDocument()
  })

  it('omits reasoning sections when their data is absent', () => {
    render(
      <CurrentSignalPanel
        hasSignal
        taSignal={_taSignal}
        regime={null}
        narrativeSignal={null}
        riskState={null}
        lifecycle={null}
        marketId="market-1"
        botState="running"
      />,
    )
    // TA reasoning always renders; the others are conditional and absent here.
    expect(screen.getByText(/◈ TA:/)).toBeInTheDocument()
    expect(screen.queryByText(/◉ Regime:/)).not.toBeInTheDocument()
    expect(screen.queryByText(/◎ Narrative:/)).not.toBeInTheDocument()
    expect(screen.queryByText(/◆ Risk:/)).not.toBeInTheDocument()
    expect(screen.queryByText(/▣ Lifecycle:/)).not.toBeInTheDocument()
  })

  it('renders reasoning sections when their data is present', () => {
    render(
      <CurrentSignalPanel
        hasSignal
        taSignal={_taSignal}
        regime={_regime}
        narrativeSignal={_narrative}
        riskState={_risk}
        lifecycle={_lifecycle}
        marketId="market-1"
        botState="running"
      />,
    )
    expect(screen.getByText(/◉ Regime:/)).toBeInTheDocument()
    expect(screen.getByText(/◎ Narrative:/)).toBeInTheDocument()
    expect(screen.getByText(/◆ Risk:/)).toBeInTheDocument()
    expect(screen.getByText(/▣ Lifecycle:/)).toBeInTheDocument()
  })

  it('shows the bot-offline hint in the header when not running and no signal', () => {
    render(
      <CurrentSignalPanel
        hasSignal={false}
        taSignal={null}
        regime={null}
        narrativeSignal={null}
        riskState={null}
        lifecycle={null}
        marketId={null}
        botState="stopped"
      />,
    )
    expect(screen.getByText('Bot offline')).toBeInTheDocument()
  })
})
