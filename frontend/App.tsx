import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes } from 'react-router-dom'

import './App.css'
import { CommandCenter } from './views/CommandCenter'
import { PolymarketView } from './views/PolymarketView'
import { ChartsView } from './views/ChartsView'
import { LatencyView } from './views/LatencyView'
import { AgentObservabilityView } from './views/AgentObservabilityView'
import { HyperliquidTerminalView } from './views/HyperliquidTerminalView'
import { useBotControl, useBotStatus } from './hooks/useBotControl'
import type { BotState } from './types'

const THEME_KEY = 'polyscalper-theme'

type Theme = 'light' | 'dark'

type AppShellState = {
  botState: BotState
  currentTime: string
  dockerStatus: string
  paperMode: boolean
  theme: Theme
  showConfirm: boolean
  error: string | null
  onThemeToggle: () => void
  onBotToggle: () => void
  onConfirmStart: () => Promise<void>
  onDismissConfirm: () => void
  onDismissError: () => void
}

const navItems = [
  { to: '/hyperliquid', label: 'Hyperliquid' },
  { to: '/command', label: 'Command Center' },
  { to: '/polymarket', label: 'Polymarket' },
  { to: '/charts', label: 'Charts' },
  { to: '/latency', label: 'Latency' },
  { to: '/agents', label: 'Agents' },
] as const

const statusColor = {
  stopped: 'var(--status-stopped)',
  starting: 'var(--status-starting)',
  running: 'var(--status-running)',
  stopping: 'var(--status-stopping)',
} satisfies Record<BotState, string>

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'dark'
  const storage = window.localStorage
  if (typeof storage?.getItem !== 'function') {
    return 'dark'
  }
  const stored = storage.getItem(THEME_KEY) as Theme | null
  if (stored === 'light' || stored === 'dark') return stored
  return 'dark'
}

function AppHeader({ botState, currentTime, theme, onThemeToggle }: Pick<AppShellState, 'botState' | 'currentTime' | 'theme' | 'onThemeToggle'>) {
  return (
    <div
      data-testid="app-topbar"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 16,
        padding: '12px 18px',
        borderBottom: '1px solid var(--color-border)',
        background: 'color-mix(in srgb, var(--color-surface) 86%, transparent)',
        backdropFilter: 'blur(16px)',
        position: 'sticky',
        top: 0,
        zIndex: 50,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <div
          style={{
            width: 34,
            height: 34,
            background: 'linear-gradient(135deg, var(--color-accent) 0%, var(--color-accent-2) 100%)',
            borderRadius: 10,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 15,
            fontWeight: 900,
            color: '#fff',
            letterSpacing: -1,
          }}
        >
          H
        </div>
        <div>
          <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text)', letterSpacing: 1.4 }}>AI TRADING BOT</div>
          <div style={{ fontSize: 10, color: 'var(--color-text-faint)', letterSpacing: 2, textTransform: 'uppercase' }}>
            Hyperliquid Terminal + Legacy Ops
          </div>
        </div>
      </div>

      <nav
        aria-label="Primary"
        style={{
          display: 'flex',
          gap: 4,
          background: 'var(--color-surface-2)',
          borderRadius: 999,
          padding: 4,
          overflowX: 'auto',
        }}
      >
        {navItems.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            style={({ isActive }) => ({
              padding: '8px 14px',
              borderRadius: 999,
              fontSize: 11,
              fontWeight: 600,
              letterSpacing: 0.4,
              background: isActive ? 'var(--color-accent)' : 'transparent',
              color: isActive ? '#fff' : 'var(--color-text-muted)',
              textDecoration: 'none',
              whiteSpace: 'nowrap',
            })}
          >
            {item.label}
          </NavLink>
        ))}
      </nav>

      <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
        <button
          type="button"
          onClick={onThemeToggle}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 36,
            height: 36,
            borderRadius: 12,
            background: 'var(--color-surface-2)',
            color: 'var(--color-text-muted)',
            border: '1px solid var(--color-border)',
          }}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        >
          {theme === 'dark' ? '☀' : '☽'}
        </button>
        <span
          style={{
            fontSize: 13,
            color: 'var(--color-text-muted)',
            fontVariantNumeric: 'tabular-nums',
            fontFamily: 'var(--font-mono)',
          }}
        >
          {currentTime}
        </span>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            padding: '6px 12px',
            borderRadius: 999,
            background: 'var(--color-surface-2)',
            border: `1px solid ${statusColor[botState]}`,
            fontSize: 10,
            fontWeight: 600,
            color: statusColor[botState],
            textTransform: 'uppercase',
            letterSpacing: 1,
          }}
        >
          <div
            style={{
              width: 6,
              height: 6,
              borderRadius: '50%',
              background: statusColor[botState],
              boxShadow: botState === 'running' ? `0 0 8px ${statusColor[botState]}` : 'none',
              animation: botState === 'running' || botState === 'starting' ? 'pulse 2s infinite' : 'none',
            }}
          />
          {botState}
        </div>
      </div>
    </div>
  )
}

