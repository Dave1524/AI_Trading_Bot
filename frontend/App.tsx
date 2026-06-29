import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes } from 'react-router-dom'

import './App.css'
import { AppShell, type Theme } from './components/AppShell'
import { useAuthStore } from './stores/authStore'
import { LoginView } from './views/LoginView'
import { CommandCenter } from './views/CommandCenter'
import { PolymarketView } from './views/PolymarketView'
import { ChartsView } from './views/ChartsView'
import { LatencyView } from './views/LatencyView'
import { AgentObservabilityView } from './views/AgentObservabilityView'
import { HyperliquidTerminalView } from './views/HyperliquidTerminalView'
import { useBotControl, useBotStatus } from './hooks/useBotControl'
import { formatDisplayTimeWithLabel } from './lib/displayTimezone'
import type { BotState } from './types'

const THEME_KEY = 'polyscalper-theme'

type ShellRouteProps = {
  botState: BotState
  currentTime: string
  theme: Theme
  showConfirm: boolean
  error: string | null
  onThemeToggle: () => void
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

function ShellRoute({ fixedHeight, ...props }: ShellRouteProps & { fixedHeight?: boolean }) {
  return (
    <AppShell {...props} navItems={navItems} fixedHeight={fixedHeight}>
      <Outlet />
    </AppShell>
  )
}

type AppRoutesProps = ShellRouteProps & {
  dockerStatus: string
  paperMode: boolean
  onBotToggle: () => void
}

function AppRoutes({ dockerStatus, paperMode, onBotToggle, ...shell }: AppRoutesProps) {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/hyperliquid" replace />} />

      <Route element={<ShellRoute {...shell} />}>
        <Route path="/hyperliquid" element={<HyperliquidTerminalView />} />
      </Route>

      <Route element={<ShellRoute {...shell} fixedHeight />}>
        <Route
          path="/command"
          element={
            <CommandCenter
              botState={shell.botState}
              dockerStatus={dockerStatus}
              onBotToggle={onBotToggle}
            />
          }
        />
        <Route path="/polymarket" element={<PolymarketView botState={shell.botState} paperMode={paperMode} />} />
        <Route path="/charts" element={<ChartsView />} />
        <Route path="/latency" element={<LatencyView />} />
        <Route path="/agents" element={<AgentObservabilityView />} />
      </Route>

      <Route path="*" element={<Navigate to="/hyperliquid" replace />} />
    </Routes>
  )
}

function App() {
  const token = useAuthStore((s) => s.token)
  if (!token) return <LoginView />

  const [showConfirm, setShowConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [currentTime, setCurrentTime] = useState(() => formatDisplayTimeWithLabel(Date.now()))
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
    const interval = setInterval(() => setCurrentTime(formatDisplayTimeWithLabel(Date.now())), 1000)
    return () => clearInterval(interval)
  }, [])

  const toggleBot = () => {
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
        onBotToggle={toggleBot}
        onConfirmStart={confirmStart}
        onDismissConfirm={() => setShowConfirm(false)}
        onDismissError={() => setError(null)}
      />
    </BrowserRouter>
  )
}

export default App
