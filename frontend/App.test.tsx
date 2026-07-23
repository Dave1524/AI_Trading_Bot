import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import { useAuthStore } from './stores/authStore'

vi.mock('./hooks/useBotControl', () => ({
  useBotControl: () => ({
    startBot: vi.fn().mockResolvedValue({ ok: true }),
    stopBot: vi.fn().mockResolvedValue({ ok: true }),
    loading: false,
    error: null,
  }),
  useBotStatus: () => ({
    data: {
      state: 'running',
      docker_status: 'running',
      paper_mode: true,
      timestamp: Date.now(),
    },
    error: null,
    loading: false,
  }),
}))

vi.mock('./views/HyperliquidTerminalView', () => ({
  HyperliquidTerminalView: () => <div data-testid="hyperliquid-view">Hyperliquid Terminal</div>,
}))

vi.mock('./views/CommandCenter', () => ({
  CommandCenter: () => <div data-testid="command-view">Command Center</div>,
}))

vi.mock('./views/PolymarketView', () => ({
  PolymarketView: () => <div data-testid="polymarket-view">Polymarket</div>,
}))

vi.mock('./views/ChartsView', () => ({
  ChartsView: () => <div data-testid="charts-view">Charts</div>,
}))

vi.mock('./views/LatencyView', () => ({
  LatencyView: () => <div data-testid="latency-view">Latency</div>,
}))

vi.mock('./views/AgentObservabilityView', () => ({
  AgentObservabilityView: () => <div data-testid="agents-view">Agents</div>,
}))

function renderAt(path: string) {
  window.history.pushState({}, '', path)
  return render(<App />)
}

describe('App routes', () => {
  beforeEach(() => {
    if (typeof window.localStorage?.removeItem === 'function') {
      window.localStorage.removeItem('polyscalper-theme')
    }
    document.documentElement.removeAttribute('data-theme')
    // App gates on auth (renders LoginView without a token); seed one so these
    // tests exercise the routed shell rather than the login screen.
    useAuthStore.setState({ token: 'test-token' })
  })

  afterEach(() => {
    cleanup()
    useAuthStore.setState({ token: null })
  })

  it('redirects / to /hyperliquid', async () => {
    renderAt('/')

    await waitFor(() => expect(window.location.pathname).toBe('/hyperliquid'))

    expect(screen.getByTestId('hyperliquid-layout')).toBeInTheDocument()
    expect(screen.getByTestId('hyperliquid-view')).toBeInTheDocument()
    expect(screen.queryByTestId('dashboard-layout')).not.toBeInTheDocument()
  })

  it('renders the hyperliquid route outside the dashboard shell', () => {
    renderAt('/hyperliquid')

    expect(screen.getByTestId('hyperliquid-layout')).toBeInTheDocument()
    expect(screen.getByTestId('app-topbar')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Hyperliquid' })).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByTestId('dashboard-layout')).not.toBeInTheDocument()
  })

  it.each([
    ['/command', 'command-view', 'Command Center'],
    ['/polymarket', 'polymarket-view', 'Polymarket'],
    ['/charts', 'charts-view', 'Charts'],
    ['/latency', 'latency-view', 'Latency'],
    ['/agents', 'agents-view', 'Agents'],
  ])('renders %s inside the dashboard shell', (path, testId, activeLabel) => {
    renderAt(path)

    expect(screen.getByTestId('dashboard-layout')).toBeInTheDocument()
    expect(screen.getByTestId(testId)).toBeInTheDocument()
    expect(screen.getByTestId('app-topbar')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: activeLabel })).toHaveAttribute('aria-current', 'page')
    expect(screen.queryByTestId('hyperliquid-layout')).not.toBeInTheDocument()
  })
})
