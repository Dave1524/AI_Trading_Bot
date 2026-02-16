import { useEffect, useState } from 'react'
import './App.css'

const API_BASE = '/api'

type HealthData = {
  redis: string
  timestamp: number
  agents: Record<string, { connected: boolean; last_seen: string | null }>
}

type MetricsData = {
  timestamp: number
  metrics: Record<string, unknown>
}

type TradeLogData = {
  trades: Array<Record<string, unknown>>
  count: number
}

function useFetch<T>(url: string, refreshMs = 5000): { data: T | null; error: string | null; loading: boolean } {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const fetch_ = async () => {
      try {
        const res = await fetch(`${API_BASE}${url}`)
        if (!res.ok) throw new Error(res.statusText)
        const json = await res.json()
        setData(json)
        setError(null)
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Disconnected')
        setData(null)
      } finally {
        setLoading(false)
      }
    }
    fetch_()
    const id = setInterval(fetch_, refreshMs)
    return () => clearInterval(id)
  }, [url, refreshMs])

  return { data, error, loading }
}

function App() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    (typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light'
  )

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
  }, [theme])

  const health = useFetch<HealthData>('/health')
  const metrics = useFetch<MetricsData>('/metrics')
  const tradeLog = useFetch<TradeLogData>('/trade-log')

  const disconnected = health.error || metrics.error

  return (
    <div className="app">
      <header>
        <h1>PolyScalper Dashboard</h1>
        <button className="theme-toggle" onClick={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}>
          {theme === 'light' ? '🌙' : '☀️'} {theme}
        </button>
      </header>

      {disconnected && (
        <div className="banner disconnected">
          Disconnected — API unreachable. Check Redis and dashboard API.
        </div>
      )}

      <section>
        <h2>Agent Health</h2>
        {health.loading ? (
          <p>Loading…</p>
        ) : health.data ? (
          <div className="health-grid">
            {Object.entries(health.data.agents).map(([name, info]) => (
              <div key={name} className={`health-card ${info.connected ? 'ok' : 'off'}`}>
                <span className="agent-name">{name}</span>
                <span className="status">{info.connected ? '●' : '○'}</span>
              </div>
            ))}
          </div>
        ) : (
          <p>—</p>
        )}
      </section>

      <section>
        <h2>Metrics (STRAT-005)</h2>
        {metrics.loading ? (
          <p>Loading…</p>
        ) : metrics.data?.metrics ? (
          <div className="metrics-grid">
            <div className="metric-card">
              <span className="label">Win Rate</span>
              <span className="value">
                {String((metrics.data.metrics.win_rate as { win_rate_pct?: number })?.win_rate_pct ?? '—')}%
              </span>
            </div>
            <div className="metric-card">
              <span className="label">Net PnL (30d)</span>
              <span className="value">
                $ {String((metrics.data.metrics.profitability as { net_pnl_usd?: number })?.net_pnl_usd ?? '—')}
              </span>
            </div>
            <div className="metric-card">
              <span className="label">Cost/Trade</span>
              <span className="value">
                $ {String((metrics.data.metrics.cost_per_trade as { rolling_7d_avg_usd?: number })?.rolling_7d_avg_usd ?? '—')}
              </span>
            </div>
          </div>
        ) : (
          <p>—</p>
        )}
      </section>

      <section>
        <h2>Trade Log (24h)</h2>
        {tradeLog.loading ? (
          <p>Loading…</p>
        ) : tradeLog.data?.trades?.length ? (
          <table className="trade-table">
            <thead>
              <tr>
                <th>Market</th>
                <th>Dir</th>
                <th>Outcome</th>
                <th>PnL %</th>
              </tr>
            </thead>
            <tbody>
              {tradeLog.data.trades.slice(-20).reverse().map((t, i) => (
                <tr key={i}>
                  <td>{String(t.market_id ?? '—')}</td>
                  <td>{String(t.direction ?? '—')}</td>
                  <td>{String(t.outcome ?? '—')}</td>
                  <td>{String(t.pnl_pct ?? '—')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No trades</p>
        )}
      </section>
    </div>
  )
}

export default App
