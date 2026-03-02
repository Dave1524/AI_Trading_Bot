import { useEffect, useState } from 'react'
import './App.css'
import { CommandCenter } from './views/CommandCenter'
import { PolymarketView } from './views/PolymarketView'
import { ChartsView } from './views/ChartsView'
import { LatencyView } from './views/LatencyView'
import { AgentObservabilityView } from './views/AgentObservabilityView'
import { useBotControl, useBotStatus } from './hooks/useBotControl'
import type { ViewType, BotState } from './types'

const THEME_KEY = 'polyscalper-theme'
type Theme = 'light' | 'dark'

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'dark'
  const stored = localStorage.getItem(THEME_KEY) as Theme | null
  if (stored === 'light' || stored === 'dark') return stored
  return 'dark'
}

function App() {
  const [activeView, setActiveView] = useState<ViewType>('command')
  const [showConfirm, setShowConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [, setClockTick] = useState(0)
  const [theme, setTheme] = useState<Theme>(getInitialTheme)

  // Use real bot control hooks
  const { startBot, stopBot } = useBotControl()
  const botStatus = useBotStatus(2000) // Poll every 2 seconds

  // Extract bot state from API
  const botState = (botStatus.data?.state as BotState) || 'stopped'
  const dockerStatus = botStatus.data?.docker_status || 'stopped'
  const paperMode = botStatus.data?.paper_mode ?? true

  // Sync theme to document and localStorage
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem(THEME_KEY, theme)
  }, [theme])

  // Clock ticker for real-time display (forces re-render every second)
  useEffect(() => {
    const interval = setInterval(() => setClockTick((t) => t + 1), 1000)
    return () => clearInterval(interval)
  }, [])

  // Clear error when bot state changes successfully
  useEffect(() => {
    if (botState === 'running' || botState === 'stopped') {
      setError(null)
    }
  }, [botState])

  const currentTime = new Date().toLocaleTimeString('nl-NL', { hour12: false, timeZone: 'Europe/Amsterdam' })

  const handleBotToggle = () => {
    if (botState === 'stopped') {
      setShowConfirm(true)
      setError(null)
    } else if (botState === 'running') {
      stopBot().catch((err) => {
        const errMsg = err instanceof Error ? err.message : 'Failed to stop bot'
        setError(errMsg)
        console.error('Failed to stop bot:', err)
      })
    }
  }

  const confirmStart = async () => {
    setShowConfirm(false)
    setError(null)
    try {
      await startBot()
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : 'Failed to start bot'
      setError(errMsg)
      console.error('Failed to start bot:', err)
    }
  }

  const statusColor = {
    stopped: 'var(--status-stopped)',
    starting: 'var(--status-starting)',
    running: 'var(--status-running)',
    stopping: 'var(--status-stopping)',
  }

  return (
    <div style={{ fontFamily: "'JetBrains Mono', 'Fira Code', 'SF Mono', monospace", background: 'var(--bg-primary)', color: 'var(--text-primary)', minHeight: '100vh', fontSize: 12, lineHeight: 1.5, overflow: 'hidden' }}>
      {/* Top Bar */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 16px', background: 'var(--bg-secondary)', borderBottom: '1px solid var(--border-color)', height: 42 }}>
        {/* Logo */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={{ width: 26, height: 26, background: 'linear-gradient(135deg, var(--accent-green) 0%, #047857 100%)', borderRadius: 6, display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 14, fontWeight: 900, color: 'var(--bg-primary)', letterSpacing: -1 }}>
            P
          </div>
          <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--text-primary)', letterSpacing: 1.5 }}>POLYSCALPER</span>
          <span style={{ fontSize: 9, color: 'var(--text-tertiary)', letterSpacing: 2, textTransform: 'uppercase', marginLeft: 8 }}>Trading Command</span>
        </div>

        {/* Navigation Tabs */}
        <div style={{ display: 'flex', gap: 2, background: 'var(--bg-tertiary)', borderRadius: 6, padding: 2 }}>
          {[
            { id: 'command' as ViewType, label: 'Command Center' },
            { id: 'polymarket' as ViewType, label: 'Polymarket' },
            { id: 'charts' as ViewType, label: 'Charts' },
            { id: 'latency' as ViewType, label: 'Latency' },
            { id: 'agents' as ViewType, label: 'Agents' },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveView(tab.id)}
              style={{
                padding: '6px 16px',
                borderRadius: 4,
                fontSize: 11,
                fontWeight: 600,
                letterSpacing: 0.5,
                background: activeView === tab.id ? 'var(--border-color)' : 'transparent',
                color: activeView === tab.id ? 'var(--text-primary)' : 'var(--text-secondary)',
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Theme toggle + Status + Clock */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
          <button
            type="button"
            onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: 32, height: 32, borderRadius: 6, background: 'var(--bg-tertiary)', color: 'var(--text-secondary)', border: '1px solid var(--border-color)' }}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? '☀' : '☽'}
          </button>
          <span style={{ fontSize: 13, color: 'var(--text-secondary)', fontVariantNumeric: 'tabular-nums' }}>{currentTime}</span>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 12px', borderRadius: 20, background: 'var(--bg-tertiary)', border: `1px solid ${statusColor[botState]}`, fontSize: 10, fontWeight: 600, color: statusColor[botState], textTransform: 'uppercase', letterSpacing: 1 }}>
            <div style={{ width: 6, height: 6, borderRadius: '50%', background: statusColor[botState], boxShadow: botState === 'running' ? `0 0 8px ${statusColor[botState]}` : 'none', animation: botState === 'running' || botState === 'starting' ? 'pulse 2s infinite' : 'none' }} />
            {botState}
          </div>
        </div>
      </div>

      {/* Main View */}
      <div style={{ height: 'calc(100vh - 42px)', overflow: 'hidden' }}>
        {activeView === 'command' && (
          <CommandCenter
            botState={botState}
            dockerStatus={dockerStatus}
            onBotToggle={handleBotToggle}
          />
        )}
        {activeView === 'polymarket' && <PolymarketView botState={botState} paperMode={paperMode} />}
        {activeView === 'charts' && <ChartsView />}
        {activeView === 'latency' && <LatencyView />}
        {activeView === 'agents' && <AgentObservabilityView />}
      </div>

      {/* Error Toast */}
      {error && (
        <div style={{ position: 'fixed', top: 16, right: 16, background: 'var(--accent-red)', border: '1px solid var(--accent-red)', borderRadius: 6, padding: '12px 16px', zIndex: 1001, maxWidth: 400, boxShadow: '0 4px 12px rgba(0,0,0,0.3)', color: 'var(--bg-primary)' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Error</div>
              <div style={{ fontSize: 11, opacity: 0.95, lineHeight: 1.4 }}>{error}</div>
            </div>
            <button
              onClick={() => setError(null)}
              style={{ background: 'transparent', border: 'none', cursor: 'pointer', fontSize: 18, padding: 0, width: 20, height: 20, display: 'flex', alignItems: 'center', justifyContent: 'center' }}
            >
              ×
            </button>
          </div>
        </div>
      )}

      {/* Confirmation Modal */}
      {showConfirm && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000 }}>
          <div style={{ background: 'var(--bg-secondary)', border: '1px solid var(--border-color)', borderRadius: 8, padding: 24, minWidth: 400, maxWidth: 500 }}>
            <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--text-primary)', marginBottom: 12 }}>Launch PolyScalper Bot?</h3>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 20, lineHeight: 1.6 }}>
              This will start all Docker containers and initialize the agent swarm. The bot will begin executing trades based on configured strategies and risk limits.
            </p>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button onClick={() => setShowConfirm(false)} style={{ padding: '8px 16px', borderRadius: 6, fontSize: 12, fontWeight: 600, background: 'var(--bg-tertiary)', color: 'var(--text-secondary)' }}>
                Cancel
              </button>
              <button onClick={confirmStart} style={{ padding: '8px 16px', borderRadius: 6, fontSize: 12, fontWeight: 600, background: 'var(--accent-green)', color: 'var(--bg-primary)' }}>
                Launch Bot
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default App
