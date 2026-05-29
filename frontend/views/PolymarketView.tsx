import { useState } from 'react'
import { Badge } from '../components/ui/badge'
import { Card } from '../components/ui/card'
import { Input } from '../components/ui/input'
import { PanelHeader } from '../components/ui/panel-header'
import { PillTabs } from '../components/ui/pill-tabs'
import { CurrentSignalPanel } from '../components/polymarket/CurrentSignalPanel'
import { MarketsTable } from '../components/polymarket/MarketsTable'
import { PerformancePanel, aggregatePerformance } from '../components/polymarket/PerformancePanel'
import { FILTER_OPTIONS, matchesFilter, type Filter } from '../components/polymarket/marketFilter'
import { usePolymarketMarkets } from '../hooks/usePolymarketMarkets'
import { useCurrentSignal } from '../hooks/useCurrentSignal'
import { useTrades } from '../hooks/useTrades'
import type { BotState } from '../types'

interface PolymarketViewProps {
  botState: BotState
  paperMode?: boolean
}

export function PolymarketView({ botState, paperMode = true }: PolymarketViewProps) {
  const markets = usePolymarketMarkets()
  const signal = useCurrentSignal()
  const trades = useTrades()
  const [filter, setFilter] = useState<Filter>('All')
  const [search, setSearch] = useState('')

  const allMarkets = markets.data?.markets ?? []
  const signalData = signal.data
  const taSignal = signalData?.ta_signal
  const narrativeSignal = signalData?.narrative_signal
  const riskState = signalData?.risk_state
  const lifecycle = signalData?.lifecycle
  const regime = signalData?.regime
  const hasSignal = taSignal != null

  const visibleMarkets = allMarkets.filter((m) => matchesFilter(m.market, m.slug, filter, search))
  const perfEntries = aggregatePerformance(trades.data?.trades ?? [])

  return (
    <div className="grid h-full gap-px bg-[var(--color-border)]" style={{ gridTemplateColumns: '1fr 360px' }}>
      <Card className="flex flex-col rounded-none border-0">
        <PanelHeader
          title="Polymarket — Active Binary Markets"
          right={
            <div className="flex items-center gap-2">
              {paperMode && <Badge variant="warning">PAPER</Badge>}
              <Input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search markets…"
                className="h-8 w-40 text-xs"
              />
              <PillTabs<Filter> value={filter} onChange={setFilter} options={FILTER_OPTIONS} size="sm" />
            </div>
          }
        />
        <div className="flex-1 overflow-y-auto">
          <MarketsTable
            loading={markets.loading && allMarkets.length === 0}
            allCount={allMarkets.length}
            rows={visibleMarkets}
          />
        </div>
      </Card>

      <div className="flex flex-col gap-px bg-[var(--color-border)]">
        <CurrentSignalPanel
          hasSignal={hasSignal}
          taSignal={taSignal}
          regime={regime}
          narrativeSignal={narrativeSignal}
          riskState={riskState}
          lifecycle={lifecycle}
          marketId={signalData?.market_id}
          botState={botState}
        />
        <PerformancePanel entries={perfEntries} paperMode={paperMode} />
      </div>
    </div>
  )
}