function HyperliquidLayout(props: AppShellState) {
  return (
    <div data-testid="hyperliquid-layout" style={{ minHeight: '100vh', color: 'var(--color-text)', fontSize: 12, lineHeight: 1.5 }}>
      <AppHeader
        botState={props.botState}
        currentTime={props.currentTime}
        theme={props.theme}
        onThemeToggle={props.onThemeToggle}
      />
      <main style={{ minHeight: 'calc(100vh - 62px)' }}>
        <Outlet />
      </main>
      <GlobalOverlays
        botState={props.botState}
        error={props.error}
        showConfirm={props.showConfirm}
        onDismissError={props.onDismissError}
        onDismissConfirm={props.onDismissConfirm}
        onConfirmStart={props.onConfirmStart}
      />
    </div>
  )
}

function DashboardShell(props: AppShellState) {
  return (
    <div data-testid="dashboard-layout" style={{ minHeight: '100vh', color: 'var(--color-text)', fontSize: 12, lineHeight: 1.5 }}>
      <AppHeader
        botState={props.botState}
        currentTime={props.currentTime}
        theme={props.theme}
        onThemeToggle={props.onThemeToggle}
      />
      <main style={{ minHeight: 'calc(100vh - 62px)', height: 'calc(100vh - 62px)' }}>
        <Outlet />
      </main>
      <GlobalOverlays
        botState={props.botState}
        error={props.error}
        showConfirm={props.showConfirm}
        onDismissError={props.onDismissError}
        onDismissConfirm={props.onDismissConfirm}
        onConfirmStart={props.onConfirmStart}
      />
    </div>
  )
}

