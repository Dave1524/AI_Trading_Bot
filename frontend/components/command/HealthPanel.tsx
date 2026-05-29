import { EquityCurve } from '../EquityCurve'
import { Card, CardContent } from '../ui/card'
import { PanelHeader } from '../ui/panel-header'
import { MetricsPanel, type Diagnostics } from './MetricsPanel'
import type { AgentStatus, BotState } from '../../types'

const STATUS_COLOR_VAR: Record<BotState, string> = {
  stopped: 'var(--color-text-faint)',
  starting: 'var(--color-warning)',
  running: 'var(--color-success)',
  stopping: 'var(--color-warning)',
}

const AGENT_DISPLAY: Record<string, { name: string; icon: string }> = {
  data_pipeline: { name: 'Data Ingestion', icon: '◉' },
  ta: { name: 'Technical Analysis', icon: '◈' },
  risk: { name: 'Risk Manager', icon: '◆' },
  executor: { name: 'Execution Engine', icon: '▣' },
  learner: { name: 'Learning Agent', icon: '◎' },
  narrative: { name: 'Narrative Detection', icon: '◎' },
}

export function buildAgentStatuses(
  agents: Record<string, { connected: boolean }> | undefined,
): AgentStatus[] {
  if (!agents) return []
  return Object.entries(agents).map(([key, info]) => {
    const display = AGENT_DISPLAY[key] || { name: key, icon: '○' }
    return {
      name: display.name,
      status: info.connected ? ('active' as const) : ('idle' as const),
      latency: '—',
      icon: display.icon,
    }
  })
}

type HealthPanelProps = {
  botState: BotState
  dockerStatus: string
  onBotToggle: () => void
  winRate: number
  pnl: number
  tradesCount: number
  tradeSource: string | null
  tradesLoading: boolean
  diagnostics: Diagnostics
  diagnosticsLoading: boolean
  agentStatuses: AgentStatus[]
}

export function HealthPanel({
  botState,
  dockerStatus,
  onBotToggle,
  winRate,
  pnl,
  tradesCount,
  tradeSource,
  tradesLoading,
  diagnostics,
  diagnosticsLoading,
  agentStatuses,
}: HealthPanelProps) {
  return (
    <div className="flex flex-col gap-px bg-[var(--color-border)]">
      <Card className="rounded-none border-0">
        <PanelHeader
          title="Master Control"
          right={<span className="text-[9px] text-[var(--color-text-faint)]">DOCKER: {dockerStatus.toUpperCase()}</span>}
        />
        <CardContent className="flex flex-col items-center gap-4">
          <PowerButton botState={botState} onToggle={onBotToggle} />
          <MetricsPanel
            botState={botState}
            winRate={winRate}
            pnl={pnl}
            tradesCount={tradesCount}
            tradeSource={tradeSource}
            tradesLoading={tradesLoading}
            diagnostics={diagnostics}
            diagnosticsLoading={diagnosticsLoading}
          />
          <div className="w-full">
            <div className="mb-1 text-[9px] uppercase tracking-[0.06em] text-[var(--color-text-faint)]">Equity Curve (24h)</div>
            <EquityCurve width={288} height={60} />
          </div>
        </CardContent>
      </Card>

      <Card className="flex-1 rounded-none border-0">
        <PanelHeader
          title="Agent Swarm"
          right={
            <span
              className="text-[9px]"
              style={{ color: botState === 'running' ? 'var(--color-success)' : 'var(--color-text-faint)' }}
            >
              {botState === 'running' ? '5/5 ONLINE' : '0/5 ONLINE'}
            </span>
          }
        />
        <CardContent className="p-2">
          {agentStatuses.map((agent) => (
            <AgentRow key={agent.name} agent={agent} botState={botState} />
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

function PowerButton({ botState, onToggle }: { botState: BotState; onToggle: () => void }) {
  const color = STATUS_COLOR_VAR[botState]
  const inFlight = botState === 'starting' || botState === 'stopping'
  return (
    <button
      onClick={onToggle}
      disabled={inFlight}
      className="flex flex-col items-center justify-center transition"
      style={{
        width: 120,
        height: 120,
        borderRadius: '50%',
        border: `3px solid ${color}`,
        background:
          botState === 'running'
            ? `radial-gradient(circle, color-mix(in srgb, ${color} 12%, transparent) 0%, transparent 70%)`
            : inFlight
            ? `radial-gradient(circle, color-mix(in srgb, ${color} 10%, transparent) 0%, transparent 70%)`
            : 'transparent',
        cursor: inFlight ? 'wait' : 'pointer',
        boxShadow: botState === 'running' ? `0 0 40px color-mix(in srgb, ${color} 25%, transparent)` : 'none',
      }}
    >
      <span style={{ fontSize: 28, color }}>
        {botState === 'running' ? '⏸' : inFlight ? '⟳' : '▶'}
      </span>
      <span style={{ fontSize: 9, fontWeight: 700, color, letterSpacing: 1 }} className="uppercase">
        {botState === 'running' ? 'STOP' : botState === 'starting' ? 'STARTING' : botState === 'stopping' ? 'STOPPING' : 'START'}
      </span>
    </button>
  )
}

function AgentRow({ agent, botState }: { agent: AgentStatus; botState: BotState }) {
  const running = botState === 'running'
  const iconColor = running
    ? agent.status === 'active'
      ? 'var(--color-success)'
      : 'var(--color-warning)'
    : 'var(--color-text-faint)'
  const textColor = running ? 'var(--color-text)' : 'var(--color-text-faint)'
  return (
    <div className="flex items-center justify-between border-b border-[var(--color-border)]/30 px-2 py-2">
      <div className="flex items-center gap-2">
        <span className="text-xs" style={{ color: iconColor }}>{agent.icon}</span>
        <span className="text-[11px]" style={{ color: textColor }}>{agent.name}</span>
      </div>
      <span className="text-[10px] tabular-nums text-[var(--color-text-faint)]">
        {running ? agent.latency : '—'}
      </span>
    </div>
  )
}