function GlobalOverlays({
  botState,
  error,
  showConfirm,
  onDismissError,
  onDismissConfirm,
  onConfirmStart,
}: Pick<AppShellState, 'botState' | 'error' | 'showConfirm' | 'onDismissError' | 'onDismissConfirm' | 'onConfirmStart'>) {
  return (
    <>
      {error && (
        <div
          style={{
            position: 'fixed',
            top: 16,
            right: 16,
            background: 'var(--color-danger)',
            border: '1px solid var(--color-danger)',
            borderRadius: 12,
            padding: '12px 16px',
            zIndex: 1001,
            maxWidth: 400,
            boxShadow: '0 12px 24px rgba(0,0,0,0.25)',
            color: '#fff',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Error</div>
              <div style={{ fontSize: 11, opacity: 0.95, lineHeight: 1.4 }}>{error}</div>
            </div>
            <button
              onClick={onDismissError}
              style={{
                background: 'transparent',
                border: 'none',
                cursor: 'pointer',
                fontSize: 18,
                padding: 0,
                width: 20,
                height: 20,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              ×
            </button>
          </div>
        </div>
      )}

      {showConfirm && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.6)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
          }}
        >
          <div
            style={{
              background: 'var(--color-surface)',
              border: '1px solid var(--color-border-strong)',
              borderRadius: 18,
              padding: 24,
              minWidth: 400,
              maxWidth: 500,
            }}
          >
            <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text)', marginBottom: 12 }}>
              Launch Legacy Bot Stack?
            </h3>
            <p style={{ fontSize: 12, color: 'var(--color-text-muted)', marginBottom: 20, lineHeight: 1.6 }}>
              This will start all Docker containers and initialize the agent swarm. The bot will begin executing trades based on configured strategies and risk limits.
            </p>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button
                onClick={onDismissConfirm}
                style={{
                  padding: '8px 16px',
                  borderRadius: 10,
                  fontSize: 12,
                  fontWeight: 600,
                  background: 'var(--color-surface-2)',
                  color: 'var(--color-text-muted)',
                }}
              >
                Cancel
              </button>
              <button
                onClick={() => void onConfirmStart()}
                style={{
                  padding: '8px 16px',
                  borderRadius: 10,
                  fontSize: 12,
                  fontWeight: 600,
                  background: botState === 'running' ? 'var(--color-danger)' : 'var(--color-success)',
                  color: '#fff',
                }}
              >
                Launch Bot
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

function AppRoutes(props: AppShellState) {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/hyperliquid" replace />} />

      <Route element={<HyperliquidLayout {...props} />}>
        <Route path="/hyperliquid" element={<HyperliquidTerminalView />} />
      </Route>

      <Route element={<DashboardShell {...props} />}>
        <Route
          path="/command"
          element={
            <CommandCenter
              botState={props.botState}
              dockerStatus={props.dockerStatus}
              onBotToggle={props.onBotToggle}
            />
          }
        />
        <Route path="/polymarket" element={<PolymarketView botState={props.botState} paperMode={props.paperMode} />} />
        <Route path="/charts" element={<ChartsView />} />
        <Route path="/latency" element={<LatencyView />} />
        <Route path="/agents" element={<AgentObservabilityView />} />
      </Route>

      <Route path="*" element={<Navigate to="/hyperliquid" replace />} />
    </Routes>
  )
}

function App() {
  const [showConfirm, setShowConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [, setClockTick] = useState(0)
  const [theme, setTheme] = useState<Theme>(getInitialTheme)

  const { startBot, stopBot } = useBotControl()
  const botStatus = useBotStatus(2000)

  const botState = (botStatus.data?.state as BotState) || 'stopped'
  const dockerStatus = botStatus.data?.docker_status || 'stopped'
  const paperMode = botStatus.data?.paper_mode ?? true

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    if (typeof window.localStorage?.setItem === 'function') {
      window.localStorage.setItem(THEME_KEY, theme)
    }
  }, [theme])

  useEffect(() => {
    const interval = setInterval(() => setClockTick((tick) => tick + 1), 1000)
    return () => clearInterval(interval)
  }, [])

  const currentTime = new Date().toLocaleTimeString('nl-NL', {
    hour12: false,
    timeZone: 'Europe/Amsterdam',
  })

  const handleBotToggle = () => {
    if (botState === 'stopped') {
      setShowConfirm(true)
      setError(null)
      return
    }

    if (botState === 'running') {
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

  return (
    <BrowserRouter>
      <AppRoutes
        botState={botState}
        currentTime={currentTime}
        dockerStatus={dockerStatus}
        paperMode={paperMode}
        theme={theme}
        showConfirm={showConfirm}
        error={error}
        onThemeToggle={() => setTheme((value) => (value === 'dark' ? 'light' : 'dark'))}
        onBotToggle={handleBotToggle}
        onConfirmStart={confirmStart}
        onDismissConfirm={() => setShowConfirm(false)}
        onDismissError={() => setError(null)}
      />
    </BrowserRouter>
  )
}

export default App
